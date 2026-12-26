// Local WET setup. Output VPOS, stage, byte count and little-endian Xenos words.
#include "xex/lzx.h"
#include "xex/xex.h"
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <span>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

using Bytes = std::vector<uint8_t>;
constexpr unsigned kBlock = 0x100000;

static uint32_t Read32(const uint8_t* p) {
    return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}

static bool Programs(std::span<const uint8_t> data) {
    for (size_t at = 0; at + 28 <= data.size(); ++at) {
        auto p = data.data() + at;
        if (p[0] != 0x10 || p[1] != 0x2a || p[2] != 0x11 || p[3] > 1) continue;
        size_t virt = Read32(p + 4), phys = Read32(p + 8), info = Read32(p + 24);
        if (info + 16 > virt || virt > kBlock || at + virt + phys > data.size()) continue;
        size_t offset = Read32(p + info), size = Read32(p + info + 4);
        if (!size || size % 12 || offset + size > phys) continue;
        uint32_t ctrl = Read32(p + info + 8), misc = Read32(p + info + 12);
        std::vector<uint32_t> row(3 + size / 4);
        row[0] = ctrl & (1 << 18) ? (misc >> 8) & 255 : UINT32_MAX;
        row[1] = 1 - p[3];
        row[2] = uint32_t(size);
        for (size_t i = 0; i < size / 4; ++i) row[3 + i] = Read32(p + virt + offset + i * 4);
        if (std::fwrite(row.data(), 4, row.size(), stdout) != row.size()) return false;
    }
    return true;
}

static bool Unpack(const Bytes& block, unsigned target, Bytes& out) {
    // WET frames have a final marker, big-endian lengths and five trailer bytes.
    Bytes stream;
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
    if (pos + 5 != block.size() || block[pos] || Read32(block.data() + pos + 1)) return false;
    return xex::LzxDecompress(stream.data(), stream.size(), kBlock, target, out, false) && out.size() == target;
}

static bool Archive(std::ifstream& file) {
    // stdin lists selected compressed blocks followed by resource spans in
    // their concatenated output. Some containers straddle a block boundary.
    unsigned count, resources;
    if (!(std::cin >> count >> resources) || !count || count > 64 || resources > 4096) return false;
    Bytes raw, decoded;
    raw.reserve(size_t(count) * kBlock);
    for (unsigned i = 0; i < count; ++i) {
        unsigned offset, packed, target;
        if (!(std::cin >> offset >> packed >> target) || packed > kBlock * 2 || !target || target > kBlock)
            return false;
        Bytes block(packed);
        if (!file.seekg(offset).read((char*)block.data(), packed) || !Unpack(block, target, decoded)) return false;
        raw.insert(raw.end(), decoded.begin(), decoded.end());
    }
    for (unsigned i = 0; i < resources; ++i) {
        unsigned offset, length;
        if (!(std::cin >> offset >> length) || size_t(offset) + length > raw.size()) return false;
        if (!Programs(std::span(raw).subspan(offset, length))) return false;
    }
    return true;
}

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
    if (argc != 2 || _setmode(_fileno(stdout), _O_BINARY) < 0) return 2;
#else
int main(int argc, char** argv) {
    if (argc != 2) return 2;
#endif
    std::filesystem::path path(argv[1]);
    std::ifstream file(path, std::ios::binary);
    if (!file) return 1;
    if (path.extension() == ".lu") return Archive(file) && !std::fflush(stdout) ? 0 : 1;
    if (path.filename() != "default.xex" || std::filesystem::file_size(path) != 22364160) return 2;
    Bytes source(22364160);
    xex::Image image;
    std::string error;
    if (!file.read((char*)source.data(), source.size()) || !image.Load(source, error) ||
        image.base != 0x82000000 || image.entry != 0x8303B668) return 1;
    return Programs(image.memory) && !std::fflush(stdout) ? 0 : 1;
}
