#include "outfit_textures.h"
#include "cpu/ppc_ops.h"
#include "gpu/xenos_format.h"
#include "kernel/memory.h"
#include <algorithm>
#include <cstring>
#include <span>

namespace wet::outfits {
namespace {
constexpr unsigned kFirst = 0xEF000;
constexpr unsigned kHeader = 0x1000;
constexpr unsigned kBytes = 0x30000;  // Tiled BC1 base level followed by packed mip chain.
constexpr unsigned kCount = 12;
constexpr unsigned kDiffuse[] = {9, 0, 3, 6};  // Body, face, left and right limbs.

// The disc's alternate outfit has injuries baked into the limb maps. For
// Workout, soften these spots on private copies, keeping the tattoo and
// clothing outside the masks. Coordinates are in the original UV atlas.
void SoftenInjuries(uint8_t* level, unsigned material) {
    struct Spot { int x, y, radius; };
    constexpr Spot left[] = {{202, 64, 22}, {193, 160, 31}, {204, 230, 66}, {180, 288, 32}, {418, 392, 67}};
    constexpr Spot right[] = {{65, 167, 77}, {31, 266, 41}, {306, 78, 36}, {335, 138, 29}, {174, 280, 28},
                              {417, 233, 26}, {343, 272, 62}, {341, 364, 28}, {54, 411, 65}};
    const auto spots = material == 3 ? std::span<const Spot>(left) : std::span<const Spot>(right);
    // Leave the packed tail (16x16 and smaller) alone.
    for (unsigned width = 128; width >= 8; width /= 2) {
        const unsigned pitch = std::max(width, 32u);
        const int step = 512 / width;
        for (unsigned y = 0; y < width; ++y) {
            for (unsigned x = 0; x < width; ++x) {
                int strength = 0;
                for (auto spot : spots) {
                    int dx = int(x) * step + step / 2 - spot.x;
                    int dy = int(y) * step + step / 2 - spot.y;
                    int r = spot.radius - step / 2;
                    if (r > 0)
                        strength = std::max(strength, 16 - 16 * (dx * dx + dy * dy) / (r * r));
                }
                if (!strength) continue;
                uint8_t* block = level + 8 * xenos::TiledOffset2D(x, y, pitch, 3);
                auto soften = [strength](unsigned color) -> uint16_t {
                    unsigned red = color >> 11, green = color >> 5 & 63, blue = color & 31;
                    // Lift only the darker endpoints toward the surrounding skin tone.
                    auto lift = [strength](int channel, int target) {
                        return channel + (std::max(0, target - channel) * strength + 9) / 19;
                    };
                    return (lift(red, 27) << 11) | (lift(green, 37) << 5) | lift(blue, 14);
                };
                uint16_t a = ppc_ld16(block), b = ppc_ld16(block + 2);
                uint16_t c = soften(a), d = soften(b);
                // Keep BC1's original transparency mode when endpoints converge.
                // One green step is the smallest separation in RGB565.
                if (a > b && c <= d) {
                    c = d | 0x20;
                    d &= ~0x20;
                } else if (a <= b && c > d) {
                    c = d;
                }
                ppc_st16(block, c);
                ppc_st16(block + 2, d);
            }
        }
        level += pitch * pitch * 8;
    }
}
}  // namespace

bool Textures::Load(const std::vector<uint8_t>& archive) {
    if (base_) return true;
    if (archive.size() != 0x400000) return false;
    static_assert(kFirst + kCount * (kHeader + kBytes) <= 0x400000);
    const auto* first = archive.data() + kFirst;
    for (unsigned i = 0; i < kCount; ++i) {
        const auto* h = first + i * (kHeader + kBytes);
        if (ppc_ld32(h) != 0x34200007 || ppc_ld32(h + 8) != 512 || ppc_ld32(h + 12) != 512 ||
            ppc_ld32(h + 36) != 10 || ppc_ld32(h + 40) != 0x1A200152 ||
            ppc_ld32(h + 56) != kHeader || ppc_ld32(h + 60) != kBytes) return false;
    }
    const auto va = mem::AllocPhysical((kCount + 2) * kBytes, mem::kMemLargePages,
                                       0, mem::kPhysicalSize - 1, mem::kLargePage);
    if (!va) return false;
    auto* data = mem::Base() + va;
    for (unsigned i = 0; i < kCount; ++i)
        std::memcpy(data + i * kBytes, first + i * (kHeader + kBytes) + kHeader, kBytes);
    for (unsigned i = 0; i < 2; ++i) {
        auto* clean = data + (kCount + i) * kBytes;
        std::memcpy(clean, data + kDiffuse[2 + i] * kBytes, kBytes);
        SoftenInjuries(clean, 3 + i);
    }
    base_ = mem::PhysicalFromVirtual(va);
    return true;
}

void Textures::Bind(uint8_t* fetch, unsigned material, bool clean) const {
    if (!base_ || !fetch || material < 1 || material > 4 || (clean && material == 2)) return;
    auto bind = [&](unsigned slot, unsigned index) {
        auto* p = fetch + 24 * slot;
        const uint32_t address = base_ + index * kBytes;
        // Change the tiled layout and addresses, retaining native sampling,
        // swizzle, signs, LOD bias and clamp modes for each shader slot.
        ppc_st32(p, (ppc_ld32(p) & 0x003FFFFF) | 0x84000000);
        ppc_st32(p + 4, (ppc_ld32(p + 4) & 0xF00) | address | 0x52);
        ppc_st32(p + 8, 511u | (511u << 13));
        ppc_st32(p + 16, (ppc_ld32(p + 16) & ~0x3FCu) | (9u << 6));
        ppc_st32(p + 20, (ppc_ld32(p + 20) & 0x1FF) | 0xA00 | (address + 0x20000));
    };
    const unsigned first = kDiffuse[material - 1];
    // Guest registers for diffuse, normal and specular. The face has a
    // separate blood layer on register 1. Keep that and shared lighting.
    bind(material == 2 ? 0 : 1, clean && material >= 3 ? kCount + material - 3 : first);
    bind(material == 2 ? 2 : 0, first + 1);
    bind(material == 2 ? 5 : 2, first + 2);
}
}  // namespace wet::outfits
