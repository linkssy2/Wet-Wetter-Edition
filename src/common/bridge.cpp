#include "bridge.h"
#include "pc.h"
#include "view.h"
#include <atomic>
#include "kernel/kernel.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <deque>
#include <limits>
#include <mutex>
#ifdef WET_REPLAY
#include <sstream>
#include <unordered_map>
#endif

namespace wet {
void WarmMenuShaders(uint8_t* base);
}

namespace {
// 82E0E220 produces a 16-byte GFxValue per argument. The payload starts at +8.
constexpr uint32_t kBool = 2, kNumber = 3, kString = 4;
constexpr uint32_t kValueSize = 16;

using Clock = std::chrono::steady_clock;
struct Sample {
    float x = -1, y = -1;
    bool down = false;
};
std::mutex pointerLock;
struct MenuPointer {
    uint32_t movie = 0;
    std::string screen;
    uint8_t previousEnable = 0;
    Clock::time_point advanced{};
    Sample position;
    std::deque<Sample> edges;

    bool Active() const {
        return movie && Clock::now() - advanced < std::chrono::milliseconds(250);
    }
} menu, prompt;

// The HUD's user prompt can cover an active start or pause menu.
MenuPointer& TopPointer() { return wet::pc::State() == 0x6DFC ? prompt : menu; }
bool waitForRelease;
std::atomic<bool> interactive, carousel;
std::string currentScreen;

// CMenu buttons use native clicks. The main carousel only needs footer hover.
bool HasButtons(std::string_view id) {
    constexpr std::string_view screens[]{
        "main_menu", "select_difficulty", "new_game_menu", "challenge_mode_menu", "extra_content", "options", "audio_video",
        "game_settings", "pause_menu", "pause_menu_chal_mode", "pause_menu_chal_mode_restart",
        "pause_options", "pause_audio_video", "pause_game_settings", "moves", "boneyard_challenges", "upgrade"
    };
    for (auto screen : screens)
        if (screen == id) return true;
    return false;
}

void ScreenChanged(uint32_t movie, std::string_view screen, bool entering) {
    std::lock_guard lock(pointerLock);
    auto& pointer = menu;
    if (entering) {
#ifdef WET_REPLAY
        logx::Flush();  // Publish TraceCall's screen marker before the menu idles.
#else
        LOGR("WET menu: OnEnterScreen(\"%.*s\")", int(screen.size()), screen.data());
#endif
        currentScreen = screen;
        interactive = screen != "start" && screen != "blank" && !screen.empty();
        carousel = screen == "main_menu" || screen == "chapter_sel";
    }
    if (pointer.movie == movie && (entering || pointer.screen == screen)) {
        kernel::W8(movie + 260, pointer.previousEnable);
        waitForRelease |= pointer.position.down;
        pointer = {};
    }
    if (!entering || !HasButtons(screen)) return;
    pointer = {};
    pointer.movie = movie;
    pointer.screen = screen;
    pointer.previousEnable = kernel::R8(movie + 260);
#ifdef WET_REPLAY
    LOGR("WET pointer: %s movie %08X listener %08X viewport %ux%u", pointer.screen.c_str(), movie,
         kernel::R32(movie + 292), kernel::R32(movie + 80), kernel::R32(movie + 84));
#endif
}

bool Number(uint32_t arg, double& result) {
    switch (kernel::R32(arg)) {
        case kBool:
            result = kernel::R8(arg + 8) != 0;
            return true;
        case kNumber:
            result = ppc_double(kernel::R64(arg + 8));
            return std::isfinite(result);
        default:
            return false;
    }
}

#ifdef WET_REPLAY
void TraceCall(const std::string& method, uint32_t args, uint32_t count) {
    std::ostringstream values;
    for (uint32_t i = 0; args && i < count && i < 10; ++i) {
        const auto arg = args + i * kValueSize;
        if (i) values << ", ";
        double number;
        if (Number(arg, number)) values << number;
        else if (kernel::R32(arg) == kString) values << '"' << kernel::ReadCString(kernel::R32(arg + 8), 128) << '"';
        else values << (kernel::R32(arg) ? "null" : "undefined");
    }
    // Polling callbacks can alternate within every frame. Remember each
    // method's last arguments until the next screen transition.
    static thread_local std::unordered_map<std::string, std::string> last;
    const auto text = values.str();
    if (auto it = last.find(method); it != last.end() && it->second == text) return;
    if (method == "OnEnterScreen" || method == "OnExitScreen" || last.size() >= 256) last.clear();
    last[method] = text;
    LOGR("WET menu: %s(%s)", method.c_str(), text.c_str());
}
#endif
}

bool wet::Interactive() { return interactive; }
bool wet::Carousel() { return carousel; }
unsigned wet::MenuShortcut(unsigned state, float x, float y) {
    if (state != 0xF0 && state != 0x5474) return 0;
    std::lock_guard lock(pointerLock);
    if (!interactive) return 0;
    if (currentScreen == "main_menu") {
        // The footer slopes up ten degrees towards the right.
        float localY = y - (490.f - x) * 0.1763f;
        if (x >= 275 && x <= 500 && localY >= 583 && localY <= 635) return 'F';
        return x >= 1015 && x <= 1195 && y >= 115 && y <= 235 ? 'R' : 0;
    }
    if (state == 0xF0 && y >= 544 && y <= 610 && x >= 573 && x <= 670) return 'C';
    if (state == 0x5474 && y >= 609 && y <= 679 && x >= 1070 && x <= 1199) return 'C';
    if (state == 0xF0 && (currentScreen == "audio_video" || currentScreen == "game_settings") &&
        x >= 391 && x <= 531 && y >= 578 && y <= 644) return 'F';
    return 0;
}

bool wet::PointerActive() {
    std::lock_guard lock(pointerLock);
    return TopPointer().Active();
}

void wet::Pointer(float x, float y, bool down) {
    std::lock_guard lock(pointerLock);
    auto& pointer = TopPointer();
    if (!pointer.Active() || !(x >= 0 && x < 1280 && y >= 0 && y < 720)) {
#ifdef WET_REPLAY
        if (down) LOGR("WET pointer: dropped press %.1f %.1f active %d", x, y, pointer.Active());
#endif
        pointer.edges.clear();
        pointer.position = {};
        waitForRelease = down;
        return;
    }
    if (!down) waitForRelease = false;
    const Sample next{x, y, down && !waitForRelease};
    // Advance consumes one button edge per frame, including a click that
    // began and ended between two frames. Coalesce ordinary motion.
    if (next.down != pointer.position.down) pointer.edges.push_back(next);
    pointer.position = next;
}

// 82E13730, immediately before GFxMovieRoot::Advance processes mouse events.
// Only access the current live root. The mouse listener is installed at 82DFAC88.
void WetMenuPointer(PPCContext& ctx, uint8_t* base) {
    const auto movie = uint32_t(ctx.r[31]);
    if (movie) wet::WarmMenuShaders(base);
    Sample sample;
    {
        std::lock_guard lock(pointerLock);
        auto& pointer = TopPointer();
        if (movie && movie == prompt.movie && &pointer != &prompt && prompt.advanced != Clock::time_point{}) {
            PPC_ST8(movie + 260, prompt.previousEnable);
            prompt = {};
        }
        if (!movie || pointer.movie != movie) return;
        if (!PPC_LD32(movie + 292)) {
            PPC_ST8(movie + 260, 0);
            pointer.advanced = {};
            return;
        }
#ifdef WET_REPLAY
        if (pointer.advanced == Clock::time_point{}) LOGR("WET pointer: enabled %s", pointer.screen.c_str());
#endif
        pointer.advanced = Clock::now();
        sample = pointer.position;
        if (!pointer.edges.empty()) {
            sample = pointer.edges.front();
            pointer.edges.pop_front();
#ifdef WET_REPLAY
            LOGR("WET pointer: %s %.0f %.0f %s", pointer.screen.c_str(), sample.x, sample.y,
                 sample.down ? "down" : "up");
#endif
        }
        // Highlight animations change the row outline under a still cursor.
        // Once over a menu item, skip only the timeline's repeat hit test.
        // Advance checks movement, button edges and wheel input separately.
        if (&pointer == &menu && !sample.down && PPC_LD32(movie + 276))
            PPC_ST8(movie + 261, 0);
    }
    PPC_ST8(movie + 260, 1);
    // NotifyMouseState applies the movie's own stage scaling and offset.
    // An off-stage release cancels a drag when the window loses focus.
    const auto x = sample.x < 0 ? -32768 : int(sample.x * PPC_LD32(movie + 80) / 1280.f);
    const auto y = sample.y < 0 ? -32768 : int(sample.y * PPC_LD32(movie + 84) / 720.f);
    auto call = ctx;
    kernel::CallGuest(call, 0x82E0ABC0, {movie, uint32_t(x), uint32_t(y), uint32_t(sample.down)});
}

// In ExternalInterface.call, immediately before the game's handler. Only claim
// wetPC. 82DCEFA0 copies the movie's return value and cleans up as usual.
bool WetExternalInterface(PPCContext& ctx, uint8_t* base) {
    const auto count = uint32_t(ctx.r[28]);
    const auto args = uint32_t(ctx.r[24]);
#ifdef WET_REPLAY
    const auto method = kernel::ReadCString(uint32_t(ctx.r[5]), 96);
    const auto op = method == "wetPC" && count && args ? kernel::ReadCString(PPC_LD32(args + 8), 8) : "";
    if (op != "fps" && op != "hudEdge")
        TraceCall(method, args, count);
#else
    const auto method = kernel::ReadCString(uint32_t(ctx.r[5]), 16);
#endif
    if ((method == "OnEnterScreen" || method == "OnExitScreen") && count == 1 &&
        args && PPC_LD32(args) == kString) {
        ScreenChanged(uint32_t(ctx.r[27]), kernel::ReadCString(PPC_LD32(args + 8), 64), method == "OnEnterScreen");
    }
    if (method != "wetPC") return false;

    // The movie return slot was reset to undefined at 82DCEF68. Leave it
    // untouched for invalid calls so they cannot change any settings.
    if (count < 1 || count > 3 || !args || PPC_LD32(args) != kString) return true;
    const auto operation = kernel::ReadCString(PPC_LD32(args + 8), 64);
    if (operation.empty() || operation.size() == 64) return true;
    if (operation == "quit" && count == 1) {
        std::lock_guard lock(pointerLock);
        if (currentScreen == "main_menu" && menu.movie == uint32_t(ctx.r[27]) && wet::pc::State() == 0xF0)
            wet::pc::Quit();
        return true;
    }
    if (operation == "prompt" && count == 1) {
        std::lock_guard lock(pointerLock);
        const auto movie = uint32_t(ctx.r[27]);
        const auto enabled = prompt.movie == movie ? prompt.previousEnable : PPC_LD8(movie + 260);
        waitForRelease |= prompt.position.down;
        prompt = {};
        prompt.movie = movie;
        prompt.screen = "userprompt";
        prompt.previousEnable = enabled;
        return true;
    }
    double row = 0, value = 0;
    if (operation == "setOutfit" && count != 2) return true;
    if (count >= 2 && (!Number(args + kValueSize, row) || row != std::trunc(row) ||
                       row < std::numeric_limits<int>::min() || row > std::numeric_limits<int>::max()))
        return true;
    if (count >= 3 && !Number(args + 2 * kValueSize, value)) return true;
    // Extra width on either side of the HUD, in the movie's 720p stage units.
    wet::MenuResult result;
    if (operation == "hudEdge") result = wet::pc::InGame()
        ? std::max(0.0, std::round(360.0 * wet::view::PresentAspect() - 640.0)) : 0.0;
    else if (operation == "fps") result = wet::pc::Fps(count == 2 && row == 1);
    else result = wet::ExternalCall(operation, int(row), value);

    // For up to ten arguments the guest uses sp+96..255 as its inline array.
    // Reuse it after the arguments have been consumed. SetExternalInterfaceRetVal
    // converts this GFxValue to the movie's own AS value and interns any string.
    const auto out = uint32_t(ctx.r[1]) + 96;
    if (const auto* number = std::get_if<double>(&result)) {
        PPC_ST32(out, kNumber);
        PPC_STF64(out + 8, *number);
    } else {
        const auto& text = std::get<std::string>(result);
        if (text.size() >= 9 * kValueSize) {
            LOGE("WET menu: return string too long for %s (%zu bytes)", operation.c_str(), text.size());
            return true;
        }
        const auto buffer = out + kValueSize;
        std::memcpy(base + buffer, text.c_str(), text.size() + 1);
        PPC_ST32(out, kString);
        PPC_ST32(out + 8, buffer);
    }
    kernel::CallGuest(ctx, 0x82E0BE88, {uint32_t(ctx.r[27]), out});
    return true;
}
