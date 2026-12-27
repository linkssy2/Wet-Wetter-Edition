#pragma once

namespace wet::prompts {
enum class Context { Menu, Gameplay, Cinematic };
void Install();
void SetContext(Context context);
// XInput button mask, 0x10000 (LT), 0x20000 (RT), or movement
// 0x40000 (forward), 0x80000 (left), 0x100000 (back), 0x200000 (right).
// Keys use Win32 virtual-key codes, plus 256 / 257 for wheel up / down.
void SetBinding(unsigned button, unsigned vk);
}
