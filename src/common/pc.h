#pragma once
#include <cstdint>
#include <string>
namespace input { struct Pad; }

namespace wet::pc {
uint32_t State();
bool InGame();
bool KeyboardMouse();
void Window(void* hwnd);
void Reset();
void ResetMouse();
bool Message(void* hwnd, uint32_t msg, uintptr_t key, intptr_t lp, intptr_t* result);
void Input(int port, input::Pad& pad);
void Shutdown();
void Quit();
void Frame();
std::string Fps(bool graph);
}
