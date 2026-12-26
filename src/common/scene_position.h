#pragma once
#include "gpu/shaders.h"

namespace wet {

class ScenePosition final : public gpu::ShaderHooks {
    static constexpr uint64_t kComposite = 0xF4E1980FC409EFC9ull;
    static constexpr uint64_t kFilm = 0x17A57C3AC2412238ull;
    static constexpr uint64_t kScaleformImage = 0x7906ECAE2AFB4CF1ull;

    std::string Vpos(uint64_t hash) const override {
        switch (hash) {
        case kComposite:
        case kFilm:
            return "(i.pos.xy - 0.5) * g_vpos_scale";
        // These screen effects normalise abs(VPOS) by the scene dimensions
        // without adding a half texel. Sample at the host pixel centre.
        case 0x5AD868172F256BE0ull:
        case 0xCE744613C2D5D0DCull:
            return "i.pos.xy * g_vpos_scale";
        default:
            return {};
        }
    }

    static std::string FilmPosition(uint32_t address, gpu::ShaderTarget) {
        // The composite adds half a host texel in the fetch. Film instead uses
        // guest pixel centres. Rebase after instruction 8 takes abs(VPOS), so
        // the first subpixel can be negative without folding over the edge.
        if (address == 8) return "r[2].xy += 0.5 * (g_vpos_scale - 1.0);";
        return {};
    }

    static std::string ImageCoverage(uint32_t address, gpu::ShaderTarget) {
        // Scaleform multiplies the transformed image alpha by edge coverage.
        // At a partially covered pixel, extrapolation can make coverage
        // negative. A negative fade bias then lights up the sprite border.
        if (address == 3) return "r[2].w = saturate(r[2].w);";
        return {};
    }

    InstructionHook PixelInstructions(uint64_t hash) const override {
        if (hash == kScaleformImage) return ImageCoverage;
        return hash == kFilm ? FilmPosition : nullptr;
    }
};

inline void InstallScenePosition() {
    static const ScenePosition hooks;
    gpu::g_shader_hooks = &hooks;
}

}  // namespace wet
