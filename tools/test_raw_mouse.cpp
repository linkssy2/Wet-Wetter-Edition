// Standalone. All packet data and monitor dimensions are synthetic.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include "common/raw_mouse.h"
#include <cstdio>
#include <cstdlib>

int main() {
    wet::RawMouse raw;
    int left = -1280, top = 0, width = 2560, height = 1440;
    auto metrics = [&](int name) {
        switch (name) {
            case SM_CXSCREEN: return 1920;
            case SM_CYSCREEN: return 1080;
            case SM_XVIRTUALSCREEN: return left;
            case SM_YVIRTUALSCREEN: return top;
            case SM_CXVIRTUALSCREEN: return width;
            case SM_CYVIRTUALSCREEN: return height;
            default: std::abort();
        }
    };
    int checks = 0;
    auto check = [&](USHORT flags, int x, int y, int dx, int dy) {
        RAWMOUSE packet{};
        packet.usFlags = flags;
        packet.lLastX = x;
        packet.lLastY = y;
        const auto [actualX, actualY] = flags & MOUSE_MOVE_ABSOLUTE ?
            raw.Decode(packet, metrics) : raw.Decode(packet);
        ++checks;
        if (dx != actualX || dy != actualY) {
            std::fprintf(stderr, "Check %d expected (%d,%d), got (%d,%d)\n", checks, dx, dy, actualX, actualY);
            std::exit(1);
        }
    };
    constexpr USHORT primary = MOUSE_MOVE_ABSOLUTE;
    constexpr USHORT desktop = MOUSE_MOVE_ABSOLUTE | MOUSE_VIRTUAL_DESKTOP;
    check(0, -200, 17, -200, 17);
    check(primary, 0, 0, 0, 0);
    check(primary, 32768, 32768, 960, 540);
    check(primary, 0, 0, -960, -540);

    // A zero-motion relative packet between absolute reports is a button,
    // not a change of coordinate system.
    check(desktop, 32472, 31241, 0, 0);
    check(0, 0, 0, 0, 0);
    check(desktop, 38235, 33974, 225, 60);
    check(desktop, 32472, 31241, -225, -60);
    check(0, 2, -3, 2, -3);
    check(desktop, 38235, 33974, 0, 0);

    // Simulate focus loss, pause, or a camera ownership transition.
    raw.Reset();
    check(desktop, 25000, 26000, 0, 0);
    check(desktop, 25001, 26001, 0, 0);
    left = 0;
    top = -1440;
    check(desktop, 0, 0, 0, 0);
    width = 3840;
    height = 2160;
    check(desktop, 32768, 32768, 0, 0);
    check(desktop, 0, 0, -1920, -1080);
    width = 0;
    check(desktop, 2000, 3000, 0, 0);
    width = 3840;
    check(desktop, 32768, 32768, 0, 0);
    check(desktop, -1, 22, 0, 0);
    check(desktop, 65535, 65535, 0, 0);

    // Subpixel packets must accumulate a whole pixel without drift.
    check(primary, 0, 0, 0, 0);
    for (int i = 1; i < 35; ++i) check(primary, i, 0, 0, 0);
    check(primary, 35, 0, 1, 0);
    std::printf("Passed %d raw mouse checks\n", checks);
}
