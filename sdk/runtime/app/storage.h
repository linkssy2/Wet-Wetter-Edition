#pragma once

#include "app/app.h"
#include <cstdlib>
#include <filesystem>

namespace app {

// Keep installed programs, compiler inputs and libraries relative to ExeDir().
// Setup passes the same absolute data directory to the host and its children.
inline const std::filesystem::path& StorageOverride() {
    static const std::filesystem::path path = [] {
#ifdef _WIN32
        const auto* value = _wgetenv(L"RECOMPLAUNCHER_DATA");
        if (!value || !*value) value = _wgetenv(L"WET_DATA");
#else
        const auto* value = std::getenv("RECOMPLAUNCHER_DATA");
        if (!value || !*value) value = std::getenv("WET_DATA");
#endif
        return value && *value ? std::filesystem::path(value).lexically_normal() : std::filesystem::path{};
    }();
    return path;
}

inline std::filesystem::path StorageDir() {
    const auto& dir = StorageOverride();
    return dir.empty() ? ExeDir() : dir;
}

inline bool StorageValid() {
    const auto& dir = StorageOverride();
    if (dir.empty()) return true;
    std::error_code ec;
    return dir.is_absolute() && dir != dir.root_path() && std::filesystem::is_directory(dir, ec);
}

}  // namespace app
