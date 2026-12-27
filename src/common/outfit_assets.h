#pragma once
#include <cstdint>
#include <filesystem>
#include <vector>

namespace wet::outfits {
// Uncompressed l01_prologue.lu [0x300000, 0x700000), or empty on failure.
std::vector<uint8_t> ReadArchive(const std::filesystem::path& disc) noexcept;
}  // namespace wet::outfits
