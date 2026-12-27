// Standalone Windows check. Link src/common/settings.cpp, sdk/runtime/app/settings.cpp
// and user32. Exercise the real movie callbacks and TOML round trip without a game.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include "common/bridge.h"
#include "common/pad_activity.h"
#include "common/settings.h"
#include "audio/xaudio2.h"
#include "core/log.h"
#ifdef NDEBUG
#error Build this standalone check with assertions enabled.
#endif
#include <cassert>
#include <cstdio>
#include <chrono>
#include <fstream>
#include <thread>

namespace app {
const GameInfo kGame{.settings = "wet-menu-test.toml", .options = wet::pc::Options(), .load = wet::pc::LoadSettings,
                    .save = wet::pc::SaveSettings};
std::filesystem::path ExeDir() { return std::filesystem::current_path(); }
unsigned resizes{};
DisplayStatus display = DisplayStatus::Ready;
void ApplyDisplay() { ++resizes; }
DisplayStatus DisplayResult() { return display; }
void* Window() { return nullptr; }
}
namespace gpu {
bool active = true;
bool Supported(app::Renderer) { return true; }
bool RendererActive(app::Renderer) { return active; }
}
namespace logx { void Write(Level, const char*, ...) {} }
namespace wet::pc {
bool InGame() { return false; }
bool keyboard = true;
bool KeyboardMouse() { return keyboard; }
input::PadType ControllerStyle(const ControllerLayout& layout) {
    return layout.Style(input::PadType::Xbox, input::PadType::Disconnected);
}
}
namespace wet::aim { void Configure(unsigned, bool) {} }
namespace wet::prompts { void SetBinding(unsigned, unsigned) {} }
namespace audio {
uint32_t preview;
void SetOutputMode(uint32_t mode) { preview = mode; }
void SetMasterVolume(uint32_t) {}
}

using namespace wet::pc;
double call(const char* op, int row = 0, double value = 0) {
    return std::get<double>(wet::ExternalCall(op, row, value));
}
std::string label(int row) { return std::get<std::string>(wet::ExternalCall("label", row, 0)); }
void choose(int row, int result = 99) { assert(call("select", row) == result); }
void page(const char* title, int rows, int focus) {
    assert(std::get<std::string>(wet::ExternalCall("title", 0, 0)) == title);
    assert(call("rows") == rows && call("tick") == focus + 2);
    for (int i = 0; i < 5; ++i) assert(label(i).empty() == (i >= rows));
}

void padActivity() {
    using namespace input;
    ControllerLayout layout;
    assert(layout.Style(PadType::Xbox, PadType::PlayStation) == PadType::PlayStation);
    assert(layout.Style(PadType::Switch, PadType::Xbox) == PadType::Switch);
    assert(layout.Style(PadType::PlayStation, PadType::Disconnected) == PadType::PlayStation);
    layout.prompts = 1;
    assert(layout.Style(PadType::PlayStation, PadType::PlayStation) == PadType::Xbox);
    for (bool ab : {false, true}) for (bool xy : {false, true}) {
        layout.swapAB = ab;
        layout.swapXY = xy;
        assert(layout.Remap(kA | kY | kStart) == ((ab ? kB : kA) | (xy ? kX : kY) | kStart));
        for (unsigned mask = 0; mask <= 0xffff; ++mask)
            assert(layout.Remap(layout.Remap(mask)) == mask);
    }
    PadActivity activity;
    input::Pad pad{.connected = true};
    for (int position : {0, 6500, 9600, 9900}) {
        pad.lx = position;
        assert(!activity.Poll(pad));
    }
    pad.lx = 10100;
    assert(activity.Poll(pad));  // Slow tilt past the threshold.
    for (int position : {32767, 19000, 8700, 10200, 0}) {
        pad.lx = position;
        assert(!activity.Poll(pad));  // Holding, jitter, and return travel.
    }
    pad.lx = -32768;
    assert(activity.Poll(pad));
    pad.ry = 16000;
    assert(activity.Poll(pad));  // Independent right stick.
    pad.ry = -16000;
    assert(activity.Poll(pad));
    pad.buttons = input::kA;
    pad.left_trigger = 128;
    assert(activity.Poll(pad) && !activity.Poll(pad));
    pad.left_trigger = 40;
    pad.buttons = 0;
    assert(!activity.Poll(pad));
    pad.left_trigger = 49;
    assert(!activity.Poll(pad));
    pad.left_trigger = 0;
    assert(!activity.Poll(pad));
    pad.left_trigger = 49;
    assert(activity.Poll(pad));
}

std::string readSettings(const std::filesystem::path& file) {
    std::ifstream in(file, std::ios::binary);
    assert(in);
    return std::string(std::istreambuf_iterator<char>(in), {});
}

void recovery(const std::filesystem::path& file, bool wait) {
    auto contents = [&] { return readSettings(file); };
    const auto before = contents();
    const auto original = app::Get().display_mode;
    choose(0); choose(3); choose(3); SettingsBack(); choose(4);
    assert(AspectMode() == 3 && label(0) == "KEEP CHANGES");
    assert(label(1) == "REVERT IN 15 S");
    choose(1);
    assert(AspectMode() == 2 && FovPercent() == 115 && contents() == before);
    SettingsBack();
    auto preview = [&] {
        choose(0); choose(0); choose(0); choose(4); choose(4);
        assert(label(0) == "KEEP CHANGES" && app::Get().display_mode != original);
        assert(!app::Save() && contents() == before);
    };
    preview();
    app::display = app::DisplayStatus::Pending;
    choose(0);
    assert(label(0) == "KEEP CHANGES");
    app::display = app::DisplayStatus::Ready;
    gpu::active = false;
    choose(0);
    assert(label(0) == "KEEP CHANGES");
    gpu::active = true;
    choose(1);
    assert(app::Get().display_mode == original && app::resizes == 2 && contents() == before);
    SettingsBack();
    // Model an unsupported exclusive fullscreen mode without changing the real monitor.
    choose(0); choose(0);
    page("DISPLAY", 5, 0);
    choose(0);
    call("tick", 1);
    SettingsAdjust(-1);
    assert(label(0) == "FULLSCREEN" && label(1) == "5120 X 1440");
    choose(4); choose(4);
    assert(label(0) == "KEEP CHANGES" && app::Get().width == 5120);
    app::display = app::DisplayStatus::Failed;
    choose(0);
    page("DISPLAY FAILED", 5, 0);
    app::display = app::DisplayStatus::Ready;
    assert(app::Get().display_mode == original && app::Get().width == 0 && app::Get().height == 0 && contents() == before);
    SettingsBack();

    const auto renderer = app::Get().renderer;
    choose(0); choose(1); choose(0); choose(4); choose(4);
    assert(app::Get().renderer != renderer);
    app::RendererFallback(app::Get().renderer, renderer);
    choose(0);
    page("DISPLAY FAILED", 5, 0);
    assert(app::Get().renderer == renderer && contents() == before);
    SettingsBack();

    if (wait) {
        preview();
        // No game calls, input polling or window messages during this interval.
        std::this_thread::sleep_for(std::chrono::seconds(16));
        page("GRAPHICS", 5, 0);
        assert(app::Get().display_mode == original && contents() == before);
        SettingsBack();
        std::puts("PASS host timer reverted after 15 seconds without guest polls");
    }
    // Deny delete sharing to force replacement failure after a complete temp file.
    auto reader = CreateFileW(file.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    assert(reader != INVALID_HANDLE_VALUE);
    preview();
    choose(0);
    page("SAVE FAILED", 3, 0);
    assert(label(0) == "RETRY" && app::Get().display_mode == original && contents() == before);
    choose(1);
    ToggleFps();
    assert(ShowFps() && contents() == before);
    choose(0); choose(3); choose(1);
    assert(ReticlePercent() == 135);
    SettingsBack(); choose(4);
    page("SAVE FAILED", 3, 0);
    assert(ReticlePercent() == 130 && contents() == before);
    choose(1);
    choose(0); choose(2); choose(2); SettingsBack(); choose(4);
    page("SAVE FAILED", 3, 0);
    assert(!InteractableRagdolls() && !ForeverRagdolls() && contents() == before);
    choose(1);
    choose(1); choose(2); choose(1); choose(4);
    page("SAVE FAILED", 3, 0);
    assert(audio::preview == 4 && app::Get().audio_output == 4 && contents() == before);
    CloseHandle(reader);
    choose(0);
    page("OPTIONS", 4, 1);
    assert(audio::preview == 1 && app::Get().audio_output == 1);
    std::ofstream(file, std::ios::app) << "body_motion = false\n[future]\ncustom = 72\n";
    assert(app::Save());
    assert(contents().find("custom = 72") != std::string::npos && contents().find("body_motion") == std::string::npos);
    std::ofstream(file, std::ios::app) << "invalid = [";
    const auto damaged = contents();
    assert(!app::Save() && contents() == damaged);
    std::puts("PASS renderer fallback, display veto, atomic save failure, retry and unknown settings");
}

void controllerOptions() {
    choose(3);
    choose(1);
    page("CONTROLLER", 5, 0);
    assert(label(1) == "PROMPTS AUTO" && label(4) == "BACK");
    choose(0, 2); // Stock controller layout.
    choose(3);
    choose(1);
    choose(1);
    choose(1);
    choose(2);
    choose(3);
    assert(label(1) == "PROMPTS PLAYSTATION" && label(4) == "APPLY");
    assert(Controller() == ControllerLayout{});
    choose(4);
    app::Load();
    InitSettings();
    assert(Controller().prompts == 2 && Controller().swapAB && Controller().swapXY);
    choose(3);
    choose(2);
    choose(4);
    choose(0);
    assert(Controller() == ControllerLayout{});
    std::puts("PASS controller page, stock layout, button swaps, TOML and defaults");
}

void outfitOptions(const std::filesystem::path& file) {
    assert(call("outfit") == 0);
    for (int index : {1, 2, 3, 0}) {
        assert(call("setOutfit", index) == index);
        assert(call("setOutfit", -1) == index && call("setOutfit", 4) == index);
        for (auto opt : app::kGame.options)
            if (opt.key == std::string_view("outfit")) *opt.value = (index + 1) % 4;
        app::Load();
        InitSettings();
        assert(Outfit() == unsigned(index) && call("outfit") == index);
    }
    const auto before = readSettings(file);
    auto reader = CreateFileW(file.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    assert(reader != INVALID_HANDLE_VALUE);
    assert(call("setOutfit", 2) == 0 && Outfit() == 0 && readSettings(file) == before);
    CloseHandle(reader);
    assert(call("setOutfit", 2) == 2 && readSettings(file) != before);
    for (auto value : {"4", "4294967295", "-1"}) {
        std::ofstream(file) << "outfit = " << value << '\n';
        app::Load();
        InitSettings();
        assert(Outfit() == 0 && call("outfit") == 0);
    }
    std::filesystem::remove(file);
    std::puts("PASS all four outfits, invalid selections and TOML, locked save rollback and retry");
}

int main(int argc, char** argv) {
    padActivity();
    const auto file = app::ExeDir() / app::kGame.settings;
    if (std::filesystem::exists(file)) return 2;
    InitSettings();
    outfitOptions(file);
    call("init");
    page("OPTIONS", 4, -1);
    choose(2);
    choose(2);
    choose(0);
    choose(0);
    assert(ListeningForBinding() && label(0) == "PRESS KEY");
    keyboard = false;
    page("B TO CANCEL", 5, 0);
    assert(call("tick", 1) == 2); // Keep the original binding focused.
    keyboard = true;
    page("ESC TO CANCEL", 5, 0);
    SettingsBack();
    assert(!ListeningForBinding() && label(0) != "PRESS KEY");
    SettingsBack();
    SettingsBack();
    SettingsBack();
    page("OPTIONS", 4, 2);
    choose(4);  // Hidden fifth row must not dispatch to a stock screen.
    choose(0);
    page("GRAPHICS", 5, 0);
    assert(label(2) == "BODY PHYSICS" && label(3) == "VIEW & EFFECTS");
    choose(2);
    page("BODY PHYSICS", 5, 0);
    assert(label(2) == "INTERACTABLE RAGDOLLS OFF" && label(3) == "FOREVER RAGDOLLS OFF");
    assert(call("slider", 2) == -1 && call("slider", 3) == -1 && label(4) == "RESET PHYSICS");
    SettingsAdjust(1);
    call("slide", 1, 0);
    assert(ChestMotion() == 120 && ButtMotion() == 0);
    choose(2);
    assert(label(2) == "INTERACTABLE RAGDOLLS ON" && label(3) == "FOREVER RAGDOLLS OFF");
    call("tick", 3);
    SettingsAdjust(-1);
    assert(label(3) == "FOREVER RAGDOLLS ON" && !InteractableRagdolls() && !ForeverRagdolls());
    SettingsBack();
    page("GRAPHICS", 5, 2);
    SettingsBack();
    page("SAVE CHANGES", 3, 0);
    choose(1);
    assert(ChestMotion() == 100 && ButtMotion() == 100 && !std::filesystem::exists(file));
    assert(!InteractableRagdolls() && !ForeverRagdolls());
    controllerOptions();
    choose(0);
    choose(2);
    call("slide", 0, .72);
    call("adjust", 1, -1);
    assert(call("slider", 0) == 7 && call("slider", 1) == 4);
    choose(3);
    SettingsBack();
    choose(4);
    assert(!InteractableRagdolls() && ForeverRagdolls());
    choose(0); choose(2); choose(2); SettingsBack(); choose(4);
    page("OPTIONS", 4, 0);
    assert(InteractableRagdolls() && ForeverRagdolls());
    choose(0);
    choose(2);
    choose(4);
    assert(ChestMotion() == 100 && ButtMotion() == 100);
    assert(label(2) == "INTERACTABLE RAGDOLLS OFF" && label(3) == "FOREVER RAGDOLLS OFF");
    SettingsBack(); SettingsBack(); choose(1);
    assert(ChestMotion() == 140 && ButtMotion() == 80);
    assert(InteractableRagdolls() && ForeverRagdolls());
    choose(0);
    choose(3);
    page("VIEW & EFFECTS", 5, 0);
    assert(label(0) == "FOV SCALE 100%" && label(3) == "ASPECT 16:9");
    assert(label(1) == "RETICLE SIZE 100%" && label(4) == "SHOW FPS OFF" && ReticlePercent() == 100);
    assert(FovPercent() == 100 && AspectMode() == 0);
    call("slide", 0, 0);
    SettingsAdjust(-1);
    assert(FovPercent() == 75 && call("slider", 0) == 0);
    call("slide", 0, 1);
    SettingsAdjust(1);
    assert(FovPercent() == 150 && call("slider", 0) == 10);
    call("tick", 1);
    call("slide", 1, 0);
    SettingsAdjust(-1);
    assert(ReticlePercent() == 50 && call("slider", 1) == 0);
    SettingsAdjust(1);
    assert(ReticlePercent() == 55 && FovPercent() == 150);
    call("slide", 1, 1);
    choose(1);
    assert(ReticlePercent() == 200 && call("slider", 1) == 10);
    for (const char* aspect : {"DISPLAY", "21:9", "32:9", "16:9"}) {
        choose(3);
        assert(label(3) == std::string("ASPECT ") + aspect && AspectMode() == 0);
    }
    SettingsBack();
    SettingsBack();
    choose(1); // Discard must also reverse a live camera preview.
    assert(FovPercent() == 100 && ReticlePercent() == 100 && AspectMode() == 0);
    choose(0);
    choose(3);
    call("slide", 1, .5);
    call("adjust", 1, 1);
    assert(label(1) == "RETICLE SIZE 130%" && ReticlePercent() == 130);
    SettingsBack();
    choose(4);  // Reticle edits alone do not change display mode or need confirmation.
    page("OPTIONS", 4, 0);
    choose(0);
    choose(3);
    call("slide", 0, .6);
    call("adjust", 0, -1);
    assert(label(0) == "FOV SCALE 115%" && FovPercent() == 115);
    choose(4);
    assert(label(4) == "SHOW FPS ON" && ShowFps());
    choose(2);
    choose(3);
    choose(3);
    SettingsBack();
    page("GRAPHICS", 5, 3);
    choose(4);
    assert(AspectMode() == 2 && label(0) == "KEEP CHANGES");
    choose(0);
    assert(AspectMode() == 2 && FovPercent() == 115);

    choose(1);
    assert(label(2) == "OUTPUT AUTO");
    choose(2);
    page("SPEAKERS", 5, 0);
    assert(label(2) == "5.1 SURROUND" && label(3) == "7.1 EXPANDED");
    choose(3);
    page("AUDIO", 5, 2);
    assert(audio::preview == 4 && app::Get().audio_output == 0);
    choose(3);  // Opening the original Mix screen requires a save decision first.
    page("SAVE CHANGES", 3, 0);
    choose(1, 0);
    page("OPTIONS", 4, 1);
    assert(audio::preview == 0 && app::Get().audio_output == 0);
    choose(1);
    choose(2);
    SettingsBack();
    page("AUDIO", 5, 2);
    for (unsigned mode : {1, 2, 4, 3, 0}) {
        SettingsAdjust(1);
        assert(audio::preview == mode);
    }
    for (int row : {2, 4, 3}) {
        choose(2);
        choose(row);
        choose(4);
        const unsigned mode = row == 2 ? 2 : row == 4 ? 3 : 4;
        app::Get().audio_output = 0;
        for (auto opt : app::kGame.options) {
            if (opt.key == std::string_view("chest_motion") || opt.key == std::string_view("butt_motion") ||
                opt.key == std::string_view("fov_percent") || opt.key == std::string_view("aspect_ratio") ||
                opt.key == std::string_view("reticle_percent"))
                *opt.value = 0;
            if (opt.key == std::string_view("interactable_ragdolls") || opt.key == std::string_view("forever_ragdolls"))
                *opt.flag = false;
        }
        app::Load();
        InitSettings();
        assert(audio::preview == mode && app::Get().audio_output == mode);
        assert(!FilmGrain() && ShowFps() && ChestMotion() == 140 && ButtMotion() == 80);
        assert(InteractableRagdolls() && ForeverRagdolls());
        assert(FovPercent() == 115 && ReticlePercent() == 130 && AspectMode() == 2);
        choose(1);
        choose(2);
        page("SPEAKERS", 5, row);
        SettingsBack();
    }
    choose(4);
    choose(3);
    choose(2);
    choose(3);  // Restore only Body Physics defaults.
    choose(0);
    page("OPTIONS", 4, 0);
    assert(ChestMotion() == 100 && ButtMotion() == 100 && audio::preview == 4 && !FilmGrain() && ShowFps());
    assert(!InteractableRagdolls() && !ForeverRagdolls());
    assert(ReticlePercent() == 130);
    choose(3);
    choose(2);
    choose(0); // Graphics defaults include the reticle.
    assert(ReticlePercent() == 100 && FovPercent() == 100);
    choose(1);
    assert(ReticlePercent() == 130 && FovPercent() == 115);
    recovery(file, argc > 1 && std::string_view(argv[1]) == "--timer");
    std::filesystem::remove(file);
    for (auto opt : app::kGame.options) {
        if (opt.key != std::string_view("reticle_percent")) continue;
        for (auto [input, expected] : {std::pair{0u, 50u}, {127u, 125u}, {128u, 130u}, {~0u, 200u}}) {
            *opt.value = input;
            InitSettings();
            assert(ReticlePercent() == expected);
        }
    }
    std::puts("PASS reticle range, drag, step, load rounding, defaults, save rollback and reload");
    std::puts("PASS native menu callbacks, row counts, slider preview, Apply/Discard, speaker IDs and TOML reload");
}
