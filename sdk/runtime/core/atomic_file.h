#pragma once
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifdef _WIN32
#include <windows.h>
#include <io.h>
#else
#include <unistd.h>
#endif
#include <cstdio>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>

namespace atomic_file {

// Callers serialize saves. Only replace the last good file after flushing the full new one.
inline void Replace(const std::filesystem::path& file, std::string_view bytes) {
    auto temp = file;
    bool owned = false;
    try {
#ifdef _WIN32
        temp += ".tmp." + std::to_string(GetCurrentProcessId());
        FILE* stream = nullptr;
        _wfopen_s(&stream, temp.c_str(), L"wbx");
#else
        temp += ".tmp." + std::to_string(getpid());
        FILE* stream = std::fopen(temp.c_str(), "wbx");
#endif
        if (!stream) throw std::runtime_error("could not create temporary file");
        owned = true;
        bool wrote = std::fwrite(bytes.data(), 1, bytes.size(), stream) == bytes.size() && !std::fflush(stream);
#ifdef _WIN32
        wrote = wrote && !_commit(_fileno(stream));
#else
        wrote = wrote && !fsync(fileno(stream));
#endif
        if (std::fclose(stream) || !wrote) throw std::runtime_error("write or flush failed");
#ifdef _WIN32
        if (!MoveFileExW(temp.c_str(), file.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
            throw std::system_error(int(GetLastError()), std::system_category(), "replace failed");
#else
        std::filesystem::rename(temp, file);
#endif
    } catch (...) {
        std::error_code ignored;
        if (owned) std::filesystem::remove(temp, ignored);
        throw;
    }
}

}  // namespace atomic_file
