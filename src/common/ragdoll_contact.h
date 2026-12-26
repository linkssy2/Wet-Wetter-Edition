#pragma once
#include "secondary_motion.h"
#include <cstdint>

namespace wet::contact {
using secondary::Vec3;
constexpr float Miss = 1e10f;

struct Strike {
    Vec3 origin, direction;
    float reach, cosine;
    bool sword;
    uint64_t hitObject = 0;

    // Return distance along the clipped shot, or radial distance squared
    // inside the sword arc. Limb centers approximate the prone silhouette.
    float Score(Vec3 center, uint64_t object = 0) const {
        auto d = center - origin;
        if (sword) {
            if (!(d.y > -1.35f && d.y < 1.45f)) return Miss;
            d.y = 0;
            const float r2 = Dot(d, d);
            if (r2 <= reach * reach && Dot(d, direction) >= std::sqrt(r2) * cosine - .15f)
                return r2;
        } else {
            // When WET itself hit this object, its ray ends at the skin.
            // Score the actual contact point without extending through cover.
            if (object && object == hitObject) {
                const auto offset = d - direction * reach;
                const float r2 = Dot(offset, offset);
                if (r2 < .36f * .36f) return reach + r2;
            }
            const float t = Dot(d, direction);
            if (t > 0 && t <= reach) {
                const auto offset = d - direction * t;
                if (Dot(offset, offset) <= .205f * .205f) return t;
            }
        }
        return Miss;
    }
};

// Sweep the player's last step so even a large frame can't skip a foot.
inline float WalkScore(Vec3 center, Vec3 feet, Vec3 forward, float step) {
    auto d = center - feet;
    if (!(d.y > -.35f && d.y < .85f)) return Miss;
    d.y = 0;
    const float along = Dot(d, forward);
    if (along < -step - .1f) return Miss;
    if (along < 0) d = d + forward * (std::min)(step, -along);
    const float r2 = Dot(d, d);
    return r2 < .65f * .65f ? r2 : Miss;
}
}
