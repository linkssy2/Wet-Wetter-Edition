#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <span>
#include <thread>

#include "app/app.h"
#include "common/shader_recipes.h"
#include "core/log.h"
#include "gpu/compiler.h"
#include "gpu/shader_object.h"

namespace wet {
namespace {
using namespace warmup;
using gpu::ShaderStage;
using gpu::ShaderTarget;
using Bytes = std::vector<uint8_t>;

struct Program {
    ShaderStage stage;
    std::span<const uint32_t> words;
};

gpu::ShaderOptions Options(const Variant& recipe, ShaderTarget target) {
    gpu::ShaderOptions options;
    options.alpha_test = recipe.alpha;
    options.vpos_reg = recipe.vpos;
    options.sampler_heap = target == ShaderTarget::Dxil;
    return options;
}

using Timings = std::array<std::atomic<int64_t>, gpu::kShaderTargets>;

bool Compile(const Program& source, const Variant& recipe, Bytes& dxil, Timings& timings) {
    const bool vertex = source.stage == ShaderStage::Vertex;
    auto build = [&](ShaderTarget target, Bytes& result) {
        const auto start = std::chrono::steady_clock::now();
        gpu::ShaderInfo info;
        const auto options = Options(recipe, target);
        const auto hlsl = gpu::TranslateShader(source.stage, source.words.data(), source.words.size(), options, info, target);
        const auto* profile = target == ShaderTarget::Dxbc ? (vertex ? L"vs_5_0" : L"ps_5_0")
                                                          : (vertex ? L"vs_6_0" : L"ps_6_0");
        const bool ok = !info.unknown && !info.memexport && gpu::CompileHlsl(hlsl, profile, result, target);
        const auto elapsed = std::chrono::steady_clock::now() - start;
        timings[size_t(target)] += std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count();
        return ok;
    };
    Bytes code_out;
#ifdef _WIN32
    if (!build(ShaderTarget::Dxil, dxil) || !build(ShaderTarget::Dxbc, code_out)) return false;
#endif
    return build(ShaderTarget::Spirv, code_out);
}

bool ReadLibrary(const std::filesystem::path& assets, std::vector<uint32_t>& words, std::vector<Program>& library) {
    // The recipe indices refer to this exact ordered library, extracted by setup.
    std::ifstream file(assets / "pc/shader-inputs.dat", std::ios::binary);
    if (!file) return false;
    words.resize(kSourceBytes / 4);
    if (!file.read(reinterpret_cast<char*>(words.data()), words.size() * 4) || file.peek() != EOF ||
        gpu::Hash64(words.data(), words.size() * 4) != kSourceHash) return false;
    std::span<const uint32_t> data(words);
    while (!data.empty()) {
        if (data.size() < 2 || data[0] > 1 || !data[1] || data[1] % 12 || data[1] / 4 > data.size() - 2) return false;
        library.push_back({ShaderStage(data[0]), data.subspan(2, data[1] / 4)});
        data = data.subspan(2 + data[1] / 4);
    }
    return library.size() == kProgramCount;
}

void RunWorkers(auto work, unsigned count = std::clamp(std::thread::hardware_concurrency() * 3 / 4, 1u, 12u)) {
    std::vector<std::jthread> workers;
    for (unsigned i = 1; i < count; ++i) workers.emplace_back(work);
    work();
}
}  // namespace

void WarmGameShaders(const std::filesystem::path& assets) {
    std::vector<uint32_t> words;
    std::vector<Program> library;
    if (!ReadLibrary(assets, words, library)) {
        LOGR("WET: shader inputs missing or invalid, translating on demand");
        return;
    }
    // Run the current translator and title hooks at startup. Otherwise even
    // a cache hit has to regenerate the entire HLSL string at first draw.
    // PreparedShader stores keys, not bytecode. On Linux the only target is SPIR-V.
#ifdef _WIN32
    constexpr auto target = ShaderTarget::Dxil;
#else
    constexpr auto target = ShaderTarget::Spirv;
#endif
    std::vector<gpu::PreparedShader> shaders(library.size());
    for (const auto& recipe : kVariants) {
        if (recipe.source >= library.size()) return;
        shaders[recipe.source].dxil.push_back({Options(recipe, target), {}, {}});
    }
    std::atomic<size_t> next = 0;
    RunWorkers([&] {
        for (;;) {
            const size_t i = next++;
            if (i >= shaders.size()) break;
            auto& shader = shaders[i];
            if (shader.dxil.empty()) continue;
            const auto& source = library[i];
            shader.stage = source.stage;
            shader.code.assign(source.words.begin(), source.words.end());
            gpu::TranslateShader(source.stage, source.words.data(), source.words.size(), {}, shader.info);
            const auto* profile = source.stage == ShaderStage::Vertex ? L"vs_6_0" : L"ps_6_0";
            for (auto& variant : shader.dxil) {
                auto hlsl = gpu::TranslateShader(source.stage, source.words.data(), source.words.size(),
                                                 variant.options, variant.info, target);
                variant.key = gpu::KeyHlsl(hlsl, profile);
            }
        }
    });
    for (auto& shader : shaders)
        if (!shader.dxil.empty()) gpu::RegisterPreparedShader(std::move(shader));
#ifdef _WIN32
    LOGR("WET: prepared linkage and D3D12 cache keys for %zu variants", std::size(kVariants));
#else
    LOGR("WET: prepared linkage and %s cache keys for %zu variants", "Vulkan", std::size(kVariants));
#endif
}

int PrepareGameShaders(const std::filesystem::path& assets) {
    std::vector<uint32_t> words;
    std::vector<Program> library;
    if (!ReadLibrary(assets, words, library)) return 1;
#ifdef _WIN32
    LOGR("WET: preparing %zu game variants for D3D12, D3D11 and Vulkan", std::size(kVariants));
#else
    LOGR("WET: preparing %zu game variants for Vulkan", std::size(kVariants));
#endif
    // Use the runtime's own compiler and lookup keys. A repeat setup only
    // compiles missing or damaged records and keeps variants learned in play.
    std::array<Bytes, std::size(kVariants) + 1> dxil;
    std::atomic<size_t> next = 0;
    std::atomic<size_t> completed = 0;
    Timings timings{};
    std::atomic<bool> failed = false;
#ifdef _WIN32
    const auto* cancel = _wgetenv(L"WET_CANCEL_FILE");
#else
    const auto* cancel = std::getenv("WET_CANCEL_FILE");
#endif
    auto work = [&] {
        while (!failed) {
            const size_t i = next++;
            if (i >= std::size(kVariants)) break;
            if (cancel && *cancel && std::filesystem::exists(cancel)) {
                failed = true;
                break;
            }
            const auto& recipe = kVariants[i];
            if (recipe.source >= library.size() || !Compile(library[recipe.source], recipe, dxil[i + 1], timings)) {
                LOGE("Could not prepare WET shader variant %zu", i);
                failed = true;
                break;
            }
            const auto done = ++completed;
            const auto step = 20 * done / std::size(kVariants);
            if (step != 20 * (done - 1) / std::size(kVariants)) {
                std::printf("Preparing shaders %zu%%\n", step * 5);
                std::fflush(stdout);
            }
        }
    };
    // Setup runs before the game starts. Leave startup and in-game threading alone.
    const unsigned workers = std::clamp(std::thread::hardware_concurrency(), 1u, 16u);
    RunWorkers(work, workers);
    LOGR("WET: %u shader workers, cumulative worker seconds: D3D12 %.2f, D3D11 %.2f, Vulkan %.2f",
         workers, timings[size_t(ShaderTarget::Dxil)].load() / 1e6,
         timings[size_t(ShaderTarget::Dxbc)].load() / 1e6, timings[size_t(ShaderTarget::Spirv)].load() / 1e6);
    if (failed || !gpu::PrepareVulkanPassShaders()) return 1;
#ifdef _WIN32
    if (!gpu::PrepareD3D12PassShaders() || !gpu::PrepareD3D11PassShaders()) return 1;
#endif
    if (!gpu::PrepareShaderCaches()) return 1;
#ifdef _WIN32
    std::vector<gpu::PipelineInput> pipelines;
    pipelines.reserve(std::size(kDraws));
    for (const auto& draw : kDraws)
        pipelines.push_back({dxil[draw.vs], dxil[draw.ps], kStates[draw.state]});
    LOGR("WET: preparing %zu local D3D12 pipelines", pipelines.size());
    std::puts("Preparing local Direct3D 12 pipelines");
    std::fflush(stdout);
    // A D3D11 or Vulkan machine may have no D3D12 device or driver blob support.
    app::Load();  // A repair or update can already have a saved MSAA setting.
    if (!gpu::PrepareD3D12Pipelines(pipelines, 720)) return 2;
#endif
    return 0;
}
}  // namespace wet
