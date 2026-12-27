#include "outfit_assets.h"
#include "app/app.h"
#include "core/log.h"
#include "lu_block.h"
#include <fstream>

namespace wet::outfits {
std::vector<uint8_t> ReadArchive(const std::filesystem::path& disc) noexcept try {
    // Fixed compressed boundaries for blocks 3..6 on the supported disc.
    // Validate exactly the bytes we decompress, without loading the whole level.
    constexpr unsigned offsets[] = {0x1953D0, 0x1FB0D6, 0x27F400, 0x30A4DC, 0x36C4C0};
    std::ifstream file(disc / "lu0/l01_prologue.lu", std::ios::binary | std::ios::ate);
    std::vector<uint8_t> packed(offsets[4] - offsets[0]);
    if (!file || file.tellg() != 22910406 ||
        !file.seekg(offsets[0]).read(reinterpret_cast<char*>(packed.data()), packed.size()) ||
        app::Sha1(packed) != "bd12c7d02e62a28d9bf0b71599b152efd8db519a") {
        LOGE("WET: missing or mismatched outfit data in lu0/l01_prologue.lu");
        return {};
    }
    std::vector<uint8_t> raw, decoded;
    raw.reserve(4 * lu::kBlock);
    for (unsigned i = 0; i < 4; ++i) {
        auto block = std::span(packed).subspan(offsets[i] - offsets[0], offsets[i + 1] - offsets[i]);
        if (!lu::Unpack(block, lu::kBlock, decoded)) {
            LOGE("WET: cannot decode outfit block %u in lu0/l01_prologue.lu", i + 3);
            return {};
        }
        raw.insert(raw.end(), decoded.begin(), decoded.end());
    }
    return raw;
} catch (const std::exception& error) {
    LOGE("WET: cannot load outfit data: %s", error.what());
    return {};
}
}  // namespace wet::outfits
