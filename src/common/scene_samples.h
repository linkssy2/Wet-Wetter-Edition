#pragma once

#include <cstdint>

namespace wet {

// WET renders the 1280x720 scene at a padded pitch. Both attachments
// must agree, including depth-only draws. Smaller passes reuse the bases.
inline bool SceneSamples(uint32_t pitch, uint32_t base, bool depth) {
    return pitch == 1360 && base == (depth ? 0u : 782u);
}

}  // namespace wet
