#include "app/app.h"
#include "core/log.h"
#include "cpu/ppc_ops.h"
#include "gpu/backend.h"
#include "gpu/compiler.h"
#include "kernel/kernel.h"
#include "kernel/memory.h"

#include <array>
#include <atomic>
#include <unordered_map>

namespace wet {
namespace {
using Words = std::vector<uint32_t>;
using Programs = std::unordered_map<uint64_t, Words>;
using gpu::ShaderStage;
using gpu::ShaderTarget;

// GFx builds these programs in memory. Only the linkage and observed draw
// states are known ahead of time. The actual inputs come from this disc.
struct Pair {
    uint64_t vs, ps;
    bool remap;
    unsigned states;
};
constexpr Pair kPairs[] = {
    {0x8bbbfbfe1638e9ee, 0x1c3e4445e53e2454, true,  0x13}, // combat HUD
    {0xd3f4dabbade8b2bd, 0xed6ec6255781cea6, true,  0x13},
    {0x755411a1e2a3a6ec, 0x453bf05c787c3da8, false, 0x03},
    {0xce25a556817a852d, 0x8a67cc42a8b04494, false, 0x60},
    {0x8bbbfbfe1638e9ee, 0x7906ecae2afb4cf1, false, 0x1f},
};
constexpr std::array<uint32_t, 20> State(uint32_t blend, uint32_t depth = 0, bool mask = false) {
    return {mask ? 0u : 28u, 0, 0, 0, depth ? 20u : 0u, 1, blend, blend, blend, blend,
            mask ? 0u : 15u, 0, depth, depth ? 65535u : 0u, 32768, 0, 0, 3, 0, 0};
}
constexpr auto kStates = std::array{
    State(0x1060106), State(0x7060706), State(0x1860186),
    State(0x1060106, 513), State(0x7060706, 513),
    State(0x10001, 34561, true), State(0x7060706, 34561, true),
};

bool Readable(uint32_t p, uint32_t bytes) {
    return p >= mem::kVirtualBase && !(p & 3) && bytes && bytes <= 4096 && p <= UINT32_MAX - bytes &&
           mem::IsCommitted(p) && mem::IsCommitted(p + bytes - 1);
}

// A compiler blob carries its code after the header. A live XDK shader
// object instead supplies a separate pointer to the same words.
Words ReadProgram(uint8_t* base, uint32_t c, uint32_t code) {
    if (!Readable(c, 0x1c) || PPC_LD32(c) >> 8 != 0x102a11) return {};
    const auto info = PPC_LD32(c + 0x18);
    if (info > 4096 || c > UINT32_MAX - info || !Readable(c + info, 8)) return {};
    if (!code) {
        const auto header = PPC_LD32(c + 4);
        if (header < info + 8 || !Readable(c, header)) return {};
        code = c + header;
    }
    const auto start = PPC_LD32(c + info), size = PPC_LD32(c + info + 4);
    if (start > 4096 || code > UINT32_MAX - start || size % 12 || !Readable(code + start, size)) return {};
    Words words(size / 4);
    for (uint32_t i = 0; i < words.size(); ++i) words[i] = PPC_LD32(code + start + i * 4);
    return words;
}

// Same XDK 7978 object layout as ObjectShader. Snapshot only the words,
// while the movie owns the renderer. No guest pointers escape to the worker.
void Collect(uint8_t* base, uint32_t wrapper, bool vertex, Programs& programs) {
    // The 24-byte GFx handles receive their XDK objects at 82C7A200 / 82C7A398.
    if (!Readable(wrapper, 24)) return;
    const auto object = PPC_LD32(wrapper + 8);
    const uint32_t offset = vertex ? 0x368 : 0x28;
    if (!Readable(object, offset + 0x1c)) return;
    const auto code = PPC_LD32(object + (vertex ? 0x20 : 0x18));
    if (!code) return;
    auto words = ReadProgram(base, object + offset, code);
    if (words.empty()) return;
    const auto hash = gpu::Hash64(words.data(), words.size() * sizeof(uint32_t));
    for (const auto& pair : kPairs)
        if (hash == (vertex ? pair.vs : pair.ps)) {
            programs.try_emplace(hash, std::move(words));
            return;
        }
}

bool Compile(const Words& words, bool vertex, bool remap, ShaderTarget target, std::vector<uint8_t>& out) {
    gpu::ShaderOptions options;
    options.sampler_heap = target == ShaderTarget::Dxil;
    if (remap) {
        options.export_map[0] = 15;
        options.export_map[1] = 0;
        options.export_map[2] = 1;
    }
    gpu::ShaderInfo info;
    auto hlsl = gpu::TranslateShader(vertex ? ShaderStage::Vertex : ShaderStage::Pixel,
                                     words.data(), words.size(), options, info, target);
    const auto* profile = target == ShaderTarget::Dxbc ? (vertex ? L"vs_5_0" : L"ps_5_0")
                                                       : (vertex ? L"vs_6_0" : L"ps_6_0");
    return !info.unknown && !info.memexport && gpu::CompileHlsl(hlsl, profile, out, target);
}

struct IntroSource {
    uint32_t address, length, entry, flags;
    uint64_t hash;
};

// The movie and GFx shaders have no disc microcode. Use the same XDK
// compiler, arguments and buffer ownership as the game's four call sites.
Words IntroWords(PPCContext& ctx, const IntroSource& src) {
    auto* base = kernel::g_base;
    const uint32_t out = uint32_t(ctx.r[1]) + 4;
    PPC_ST32(out, 0);
    const int32_t result = int32_t(kernel::CallGuest(ctx, 0x83079A38,
        {src.address, src.length, 0, 0, src.entry, src.entry - 8, src.flags, out, 0, 0}));
    const auto blob = PPC_LD32(out);
    if (!Readable(blob, 4)) return {};
    const auto table = PPC_LD32(blob);
    if (!Readable(table, 16)) return {};
    Words words;
    if (result >= 0) {
        const auto c = uint32_t(kernel::CallGuest(ctx, PPC_LD32(table + 12), {blob}));
        words = ReadProgram(base, c, 0);
        if (!words.empty() && gpu::Hash64(words.data(), words.size() * sizeof(uint32_t)) != src.hash)
            words.clear();
    }
    kernel::CallGuest(ctx, PPC_LD32(table + 8), {blob});
    return words;
}

void Prepare(const Programs& programs, ShaderTarget target) {
    // Retain the immutable bytecode behind the published spans, including
    // across a device reset. A missing pair falls back to normal first use.
    static std::array<std::vector<uint8_t>, std::size(kPairs) * 2> code;
    static std::vector<gpu::PipelineInput> draws;
    for (size_t i = 0; i < std::size(kPairs); ++i) {
        const auto& pair = kPairs[i];
        const auto vs = programs.find(pair.vs), ps = programs.find(pair.ps);
        if (vs == programs.end() || ps == programs.end()) continue;
        auto& v = code[2*i];
        auto& p = code[2*i+1];
        if (!Compile(vs->second, true, pair.remap, target, v) ||
            !Compile(ps->second, false, false, target, p)) continue;
        if (target == ShaderTarget::Dxil)
            for (unsigned s = 0; s < kStates.size(); ++s)
                if (pair.states & (1u << s)) draws.push_back({v, p, kStates[s]});
    }
    if (!draws.empty()) gpu::g_runtime_pipelines.store(&draws, std::memory_order_release);
#ifdef WET_REPLAY
    LOGR("WET GFx: %zu programs, %zu pipeline recipes", programs.size(), draws.size());
#endif
}
} // namespace

void PrepareIntroShaders(PPCContext& ctx) {
    static std::atomic<bool> once{false};
    if (once.exchange(true)) return;
    // VS/PS pairs from 82B97100, 82B97218 and 82C6DFB0, 82C6DE90.
    constexpr IntroSource intro[] = {
        {0x8230cf38, 512, 0x8230fe98, 1, 0x8bbbfbfe1638e9ee},
        {0x8230e7d0, 379, 0x8230fea8, 1, 0x7906ecae2afb4cf1},
        {0x8231ba70, 105, 0x8231c00c, 0, 0xfb6a8403f62c1c61},
        {0x8231bae0, 608, 0x8231bfec, 0, 0xd910a568401fb552},
    };
    PPCContext call = ctx;
    call.r[1] -= 16;
    if (!Readable(uint32_t(call.r[1]), 16)) return;
    kernel::W32(uint32_t(call.r[1]), uint32_t(ctx.r[1]));
    kernel::W32(uint32_t(call.r[1]) + 8, uint32_t(ctx.lr));
    const auto renderer = app::Get().renderer;
    const auto target = renderer == app::Renderer::D3D12 ? ShaderTarget::Dxil :
                        renderer == app::Renderer::D3D11 ? ShaderTarget::Dxbc : ShaderTarget::Spirv;
    static std::array<std::vector<uint8_t>, 4> code;
    static std::vector<gpu::PipelineInput> draws;
    for (unsigned i = 0; i < std::size(intro); ++i) {
        const auto words = IntroWords(call, intro[i]);
#ifdef WET_REPLAY
        LOGR("WET intro: %08x %zu words", intro[i].address, words.size());
#endif
        if (!words.empty() && !Compile(words, !(i & 1), false, target, code[i])) code[i].clear();
    }
    if (target != ShaderTarget::Dxil) return;
    if (!code[0].empty() && !code[1].empty()) draws.push_back({code[0], code[1], kStates[1]});
    auto movie = State(0x10001);
    movie[18] = 2; // triangle strip with 32-bit restart
    if (!code[2].empty() && !code[3].empty()) draws.push_back({code[2], code[3], movie});
    if (!draws.empty()) gpu::g_device_pipelines.store(&draws, std::memory_order_release);
}

void WarmMenuShaders(uint8_t* base) {
    static std::atomic<bool> started{false};
    if (started.load(std::memory_order_relaxed)) return;
    // Movie manager (82AE1798), GFx wrapper (82AE17E4), renderer (82B9B13C).
    const auto manager = PPC_LD32(0x834b9e18);
    if (!Readable(manager, 48)) return;
    const auto gfx = PPC_LD32(manager + 44);
    if (!Readable(gfx, 20)) return;
    const auto r = PPC_LD32(gfx + 16);
    if (!Readable(r, 188) || PPC_LD32(r) != 0x82310b44 || PPC_LD8(r + 16) != 1 ||
        !PPC_LD32(r + 184) || PPC_LD32(r + 184) != PPC_LD32(0x8347f618)) return;
    ShaderTarget target;
    if (gpu::RendererActive(app::Renderer::D3D12)) target = ShaderTarget::Dxil;
    else if (gpu::RendererActive(app::Renderer::D3D11)) target = ShaderTarget::Dxbc;
    else if (gpu::RendererActive(app::Renderer::Vulkan)) target = ShaderTarget::Spirv;
    else return;
    if (started.exchange(true)) return;
    Programs programs;
    for (unsigned i = 0; i < 5; ++i) Collect(base, PPC_LD32(r + 64 + i*4), true, programs);
    for (unsigned i = 0; i < 24; ++i) Collect(base, PPC_LD32(r + 88 + i*4), false, programs);
    if (!programs.empty())
        gpu::Post([programs = std::move(programs), target] { Prepare(programs, target); });
}
} // namespace wet
