#pragma once
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <cstdint>
#include <span>

namespace gpu {

// A fixed prefix of an append-only cache. Release the view before truncating the file.
class CacheView {
public:
    CacheView() = default;
    CacheView(const CacheView&) = delete;
    CacheView& operator=(const CacheView&) = delete;
    ~CacheView() { Reset(); }

    bool Map(HANDLE file, size_t size) {
        Reset();
        if (!size) return false;
        HANDLE mapping = CreateFileMappingW(file, nullptr, PAGE_READONLY, 0, 0, nullptr);
        if (!mapping) return false;
        auto* p = static_cast<const uint8_t*>(MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, size));
        CloseHandle(mapping);
        if (!p) return false;
        bytes_ = {p, size};
        return true;
    }

    std::span<const uint8_t> Bytes() const { return bytes_; }

    void Reset() {
        if (!bytes_.empty()) UnmapViewOfFile(bytes_.data());
        bytes_ = {};
    }

private:
    std::span<const uint8_t> bytes_;
};

}  // namespace gpu
