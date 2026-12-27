#pragma once
#include "xex/lzx.h"
#include <span>

namespace wet::lu {
constexpr unsigned kBlock = 0x100000;

// WET frames have a final marker, big-endian lengths and five trailer bytes.
inline bool Unpack(std::span<const uint8_t> block, unsigned target, std::vector<uint8_t>& out) {
    if (!target || target > kBlock || block.size() > 2 * kBlock) return false;
    std::vector<uint8_t> stream;
    stream.reserve(block.size());
    size_t pos = 0;
    for (unsigned at = 0; at < target; at += 0x8000) {
        if (pos + 5 > block.size()) return false;
        if (target - at <= 0x8000) {
            if (block[pos] != 255 || (block[pos + 1] * 256u + block[pos + 2]) != target - at) return false;
            pos += 3;
        }
        size_t n = block[pos] * 256u + block[pos + 1];
        pos += 2;
        if (!n || pos + n + 5 > block.size()) return false;
        stream.insert(stream.end(), block.data() + pos, block.data() + pos + n);
        pos += n;
    }
    if (pos + 5 != block.size()) return false;
    for (uint8_t byte : block.subspan(pos)) if (byte) return false;
    return xex::LzxDecompress(stream.data(), stream.size(), kBlock, target, out, false) && out.size() == target;
}
}  // namespace wet::lu
