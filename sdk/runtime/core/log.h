#pragma once
#include <atomic>
#include <cstdarg>
#include <cstdint>
#include <string>

namespace logx {

// WET's shipping host opts into diagnostics for one process at a time.
enum class Level { Debug, Info, Warn, Error, Report };

// release: dir/prefix.log, carried on when append; debug: dir/prefix_NNN.log per run, newest 30 kept
void Init(const std::string& dir, const std::string& prefix, bool append = false);
void Write(Level lv, const char* fmt, ...) __attribute__((format(printf, 2, 3)));
bool ReportsEnabled();
void Flush();
const std::string& Path();

#if defined(NDEBUG) || BODYCOUNT_SHIPPING || WET_SHIPPING
inline constexpr bool kVerbose = false;
#else
inline constexpr bool kVerbose = true;
#endif

}  // namespace logx

#define LOGE(...) ::logx::Write(::logx::Level::Error, __VA_ARGS__)
#if BODYCOUNT_SHIPPING
#define LOGD(...) ((void)0)
#define LOGI(...) ((void)0)
#define LOGW(...) ((void)0)
#define LOGR(...) ((void)0)
#define LOG_FIRST(...) ((void)0)
#else
// Avoid evaluating diagnostic arguments and incrementing counters during normal play.
#if WET_SHIPPING
#define LOGX_ENABLED ::logx::ReportsEnabled()
#else
#define LOGX_ENABLED true
#endif
#define LOGX_NOTE(level, ...) (LOGX_ENABLED ? ::logx::Write(::logx::Level::level, __VA_ARGS__) : (void)0)
#define LOGD(...) LOGX_NOTE(Debug, __VA_ARGS__)
#define LOGI(...) LOGX_NOTE(Info, __VA_ARGS__)
#define LOGW(...) LOGX_NOTE(Warn, __VA_ARGS__)
#define LOGR(...) LOGX_NOTE(Report, __VA_ARGS__)

// logs only the first n times a call site is reached
#define LOG_FIRST(n, ...)                                  \
    do {                                                   \
        static std::atomic<int> _c{0};                     \
        if (LOGX_ENABLED && _c.fetch_add(1, std::memory_order_relaxed) < (n)) LOGI(__VA_ARGS__); \
    } while (0)
#endif
