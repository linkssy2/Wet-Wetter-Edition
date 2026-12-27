#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#else
#include "app/host_events.h"
#endif
#include "settings.h"
#include "aim.h"
#include "bridge.h"
#include "pc.h"
#include "pad_activity.h"
#include "prompts.h"
#include "audio/xaudio2.h"
#include "core/log.h"
#include "gpu/backend.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <chrono>
#include <cmath>
#include <initializer_list>
#include <toml++/toml.hpp>
#include <utility>

namespace wet::pc {
namespace {
using Clock = std::chrono::steady_clock;
using std::to_string;

// Bit indices shared with Input and the in-game prompt images. D-pad weapons
// always use the arrow keys. 10 and 11 are unused bits in an XInput report.
using Keys = std::array<uint32_t, 22>;
constexpr Keys defaults{VK_UP, VK_DOWN, VK_LEFT, VK_RIGHT, VK_ESCAPE, VK_TAB, VK_SHIFT, VK_CONTROL,
                        'Q', 'E', 0, 0, VK_SPACE, 'C', 'R', 'F', VK_RBUTTON, VK_LBUTTON, 'W', 'A', 'S', 'D'};
constexpr unsigned groups[][4] = {{18,19,20,21}, {12,13,14,15}, {17,16,8,9}, {4,5,6,7}};
constexpr const char* keys[] = {
    nullptr, nullptr, nullptr, nullptr, "key_pause", "key_moves", "key_ls", "key_rs",
    "key_lb", "key_rb", nullptr, nullptr, "key_jump", "key_slide", "key_sword", "key_interact",
    "key_wall_run", "key_shoot", "key_forward", "key_left", "key_backward", "key_right"
};
constexpr const char* actions[] = {
    "UP", "DOWN", "LEFT", "RIGHT", "PAUSE", "MOVES", "L STICK", "RESET AIM",
    "L BUMPER", "R BUMPER", "", "", "JUMP", "SLIDE", "SWORD", "INTERACT",
    "WALL RUN", "SHOOT", "FORWARD", "LEFT", "BACKWARD", "RIGHT"
};
constexpr uint32_t minFov = 75, maxFov = 150, minReticle = 50, maxReticle = 200, viewStep = 5;
constexpr const char* aspects[] = {"16:9", "DISPLAY", "21:9", "32:9"};
constexpr const char* promptStyles[] = {"AUTO", "XBOX", "PLAYSTATION", "SWITCH"};
struct Controls {
    Keys bindings = defaults;
    ControllerLayout pad;
    uint32_t volume = 100, sensitivity = 100;
    uint32_t chest = 100, butt = 100;
    uint32_t fov = 100, reticle = 100, aspect = 0;
    bool fps = false, grain = true, invert = false, mute = false;
    bool interactableRagdolls = false, foreverRagdolls = false;
    bool operator==(const Controls&) const = default;
};
Controls saved, edit;
// Extra Content saves immediately, outside the Options preview and reset flow.
uint32_t savedOutfit{};
std::atomic<uint32_t> equipped{};
std::atomic<ControllerLayout> controller{};
std::atomic<uint32_t> bindings[defaults.size()]{};
std::atomic<bool> showFps, open;
std::atomic<bool> filmGrain{true};
std::atomic<uint32_t> chestMotion{100}, buttMotion{100};
std::atomic<bool> interactableRagdolls{false}, foreverRagdolls{false};
std::atomic<uint32_t> fovPercent{100}, reticlePercent{100}, aspectMode{0};

// Only copy the settings owned by this menu. The SDK manages players, language,
// capture options and its renderer fallback independently.
struct Video {
    app::DisplayMode mode;
    uint32_t width, height, scale, cap;
    bool vsync;
    app::Renderer renderer;
    uint32_t aniso, msaa;
    uint32_t aspect = 0;
    bool operator==(const Video&) const = default;
};
Video ReadVideo() {
    const auto& s = app::Get();
    return {s.display_mode, s.width, s.height, s.render_percent, s.fps_cap, s.vsync, s.renderer, s.aniso, s.msaa, AspectMode()};
}
void WriteVideo(const Video& v) {
    auto& s = app::Get();
    const bool resize = s.display_mode != v.mode || s.width != v.width || s.height != v.height;
    s.display_mode = v.mode;
    s.width = v.width;
    s.height = v.height;
    s.render_percent = v.scale;
    s.fps_cap = v.cap;
    s.vsync = v.vsync;
    s.aniso = v.aniso;
    s.msaa = v.msaa;
    s.renderer = v.renderer;
    aspectMode = v.aspect;
    if (resize) app::ApplyDisplay();
}
Video video{}, previous{};
uint32_t output;
// Preserve the saved SDK mode numbers, including Mono before 7.1.
constexpr struct {
    uint32_t mode;
    const char *name, *label;
} speakers[] = {
    {audio::kOutputAuto, "AUTO", "AUTO"},
    {audio::kOutputStereo, "STEREO", "STEREO"},
    {audio::kOutputSurround, "5.1", "5.1 SURROUND"},
    {audio::kOutputSurround71, "7.1", "7.1 EXPANDED"},
    {audio::kOutputMono, "MONO", "MONO"}
};
int SpeakerRow() {
    for (int i = 0; i < int(std::size(speakers)); ++i)
        if (speakers[i].mode == output) return i;
    return 0;
}

// Graphics through Gameplay are the root rows. Display through Effects
// are the Graphics rows, in the same order on the title and pause screens.
enum Page { Stock, Graphics, Audio, Mouse, Gameplay, Display, Rendering, Physics, Effects, Speakers, Bindings,
            Movement, Actions, Combat, Other, Gamepad, Defaults, Save, Confirm };
constexpr const char* titles[] = {"OPTIONS", "GRAPHICS", "AUDIO", "KEYBOARD & MOUSE", "GAMEPLAY",
                                  "DISPLAY", "RENDERING", "BODY PHYSICS", "VIEW & EFFECTS", "SPEAKERS", "BINDINGS",
                                  "MOVEMENT", "ACTIONS", "COMBAT", "OTHER", "CONTROLLER", "RESTORE DEFAULTS", "SAVE CHANGES"};
Page page = Stock, category = Graphics;
auto& guard = app::SettingsLock();
#ifdef _WIN32
HANDLE previewTimer{};
#endif
int repaint = 0, focus = 0, listening = -1, pendingNative = -1;
std::string warning;
Clock::time_point deadline;
int remaining;

int Rows() {
    if (page == Stock) return 4;
    if (page == Save) return 3;
    return 5;
}

void Sound(const Controls& c, uint32_t layout) {
#ifdef WET_REPLAY
    audio::SetMasterVolume(0);
#else
    audio::SetMasterVolume(c.mute ? 0 : c.volume);
#endif
    audio::SetOutputMode(layout);
}

void Preview(const Controls& c, uint32_t layout) {
    showFps = c.fps;
    filmGrain = c.grain;
    fovPercent = c.fov;
    reticlePercent = c.reticle;
    chestMotion = c.chest;
    buttMotion = c.butt;
    Sound(c, layout);
}

void Publish() {
    aspectMode = saved.aspect;
    Preview(saved, app::Get().audio_output);
    // A preview could discard retained bodies before the player confirms.
    interactableRagdolls = saved.interactableRagdolls;
    foreverRagdolls = saved.foreverRagdolls;
#ifdef WET_REPLAY
    LOGR("WET PC: ragdolls interactable %u forever %u", unsigned(saved.interactableRagdolls), unsigned(saved.foreverRagdolls));
#endif
    aim::Configure(saved.sensitivity, saved.invert);
    controller = saved.pad;
    for (unsigned i = 0; i < defaults.size(); ++i) {
        bindings[i] = saved.bindings[i];
        if (defaults[i]) prompts::SetBinding(1u << i, saved.bindings[i]);
    }
}

std::string KeyName(unsigned key) {
    if ((key >= 'A' && key <= 'Z') || (key >= '0' && key <= '9')) return std::string(1, char(key));
    if (key >= VK_F1 && key <= VK_F12 && key != VK_F2 && key != VK_F3 && key != VK_F10)
        return "F" + to_string(key - VK_F1 + 1);
    if (key >= VK_NUMPAD0 && key <= VK_NUMPAD9) return "NUM " + to_string(key - VK_NUMPAD0);
    if (key >= 186 && key <= 192) return std::string(1, ";=,-./\x60"[key - 186]);
    if (key >= 219 && key <= 222) return std::string(1, "[\\]'"[key - 219]);
    switch (key) {
        case VK_ESCAPE: return "ESC";
        case VK_CONTROL: return "CTRL";
        case VK_SHIFT: return "SHIFT";
        case VK_SPACE: return "SPACE";
        case VK_RETURN: return "ENTER";
        case VK_BACK: return "BKSP";
        case VK_CAPITAL: return "CAPS";
        case VK_TAB: return "TAB";
        case VK_PRIOR: return "PG UP";
        case VK_NEXT: return "PG DN";
        case VK_HOME: return "HOME";
        case VK_END: return "END";
        case VK_INSERT: return "INS";
        case VK_DELETE: return "DEL";
        case VK_LBUTTON: return "LMB";
        case VK_RBUTTON: return "RMB";
        case VK_MBUTTON: return "MMB";
        case VK_XBUTTON1: return "M4";
        case VK_XBUTTON2: return "M5";
        case 256: return "WH UP";
        case 257: return "WH DN";
        default: return {};
    }
}

void Go(Page next, int row = 0) {
    page = next;
    open = page != Stock;
    listening = -1;
    pendingNative = -1;
    warning.clear();
    repaint = 2 + row;
    focus = row;
#ifdef WET_REPLAY
    LOGR("WET PC: page %s row %d", page == Confirm ? "CONFIRM" : titles[page], row);
#endif
}

void EndPreview() {
#ifdef _WIN32
    if (previewTimer) DeleteTimerQueueTimer(nullptr, std::exchange(previewTimer, nullptr), nullptr);
#endif
    app::SetDisplayPreview(false);
}

void Revert() {
    if (page != Confirm) return;
    EndPreview();
    // Keep a working fallback if the old renderer itself was lost.
    if (app::Get().renderer != video.renderer) previous.renderer = app::Get().renderer;
    WriteVideo(previous);
    video = previous;
    LOGR("WET PC: reverted display");
}

bool CheckPreview() {
    if (page != Confirm) return false;
    const bool failed = app::Get().renderer != video.renderer || app::DisplayResult() == app::DisplayStatus::Failed;
    if (!failed && Clock::now() < deadline) return true;
    Revert();
    Go(category);
    if (failed) warning = "DISPLAY FAILED";
    return false;
}

// A guest wait or focus pause can stop both menu drawing and controller polling.
#ifdef _WIN32
void CALLBACK DisplayTimer(void*, BOOLEAN) {
    std::lock_guard lock(guard);
    if (page == Confirm && !CheckPreview()) LOGR("WET PC: host timer restored display");
}
#endif

void Cancel() {
    Revert();
    Preview(saved, app::Get().audio_output);
    Go(Stock, category - Graphics);
}

bool Changed() {
    return saved != edit || ReadVideo() != video || output != app::Get().audio_output;
}

void Commit() {
    if (page == Confirm) {
        if (!CheckPreview()) return;
        if (app::DisplayResult() != app::DisplayStatus::Ready || !gpu::RendererActive(video.renderer)) return;
        EndPreview();
    }
    const auto before = saved;
    const auto oldOutput = app::Get().audio_output;
    saved = edit;
    saved.aspect = video.aspect;
    app::Get().audio_output = output;
    if (!app::Save()) {
        saved = before;
        app::Get().audio_output = oldOutput;
        WriteVideo(previous);
        Publish();
        const auto native = pendingNative;
        Go(Save);
        pendingNative = native;
        warning = "SAVE FAILED";
        return;
    }
    Publish();
    LOGR("WET PC: applied settings");
    Go(Stock, category - Graphics);
}

void Apply() {
    previous = ReadVideo();
    if (previous.mode == video.mode && previous.width == video.width && previous.height == video.height &&
        previous.renderer == video.renderer && previous.scale == video.scale && previous.msaa == video.msaa &&
        previous.aspect == video.aspect) {
        WriteVideo(video);
        return Commit();
    }
#ifdef _WIN32
    if (!CreateTimerQueueTimer(&previewTimer, nullptr, DisplayTimer, nullptr, 200, 200, WT_EXECUTEDEFAULT)) {
        LOGE("WET PC: display timer failed (%lu)", GetLastError());
        Go(Save);
        warning = "TIMER FAILED";
        return;
    }
#endif
    app::SetDisplayPreview(true);
    remaining = 15;
    deadline = Clock::now() + std::chrono::seconds(remaining);
    WriteVideo(video);
    Go(Confirm);
    LOGR("WET PC: display preview started");
}

void Back() {
    if (listening >= 0) {
        listening = -1;
        warning.clear();
        repaint = 1;
    } else if (page == Confirm) {
        Revert();
        Go(category);
    } else if (page >= Movement && page <= Other) Go(Bindings, page - Movement);
    else if (page == Bindings) Go(Mouse, 2);
    else if (page >= Display && page <= Effects) Go(Graphics, page - Display);
    else if (page == Speakers) Go(Audio, 2);
    else if (page == Gamepad) Go(Gameplay, 1);
    else if (page == Defaults) Go(Gameplay, 2);
    else if (page == Save) Go(category);
    else if (page != Stock && Changed()) Go(Save);
    else if (page != Stock) Go(Stock, category - Graphics);
}

std::string Label(int row) {
    if (row < 0 || row >= Rows()) return {};
    auto toggle = [](bool on) { return on ? "ON" : "OFF"; };
    auto multi = [](unsigned n) { return n ? to_string(n) + "X" : std::string("OFF"); };
    constexpr const char* modes[] = {"FULLSCREEN", "BORDERLESS", "WINDOWED"};
    constexpr const char* renderers[] = {"D3D11", "D3D12", "VULKAN"};
    switch (page) {
        case Stock: return titles[Graphics + row];
        case Graphics:
            if (row < 4) return titles[Display + row];
            return Changed() ? "APPLY" : "BACK";
        case Effects:
            if (row == 0) return "FOV SCALE " + to_string(edit.fov) + "%";
            if (row == 1) return "RETICLE SIZE " + to_string(edit.reticle) + "%";
            if (row == 2) return std::string("FILM GRAIN ") + toggle(edit.grain);
            if (row == 3) return std::string("ASPECT ") + aspects[video.aspect];
            return std::string("SHOW FPS ") + toggle(edit.fps);
        case Display:
            if (row == 0) return modes[unsigned(video.mode)];
            if (row == 1) return video.width ? to_string(video.width) + " X " + to_string(video.height) : "DESKTOP";
            if (row == 2) return std::string("VSYNC ") + toggle(video.vsync);
            if (row == 3) return video.cap == 0 ? "NO FPS CAP" : video.cap == 1 ? "CAP REFRESH" : "CAP " + to_string(video.cap);
            return "BACK";
        case Rendering:
            if (row == 0) return renderers[unsigned(video.renderer)];
            if (row == 1) return "SCALE " + to_string(video.scale) + "%";
            if (row == 2) return "FILTER " + multi(video.aniso);
            if (row == 3) return "MSAA " + multi(video.msaa);
            return "BACK";
        case Audio:
            if (row == 0) return "MASTER " + to_string(edit.volume) + "%";
            if (row == 1) return std::string("MUTE ") + toggle(edit.mute);
            if (row == 2) return std::string("OUTPUT ") + speakers[SpeakerRow()].name;
            if (row == 3) return "MIX & SUBTITLES";
            return Changed() ? "APPLY" : "BACK";
        case Speakers:
            return std::string(speakers[row].label) + (speakers[row].mode == output ? "  ON" : "");
        case Mouse:
            if (row == 0) return "SPEED " + to_string(edit.sensitivity) + "%";
            if (row == 1) return std::string("INVERT Y ") + toggle(edit.invert);
            if (row == 2) return "BINDINGS";
            if (row == 3) return "RESET MOUSE";
            return Changed() ? "APPLY" : "BACK";
        case Gameplay: {
            constexpr const char* labels[] = {"GAME SETTINGS", "CONTROLLER", "DEFAULTS", "STORAGE", "BACK"};
            return labels[row];
        }
        case Gamepad:
            if (row == 0) return "CONTROLS";
            if (row == 1) return std::string("PROMPTS ") + promptStyles[edit.pad.prompts];
            if (row == 2) return std::string("SWAP JUMP/SLIDE ") + toggle(edit.pad.swapAB);
            if (row == 3) return std::string("SWAP SWORD/USE ") + toggle(edit.pad.swapXY);
            return Changed() ? "APPLY" : "BACK";
        case Physics:
            if (row == 0) return "CHEST " + to_string(edit.chest) + "%";
            if (row == 1) return "BUTT " + to_string(edit.butt) + "%";
            if (row == 2) return std::string("INTERACTABLE RAGDOLLS ") + toggle(edit.interactableRagdolls);
            if (row == 3) return std::string("FOREVER RAGDOLLS ") + toggle(edit.foreverRagdolls);
            return "RESET PHYSICS";
        case Bindings: return row == 4 ? "BACK" : titles[Movement + row];
        case Defaults: {
            constexpr const char* labels[] = {"GRAPHICS", "AUDIO", "KEYBOARD & MOUSE", "BODY PHYSICS", "ALL SETTINGS"};
            return labels[row];
        }
        case Save: {
            if (!warning.empty() && row == 0) return "RETRY";
            constexpr const char* labels[] = {"APPLY", "DISCARD", "KEEP EDITING"};
            return labels[row];
        }
        case Confirm: {
            // The native title art can cover the digits. Keep the countdown on the button.
            if (row == 1) return "REVERT IN " + to_string(remaining) + " S";
            constexpr const char* labels[] = {"KEEP CHANGES", "REVERT", "EDIT DISPLAY", "EDIT RENDERING", "CANCEL ALL"};
            return labels[row];
        }
        default: {
            if (row == 4) return "BACK";
            const int action = groups[page - Movement][row];
            if (action == listening) return warning.empty() ? "PRESS KEY" : warning;
            return std::string(actions[action]) + "  " + KeyName(edit.bindings[action]);
        }
    }
}

uint32_t Next(uint32_t value, int step, std::initializer_list<uint32_t> choices) {
    const auto it = std::find(choices.begin(), choices.end(), value);
    if (it == choices.end()) return *choices.begin();
    const int n = int(choices.size());
    return choices.begin()[(int(it - choices.begin()) + step + n) % n];
}

void Adjust(int row, int step) {
    if (listening >= 0 || row < 0 || row >= Rows()) return;
    if (page == Display) {
        if (row == 0) video.mode = app::DisplayMode(Next(unsigned(video.mode), step, {2, 1, 0}));
        if (row == 1) {
            constexpr app::Mode modes[] = {{0,0}, {1280,720}, {1280,800}, {1366,768}, {1600,900}, {1920,1080},
                                           {1920,1200}, {2560,1080}, {2560,1440}, {2560,1600}, {3440,1440},
                                           {3840,1080}, {3840,1600}, {3840,2160}, {5120,1440}};
            constexpr int count = int(std::size(modes));
            int i = 0;
            while (i < count && (video.width != modes[i].width || video.height != modes[i].height)) ++i;
            const auto& mode = modes[(i + step + count) % count];
            video.width = mode.width;
            video.height = mode.height;
        }
        if (row == 2) video.vsync = !video.vsync;
        if (row == 3) video.cap = Next(video.cap, step, {1, 30, 60, 90, 120, 144, 165, 240, 0});
    } else if (page == Effects) {
        if (row < 2) {
            auto& value = row ? edit.reticle : edit.fov;
            value = uint32_t(std::clamp(int(value) + step * int(viewStep),
                                        int(row ? minReticle : minFov), int(row ? maxReticle : maxFov)));
            (row ? reticlePercent : fovPercent) = value;
        }
        if (row == 2) filmGrain = edit.grain = !edit.grain;
        if (row == 3) video.aspect = Next(video.aspect, step, {0, 1, 2, 3});
        if (row == 4) showFps = edit.fps = !edit.fps;
#ifdef WET_REPLAY
        LOGR("WET PC: view fov %u aspect %u reticle %u", edit.fov, video.aspect, edit.reticle);
#endif
    } else if (page == Rendering) {
        if (row == 0) {
            auto next = video.renderer;
            for (int i = 0; i < 3; ++i) {
                next = app::Renderer(Next(unsigned(next), step, {0, 1, 2}));
                if (gpu::Supported(next)) {
                    video.renderer = next;
                    break;
                }
            }
        }
        if (row == 1) video.scale = Next(video.scale, step, {50, 75, 100, 125, 150, 200});
        if (row == 2) video.aniso = Next(video.aniso, step, {0, 2, 4, 8, 16});
        if (row == 3) video.msaa = Next(video.msaa, step, {0, 2, 4});
    } else if (page == Audio) {
        if (row == 0) edit.volume = uint32_t(std::clamp(int(edit.volume) + 5 * step, 0, 100));
        if (row == 1) edit.mute = !edit.mute;
        if (row == 2) {
            constexpr int count = int(std::size(speakers));
            output = speakers[(SpeakerRow() + step + count) % count].mode;
        }
        Sound(edit, output);
    } else if (page == Mouse) {
        if (row == 0) edit.sensitivity = uint32_t(std::clamp(int(edit.sensitivity) + 5 * step, 5, 500));
        if (row == 1) edit.invert = !edit.invert;
    } else if (page == Gamepad) {
        if (row == 1) edit.pad.prompts = Next(edit.pad.prompts, step, {0, 1, 2, 3});
        if (row == 2) edit.pad.swapAB = !edit.pad.swapAB;
        if (row == 3) edit.pad.swapXY = !edit.pad.swapXY;
    } else if (page == Physics && row < 2) {
        auto& value = row ? edit.butt : edit.chest;
        value = uint32_t(std::clamp(int(value) + step * 20, 0, 200));
        (row ? buttMotion : chestMotion) = value;
#ifdef WET_REPLAY
        LOGR("WET PC: motion chest %u butt %u", edit.chest, edit.butt);
#endif
    } else if (page == Physics && row == 2) {
        edit.interactableRagdolls = !edit.interactableRagdolls;
    } else if (page == Physics && row == 3) {
        edit.foreverRagdolls = !edit.foreverRagdolls;
    } else return;
    repaint = 1;
}

void ResetPhysics() {
    const Controls clean{};
    edit.chest = clean.chest;
    edit.butt = clean.butt;
    edit.interactableRagdolls = clean.interactableRagdolls;
    edit.foreverRagdolls = clean.foreverRagdolls;
}

void Select(int row) {
    if (listening >= 0) return;
    if (row == 4 && (page == Graphics || page == Audio || page == Mouse || page == Gamepad))
        return Changed() ? Apply() : Back();
    switch (page) {
        case Stock:
            edit = saved;
            video = ReadVideo();
            output = app::Get().audio_output;
            category = Page(Graphics + row);
            Go(category);
            return;
        case Graphics: return Go(Page(Display + row));
        case Effects: break; // All five rows are settings. The native Back footer stays available.
        case Display:
        case Rendering:
            if (row == 4) return Back();
            break;
        case Audio:
            if (row == 2) return Go(Speakers, SpeakerRow());
            // A click cycles from full volume back to zero. Arrows stop at the endpoints.
            if (row == 0 && edit.volume == 100) {
                edit.volume = 0;
                row = 3;
            }
            break;
        case Speakers:
            output = speakers[row].mode;
            Sound(edit, output);
            return Back();
        case Mouse:
            if (row == 2) return Go(Bindings);
            if (row == 3) {
                edit.invert = false;
                edit.sensitivity = 100;
            }
            break;
        case Gameplay:
            if (row == 1) return Go(Gamepad);
            return row == 2 ? Go(Defaults) : Back();
        case Gamepad: break;
        case Physics:
            if (row == 4) {
                ResetPhysics();
                Preview(edit, output);
                repaint = 1;
                return;
            }
            break;
        case Bindings: return row == 4 ? Back() : Go(Page(Movement + row));
        case Defaults: {
            constexpr Page pages[] = {Graphics, Audio, Mouse, Physics, Gameplay};
            category = pages[row];
            const Controls clean{};
            if (row == 4) edit.pad = clean.pad;
            if (category == Graphics || row == 4) {
                video = {app::DisplayMode::Borderless, 0, 0, 100, app::kFpsCapRefresh, true,
                         app::DefaultRenderer(), 0, 0};
                edit.grain = clean.grain;
                edit.fps = clean.fps;
                edit.fov = clean.fov;
                edit.reticle = clean.reticle;
            }
            if (category == Audio || row == 4) {
                output = audio::kOutputAuto;
                edit.volume = clean.volume;
                edit.mute = clean.mute;
            }
            if (category == Mouse || row == 4) {
                edit.sensitivity = clean.sensitivity;
                edit.invert = clean.invert;
                edit.bindings = clean.bindings;
            }
            if (category == Physics || row == 4) {
                ResetPhysics();
                if (category == Physics) category = Graphics;
            }
            Preview(edit, output);
            return Go(Save);
        }
        case Save:
            if (row == 0) return Apply();
            if (row == 1) return Cancel();
            return Back();
        case Confirm:
            if (row == 0) return Commit();
            if (row == 4) return Cancel();
            Revert();
            if (row == 2 || row == 3) category = Graphics;
            return Go(row == 2 ? Display : row == 3 ? Rendering : category);
        default:
            if (row == 4) return Back();
            focus = row;
            listening = int(groups[page - Movement][row]);
            repaint = 1;
            return;
    }
    Adjust(row, 1);
}
}  // namespace

std::vector<app::Option> Options() {
    std::vector<app::Option> options = {
        {"show_fps", &saved.fps, nullptr}, {"film_grain", &saved.grain, nullptr},
        {"fov_percent", nullptr, &saved.fov}, {"aspect_ratio", nullptr, &saved.aspect},
        {"reticle_percent", nullptr, &saved.reticle},
        {"outfit", nullptr, &savedOutfit},
        {"chest_motion", nullptr, &saved.chest}, {"butt_motion", nullptr, &saved.butt},
        {"interactable_ragdolls", &saved.interactableRagdolls, nullptr},
        {"forever_ragdolls", &saved.foreverRagdolls, nullptr},
        {"master_volume", nullptr, &saved.volume},
        {"mute", &saved.mute, nullptr}, {"mouse_sensitivity", nullptr, &saved.sensitivity},
        {"mouse_invert_y", &saved.invert, nullptr},
        {"controller_prompts", nullptr, &saved.pad.prompts},
        {"controller_swap_ab", &saved.pad.swapAB, nullptr},
        {"controller_swap_xy", &saved.pad.swapXY, nullptr}
    };
    for (unsigned i = 0; i < defaults.size(); ++i)
        if (keys[i]) options.push_back({keys[i], nullptr, &saved.bindings[i]});
    return options;
}

void LoadSettings(const void* table) {
    // Migrate the single switch without re-saving it alongside the two sliders.
    const auto& t = *static_cast<const toml::table*>(table);
    if (!t["body_motion"].value_or(true)) {
        if (!t.contains("chest_motion")) saved.chest = 0;
        if (!t.contains("butt_motion")) saved.butt = 0;
    }
}

void SaveSettings(void* table) {
    static_cast<toml::table*>(table)->erase("body_motion");
}

void InitSettings() {
    if (savedOutfit > 3) savedOutfit = 0;
    equipped = savedOutfit;
    saved.fov = (std::clamp(saved.fov, minFov, maxFov) + viewStep / 2) / viewStep * viewStep;
    saved.reticle = (std::clamp(saved.reticle, minReticle, maxReticle) + viewStep / 2) / viewStep * viewStep;
    if (saved.aspect >= std::size(aspects)) saved.aspect = 0;
    if (saved.pad.prompts >= std::size(promptStyles)) saved.pad.prompts = 0;
    saved.chest = std::min(saved.chest, 200u);
    saved.butt = std::min(saved.butt, 200u);
#ifdef WET_REPLAY
    LOGR("WET PC: loaded chest %u butt %u", saved.chest, saved.butt);
    LOGR("WET PC: loaded fov %u aspect %u reticle %u", saved.fov, saved.aspect, saved.reticle);
#endif
    saved.volume = std::min(saved.volume, 100u);
    saved.sensitivity = std::clamp(saved.sensitivity, 5u, 500u);
    for (unsigned i = 0; i < defaults.size(); ++i) {
        if (!keys[i]) continue;
        const auto key = saved.bindings[i];
        if (KeyName(key).empty() || (key == VK_ESCAPE && i != 4) ||
            std::count(saved.bindings.begin(), saved.bindings.end(), key) != 1) {
            LOGE("WET PC: invalid or duplicate key for %s, restoring default bindings", keys[i]);
            saved.bindings = defaults;
            break;
        }
    }
    Publish();
}

ControllerLayout Controller() { return controller.load(); }
uint32_t Binding(unsigned button) {
    if (!std::has_single_bit(button) || button >= (1u << defaults.size())) return 0;
    return bindings[std::countr_zero(button)].load();
}

bool Capture(unsigned vk) {
    std::lock_guard lock(guard);
    if (listening < 0) return false;
    if (vk == VK_ESCAPE) Back();
    else if (KeyName(vk).empty()) warning = "RESERVED";
    else {
        const auto found = std::find(edit.bindings.begin(), edit.bindings.end(), vk);
        if (found != edit.bindings.end() && found - edit.bindings.begin() != listening) {
            warning = std::string("USED BY ") + actions[found - edit.bindings.begin()];
        } else {
            edit.bindings[listening] = vk;
            Back();
        }
    }
    repaint = 1;
    return true;
}

bool ShowFps() { return showFps; }
bool FilmGrain() { return filmGrain; }
uint32_t FovPercent() { return fovPercent; }
uint32_t ReticlePercent() { return reticlePercent; }
uint32_t AspectMode() { return aspectMode; }
uint32_t ChestMotion() { return chestMotion; }
uint32_t ButtMotion() { return buttMotion; }
uint32_t Outfit() { return equipped; }
bool InteractableRagdolls() { return interactableRagdolls; }
bool ForeverRagdolls() { return foreverRagdolls; }
void ToggleFps() {
    std::lock_guard lock(guard);
    if (page != Stock) {
        showFps = edit.fps = !edit.fps;
        repaint = 1;
        return;
    }
    saved.fps = !saved.fps;
    if (app::Save()) showFps = saved.fps;
    else saved.fps = !saved.fps;
}

bool SettingsOpen() { return open; }
bool ListeningForBinding() {
    std::lock_guard lock(guard);
    return listening >= 0;
}
void SettingsBack() {
    std::lock_guard lock(guard);
    Back();
}
void SettingsAdjust(int direction) {
    std::lock_guard lock(guard);
    if (direction) Adjust(focus, direction > 0 ? 1 : -1);
}

#ifndef _WIN32
// The SDL window loop keeps ticking even when guest threads are paused.
void DisplayTick() {
    std::lock_guard lock(guard);
    if (page == Confirm && !CheckPreview()) LOGR("WET PC: host timer restored display");
}
#endif

void SettingsUpdate() {
    if (!open) return;
    std::lock_guard lock(guard);
    if (page == Stock) return;
    if (InGame()) return Cancel();
    if (page != Confirm) return;
    const auto now = Clock::now();
    // The host timer owns expiry, including while this update is suspended.
    const int seconds = std::max(0, int(std::chrono::ceil<std::chrono::seconds>(deadline - now).count()));
    if (seconds != remaining) {
        remaining = seconds;
        if (!repaint) repaint = 1;
    }
}
}  // namespace wet::pc

wet::MenuResult wet::ExternalCall(std::string_view op, int row, double value) {
    using namespace wet::pc;
    if (op == "filmGrain") return double(FilmGrain());
    if (op == "outfit") return double(Outfit());
    std::lock_guard lock(guard);
    if (op == "setOutfit") {
        if (row >= 0 && row < 4 && uint32_t(row) != savedOutfit && page == Stock) {
            savedOutfit = uint32_t(row);
            if (app::Save()) equipped = savedOutfit;
            else savedOutfit = Outfit();
        }
        return double(Outfit());
    }
    if (op == "init") {
        if (page != Stock) Cancel();
        repaint = 1;
        return 1.0;
    }
    if (op == "title") {
        if (!warning.empty() && listening < 0) return warning;
        if (page == Confirm) return std::string("KEEP?");
        if (listening >= 0) {
            if (KeyboardMouse()) return std::string("ESC TO CANCEL");
            const auto style = ControllerStyle(Controller());
            if (style == input::PadType::PlayStation) return std::string("CIRCLE TO CANCEL");
            return std::string(style == input::PadType::Switch ? "A TO CANCEL" : "B TO CANCEL");
        }
        return std::string(titles[page]);
    }
    if (op == "label") return Label(row);
    if (op == "rows") return double(Rows());
    if (op == "storage") return page == Gameplay && row == 3 ? 1.0 : 0.0;
    const bool master = page == Audio && row == 0;
    const bool fov = page == Effects && row == 0;
    const bool reticle = page == Effects && row == 1;
    const bool slider = master || fov || reticle || (page == Physics && row >= 0 && row < 2);
    const unsigned step = fov || reticle ? viewStep : master ? 10 : 20;
    const unsigned low = fov ? minFov : reticle ? minReticle : 0;
    const unsigned high = fov ? maxFov : reticle ? maxReticle : step * 10;
    auto& current = fov ? edit.fov : reticle ? edit.reticle : master ? edit.volume : (row ? edit.butt : edit.chest);
    // The original bar draws ten segments. Dragging uses the full value range.
    if (op == "slider") return slider ? std::round(10. * (current - low) / (high - low)) : -1.0;
    if (op == "adjust" && slider && (value == 1 || value == -1)) {
        Adjust(row, int(value));
        return 1.0;
    }
    if (op == "slide" && slider && std::isfinite(value)) {
        const auto target = low + uint32_t(std::lround(std::clamp(value, 0., 1.) * ((high - low) / step))) * step;
        if (target != current) {
            current = target;
            if (master) Sound(edit, output);
            else if (fov) fovPercent = current;
            else if (reticle) reticlePercent = current;
            else (row ? buttMotion : chestMotion) = current;
            repaint = 1;
#ifdef WET_REPLAY
            if (master) LOGR("WET PC: drag volume %u", edit.volume);
            else if (fov) LOGR("WET PC: drag fov %u", edit.fov);
            else if (reticle) LOGR("WET PC: drag reticle %u", edit.reticle);
            else LOGR("WET PC: drag chest %u butt %u", edit.chest, edit.butt);
#endif
        }
        return 1.0;
    }
    if (op == "tick") {
        if (listening >= 0) {
            static bool keyboard = true;
            const bool current = KeyboardMouse();
            if (std::exchange(keyboard, current) != current || row != focus)
                repaint = 2 + focus;
        } else if (row >= 0 && row < Rows() && repaint < 2) focus = row;
        return double(std::exchange(repaint, 0));
    }
    if (op == "select" && row >= 0 && row < 5) {
        if (row >= Rows()) return 99.0;
        // The movie dispatches these through its original transitions and storage checks.
        if ((page == Audio && row == 3) || (page == Gameplay && (row == 0 || row == 3)) ||
            (page == Gamepad && row == 0)) {
            const int native = page == Audio ? 0 : page == Gamepad ? 2 : row == 3 ? 3 : 1;
            if (Changed()) {
                Go(Save);
                pendingNative = native;
                return 99.0;
            }
            Go(Stock, category - Graphics);
            return double(native);
        }
        const int native = pendingNative;
        Select(row);
        if (page == Stock && native >= 0) return double(native);
        return 99.0;
    }
    return 0.0;
}
