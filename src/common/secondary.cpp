#include "secondary_motion.h"
#include "outfits.h"
#include "gpu/backend.h"
#include "gpu/compiler.h"
#include "settings.h"
#ifdef WET_REPLAY
#include <cstdlib>
#include "core/log.h"
#include "pc.h"
#endif

#include <bit>
#include <chrono>
#include <cstring>

namespace wet::secondary {
namespace {
using Pair = std::array<Vec3, 2>;
using outfits::Section;

float Read(const uint8_t* p) {
    uint32_t word;
    std::memcpy(&word, p, 4);
    return std::bit_cast<float>(__builtin_bswap32(word));
}
Vec3 Read3(const uint8_t* p) { return {Read(p), Read(p + 4), Read(p + 8)}; }
void Write3(uint8_t* p, Vec3 v) {
    for (float f : {v.x, v.y, v.z}) {
        auto word = __builtin_bswap32(std::bit_cast<uint32_t>(f));
        std::memcpy(p, &word, 4);
        p += 4;
    }
}

struct Bone {
    Vec3 x, y, z, translation;
    explicit Bone(const uint8_t* p)
        : x(Read3(p)), y(Read3(p + 16)), z(Read3(p + 32)),
          translation{Read(p + 12), Read(p + 28), Read(p + 44)} {}
    Vec3 Rotate(Vec3 v) const { return {Dot(x,v), Dot(y,v), Dot(z,v)}; }
    Vec3 Local(Vec3 v) const { return x * v.x + y * v.y + z * v.z; }
    Vec3 Point(Vec3 v) const { return Rotate(v) + translation; }
};

template<bool Hip>
struct Region {
    Motion<2, Hip> motion;
    Pair offsets{};
    uint64_t last = UINT64_MAX;
    double clock = 0;

    // The first matching pass samples the animated pose. Reuse that result
    // across the jacket, undershirt, collar and shadow, in any draw order.
    void Update(uint64_t frame, double now, const uint8_t* palette, Section section, uint32_t percent) {
        if (frame == last) return;
        if (!percent) {
            motion.Reset();
            offsets = {};
            last = frame;
            clock = now;
            return;
        }
        if (frame != last + 1) motion.Reset();
        const bool shadow = section == Section::Shadow;
        // The chest joint is first in the face palette.
        const unsigned parentSlot = section == Section::Face ? 0 : Hip && shadow ? 22 : 2;
        const Bone parent(palette + parentSlot * 48);
        Pair anchors, rests;
        for (int i = 0; i < 2; ++i) {
            const float side = i ? -1.f : 1.f;
            if constexpr (Hip) {
                const Vec3 seat{side * .07f, .952f, -.092f};
                const unsigned thigh = shadow ? (i ? 27 : 23) : (i ? 8 : 3);
                // Preserve the native blend at the back of each trouser leg.
                anchors[i] = parent.Point(seat) * .8f + Bone(palette + 48 * thigh).Point(seat) * .2f;
                rests[i] = parent.Rotate({side * .055f, -.06f, -.092f});
            } else {
                anchors[i] = parent.Point({side * .066f, 1.365f, .146f});
                rests[i] = parent.Rotate({side * .032f, .036f, .095f});
            }
        }
        const Pair world = motion.Advance(anchors, rests, float(now - clock));
        const float strength = (std::min)(percent, 200u) / 100.f;
        for (int i = 0; i < 2; ++i) {
            const Vec3 delta = parent.Local(world[i]) * (Hip ? .4f : .32f);
            // Ignore invalid matrices and sub-micron motion once settled.
            const float squared = Dot(delta, delta);
            offsets[i] = {};
            if (!(squared > 1e-12f && squared < .03f * .03f)) continue;

            // Above 100%, keep small motion linear but ease the largest swings
            // into the last 2 mm before the jacket and trousers start folding.
            float gain = strength;
            if (strength > 1.f) {
                constexpr float knee = Hip ? .026f : .018f;
                constexpr float room = .002f;
                const float length = std::sqrt(squared);
                const float excess = length * strength - knee;
                if (excess > 0.f)
                    gain = (std::max)(1.f, (knee + room * excess / (room + excess)) / length);
            }
            offsets[i] = delta * gain;
        }
        clock = now;
        last = frame;
    }
};

Vec3 Cross(Vec3 a, Vec3 b) {
    return {a.y*b.z-a.z*b.y, a.z*b.x-a.x*b.z, a.x*b.y-a.y*b.x};
}
float Smooth(float x) { return x*x*(3.f-2.f*x); }
float Slope(float x) { return 6.f*x*(1.f-x); }

// A continuous falloff in Rubi's bind pose gives both sides of a duplicated
// garment seam the same displacement, including across separate draws.
void Deform(uint8_t* vertex, bool shadow, bool hip, const Pair& offsets) {
    uint8_t* pos = vertex + (shadow ? 12 : 16);
    const Vec3 p = Read3(pos);
    // Stop above the lower spine blend. Its jacket fold closes in the dive.
    const Vec3 center = hip ? Vec3{.071f,.948f,-.105f} : Vec3{.065f,1.375f,.148f};
    const Vec3 radius = hip ? Vec3{.104f,.107f,.095f} : Vec3{.099f,.088f,.097f};
    if (std::abs(p.y - center.y) >= radius.y || std::abs(p.z - center.z) >= radius.z ||
        std::abs(p.x) >= center.x + radius.x) return;
    const float t = std::clamp(.5f + p.x * 8.f, 0.f, 1.f);
    Vec3 delta{}, gradient[2]{};
    for (int i = 0; i < 2; ++i) {
        const float side = i ? -1.f : 1.f;
        const Vec3 d{(p.x - side*center.x)/radius.x, (p.y-center.y)/radius.y, (p.z-center.z)/radius.z};
        const float q = 1.f - Dot(d,d);
        if (q <= 0.f) continue;
        const float weight = Smooth(i ? 1.f - t : t);
        delta = delta + offsets[i] * (weight * Smooth(q));
        gradient[i] = Vec3{d.x/radius.x, d.y/radius.y, d.z/radius.z} * (-2.f * weight * Slope(q));
        gradient[i].x += side * 8.f * Slope(t) * Smooth(q);
    }
    if (Dot(delta,delta) == 0.f) return;
    Write3(pos, p + delta);
    if (shadow) return;

    // Apply the cofactor of the deformation gradient to the original normal.
    const Vec3 n = Read3(vertex + 28), u = offsets[0], v = offsets[1];
    const Vec3 a = gradient[0], b = gradient[1];
    Vec3 normal = n * (1.f + Dot(u,a) + Dot(v,b)) - a * Dot(u,n) - b * Dot(v,n)
                + Cross(a,b) * Dot(Cross(u,v),n);
    const float length = Length(normal);
    if (length > .001f) Write3(vertex + 28, normal * (1.f / length));
}

// Renderer
struct Mesh {
    Section section;
    uint32_t size, stride, indices, bones, paletteSlot;
    uint64_t hash, shader;
};

// The car-hopping and skydiving models reorder some vertices and strips,
// but their local joint lists match the ordinary gameplay model exactly.
constexpr Mesh meshes[] = {
    {Section::Jacket,   66060, 60,  2144, 17, 8, 0x9eb243791a176f2dull, 0x3a0d9641a30bee8cull},
    {Section::Shirt,    92848, 56,  3588, 52, 7, 0xa5410822991b14c8ull, 0x613f565e0ffa4618ull},
    {Section::Trousers, 81256, 56,  2920, 15, 7, 0x38b071d3b4800fbeull, 0x613f565e0ffa4618ull},
    {Section::Shadow,   64224, 24, 10704, 33, 3, 0xf4c7a7fc5eee2d75ull, 0xc5f1386eba62a48aull},
    {Section::Face,     54040, 56,  2406, 35, 7, 0xdb35ddd4f16ae3e4ull, 0x613f565e0ffa4618ull},
    {Section::Jacket,   66060, 60,  2144, 17, 8, 0x4c4d4b0c5920d991ull, 0x3a0d9641a30bee8cull},
    {Section::Jacket,   66060, 60,  2143, 17, 8, 0x6944c9db82dc7f5cull, 0x3a0d9641a30bee8cull},
    {Section::Shirt,    92848, 56,  3600, 52, 7, 0xf7634a8844354717ull, 0x613f565e0ffa4618ull},
};

Region<false> chest;
Region<true> hip;

const gpu::StreamFetch* Body(const gpu::State& s, const gpu::DrawArgs& a, uint64_t frame,
                             unsigned outfit, outfits::Skin& skin) {
    const auto count = s.vs->info.fetches.size();
    if (count < 6 || count > 32 || !s.consts) return nullptr;
    const auto& v = a.streams[0];
    if (!v.data || v.first || v.endian != 2) return nullptr;
    const Mesh* mesh = nullptr;
    uint64_t hash = 0;
    // Rage draws the same skinned vertices through a textureless silhouette shader.
    const bool rage = outfit && count == 7 && s.vs->hash == 0xb4bbb58f342ef18bull &&
                      s.ps && s.ps->hash == 0x04b223441fb49d29ull;
    for (auto& m : meshes) {
        if (m.size != v.size || m.indices != a.count || m.stride != v.fetch.stride ||
            (!rage && (m.shader != s.vs->hash || count <= m.paletteSlot)) ||
            (m.section == Section::Face && !outfit) || (rage && m.section == Section::Shadow)) continue;
        if (!hash) hash = gpu::Hash64(v.data, v.size);
        if (hash == m.hash) {
            mesh = &m;
            break;
        }
    }
    if (!mesh) return nullptr;
    const auto section = mesh->section;
    skin = {section, rage ? outfits::kRagePalette : mesh->paletteSlot};
    const bool shadow = section == Section::Shadow, legs = section == Section::Trousers;
    // Keep every pass of one pose at the same strength, including its shadow.
    static uint64_t sampleFrame = UINT64_MAX;
    static uint32_t chestPercent, buttPercent;
    if (sampleFrame != frame) {
        chestPercent = pc::ChestMotion();
        buttPercent = pc::ButtMotion();
        sampleFrame = frame;
    }
    if (shadow ? !chestPercent && !buttPercent : !(legs ? buttPercent : chestPercent)) return nullptr;
    const auto& bank = a.streams[skin.slot];
    if (!bank.data || bank.first || bank.endian != 2 || bank.fetch.stride != 16 ||
        bank.fetch.address || bank.fetch.format != 0xE6 || bank.size != mesh->bones * 48 * 3) return nullptr;
    // The skin shader selects one of three matrix banks via c9.x, in rows.
    const float row = Read(s.consts + 9 * 16);
    if (row != 0 && row != mesh->bones * 3 && row != mesh->bones * 6) return nullptr;
    const auto* palette = bank.data + uint32_t(row) * 16;
    using Clock = std::chrono::steady_clock;
    const double now = std::chrono::duration<double>(Clock::now().time_since_epoch()).count();
    if (!legs) chest.Update(frame, now, palette, section, chestPercent);
    if (section == Section::Face) return nullptr;
    if (legs || shadow) hip.Update(frame, now, palette, section, buttPercent);

    // The title submits under its draw lock. CopyDraw snapshots these bytes
    // before the next draw. Leave the original streams and skeleton untouched.
    static uint8_t bytes[meshes[1].size];
    if (v.size > sizeof(bytes)) return nullptr;
    static gpu::StreamFetch streams[32];
    std::memcpy(bytes, v.data, v.size);
    for (uint32_t offset = 0; offset < v.size; offset += mesh->stride) {
        uint8_t* vertex = bytes + offset;
        const uint8_t bone = vertex[0];
        if (shadow && bone != 2 && bone != 22 && bone != 23 && bone != 27) continue;
        const bool lower = legs || (shadow && bone != 2);
        Deform(vertex, shadow, lower, lower ? hip.offsets : chest.offsets);
    }
    std::copy_n(a.streams, count, streams);
    for (size_t i = 0; i < count; ++i) {
        if (streams[i].data != v.data) continue;
        if (streams[i].first || streams[i].size != v.size) return nullptr;
        streams[i].data = bytes;
    }
#ifdef WET_REPLAY
    // Keep synchronous per-mesh file writes and validation hashes out of timing runs.
    static const bool timing = std::getenv("WET_FRAME_TIMES") != nullptr;
    if (timing) return streams;
    LOGR("WET motion: %llu %04X %u %u %.6f %.6f %.6f %.6f %016llX", frame, pc::State(), v.size,
         uint32_t(row), Length(chest.offsets[0]), Length(chest.offsets[1]), Length(hip.offsets[0]),
         Length(hip.offsets[1]), gpu::Hash64(bytes, v.size));
#endif
    return streams;
}

// The white aiming ring is a camera-facing quad. Its position comes from
// the draw transform. The ten lock-on arrows share its VS but use another PS.
const gpu::StreamFetch* Reticle(const gpu::State& s, const gpu::DrawArgs& a) {
    if (s.vs->hash != 0x7383414B41ED036Aull || !s.ps || s.ps->hash != 0xD2CDFF93794CF0B8ull ||
        a.prim != gpu::kPrimTriangleStrip || s.vs->info.fetches.size() != 2) return nullptr;
    const auto percent = pc::ReticlePercent();
    if (percent == 100) return nullptr;
    const auto& v = a.streams[0];
    const auto& uv = a.streams[1];
    if (!v.data || v.first || v.endian != 2 || v.size != 64 || v.fetch.stride != 16 ||
        v.fetch.address || v.fetch.format != 0xF9 || uv.data != v.data || uv.first ||
        uv.size != v.size || uv.fetch.stride != 16 || uv.fetch.address != 12) return nullptr;

    // Another dynamics.lu material shares the shader. Only the four weapon
    // reticle meshes should change, even if another quad has the same layout.
    switch (gpu::Hash64(v.data, v.size)) {
        case 0x11729C5C0035087Eull: // pistols
        case 0x89555EA5DA9A5760ull: // shotgun
        case 0x9DD5F850D3B41CF5ull: // SMG
        case 0x56C5C0C0BDC33093ull: // crossbow
            break;
        default: return nullptr;
    }
    // CopyDraw snapshots both attributes. Scale local XY around the origin
    // without changing the guest buffer, UVs, depth or aiming ray.
    thread_local uint8_t bytes[64];
    thread_local gpu::StreamFetch streams[2];
    std::memcpy(bytes, v.data, sizeof(bytes));
    const float scale = percent * 0.01f;
    for (unsigned i = 0; i < sizeof(bytes); i += 16) {
        auto p = Read3(bytes + i);
        Write3(bytes + i, {p.x * scale, p.y * scale, p.z});
    }
    std::copy_n(a.streams, 2, streams);
    streams[0].data = streams[1].data = bytes;
#ifdef WET_REPLAY
    static thread_local uint32_t logged;
    if (logged != percent) {
        LOGR("WET reticle: %u%% local x %.7f -> %.7f", percent, Read(v.data), Read(bytes));
        logged = percent;
    }
#endif
    return streams;
}
} // namespace

void ApplyMotion(std::span<uint8_t> vertices, uint64_t frame) {
    // All materials share the same bind-space field, including seams.
    const bool upper = chest.last == frame && pc::ChestMotion();
    const bool lower = hip.last == frame && pc::ButtMotion();
    if (!upper && !lower) return;
    for (size_t i = 0; i < vertices.size(); i += 56) {
        auto* p = vertices.data() + i;
        const bool low = Read(p + 20) < 1.15f;
        if (low ? lower : upper) Deform(p, false, low, low ? hip.offsets : chest.offsets);
    }
}
} // namespace wet::secondary

namespace wet {
void InstallVertexEdits() {
    gpu::g_edit_draw = [](const gpu::State& s, const gpu::DrawArgs& a, uint64_t frame,
                          std::span<const gpu::DrawPart>& parts) {
        // Sample the original animation even when an outfit replaces its draws.
        outfits::Skin skin;
        const auto outfit = pc::Outfit();
        auto* streams = a.count == 4 ? secondary::Reticle(s, a) : secondary::Body(s, a, frame, outfit, skin);
        if (outfit && skin.section != outfits::Section::Other) {
            auto args = a;
            if (streams) args.streams = streams;
            if (outfits::Replace(skin, outfit, s, args, frame, parts)) return true;
        }
        if (!streams) return false;
        static thread_local gpu::DrawPart part;
        part = {a, s.fetch};
        part.args.streams = streams;
        parts = {&part, 1};
        return true;
    };
}
}
