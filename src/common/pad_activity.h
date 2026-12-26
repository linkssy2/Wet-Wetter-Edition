#pragma once
#include "core/input.h"

namespace wet::pc {
// A held control must return through the inner dead zone before its next
// outward movement can take the pointer back. Track each axis separately.
struct PadActivity {
    uint16_t buttons = 0;
    int lx = 0, ly = 0, rx = 0, ry = 0, lt = 0, rt = 0;

    static bool Moved(int& direction, int value, int outer = 10000, int inner = 7500) {
        if (value > -inner && value < inner) direction = 0;
        const int next = (value > outer) - (value < -outer);
        if (!next || next == direction) return false;
        direction = next;
        return true;
    }

    bool Poll(const input::Pad& pad) {
        bool active = (pad.buttons & ~buttons) != 0;
        buttons = pad.buttons;
        active |= Moved(lx, pad.lx);
        active |= Moved(ly, pad.ly);
        active |= Moved(rx, pad.rx);
        active |= Moved(ry, pad.ry);
        active |= Moved(lt, pad.left_trigger, 48, 32);
        active |= Moved(rt, pad.right_trigger, 48, 32);
        return active;
    }
};
}  // namespace wet::pc
