#pragma once
#include "core/input.h"

namespace wet::pc {
struct ControllerLayout {
    uint32_t prompts = 0; // Auto, Xbox, PlayStation, Switch
    bool swapAB = false, swapXY = false;
    bool operator==(const ControllerLayout&) const = default;

    // A virtual Xbox pad can hide a PlayStation pad behind Steam Input.
    input::PadType Style(input::PadType physical, input::PadType hint) const {
        using enum input::PadType;
        if (prompts) return input::PadType(prompts);
        if (physical == PlayStation || physical == Switch) return physical;
        return hint != Disconnected ? hint : Xbox;
    }

    // Swapping twice restores the original, so prompts and physical input
    // can use exactly the same mapping, even for simultaneous presses.
    unsigned Remap(unsigned buttons) const {
        auto swap = [&](unsigned a, unsigned b) {
            if (bool(buttons & a) != bool(buttons & b)) buttons ^= a | b;
        };
        if (swapAB) swap(input::kA, input::kB);
        if (swapXY) swap(input::kX, input::kY);
        return buttons;
    }
};
ControllerLayout Controller();
input::PadType ControllerStyle(const ControllerLayout& layout);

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
