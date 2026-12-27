#include "core/log.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <mutex>
#include <thread>
#include <vector>

namespace fs = std::filesystem;

namespace logx {

static std::mutex g_mutex;
static FILE* g_file = nullptr;
static std::string g_path;
#if BODYCOUNT_SHIPPING || WET_SHIPPING
static bool g_append = false;
#endif
static auto g_start = std::chrono::steady_clock::now();

#if WET_SHIPPING
static bool g_preparing = false;

// Rotate only on the first actual write. Quiet runs and relaunches leave history alone.
static FILE* OpenReport() {
    std::error_code ec;
    fs::path path(g_path);
    const auto type = fs::symlink_status(path, ec).type();
    if (type != fs::file_type::regular && type != fs::file_type::not_found) return nullptr;
    if (!g_append && !g_preparing && type == fs::file_type::regular) {
        auto archive = [&](int n) {
            return path.parent_path() / (path.stem().string() + "." + std::to_string(n) + ".log");
        };
        for (int i = 3; i > 0; --i) {
            const auto source = i == 1 ? path : archive(i - 1);
            const auto target = archive(i);
            const auto from = fs::symlink_status(source, ec).type();
            if (from == fs::file_type::not_found) continue;
            const auto to = fs::symlink_status(target, ec).type();
            if (from != fs::file_type::regular ||
                (to != fs::file_type::regular && to != fs::file_type::not_found)) break;
            fs::rename(source, target, ec);
            if (ec) break;
        }
    }
    // If rotation failed, preserve the previous report by appending.
    return std::fopen(g_path.c_str(), g_preparing && !g_append ? "w" : "a");
}
#endif

bool ReportsEnabled() {
#if WET_SHIPPING
    static const bool enabled = [] {
        const char* value = std::getenv("WET_DIAGNOSTICS");
        return value && value[0] == '1' && !value[1];
    }();
    return enabled || g_preparing;
#elif BODYCOUNT_SHIPPING
    return false;
#else
    return true;
#endif
}

constexpr int kKeep = 30;

// the run number of prefix_NNN.log, 0 for another name
static int RunNumber(const fs::path& file, const std::string& prefix) {
    std::string name = file.filename().string();
    if (file.extension() != ".log" || name.size() <= prefix.size() + 1 || name.compare(0, prefix.size() + 1, prefix + "_"))
        return 0;
    return std::atoi(name.c_str() + prefix.size() + 1);
}

void Init(const std::string& dir, const std::string& prefix, bool append) {
    std::lock_guard<std::mutex> lock(g_mutex);
    std::error_code ec;
    fs::create_directories(dir, ec);
    if (!kVerbose) {
        g_path = (fs::path(dir) / (prefix + ".log")).string();
#if WET_SHIPPING
        // Init runs before worker threads start. Setup keeps its own progress log.
        g_preparing = prefix == "shader-preparation";
#endif
#if BODYCOUNT_SHIPPING || WET_SHIPPING
        g_append = append;
#else
        g_file = std::fopen(g_path.c_str(), append ? "a" : "w");
#endif
        return;
    }
    std::vector<std::pair<int, fs::path>> runs;
    for (const auto& e : fs::directory_iterator(dir, ec))
        if (int n = RunNumber(e.path(), prefix)) runs.emplace_back(n, e.path());
    std::sort(runs.begin(), runs.end());
    for (size_t i = 0; i + kKeep <= runs.size(); i++) fs::remove(runs[i].second, ec);
    char name[256];
    std::snprintf(name, sizeof(name), "%s_%03d.log", prefix.c_str(), runs.empty() ? 1 : runs.back().first + 1);
    g_path = (fs::path(dir) / name).string();
    g_file = std::fopen(g_path.c_str(), "w");
}

const std::string& Path() { return g_path; }

void Write(Level lv, const char* fmt, ...) {
#if BODYCOUNT_SHIPPING || WET_SHIPPING
    if (lv != Level::Error && !ReportsEnabled()) return;
#else
    static const bool diagnostics = std::getenv("WET_DIAGNOSTICS") != nullptr;
    if (!kVerbose && !diagnostics && lv < Level::Error) return;
#endif
    char msg[4096];
    va_list ap;
    va_start(ap, fmt);
    std::vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    double t = std::chrono::duration<double>(std::chrono::steady_clock::now() - g_start).count();
    static const char* names[] = {"debug", "info", "warn", "error", "info"};
    auto tid = std::hash<std::thread::id>()(std::this_thread::get_id()) & 0xFFFF;
    std::lock_guard<std::mutex> lock(g_mutex);
#if BODYCOUNT_SHIPPING || WET_SHIPPING
    // No empty log for successful sessions. The compiler shares this directory.
#if WET_SHIPPING
    if (!g_file && !g_path.empty()) g_file = OpenReport();
#else
    if (!g_file && !g_path.empty()) g_file = std::fopen(g_path.c_str(), g_append ? "a" : "w");
#endif
#endif
    char line[4300];
    int n = kVerbose ? std::snprintf(line, sizeof(line), "[%9.3f] [%s] [t%04zx] %s\n", t, names[int(lv)], size_t(tid), msg)
                     : std::snprintf(line, sizeof(line), "[%9.3f] %s%s\n", t, lv == Level::Error ? "error: " : "", msg);
    n = std::min(n, int(sizeof(line)) - 1);
    if (g_file) {
        std::fwrite(line, 1, size_t(n), g_file);
        if (lv >= Level::Warn) std::fflush(g_file);
    }
    std::fwrite(line, 1, size_t(n), stderr);
}

void Flush() {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (g_file) std::fflush(g_file);
}

}  // namespace logx
