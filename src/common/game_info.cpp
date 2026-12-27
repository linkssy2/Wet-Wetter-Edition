#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#else
#include "app/host_window.h"
#endif
#include <algorithm>
#include <atomic>
#include <bit>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <imgui.h>
#include "app/app.h"
#include "audio/xaudio2.h"
#include "core/input.h"
#include "core/log.h"
#include "gpu/compiler.h"
#include "live/guide.h"
#include "kernel/kernel.h"
#include "pc.h"
#include "settings.h"
#include "outfits.h"
#include "prompts.h"
#include "scene_position.h"
#include "scene_samples.h"
#include "view.h"
#include "msaa_recipes.h"

extern const char kImageSha1[];
namespace wet {
int PrepareGameShaders(const std::filesystem::path& assets);
void WarmGameShaders(const std::filesystem::path& assets);
void InstallVertexEdits();
void PrepareIntroShaders(PPCContext&);
}

namespace {
#ifdef WET_REPLAY
using Clock = std::chrono::steady_clock;
struct Press { unsigned start, length, buttons; };
std::vector<Press> replay;
std::atomic<unsigned> windowPad;
Clock::time_point started;
#endif

// Use one root for the disc, menu overlays and shaders. Only fall back to
// older installs and development trees when the installed folder is absent.
std::filesystem::path InstalledAssets(const std::filesystem::path& folder) {
    if (folder.empty()) return {};
    const auto installed = folder / "installed";
    std::error_code ec;
    const auto status = std::filesystem::symlink_status(installed, ec);
    if (status.type() == std::filesystem::file_type::not_found) return folder;
    if (ec || !std::filesystem::is_directory(status)) {
        LOGE("WET: cannot use assets/installed. Check the installation folder.");
        return {};
    }
    return installed;
}

bool FindGame(const std::filesystem::path& folder, app::GameFiles& game) {
    const auto assets = InstalledAssets(folder);
    std::ifstream stream;
    if (!assets.empty()) {
        game.dir = assets / "disc";
        stream.open(game.dir / "default.xex", std::ios::binary | std::ios::ate);
    }
    if (stream.is_open() && stream.tellg() == 22364160) {
        game.xex.resize(22364160);
        if (stream.seekg(0).read(reinterpret_cast<char*>(game.xex.data()), game.xex.size()) &&
            app::Sha1(game.xex) == kImageSha1) {
#ifdef WET_REPLAY
            if (std::filesystem::is_regular_file("route/global.lu"))
                kernel::MountDiscOverlay("lu0", std::filesystem::absolute("route").string());
#endif
            kernel::MountDiscOverlay("lu0", (assets / "pc/lu0").string());
            wet::outfits::Prepare(game.dir);
#ifdef _WIN32
            wet::WarmGameShaders(assets);
#else
            if (gpu::g_shader_hooks) wet::WarmGameShaders(assets); // Skip a module-only --check.
#endif
            LOGR("WET: %s, default.xex SHA1 %s", game.dir.string().c_str(), kImageSha1);
            return true;
        }
    }
#ifdef _WIN32
    MessageBoxW(nullptr, app::kGame.missing, L"WET", MB_ICONERROR);
#else
    LOGE("Missing or unsupported WET disc. Use WET Launcher to verify the installation.");
#endif
    return false;
}

int PrepareShaders(const std::filesystem::path& folder) {
    const auto assets = InstalledAssets(folder);
    if (assets.empty()) return 1;
    wet::InstallScenePosition();
    std::error_code ec;
    if (std::filesystem::exists(assets / "pc/shader-inputs.dat", ec)) return wet::PrepareGameShaders(assets);
    if (ec) return 1;
#ifdef _WIN32
    auto starter = assets / "pc/starter";
    bool seeded = std::filesystem::exists(starter, ec);
    if (ec) return 1;
    if (seeded) {
        gpu::SetD3D12Preload(starter, 0x1320776296e3f423ULL, 0x88fadfd382e76279ULL);
        if (!gpu::PrepareShaderCaches() || gpu::PreloadD3D12().empty()) return 1;
    }
    if (!gpu::PrepareD3D12PassShaders() || !gpu::PrepareD3D11PassShaders() ||
        !gpu::PrepareVulkanPassShaders() || !gpu::PrepareShaderCaches()) return 1;
    if (!seeded) LOGR("WET: no local starter files, game shaders will compile on demand");
    return seeded && !gpu::PrepareD3D12Pipelines() ? 2 : 0;
#else
    LOGE("WET: missing pc/shader-inputs.dat. Run setup to extract the shader inputs.");
    return 1;
#endif
}

void ConfigureIntro() {
    const char* skip = std::getenv("WET_SKIP_INTRO");
    if (!skip || std::strcmp(skip, "1") != 0) return;

    // Both remaining movies carry legal notices. Keep their order and let WET
    // advance to the title screen itself, without synthesizing controller input.
    constexpr uint32_t address = 0x835E03A9;
    constexpr char original[] =
        "intro-binks-list = Bethesda_Logo.bik,A2M_Logo.bik,bethsofta2m_legaltext.bik,VariousLogos.bik;\r\n";
    constexpr char reduced[] = "intro-binks-list = bethsofta2m_legaltext.bik,VariousLogos.bik;";
    constexpr size_t lineLength = sizeof(original) - 3;  // preserve CRLF
    constexpr size_t newLength = sizeof(reduced) - 1;
    static_assert(newLength <= lineLength);
    const auto& image = kernel::LoadedImage();
    if (image.base != 0x82000000 || image.memory.size() < address - image.base + sizeof(original) - 1 ||
        std::memcmp(kernel::HostPtr(address), original, sizeof(original) - 1) != 0) {
        LOGE("WET: unrecognized startup playlist, keeping the original intro");
        return;
    }
    auto* line = static_cast<char*>(kernel::HostPtr(address));
    std::memcpy(line, reduced, newLength);
    std::memset(line + newLength, ' ', lineLength - newLength);
    LOGR("WET: skipping Bethesda and A2M logos, preserving both notice screens");
}

void Init() {
    gpu::g_device_shaders = wet::PrepareIntroShaders;
    wet::view::Install();
    wet::InstallScenePosition();
    wet::InstallVertexEdits();
    wet::prompts::Install();
    wet::pc::InitSettings();
#ifdef WET_REPLAY
    audio::SetMasterVolume(0);
    const char* p = std::getenv("WET_PAD");
    while (p && *p) {
        Press press{};
        int n = 0;
        if (std::sscanf(p, "%9u:%9u:%6x%n", &press.start, &press.length, &press.buttons, &n) != 3 ||
            !n || (p[n] && p[n] != ',')) {
            LOGE("Invalid test pad sequence");
            replay.clear();
            break;
        }
        replay.push_back(press);
        p += n;
        if (*p) ++p;
    }
    LOGR("Isolated test: muted, %zu controller events", replay.size());
#endif
}

void Pad(int port, input::Pad& pad) {
    using namespace input;
#ifdef WET_REPLAY
    {
        pad = {.connected = port == 0};
        if (port == 0) {
            const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - started).count();
            unsigned mask = windowPad.load();
            for (auto press : replay)
                if (ms >= press.start && ms < press.start + press.length) mask |= press.buttons;
            pad.buttons = uint16_t(mask);
            if (mask & 0x10000) pad.ly = 32767;
            if (mask & 0x20000) pad.rx = 24576;
            if (mask & 0x40000) pad.right_trigger = 255;
            if (mask & 0x80000) pad.left_trigger = 255;
            if (mask & 0x100000) pad.ry = -18000;
            if (mask & 0x200000) pad.ry = 18000;
            if (mask & 0x400000) pad.ly = -32767;
            if (mask & 0x800000) pad.lx = 32767;
            if (mask & 0x1000000) pad.lx = -32767;
            if (mask & 0x2000000) pad.rx = 18000;
            if (mask & 0x4000000) pad.lx = 6500;
            static std::atomic<unsigned> last = 0;
            if (last.exchange(mask) != mask) LOGR("WET test: %lld ms pad %04X", ms, mask);
        }
    }
#endif
    wet::pc::Input(port, pad);
    wet::live::Pad(port, pad);
}

const uint8_t* WetPixelConstants(uint64_t shader, const uint8_t* ps) {
    if (shader != 0x17A57C3AC2412238ull || wet::pc::FilmGrain()) return ps;
    auto read = [ps](unsigned reg, unsigned component = 0) {
        uint32_t bits;
        std::memcpy(&bits, ps + reg * 16 + component * 4, sizeof(bits));
        return std::bit_cast<float>(__builtin_bswap32(bits));
    };
    thread_local uint8_t adjusted[256 * 16];
    std::memcpy(adjusted, ps, sizeof(adjusted));
    auto write = [](unsigned reg, float value, unsigned component = 0) {
        auto bits = __builtin_bswap32(std::bit_cast<uint32_t>(value));
        std::memcpy(adjusted + reg * 16 + component * 4, &bits, sizeof(bits));
    };
    write(18, 0);  // fine grain
    // Only the normal gameplay preset. Menus and near-death cues use separate film settings.
    if (read(14) == -0.5f && read(15) == 80.f && read(16) < 0.2f) {
        // With c13 neutral the scene lookup is uv - c12.xy * (0.6, 1).
        // Stabilize the random weave and tint, sampling the centers of the resolved texels.
        write(12, -0.5f / (0.6f * 1280.f));
        write(12, -0.5f / 720.f, 1);
        std::memset(adjusted + 13 * 16, 0, 3 * sizeof(float));
        write(14, 0);  // animated dust and scratches
        write(15, 0);  // freeze the projector phase at the shader's 0.65 floor
        write(16, 0.04f);  // steady 0.986 gain, matching the average flicker and grain
    }
    return adjusted;
}

void Ui() {
    wet::live::Draw();
    if (wet::live::IsOpen()) wet::pc::Reset();
    wet::pc::Frame();
}
}

const app::GameInfo app::kGame = {
    .title = L"WET", .short_title = L"WET", .name = L"WET", .log = "wet",
    .settings = "settings.toml", .splash = L"splash",
    .missing = L"Missing or unsupported WET disc. Use Game files in WET Launcher to verify the installation.",
    .images = {{"default.xex", "WET"}},
    .options = wet::pc::Options(),
    .load = wet::pc::LoadSettings,
    .save = wet::pc::SaveSettings,
    .init = Init,
    .loaded = ConfigureIntro,
    .window = [](void* hwnd) {
#ifdef WET_REPLAY
        started = Clock::now();
#endif
        ImGui::GetIO().ConfigFlags |= ImGuiConfigFlags_NoMouseCursorChange;
        wet::pc::Window(hwnd);
        wet::live::Window(hwnd);
    },
#ifdef WET_REPLAY
    .message = [](void* hwnd, uint32_t msg, uintptr_t wp, intptr_t lp, intptr_t* result) {
        if (msg == WM_APP + 43) { windowPad = unsigned(wp); return true; }
        return wet::pc::Message(hwnd, msg, wp, lp, result);
    },
#else
    .message = wet::pc::Message,
#endif
    .ui = Ui,
    .pad = Pad,
    .compiler_colours = {0xFF15100E, 0xFFFFEECD, 0xFFB3A288, 0xFF3C2A21, 0xFFC9201A, 0xFFFFFFFF},
    .shutdown = [] { wet::pc::Shutdown(); wet::live::Shutdown(); },
    .filter = wet::live::Message,
    .languages = {app::kEnglish, app::kFrench, app::kGerman, app::kSpanish, app::kItalian},
    .find_game = ::FindGame,
    .prepare_shaders = ::PrepareShaders,
    .multisample = wet::SceneSamples,
    .multisample_pipeline = [](uint64_t key) {
        using wet::warmup::kScenePipelines;
        return std::binary_search(std::begin(kScenePipelines), std::end(kScenePipelines), key);
    },
    .present_aspect = wet::view::PresentAspect,
    .pixel_constants = WetPixelConstants,
    .loading_scene = [] { return wet::pc::State() == 0x5550; },
};
