#pragma once
#include <cstdint>
#include <vector>

namespace wet::outfits {
class Textures {
public:
    bool Load(const std::vector<uint8_t>& archive);
    void Bind(uint8_t* fetch, unsigned material, bool clean) const;

private:
    uint32_t base_ = 0;
};
}  // namespace wet::outfits
