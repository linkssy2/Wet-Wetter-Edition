#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <windowsx.h>
#include "raw_mouse.h"
#else
#include "app/host_window.h"
#endif
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <mutex>
#include <string_view>
#include "kernel/kernel.h"
#include "core/input.h"
#include "live/guide.h"
#include "aim.h"
#include "bridge.h"
#include "frame_timing.h"
#include "pc.h"
#include "pad_activity.h"
#include "prompts.h"
#include "settings.h"
#include "view.h"

namespace wet::pc {
namespace {
using namespace input;
constexpr unsigned CursorChanged = WM_APP + 41;
constexpr unsigned FrameHitch = WM_APP + 44;
constexpr uint32_t GameplayState = 0x248;
std::atomic<uint32_t> state;
std::mutex timingLock;
FrameTiming timing;
const auto initialPad = [] {
    const char* managed = std::getenv("RECOMPLAUNCHER");
    const char* type = std::getenv("RECOMPLAUNCHER_PAD");
    if (managed && std::string_view(managed) == "1" && type) {
        if (std::string_view(type) == "playstation") return PadType::PlayStation;
        if (std::string_view(type) == "xbox") return PadType::Xbox;
    }
    return PadType::Disconnected;
}();
std::atomic<PadType> physicalPad{PadType::Disconnected}, padHint{initialPad};
std::atomic<bool> kb{initialPad == PadType::Disconnected};
std::mutex keys;
std::array<bool, 258> held{}, taps{};
uint64_t wheelUntil[2]{};
#ifdef _WIN32
bool clipped;
RawMouse mouse;
#else
using HWND = app::HostWindow;
using RECT = app::HostRect;
constexpr auto GetClientRect = app::ClientRect;
constexpr auto GetForegroundWindow = app::FocusedWindow;
constexpr auto GetTickCount64 = app::HostTicks;
constexpr auto PostMessageW = app::PostHostMessage;
#endif
int lastX = -1, lastY = -1;
std::atomic<bool> leftDown;
unsigned shortcut;

// 828B71B8 reads the top of the game state deque. Each entry is a
// singleton owned by the state manager at 834C4908.
uint32_t Top() {
    auto read = [](uint32_t va) -> uint32_t {
        return va >= 0x10000 && !(va & 3) && mem::IsCommitted(va) ? kernel::R32(va) : 0;
    };
    if (!kernel::g_base) return 0;
    const auto s = read(read(0x834FB234) + 172) + 144;
    const auto n = read(s + 40);
    if (!n || n > 256) return 0;
    const auto i = read(s + 36) + n - 1;
    const auto q = read(read(s + 12)), size = read(q + 20);
    if (!size || (i >> 2) >= size * 2) return 0;
    const auto block = (i >> 2) % size;
    const auto top = read(read(read(q + 16) + block * 4) + (i & 3) * 4);
    return top ? top - read(0x834C4908) : 0;
}

prompts::Context KeyContext(uint32_t top) {
    if (top == GameplayState || top == 0x6CE8) return prompts::Context::Gameplay;
    if (top == 0x56D0) return prompts::Context::Cinematic;
    return prompts::Context::Menu;
}
bool Menu() { return (State() == 0xF0 && Interactive()) || State() == 0x5474 || State() == 0x6DFC || PointerActive(); }
bool Focused() {
#ifdef WET_REPLAY
    return true;
#else
    return app::Window() && GetForegroundWindow() == app::Window();
#endif
}
void Device(bool keyboard) {
    if (kb.exchange(keyboard) == keyboard) return;
    if (!keyboard) {
        leftDown = false;
        Pointer(-1, -1, false);
    }
#ifdef WET_REPLAY
    LOGR("WET input: %s", keyboard ? "keyboard/mouse" : "controller");
#endif
}

void Cursor(HWND hwnd, bool focus) {
    const bool guide = wet::live::IsOpen();
#ifdef _WIN32
#ifndef WET_REPLAY
    if (focus && InGame() && aim::Active() && !guide && kb) {
        RECT rect;
        if (GetClientRect(hwnd, &rect) && !IsRectEmpty(&rect)) {
            MapWindowPoints(hwnd, nullptr, reinterpret_cast<POINT*>(&rect), 2);
            if (ClipCursor(&rect)) {
                if (!clipped) LOGI("WET mouse: confined to %ld x %ld", rect.right - rect.left, rect.bottom - rect.top);
                clipped = true;
            } else LOG_FIRST(3, "WET mouse: ClipCursor failed (%lu)", GetLastError());
        }
    } else if (clipped) {
        ClipCursor(nullptr);
        clipped = false;
        LOGI("WET mouse: released");
    }
#endif
    HCURSOR cursor = nullptr;
    if (!focus || guide || (kb && Menu())) {
        HIGHCONTRASTW hc{sizeof(hc)};
        if (focus && SystemParametersInfoW(SPI_GETHIGHCONTRAST, sizeof(hc), &hc, 0) && !(hc.dwFlags & HCF_HIGHCONTRASTON))
            cursor = LoadCursorW(GetModuleHandleW(nullptr), MAKEINTRESOURCEW(2));
        if (!cursor) cursor = LoadCursorW(nullptr, IDC_ARROW);
    }
    POINT pt{};
    if (!focus || (GetCursorPos(&pt) && WindowFromPoint(pt) == hwnd)) SetCursor(cursor);
#else
    app::SetPointer(hwnd, focus, guide || (kb && Menu()), InGame() && aim::Active() && !guide && kb, false);
#endif
}

struct Point { float x, y; };
Point GuestPoint(HWND hwnd, intptr_t lp) {
    RECT rect{};
    GetClientRect(hwnd, &rect);
    const float aspect = view::PresentAspect();
    const float sceneHeight = std::min(float(rect.bottom), rect.right / aspect);
    const float scale = sceneHeight * std::min(1.f, aspect / view::Native) / 720.f;
    if (scale <= 0) return {-1, -1};
    return {(GET_X_LPARAM(lp) - rect.right / 2.f) / scale + 640.f,
            (GET_Y_LPARAM(lp) - rect.bottom / 2.f) / scale + 360.f};
}

void Motion(int dx, int dy) {
    if (!(dx || dy) || !Focused() || wet::live::IsOpen() || !InGame()) return;
    Device(true);
    aim::Motion(dx, dy);
}
}  // namespace

// Called once by each backend's presentation UI, independent of guest updates.
void Frame() {
    const bool active = ShowFps() && InGame() && !wet::live::IsOpen();
    // Only the presentation thread updates recording. Reset once when the HUD closes.
    if (!active && !timing.Recording()) return;
    const auto now = FrameTiming::Clock::now();
    std::lock_guard lock(timingLock);
    timing.Sample(now, active);
    if (!logx::ReportsEnabled()) return;

    // Keep the raw gap even when the graph clips or resets. LOGR flushes,
    // so leave that work to the window thread, at most once per second.
    using namespace std::chrono;
    using Time = FrameTiming::Clock::time_point;
    static Time previous{}, reported{};
    static size_t frame = 0;
    ++frame;
    const auto last = previous;
    previous = active ? now : Time{};
    if (!active || last == Time{} || now - last < milliseconds(40) ||
        (reported != Time{} && now - reported < seconds(1))) return;
    reported = now;
    if (auto hwnd = static_cast<HWND>(app::Window()))
        PostMessageW(hwnd, FrameHitch, frame, duration_cast<microseconds>(now - last).count());
}
std::string Fps(bool graph) {
    if (!ShowFps() || !InGame()) return {};
    std::lock_guard lock(timingLock);
    return timing.Read(graph);
}
uint32_t State() { return state.load(); }
bool InGame() { return State() == GameplayState; }
bool KeyboardMouse() { return kb.load(); }
input::PadType ControllerStyle(const ControllerLayout& layout) {
    return layout.Style(physicalPad, padHint);
}
void Window(void* window) {
    RECT client{};
    if (GetClientRect(static_cast<HWND>(window), &client)) view::Resize(client.right, client.bottom);
#if defined(_WIN32) && !defined(WET_REPLAY)
    RAWINPUTDEVICE mouse{1, 2, 0, static_cast<HWND>(window)};
    if (!RegisterRawInputDevices(&mouse, 1, sizeof(mouse))) LOGE("WET: Raw Input registration failed (%lu)", GetLastError());
    else LOGI("WET mouse: foreground Raw Input registered");
#endif
}
void ResetMouse() {
#ifdef _WIN32
    mouse.Reset();
#endif
}
void Reset() {
    leftDown = false;
    aim::Reset();
    Pointer(-1, -1, false);
    std::lock_guard lock(keys);
    held.fill(false);
    taps.fill(false);
    wheelUntil[0] = wheelUntil[1] = 0;
}
void Shutdown() {
    Reset();
#ifdef _WIN32
    if (clipped) ClipCursor(nullptr);
#endif
}

void Quit() {
    auto hwnd = static_cast<HWND>(app::Window());
    if (hwnd && PostMessageW(hwnd, WM_CLOSE, 0, 0)) LOGR("WET: Quit to Desktop requested");
#ifdef _WIN32
    else LOGE("WET: Could not close the game window (%lu)", GetLastError());
#else
    else LOGE("WET: Could not close the game window (%s)", SDL_GetError());
#endif
}

bool Message(void* window, uint32_t msg, uintptr_t key, intptr_t lp, intptr_t* result) {
    const auto hwnd = static_cast<HWND>(window);
    if (msg == FrameHitch) {
        LOGR("WET hitch: gameplay state %08X frame %zu gap %.3f ms", GameplayState, size_t(key), double(lp) / 1000.);
        return true;
    }
    if (msg == WM_KILLFOCUS || msg == WM_CANCELMODE || msg == WM_CLOSE || msg == WM_DESTROY) {
        leftDown = false;
        shortcut = 0;
        Reset();
        Cursor(hwnd, false);
        return false;
    }
    if (msg == WM_SETCURSOR && LOWORD(lp) == HTCLIENT) {
        Cursor(hwnd, Focused());
        *result = 1;
        return true;
    }
    if (msg == WM_DISPLAYCHANGE) ResetMouse();
    if (msg == WM_SIZE) view::Resize(LOWORD(lp), HIWORD(lp));
    if (msg == CursorChanged || msg == WM_SETFOCUS || msg == WM_SIZE || msg == WM_MOVE || msg == WM_DISPLAYCHANGE) {
        Cursor(hwnd, Focused());
        return msg == CursorChanged;
    }
    if (msg == WM_INPUT) {
#ifdef _WIN32
        RAWINPUT raw{};
        UINT size = sizeof(raw);
        if (GET_RAWINPUT_CODE_WPARAM(key) == RIM_INPUT &&
            GetRawInputData(reinterpret_cast<HRAWINPUT>(lp), RID_INPUT, &raw, &size, sizeof(RAWINPUTHEADER)) == sizeof(raw) &&
            raw.header.dwType == RIM_TYPEMOUSE && Focused() && InGame() && !wet::live::IsOpen()) {
            const auto [dx, dy] = mouse.Decode(raw.data.mouse);
            if (dx || dy) {
                LOG_FIRST(32, "WET mouse: WM_INPUT flags %04X delta %d %d", raw.data.mouse.usFlags, dx, dy);
                Motion(dx, dy);
            }
        }
        return false; // DefWindowProc frees the packet.
#else
        const auto* delta = reinterpret_cast<const float*>(lp);
        Motion(int(std::lround(delta[0])), int(std::lround(delta[1])));
        return false;
#endif
    }
#ifdef WET_REPLAY
    if (msg == WM_APP + 42) { Motion(int(key), int(lp)); return true; }
#endif
    if (!Focused() || wet::live::IsOpen()) return false;
    bool down = true, wheel = false;
    switch (msg) {
        case WM_MOUSEMOVE: {
            int x = GET_X_LPARAM(lp), y = GET_Y_LPARAM(lp);
            if (x != lastX || y != lastY) {
                // A newly shown window reports the stationary pointer once.
                if (lastX != -1 || lastY != -1) Device(true);
                lastX = x;
                lastY = y;
                if (PointerActive() && kb) {
                    auto p = GuestPoint(hwnd, lp);
                    Pointer(p.x, p.y, leftDown);
                }
            }
            return false;
        }
        case WM_KEYUP: case WM_KEYDOWN:
            if (key >= 256 || key == VK_F3 || (msg == WM_KEYDOWN && (lp & (1u << 30)))) return false;
            down = msg == WM_KEYDOWN;
            break;
        case WM_LBUTTONUP: case WM_LBUTTONDOWN: down = msg == WM_LBUTTONDOWN; key = VK_LBUTTON; break;
        case WM_RBUTTONUP: case WM_RBUTTONDOWN: down = msg == WM_RBUTTONDOWN; key = VK_RBUTTON; break;
        case WM_MBUTTONUP: case WM_MBUTTONDOWN: down = msg == WM_MBUTTONDOWN; key = VK_MBUTTON; break;
        case WM_XBUTTONUP: case WM_XBUTTONDOWN:
            down = msg == WM_XBUTTONDOWN;
            key = GET_XBUTTON_WPARAM(key) == XBUTTON1 ? VK_XBUTTON1 : VK_XBUTTON2;
            break;
        case WM_MOUSEWHEEL:
            key = GET_WHEEL_DELTA_WPARAM(key) > 0 ? 256 : 257;
            wheel = true;
            break;
        default: return false;
    }
#ifdef WET_REPLAY
    LOGR("WET input: key %u down %d pointer %d", unsigned(key), down, PointerActive());
#endif
    if (down) {
        Device(true);
        if (Capture(unsigned(key))) return true;
        if (key == VK_F2) { ToggleFps(); return true; }
    }
    if (key == VK_LBUTTON) {
        auto p = GuestPoint(hwnd, lp);
        // The painted footer and carousel shortcuts are outside CMenu.
        if (down) shortcut = MenuShortcut(State(), p.x, p.y);
        if (shortcut) {
            key = shortcut;
            if (!down) shortcut = 0;
        } else if (down ? (PointerActive() && !Carousel()) || State() == 0x6DFC : leftDown.load()) {
            leftDown = down;
            Pointer(p.x, p.y, down);
            return true;
        }
    }
    std::lock_guard lock(keys);
    if (down && !held[key]) taps[key] = true;
    if (wheel) wheelUntil[key - 256] = GetTickCount64() + 85;
    held[key] = down && !wheel;
    return false;
}

void Input(int port, input::Pad& pad) {
    if (port != 0) return;
    static std::mutex poll;
    std::lock_guard lock(poll);
    const auto next = Top();
    const auto context = KeyContext(next);
    if (state.exchange(next) != next) {
        view::StateChanged(next);
        Reset();
        prompts::SetContext(context);
        // The diagnostic runner waits on transitions before posting input.
        LOGR("WET state: %08X", next);
    }
    SettingsUpdate();
    static int cursorMode = -1;
    static PadActivity activity;
    const bool foreground = Focused();
    const bool focus = foreground && !wet::live::IsOpen();
    if (physicalPad.exchange(pad.type) != PadType::Disconnected && pad.type == PadType::Disconnected) {
        padHint = PadType::Disconnected; // The launcher's hint was for the first controller.
        Device(true);
    }
    if (focus && activity.Poll(pad)) Device(false);
    const int mode = focus ? (kb ? (Menu() ? 1 : InGame() && aim::Active() ? 2 : 0) : 0) : 3;
    if (mode != cursorMode && app::Window()) {
#ifdef WET_REPLAY
        LOGR("WET cursor: mode %d", mode);
#endif
        if (!focus) Reset();
        PostMessageW(static_cast<HWND>(app::Window()), CursorChanged, 0, 0);
        cursorMode = mode;
    }
    if (!focus) {
        // Keep the foreground Guide's own input, never drive a background menu.
        if (!foreground) pad = {.connected = pad.connected};
        return;
    }
    // The stock movie handles vertical stick travel. PC value rows use the
    // same one-step adjustment for a deliberate horizontal tilt as for D-pad.
    static int horizontal = 0;
    const bool tilt = PadActivity::Moved(horizontal, pad.lx, 18000, 10000);
    const bool sideways = abs(pad.lx) > abs(pad.ly);
    if (kb && Menu()) pad.lx = pad.ly = pad.rx = pad.ry = 0;
    // Leave menu navigation and keyboard bindings independent of gameplay swaps.
    if (context != prompts::Context::Menu) pad.buttons = uint16_t(Controller().Remap(pad.buttons));
    if (port == KeyboardPort()) {
        std::array<bool, 258> active;
        {
            std::lock_guard lock(keys);
            active = held;
            for (size_t i = 0; i < active.size(); ++i) active[i] |= taps[i];
            const auto now = GetTickCount64();
            for (unsigned i = 0; i < 2; ++i) active[256+i] |= now < wheelUntil[i];
            taps.fill(false);
        }
        auto pressed = [&](unsigned button) { auto k = Binding(button); return k && k < active.size() && active[k]; };
        auto axis = [&](int16_t& value, bool positive, bool negative) {
            if (positive != negative) value = positive ? 32767 : -32767;
        };
        if (context == prompts::Context::Gameplay) {
            for (unsigned button = 1; button <= kY; button <<= 1)
                if ((button & 0xF3FF) && pressed(button)) pad.buttons |= button;
            if (pressed(0x10000)) pad.left_trigger = 255;
            if (pressed(0x20000)) pad.right_trigger = 255;
            axis(pad.lx, pressed(0x200000), pressed(0x80000));
            axis(pad.ly, pressed(0x40000), pressed(0x100000));
            // Keep the original keyboard-only look controls until reassigned.
            auto lookKey = [&](unsigned k) {
                if (!active[k]) return false;
                for (unsigned b = 1; b <= 0x200000; b <<= 1) if (Binding(b) == k) return false;
                return true;
            };
            axis(pad.rx, lookKey('L'), lookKey('J'));
            axis(pad.ry, lookKey('I'), lookKey('K'));
        } else {
            const bool carousel = State() == 0xF0 && Carousel();
            if (active[VK_UP] || active['W'] || (!carousel && active[256])) pad.buttons |= kDpadUp;
            if (active[VK_DOWN] || active['S'] || (!carousel && active[257])) pad.buttons |= kDpadDown;
            if (active[VK_LEFT] || active['A'] || (carousel && active[256])) pad.buttons |= kDpadLeft;
            if (active[VK_RIGHT] || active['D'] || (carousel && active[257])) pad.buttons |= kDpadRight;
            // The title and startup movies expect Start. The loading screen
            // draws the same Accept glyph as interactive screens, even
            // though the cursor is hidden while the level loads.
            const bool start = State() == 0x6BCC || (State() == 0xF0 && !Interactive());
            if (active[VK_RETURN] || active[VK_LBUTTON]) pad.buttons |= start ? kStart : kA;
            if (active[VK_SPACE]) pad.buttons |= kA;
            // Interactive cinematics use B for a timed action, not menu Back.
            if (active[VK_ESCAPE]) pad.buttons |= context == prompts::Context::Cinematic ? kStart : kB;
            if (active[VK_RBUTTON] || active['C']) pad.buttons |= kB;
            if (active[VK_TAB]) pad.buttons |= kBack;
            if (active['Q']) pad.buttons |= kLeftShoulder;
            if (active['E']) pad.buttons |= kRightShoulder;
            if (active['R']) pad.buttons |= kX;
            if (active['F']) pad.buttons |= kY;
        }
    }
    static uint16_t lastButtons;
    const auto edge = pad.buttons & ~lastButtons;
    lastButtons = pad.buttons;
    // Keep the key that just closed a PC page out of the stock menu
    // until released, including when a controller button is held.
    static uint16_t swallowed;
    swallowed &= pad.buttons;
    if (SettingsOpen()) {
        const bool adjust = tilt && sideways && !kb;
        if (sideways && horizontal) pad.ly = 0;
        pad.lx = 0;
        if (ListeningForBinding()) {
            swallowed |= pad.buttons;
            pad.ly = pad.rx = pad.ry = 0;
        }
        if (edge & kB) SettingsBack();
        else if (edge & (kDpadLeft | kDpadRight)) SettingsAdjust(edge & kDpadLeft ? -1 : 1);
        else if (adjust) SettingsAdjust(horizontal);
        swallowed |= pad.buttons & (kB | kStart | kDpadLeft | kDpadRight);
    }
    pad.buttons &= ~swallowed;
}
}
