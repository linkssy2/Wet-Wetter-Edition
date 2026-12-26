#pragma once
#include <windows.h>
#include <cstdint>
#include <mutex>
#include <utility>

namespace wet {
class RawMouse {
    struct Screen {
        bool desktop;
        int left, top, width, height;
        bool operator==(const Screen&) const = default;
    };
    std::mutex guard;
    Screen previous{};
    int x = 0, y = 0;
    bool valid = false;

public:
    // State changes and the Guide can reset us from outside the window thread.
    void Reset() {
        std::lock_guard lock(guard);
        valid = false;
    }

    template<class Metrics = decltype(&GetSystemMetrics)>
    std::pair<int, int> Decode(const RAWMOUSE& mouse, Metrics metric = GetSystemMetrics) {
        if (!(mouse.usFlags & MOUSE_MOVE_ABSOLUTE)) {
            // Button-only reports can omit the absolute flag between two positions.
            if (mouse.lLastX || mouse.lLastY) Reset();
            return {mouse.lLastX, mouse.lLastY};
        }
        const bool desktop = (mouse.usFlags & MOUSE_VIRTUAL_DESKTOP) != 0;
        const Screen screen{desktop, desktop ? metric(SM_XVIRTUALSCREEN) : 0, desktop ? metric(SM_YVIRTUALSCREEN) : 0,
                            metric(desktop ? SM_CXVIRTUALSCREEN : SM_CXSCREEN),
                            metric(desktop ? SM_CYVIRTUALSCREEN : SM_CYSCREEN)};
        std::lock_guard lock(guard);
        if (screen.width <= 0 || screen.height <= 0 ||
            unsigned(mouse.lLastX) > 65535 || unsigned(mouse.lLastY) > 65535) {
            valid = false;
            return {};
        }
        // Subtract positions after scaling. Tiny successive movements then
        // add up correctly, and a negative desktop origin cancels out.
        const int px = int(int64_t(mouse.lLastX) * screen.width / 65535);
        const int py = int(int64_t(mouse.lLastY) * screen.height / 65535);
        std::pair<int, int> delta{};
        if (valid && previous == screen) delta = {px - x, py - y};
        x = px;
        y = py;
        previous = screen;
        valid = true;
        return delta;
    }
};
}  // namespace wet
