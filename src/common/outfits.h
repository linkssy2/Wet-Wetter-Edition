#pragma once

#include <filesystem>
#include <span>
#include <cstdint>

namespace gpu { struct State; struct DrawArgs; struct DrawPart; }
namespace wet::outfits {
enum class Section { Other, Jacket, Shirt, Trousers, Shadow, Face };
constexpr unsigned kRagePalette = 4;
struct Skin {
    Section section = Section::Other;
    unsigned slot = 0;
};
void Prepare(const std::filesystem::path& disc);
bool Replace(Skin skin, unsigned outfit, const gpu::State& s, const gpu::DrawArgs& a, uint64_t frame, std::span<const gpu::DrawPart>& parts);
}
namespace wet::secondary {
void ApplyMotion(std::span<uint8_t> vertices, uint64_t frame);
}
