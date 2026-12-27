#include "view.h"
#include "pc.h"
#include "settings.h"
#include "gpu/backend.h"

#include <algorithm>
#include <atomic>
#include <bit>
#include <cmath>
#include <cstring>

namespace wet::view {
namespace {
std::atomic<float> windowAspect{Native}, active{Native};

// Full-screen layers share the HUD's image and solid mesh programs.
bool Backdrop(const uint8_t* matrix, bool solid) {
    if (!matrix) return false;
    auto value = [matrix](int index) {
        uint32_t word;
        std::memcpy(&word, matrix + index * 4, 4);
        return std::bit_cast<float>(__builtin_bswap32(word));
    };
    const float xx = value(0), xy = value(1), x = value(3), y = value(7);
    // The fade after the countdown overscans both axes. Ordinary HUD meshes
    // also start near the top left, but do not use this scale and overscan.
    if (solid) return xy == 0 && std::abs(xx - 6.6375e-5f) < 1.e-7f &&
                      std::abs(x + 1.01f) < .001f && std::abs(y - 1.0125f) < .001f;
    // Pause tint and torn paper are anchored at the top left or top centre.
    if (xx > 4.e-5f && xy == 0 && std::abs(y - 1.f) < .003f &&
        (std::abs(x + 1.f) < .003f || std::abs(x) < .003f)) return true;
    // hudFilth draws the same vignette tile at four quarter turns. Keep its
    // corners and scissor on the scene when the HUD is fitted to a taller view.
    return std::abs(std::abs(x) - 1.f) < .01f && std::abs(std::abs(y) - 1.f) < .01f &&
           std::abs(std::max(std::abs(xx), std::abs(xy)) - 1.6974e-5f) < 1.e-7f;
}

// WET's Scaleform image, mesh, mask and text programs on the final colour
// target. Keep film, full-frame effects and world geometry at scene width.
gpu::Canvas Hud(const gpu::State& s, float aspect) {
    // On wider displays the player HUD movie fits its own bounds before
    // Scaleform culls off-stage clips. Pause screens still use the centred canvas.
    if (aspect == Native || (aspect > Native && pc::InGame()) ||
        !s.vs || !s.ps || (s.Reg(gpu::kRbSurfaceInfo) & 0x3fff) != 1360 ||
        (s.Reg(gpu::kRbColorInfo) & 0xfff) != 782) return {};
    const auto vs = s.vs->hash, ps = s.ps->hash;
    const bool image = vs == 0x8BBBFBFE1638E9EEull && ps == 0x7906ECAE2AFB4CF1ull;
    const bool solid = vs == 0xD3F4DABBADE8B2BDull && ps == 0xED6EC6255781CEA6ull;
    if ((image || (solid && aspect < Native)) && Backdrop(s.consts, solid)) return {};
    if (!(image || solid || (vs == 0x8BBBFBFE1638E9EEull && ps == 0x1C3E4445E53E2454ull) ||
          (vs == 0xCE25A556817A852Dull && ps == 0x8A67CC42A8B04494ull) ||
          (vs == 0x755411A1E2A3A6ECull && ps == 0x453BF05C787C3DA8ull))) return {};
    return {std::min(1.f, Native / aspect), std::min(1.f, aspect / Native), 640, 360};
}
}

void Install() { gpu::g_draw_canvas = Hud; }

void Resize(unsigned width, unsigned height) {
    if (width && height) windowAspect = std::clamp(float(width) / height, 4.f / 3, 32.f / 9);
}

float Aspect() {
    switch (pc::AspectMode()) {
    case 1: return windowAspect.load();
    case 2: return 21.f / 9;
    case 3: return 32.f / 9;
    default: return Native;
    }
}

float FovScale() { return pc::FovPercent() / 100.f; }
void Activate(float aspect) { active = aspect; }
float PresentAspect() { return active.load(); }

void StateChanged(unsigned state) {
    // Pause and the title's modal prompt keep the last world image.
    if (state != 0x248 && state != 0x5474 && state != 0x6DFC) active = Native;
}
}  // namespace wet::view
