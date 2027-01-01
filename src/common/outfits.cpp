#include "outfits.h"
#include "outfit_assets.h"
#include "outfit_textures.h"
#include <algorithm>
#include "gpu/backend.h"
#include "gpu/compiler.h"
#include "core/log.h"
#include <array>
#include <bit>
#include <cstdlib>
#include <cstring>
#include <vector>

namespace wet::outfits {
namespace {
using namespace gpu;
using Matrix = std::array<uint8_t, 48>;
using Fetches = std::array<uint8_t, 32 * 24>;

uint32_t Word(const uint8_t* p) {
    uint32_t v;
    std::memcpy(&v, p, sizeof v);
    return __builtin_bswap32(v);
}
float Float(const uint8_t* p) { return std::bit_cast<float>(Word(p)); }
void Scale(uint8_t* p, float factor) {
    auto v = __builtin_bswap32(std::bit_cast<uint32_t>(Float(p) * factor));
    std::memcpy(p, &v, sizeof v);
}

// Joint numbers in the gameplay model's three local skinning palettes.
constexpr uint8_t jacket[] = {3,4,5,7,8,42,44,45,70,72,74,75,100,103,105,110,113};
constexpr uint8_t trousers[] = {3,4,113,114,115,116,117,120,121,122,123,124,127,131,134};
constexpr uint8_t shirt[] = {3,4,5,42,45,46,47,48,49,51,52,53,54,56,57,58,60,61,62,63,65,66,67,
    70,72,75,76,77,78,79,81,82,83,84,86,87,88,90,91,92,93,95,96,97,100,110,113,114,115,121,131,134};

// The prologue rig omits two accessory joints before the pelvis and another
// before the belt. Its upper-arm twist helpers have no gameplay draw slots.
unsigned Joint(unsigned id) {
    if (id == 71 || id == 101) return id - 27;
    if (id <= 110) return id;
    return id + (id <= 129 ? 2 : 3);
}

struct Material {
    unsigned id{};
    std::vector<uint8_t> original, tucked, vertices, indices, upper, upperStrip;
    std::vector<unsigned> joints;
    std::array<Matrix, 52 * 2 + 64> bank{};
    std::array<StreamFetch, 32> streams{};
    Fetches fetches{};

    void Build(const uint8_t* model, unsigned section) {
        const auto* header = model + Word(model + 68 + 8 * section);
        id = section;
        const auto* mesh = model + Word(header + 64);
        const auto* source = model + Word(mesh + 4);
        const auto* strip = model + Word(mesh + 12);
        // Same weights, bind pose, normal, tangent and UV as the 56-byte
        // gameplay shirt stream. Supply its missing vertex colour.
        original.resize(Word(mesh + 8) / 52 * 56);
        for (size_t i = 0; i < original.size(); i += 56, source += 52) {
            std::memcpy(original.data() + i, source, 52);
            original[i + 52] = 255;
        }
        indices.assign(strip, strip + Word(mesh + 16));
        // The matching neck uses the first 33 slots of the gameplay face
        // palette in order. Keep that draw's own matrices and bank selector.
        if (section == 2) return;
        const auto* palette = model + Word(header + 116);
        for (unsigned i = 0; i < Word(header + 120); ++i)
            joints.push_back(Joint(Word(palette + 8*i)));
        vertices.resize(original.size());

        // Wounded keeps the gameplay trousers. Tuck the red top slightly
        // inside the waistband and drop the cutscene boots and lower body.
        tucked = original;
        for (size_t i = 0; i < tucked.size(); i += 56) {
            auto* p = tucked.data() + i + 16;
            const float factor = 1.f - std::clamp((1.12f - Float(p+4)) * 2.3f, 0.f, .18f);
            Scale(p, factor);
            Scale(p+8, factor);
        }
        // Preserve the winding of each strip, even where its first surviving
        // triangle has odd parity. The original stream uses BE16 restart.
        unsigned n = 0;
        uint16_t tri[3]{};
        for (size_t i = 0; i < indices.size(); i += 2) {
            const uint16_t ix = (strip[i] << 8) | strip[i + 1];
            if (ix == 0xffff) { n = 0; continue; }
            tri[n % 3] = ix;
            if (++n < 3) continue;
            auto a = tri[n % 3], b = tri[(n+1) % 3], c = tri[(n+2) % 3];
            if (a == b || b == c || a == c) continue;
            if (!(n & 1)) std::swap(a,b);
            auto keep = [&](unsigned k) { return Float(tucked.data() + 56*k + 20) >= 1.00f; };
            if (keep(a) && keep(b) && keep(c)) {
                for (auto k : {a,b,c}) {
                    upper.push_back(uint8_t(k >> 8));
                    upper.push_back(uint8_t(k));
                }
                // Rage only has a prepared strip pipeline. Restart after each
                // clipped triangle so its winding matches the lit triangle list.
                upperStrip.insert(upperStrip.end(), upper.end() - 6, upper.end());
                upperStrip.insert(upperStrip.end(), 2, 0xff);
            }
        }
    }

    void InitFace(const StreamFetch& face) {
        // Vertex order differs, but the mouth's white mask shares UVs.
        std::vector<uint32_t> mouth;
        for (size_t i = 0; i < face.size; i += 56)
            if (Word(face.data + i + 52) == 0xffffffff)
                mouth.push_back(Word(face.data + i + 48));
        for (size_t i = 0; i < original.size(); i += 56)
            if (std::find(mouth.begin(), mouth.end(), Word(original.data() + i + 48)) != mouth.end())
                std::memset(original.data() + i + 52, 255, 4);
        vertices.resize(original.size());
    }
};

struct Wardrobe {
    std::vector<uint8_t> archive;
    Textures textures;
    Material materials[4];
    std::array<Matrix, 141> pose{};
    DrawPart draws[4]{};
    State shirtState;
    uint8_t constants[512 * 16], bools[8 * 4], loops[32 * 4];
    uint64_t sampleFrame = UINT64_MAX;
    unsigned sampled = 0, shirtBank = 0;
    bool ready = false;

    bool Load() {
        if (archive.empty()) return ready;
        auto raw = std::move(archive);
        if (!textures.Load(raw)) {
            LOGE("WET: cannot load outfit textures, using the default costume");
            return false;
        }
        // ReadArchive pins all four blocks, including this model's offsets.
        const uint8_t* model = raw.data() + 0x75000;
        materials[0].Build(model, 1);
        materials[1].Build(model, 3);
        materials[2].Build(model, 4);
        materials[3].Build(model, 2);
        return ready = true;
    }

    template<size_t N>
    bool Sample(const State& s, const DrawArgs& a, unsigned slot, const uint8_t (&ids)[N],
                uint64_t frame, unsigned bit) {
        const auto& stream = a.streams[slot];
        if (!stream.data || stream.first || stream.size != 3*N*48 || stream.fetch.stride != 16 ||
            stream.endian != 2 || stream.fetch.address || stream.fetch.format != 0xE6) return false;
        const float row = Float(s.consts + 9*16);
        if (row != 0 && row != N*3 && row != N*6) return false;
        if (sampleFrame != frame || (sampled & bit)) sampled = 0;
        sampleFrame = frame;
        sampled |= bit;
        auto* palette = stream.data + uint32_t(row)*16;
        for (unsigned j = 0; j < N; ++j) std::memcpy(pose[ids[j]].data(), palette + j*48, 48);
        return true;
    }

    // The camera can sort the shirt ahead of either other skinning palette.
    // Keep its shader and constants, not the guest's mutable constant pointers.
    void SaveShirt(const State& s) {
        shirtState = s;
        std::memcpy(constants, s.consts, sizeof constants);
        if (s.bools) std::memcpy(bools, s.bools, sizeof bools);
        if (s.loops) std::memcpy(loops, s.loops, sizeof loops);
        shirtState.consts = constants;
        shirtState.bools = s.bools ? bools : nullptr;
        shirtState.loops = s.loops ? loops : nullptr;
        shirtState.fetch = nullptr; // each material owns its fetches
    }

    void PrepareDraw(const State& s, const DrawArgs& a, unsigned slot, unsigned index, unsigned outfit, bool defer) {
        auto& m = materials[index];
        const bool pants = outfit == 3 && m.id != 2;
        const bool rage = slot == kRagePalette;
        const auto& ib = pants ? (rage ? m.upperStrip : m.upper) : m.indices;
        const unsigned count = unsigned(s.vs->info.fetches.size());
        for (unsigned j = 0; j < count; ++j) {
            auto& v = m.streams[j] = a.streams[j];
            if (v.data == a.streams[0].data) {
                v.data = m.vertices.data();
                v.size = uint32_t(m.vertices.size());
            } else if (m.id != 2) {
                v.data = m.bank.front().data();
                v.size = sizeof m.bank;
            }
        }
        std::memcpy(m.fetches.data(), s.fetch, m.fetches.size());
        if (!rage) textures.Bind(m.fetches.data(), m.id, outfit == 2);
        auto& part = draws[index];
        part = {a, m.fetches.data(), defer ? &shirtState : nullptr};
        part.args.streams = m.streams.data();
        part.args.indices = ib.data();
        part.args.count = uint32_t(ib.size()/2);
        if (pants && !rage) part.args.prim = kPrimTriangleList;
    }

    void Pose(unsigned index, unsigned outfit, uint64_t frame) {
        auto& m = materials[index];
        const bool pants = outfit == 3 && m.id != 2;
        const auto& source = pants ? m.tucked : m.original;
        std::memcpy(m.vertices.data(), source.data(), source.size());
        secondary::ApplyMotion(m.vertices, frame);
        if (m.id == 2) return;
        for (unsigned j = 0; j < m.joints.size(); ++j) m.bank[shirtBank + j] = pose[m.joints[j]];
#ifdef WET_REPLAY
        static const bool timing = std::getenv("WET_FRAME_TIMES") != nullptr;
        if (timing) return;
        unsigned moved[2]{};
        for (size_t p = 16; p < m.vertices.size(); p += 56) {
            const auto* bind = source.data() + p;
            if (std::memcmp(bind, m.vertices.data() + p, 12)) ++moved[Float(bind + 4) < 1.15f];
        }
        LOGR("WET wardrobe: %llu outfit %u mat %u count %u moved %u %u %016llX", frame, outfit, m.id,
             draws[index].args.count, moved[0], moved[1], gpu::Hash64(m.vertices.data(), m.vertices.size()));
#endif
    }
};
Wardrobe wardrobe;
} // namespace

void Prepare(const std::filesystem::path& disc) {
    // Read once at boot, before the first combat frame. Guest memory becomes
    // available later. Only an equipped alternative needs texture storage.
    wardrobe.archive = ReadArchive(disc);
}

bool Replace(Skin skin, unsigned outfit, const State& s, const DrawArgs& a, uint64_t frame, std::span<const DrawPart>& parts) {
    if (!s.consts || !s.fetch || !s.ps || !a.indices || a.index32 || a.base_vertex ||
        a.prim != kPrimTriangleStrip) return false;
    auto& w = wardrobe;
    const auto [section, slot] = skin;
    const auto count = s.vs->info.fetches.size();
    if (section == Section::Shadow || slot >= count || count > w.materials[0].streams.size() || !w.Load())
        return false;
    if (section == Section::Face || section == Section::Shirt) {
        for (const auto& stream : std::span(a.streams, count)) {
            if (stream.first || (stream.data != a.streams[0].data && stream.data != a.streams[slot].data))
                return false;
        }
    }
    if (section == Section::Face) {
        // The gameplay neck ends inside the jacket, short of the open collar.
        auto& face = w.materials[3];
        if (face.vertices.empty()) face.InitFace(a.streams[0]);
        w.PrepareDraw(s, a, slot, 3, outfit, false);
        w.Pose(3, outfit, frame);
        parts = {w.draws + 3, 1};
        return true;
    }
    constexpr unsigned coat = 1, legs = 2, top = 4, complete = coat | legs | top;
    if (section == Section::Jacket) {
        if (!w.Sample(s, a, slot, jacket, frame, coat)) return false;
    } else if (section == Section::Trousers) {
        if (!w.Sample(s, a, slot, trousers, frame, legs)) return false;
    } else if (section == Section::Shirt) {
        if (!w.Sample(s, a, slot, shirt, frame, top)) return false;
        w.shirtBank = unsigned(Float(s.consts + 9*16)) / 3;
        const bool defer = w.sampled != complete;
        if (defer) w.SaveShirt(s);
        for (unsigned i = 0; i < 3; ++i) w.PrepareDraw(s, a, slot, i, outfit, defer);
    } else {
        return false;
    }
    // Wounded keeps the gameplay trousers even if they complete the pose.
    const bool keep = section == Section::Trousers && outfit == 3;
    if (w.sampled != complete) return !keep;
    w.sampled = 0;
    for (unsigned i = 0; i < 3; ++i) w.Pose(i, outfit, frame);
    if (keep) w.draws[3] = {a, s.fetch};
    parts = {w.draws, keep ? 4u : 3u};
    return true;
}
} // namespace wet::outfits
