#include "aim.h"
#include "pc.h"
#include "cpu/ppc_ops.h"
#include "core/log.h"

#include <algorithm>
#include <chrono>
#include <mutex>
#include <utility>

namespace {
using Clock = std::chrono::steady_clock;
constexpr auto timeout = std::chrono::milliseconds(150);
std::mutex guard;
Clock::time_point last;
uint32_t owner;
float scale = 0.001f;
bool inverted;
struct Angles { float yaw, pitch; };
Angles queued{}, step{};

void Clear() {
    wet::pc::ResetMouse();
    owner = 0;
    queued = step = {};
}
}

namespace wet::aim {
void Configure(unsigned sensitivity, bool invert_y) {
    std::lock_guard lock(guard);
    scale = std::clamp(sensitivity, 1u, 500u) * 0.00001f;
    inverted = invert_y;
}

bool Active() {
    std::lock_guard lock(guard);
    return owner && Clock::now() - last < timeout;
}

void Reset() {
    std::lock_guard lock(guard);
    Clear();
}

void Motion(int dx, int dy) {
    std::lock_guard lock(guard);
    if (!owner || Clock::now() - last >= timeout) return;
    queued.yaw -= float(dx) * scale;
    queued.pitch += float(dy) * (inverted ? -scale : scale);
}
}

// Cam3rd's manual look test, after the native realignment locks at 829B81B8..829B8248.
// r11 is the activity boolean. Leave both physical stick axes and their filter untouched.
void WetMouseActivity(PPCContext& ctx, uint8_t* base) {
    const auto camera = uint32_t(ctx.r[29]);
    const auto input = PPC_LD32(camera + 488);
    const bool active = wet::pc::InGame() && input && PPC_LD32(input + 4);
    std::lock_guard lock(guard);
    if (!active) {
        Clear();
        return;
    }
    const auto now = Clock::now();
    if (owner != camera || now - last >= timeout) {
        Clear();
        owner = camera;
        LOGI("WET aim: Cam3rd %08X input %08X flags %08X", camera, input, PPC_LD32(camera + 160));
    }
    last = now;
    step = std::exchange(queued, Angles{});
    if (step.yaw || step.pitch) ctx.r[11] = 1;
}

// 829B1A7C and 829B1AA4 pass yaw and pitch destinations in their stack frame.
// 829AB470 allocates 144 bytes and computes the stick step using dt and Cam3rdData
// speeds. Add mouse radians once, before 829A8168 wraps and clamps the angle.
void WetMouseRadians(PPCContext& ctx, uint8_t*) {
    const auto offset = uint32_t(ctx.r[30] - ctx.r[1]) - 144;
    if (offset != 84 && offset != 80) return;
    const bool yaw = offset == 84;
    std::lock_guard lock(guard);
    if (!owner || owner != uint32_t(ctx.r[31])) return;
    const auto motion = std::exchange(yaw ? step.yaw : step.pitch, 0.f);
#ifdef WET_REPLAY
    if (motion || ctx.f[2])
        LOGR("WET aim: %s angle %.6f stick %.6f mouse %.6f", yaw ? "yaw" : "pitch", ctx.f[1], ctx.f[2], motion);
#else
    if (motion)
        LOG_FIRST(40, "WET aim: %s angle %.6f stick %.6f mouse %.6f", yaw ? "yaw" : "pitch", ctx.f[1], ctx.f[2], motion);
#endif
    if (motion) ctx.f[2] = float(ctx.f[2]) + motion;
}
