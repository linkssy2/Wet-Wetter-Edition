#include "common/prompts.h"
#include "common/pc.h"
#include "common/pad_activity.h"
#include "core/input.h"
#include "gpu/texturedumper.h"
#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <mutex>
#include <string_view>

namespace wet::prompts {
namespace {
using namespace gpu::texturedumper;
constexpr unsigned LT = 0x10000, RT = 0x20000;
constexpr unsigned Forward = 0x40000, Left = 0x80000, Backward = 0x100000, Right = 0x200000;
constexpr unsigned Enter = 13, Escape = 27, Space = 32;
constexpr unsigned WheelUp = 256, WheelDown = 257, Vertical = 258, Horizontal = 259, Look = 260;
constexpr unsigned Directions = 261, Move = 262;
using Keys = std::array<unsigned, 22>;
constexpr Keys menu = {
    38, 40, 37, 39, Enter, 9, 16, 17, 'Q', 'E', 0, 0, Enter, Escape, 'R', 'F', 2, 1,
    'W', 'A', 'S', 'D'
};
Keys playing = {38, 40, 37, 39, Escape, 9, 16, 17, 'Q', 'E', 0, 0, Space, 'C', 'R', 'F', 2, 1,
                'W', 'A', 'S', 'D'};
std::mutex guard;
Context current = Context::Menu;

// The renderer latches one variant per frame. Keep it together with the
// corresponding bindings even if a key changes during a texture upload.
thread_local Keys layout;
thread_local Context context;
thread_local pc::ControllerLayout controller;
thread_local input::PadType style;
thread_local uint32_t generation;
uint32_t Variant() {
    std::lock_guard lock(guard);
    const auto pad = pc::Controller();
    const auto next = pc::KeyboardMouse() ? input::PadType::Disconnected : pc::ControllerStyle(pad);
    if (next == input::PadType::Xbox && !pad.swapAB && !pad.swapXY) return 0;
    if (!generation || playing != layout || current != context || style != next || controller != pad) {
        layout = playing;
        context = current;
        style = next;
        controller = pad;
        if (++generation == 0) generation = 1;
    }
    return generation;
}

// global.lu's "buttons" movie exports separate DXT5 images. Match the
// texture's content hash, never the allocation address. Columns are the
// numbered HUD sprite, then the _b / _bk / _dg / _g menu variants and
// the full-colour face button. 0 marks a variant the game doesn't have.
constexpr uint32_t paper = 0xE6CEB5, sage = 0x596D63;
constexpr uint32_t colors[] = {paper, 0xAFA694, 0, 0x313839, sage, paper};
struct Glyph {
    unsigned action;
    uint64_t keys[std::size(colors)];
};
constexpr Glyph glyphs[] = {
    {input::kA, {0x9BBAF2CDD75911D7, 0xCEC1C4853EEE2F62, 0x491123BF07820006, 0x53F4CE9BFCE92D1A, 0xE08FD10F1298160B, 0x9E59A65B3CAC1920}},
    {input::kB, {0x799B40D8119A44BE, 0x6A2B048134FF5A03, 0xFFB5EB777AEAB946, 0x6C84F9AA7D3E419A, 0x95B2B377CFD8CF58, 0xCAF90C80BEA05AE4}},
    {input::kX, {0x6BA62A7B3E6C36F2, 0x5A874AD5DF2BB0E4, 0xFEFD2717B5CB34AD, 0x01155F83CA16DEA7, 0xD6E34FEC506C8062, 0x002F6D80A64BF618}},
    {input::kY, {0xBE6839FD506727E8, 0xDB152DB70FF3EA36, 0x116A8F93A29B374B, 0x4C45DADE3D0C7456, 0x8B783A96381E379F, 0x5FAF6B8DC63067FC}},
    {input::kStart, {0x9D61A4226F7DC024, 0xFB989265B52722D0, 0xC6580E3516C91C20, 0x24760904E1BBAF69, 0x9B1F853FA28DA6EB}},
    {input::kBack, {0x75989839175EE207, 0x129B1523E8A2D836, 0x962D6C1DFEA82D50, 0x9B2C96BEF8008484, 0xF1FF33EAC6961625}},
    {input::kLeftShoulder, {0x9D0D0309AAC2D3FF, 0x74B4B18B81F232D1, 0xF43A5349B38CC322, 0x4B76BDD091CD8DE6, 0x644BA0C3291DB4CE}},
    {input::kRightShoulder, {0x7C62AFB6C39EF643, 0x9D5DF38F0E813EEB, 0x01E9B025978EFB08, 0xC848E345168EC5F2, 0xDF227B7469F827E7}},
    {LT, {0x54B1D1570C439749, 0xD0FB1753469BBBFC, 0xF7B4554628673BAF, 0x5818A765D8F8898C, 0x071E4849DB857AAA}},
    {RT, {0xFF1D975A462A5415, 0xA4CD924415C94FE8, 0xD31DB5E72ED8060F, 0xEE2236CF0B48B23C, 0x65A5624887ECB93E}},
    {input::kLeftThumb, {0x06C0D5A1E4BD43C4, 0x4FB836BB39F49238, 0xA3BF08A3B87E4DA5, 0x47046F4AB478B757, 0xCB78A3A2C8B3B05F}},
    {input::kRightThumb, {0x6AA7155EE10654B4, 0x3CCE25E24D401310, 0xE7C06615F2325CFD, 0x10E2CA5268422242, 0xE6046C4466D12208}},
    {input::kDpadUp, {0x517A7D003E4845C5, 0x6C49F1A684FEF297, 0xA02277FBFCC3DBA6, 0xC038912ABCD33767, 0xBF4B2125545D506A}},
    {input::kDpadDown, {0x2EB48567F28DFF20, 0x677F64275BF81799, 0x9AF7458A9EAB32A8, 0x7C2467D2A49E858A, 0xD53AF86D47B8D63D}},
    {input::kDpadLeft, {0xCC79C6BBF7B3D1FA, 0xCE7ADDCFB2BE2827, 0x2EB6C8C66A0D0B08, 0x190060C7E4663E0B, 0xF2C4C0F21F035895}},
    {input::kDpadRight, {0xEE60A80546B8C9FB, 0x416C377927618627, 0xDB71967960A4AEB9, 0xD3719751858E2EBD, 0x495B896CB24A391D}},
    {Directions, {0, 0x7D530DA83C7D981B, 0xB3EE267EB47C0011, 0x19C1541118226E21, 0x67561709035DEB42}},
    {Vertical, {0, 0x208D17579E8CB72A, 0x9E462E40C033B3E5, 0x3A5A2F70D3D692DB, 0x5D5903795BC0ADD3}},
    {Horizontal, {0, 0xE9BEE477736D3761, 0xE2FB931F430129C2, 0xC141DE22054F2192, 0xF7B3A5F8D98A7420}},
    {Move, {0, 0x9C9C8BB672D8C815, 0x08CA56ABB1DB75AC, 0xB00A04E9A2205990, 0x6DC0BAA3801F8150}},
    {Look, {0, 0xF51F521B1F06ADDE, 0x91BD58CF8DA3CD57, 0x3912CD34B4815DDC, 0x931D5EA3B26C5C90}},
    {input::kA, {0x998B68CA97A99436, 0x7BA113228BA346BD}},  // SelectCardButton, button_A_s
};

bool Box(float x, float y, float w, float h, float r) {
    float a = std::max(std::abs(x) - w + r, 0.f);
    float b = std::max(std::abs(y) - h + r, 0.f);
    return a*a + b*b <= r*r;
}

// Five-bit rows from the shared Bodycount key legends.
bool Label(std::string_view text, float x, float y) {
    constexpr std::string_view chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ;=,-./\x60[\\]'<>*+";
    static constexpr uint8_t font[][7] = {
        {14,17,19,21,25,17,14}, {4,12,4,4,4,4,14}, {14,17,1,2,4,8,31}, {30,1,1,14,1,1,30},
        {2,6,10,18,31,2,2}, {31,16,16,30,1,1,30}, {14,16,16,30,17,17,14}, {31,1,2,4,8,8,8},
        {14,17,17,14,17,17,14}, {14,17,17,15,1,1,14},
        {14,17,17,31,17,17,17}, {30,17,17,30,17,17,30}, {15,16,16,16,16,16,15},
        {30,17,17,17,17,17,30}, {31,16,16,30,16,16,31}, {31,16,16,30,16,16,16},
        {15,16,16,23,17,17,15}, {17,17,17,31,17,17,17}, {14,4,4,4,4,4,14},
        {7,2,2,2,2,18,12}, {17,18,20,24,20,18,17}, {16,16,16,16,16,16,31},
        {17,27,21,21,17,17,17}, {17,25,25,21,19,19,17}, {14,17,17,17,17,17,14},
        {30,17,17,30,16,16,16}, {14,17,17,17,21,18,13}, {30,17,17,30,20,18,17},
        {15,16,16,14,1,1,30}, {31,4,4,4,4,4,4}, {17,17,17,17,17,17,14},
        {17,17,17,17,17,10,4}, {17,17,17,21,21,21,10}, {17,17,10,4,10,17,17},
        {17,17,10,4,4,4,4}, {31,1,2,4,8,16,31},
        {0,6,6,0,6,6,4}, {0,0,31,0,31,0,0}, {0,0,0,0,0,6,4}, {0,0,0,31,0,0,0},
        {0,0,0,0,0,6,6}, {1,1,2,4,8,16,16}, {8,4,2,0,0,0,0}, {14,8,8,8,8,8,14},
        {16,16,8,4,2,1,1}, {14,2,2,2,2,2,14}, {6,6,4,0,0,0,0},
        {0,2,4,8,4,2,0}, {0,8,4,2,1,2,0}, {0,21,14,31,14,21,0}, {0,4,4,31,4,4,0}
    };
    static_assert(std::size(font) == chars.size());
    const float width = float(text.size() * 6 - 1);
    const float col = x / std::min(3.6f, 31.f / width) + width / 2;
    if (col < 0 || col >= width || std::abs(y) >= 10.5f) return false;
    const auto glyph = chars.find(text[int(col) / 6]);
    return glyph != chars.npos && (font[glyph][int((y + 10.5f) / 3)] & (16 >> (int(col) % 6)));
}

bool Arrow(float x, float y) {
    return (std::abs(x) < 3 && y >= -8 && y <= 11) ||
           (std::abs(x) < 11 && std::abs(y + 9 - std::abs(x)) < 3.5f);
}

bool Legend(unsigned key, float x, float y) {
    const float u = std::abs(x), v = std::abs(y);
    switch (key) {
        case 8: return v < 10 && x > v - 15 && x < 14 &&
            (x < v - 10 || x > 10 || v > 6 || (v < 5 && std::abs(std::abs(x - 3) - v) < 2));
        case 9: return (x > 11 && x < 15 && v < 11) || (x > -15 && x < 5 && v < 2.5f) ||
            (x > -2 && x < 9 && std::abs(x + v - 9) < 3);
        case Enter: return (x > 8 && x < 14 && y > -10 && y < 5) ||
            (x > -10 && x < 14 && std::abs(y - 2) <= 3) ||
            (x < -4 && std::abs(std::abs(y - 2) - x - 13) < 3.5f && x > -15);
        case 16: case 160: case 161: return (u < 6 && y > 0 && y < 11) || (y < 2 && u < y + 14);
        case 17: case 162: case 163: return Label("CTRL", x, y);
        case 18: case 164: case 165: return Label("ALT", x, y);
        case 20: return (u < 6 && y >= 0 && y < 5) || (y < 0 && u < y + 13) ||
                        (u < 7 && y > 8 && y < 12);
        case Escape: return Label("ESC", x, y);
        case Space: return u < 14 && y > -6 && y < 5 && (y >= 0 || u > 9);
        case 33: case 34: {
            float h = key == 33 ? y : -y;
            return (u < 11 && h > -13 && h < -9) || Arrow(x, (h - 3) * 1.3f);
        }
        case 35: case 36: {
            float h = key == 36 ? x : -x;
            return (v < 11 && h > -14 && h < -10) || Arrow(y, (h - 3) * 1.3f);
        }
        case 37: return Arrow(y, x);
        case 38: return Arrow(x, y);
        case 39: return Arrow(y, -x);
        case 40: return Arrow(x, -y);
        case 45: return Label("INS", x, y);
        case 46: return Label("DEL", x, y);
    }
    if (key >= 96 && key <= 111) {
        constexpr std::string_view pad = "0123456789*+,-./";
        if (x < -5) return x > -16 && v < 9 && (x < -12 || x > -9) && (v < 2 || v > 5);
        return Label(pad.substr(key - 96, 1), (x - 6) * 1.1f, y);
    }
    if (key >= 112 && key <= 123) {
        constexpr std::string_view fn[] = {"F1","F2","F3","F4","F5","F6","F7","F8","F9","F10","F11","F12"};
        return Label(fn[key - 112], x, y);
    }
    if (key >= 186 && key <= 192) return Label(std::string_view(";=,-./\x60").substr(key - 186, 1), x, y);
    if (key >= 219 && key <= 222) return Label(std::string_view("[\\]'").substr(key - 219, 1), x, y);
    if (key == 226) return Label("<>", x, y);
    char letter = char(key);
    return Label({&letter, 1}, x, y);
}

// WET's Flash shader can discard all three colour channels and tint only the
// alpha silhouette. Cut the legend and bevel out of the paper itself.
bool Ink(unsigned key, float x, float y) {
    if (key == Directions || key == Move) {
        const auto& keys = context == Context::Gameplay ? layout : menu;
        int col = y < 0 ? 0 : x < -8 ? -1 : x > 8 ? 1 : 0;
        unsigned index = y < 0 ? 0 : 2 + col;
        constexpr unsigned arrows[] = {38, 37, 40, 39};
        unsigned k = key == Move ? keys[18 + index] : arrows[index];
        float u = x - 16*col, v = y < 0 ? y+10 : y-10;
        if (k < 7 || k >= WheelUp) return Ink(k, u*3.f, v*2.5f);
        return Box(u, v, 7, 9, 2) && !Legend(k, u*2.1f, v*1.65f);
    }
    if (key == Horizontal) return Ink(Vertical, y, x);
    if (key == Vertical) {
        float h = (y < 0 ? y + 12 : y - 12);
        return Box(x, h, 14, 10.5f, 3) && !Arrow(x * 1.5f, h * (y < 0 ? 1.55f : -1.55f));
    }
    if (key == 1 || key == 2 || (key >= 4 && key <= 6) || key == WheelUp || key == WheelDown || key == Look) {
        if (key == 5 || key == 6) {
            x -= 3;
            if (Box(x + 20, y - 1, 2.5f, 10, 2))
                return (y > 1) == (key == 5) && std::abs(y - 1) > 1;
        }
        if (!Box(x, y, 16, 23, 14)) return false;
        if (!Box(x, y, 13, 20, 11)) return true;
        if (std::abs(y) < 1.5f) return true;
        if (key == WheelUp || key == WheelDown) {
            if (y > 0) return Arrow(x * 1.5f, (y - 10) * (key == WheelUp ? 1.6f : -1.6f));
        }
        if (key == 4 || key == WheelUp || key == WheelDown) return Box(x, y + 10, 3.5f, 6.5f, 2);
        if (key == Look && y > 0) {
            float u = std::abs(x), v = std::abs(y - 10);
            return (u < 10 && v < 1.5f) || (u > 4 && u < 10 && std::abs(u + v - 9) < 2);
        }
        if (std::abs(x) < 1.5f && y < -1) return true;
        return y < -3.5f && Box(x, y, 11, 18, 9) && (key == 1 ? x < -3.5f : key == 2 && x > 3.5f);
    }
    float h = key == Space ? 15.f : 21.f;
    if (!Box(x, y, 23, h, 5)) return false;
    if (!Box(x, y + 1, 20.5f, h - 3.5f, 4)) return true;
    return Box(x, y + 2, 18.5f, h - 6.5f, 2.5f) && !Legend(key, x, y + 2);
}

bool Covers(const xenos::TextureFetch& t, DXGI_FORMAT format) {
    return format == DXGI_FORMAT_BC3_UNORM && ((t.width == t.height && (t.width == 32 || t.width == 64)) ||
        (t.width == 512 && (t.height == 256 || t.height == 64)));
}

// SDL reports physical positions. Preserve the game's tint and key off the
// silhouette, as in the keyboard legends above.
bool PadInk(unsigned action, float x, float y) {
    const bool ps = style == input::PadType::PlayStation;
    const bool sw = style == input::PadType::Switch;
    if (action >= input::kA && action <= input::kY) {
        const float r2 = x*x + y*y;
        if (r2 > 23*23) return false;
        if (ps) {
            const float u = std::abs(x), v = std::abs(y);
            switch (action) {
                case input::kA: return std::max(u, v) > 11 || std::abs(u-v) > 3;
                case input::kB: return r2 > 14*14 || r2 < 10*10;
                case input::kX: return std::max(u, v) > 13 || std::max(u, v) < 9;
                case input::kY: return y > 11 || u*1.7f > y+16 || (y < 7 && u*1.7f < y+8);
            }
        }
        const auto letters = sw ? "BAYX" : "ABXY";
        return !Label({letters + (std::countr_zero(action) - 12), 1}, x, y);
    }
    std::string_view label;
    switch (action) {
        case input::kLeftShoulder: label = ps ? "L1" : "L"; break;
        case input::kRightShoulder: label = ps ? "R1" : "R"; break;
        case LT: label = ps ? "L2" : sw ? "ZL" : "LT"; break;
        case RT: label = ps ? "R2" : sw ? "ZR" : "RT"; break;
        case input::kStart: label = ps ? "OPT" : sw ? "+" : "START"; break;
        case input::kBack: label = ps ? "SHARE" : sw ? "-" : "BACK"; break;
        case input::kLeftThumb: label = "L3"; break;
        case input::kRightThumb: label = "R3"; break;
        case Move: label = "L"; break;
        case Look: label = "R"; break;
        default: return false;
    }
    return Box(x, y, 23, 17, 9) && !Label(label, x, y);
}

// The Controls movie draws the illustration in two tiles. Its second UV
// origin is (41, 256). Keep the game's translated labels and the outer
// ends of their leaders fixed. The diagram always shows gameplay bindings.
void Controls(bool bottom, Image& out) {
    out = {DXGI_FORMAT_R8G8B8A8_UNORM, 1024, bottom ? 128u : 512u, std::vector<Level>(1)};
    auto& top = out.levels.front();
    top.pitch = out.width * 4;
    top.px.resize(top.pitch * out.height);
    constexpr uint32_t ink = 0x271F1D;
    auto plot = [&](int x, int y, uint32_t rgb) {
        if (bottom) { x -= 82; y -= 512; }
        if (unsigned(x) >= out.width || unsigned(y) >= out.height) return;
        unsigned i = y * out.width + x;
        const auto tone = 255 - ((i * 2654435761u) >> 27);
        for (unsigned c = 0; c < 3; ++c)
            top.px[i*4+c] = uint8_t(((rgb >> (16 - 8*c)) & 255) * tone / 255);
        top.px[i*4+3] = 255;
    };
    struct Line { int x, y, endX, endY; };
    static constexpr Line lines[] = {
        {110,35,134,35}, {134,35,152,61}, {225,29,225,60}, {301,29,301,60},
        {414,35,390,35}, {390,35,375,58}, {39,168,107,168}, {22,217,200,217},
        {475,114,361,114}, {361,114,327,133}, {480,168,454,168}, {454,168,432,148},
        {432,148,397,148}, {499,218,475,218}, {475,218,446,185}, {446,185,353,185},
        {504,274,449,274}, {449,274,403,228}, {314,298,314,219}
    };
    for (int shadow : {1, 0}) for (auto [x, y, ex, ey] : lines) {
        int steps = 2 * std::max(std::abs(ex-x), std::abs(ey-y));
        for (int i = 0; i <= steps; ++i) {
            int u = 2*x + 2*(ex-x)*i/steps, v = 2*y + 2*(ey-y)*i/steps;
            for (int dx = -6; dx <= 6; ++dx) for (int dy = -6; dy <= 6; ++dy)
                if (dx*dx + dy*dy <= 36) plot(u+dx, v+dy+4*shadow, shadow ? ink : sage);
        }
    }

    struct Cap { int x, y, size; unsigned action; };
    static constexpr Cap caps[] = {
        {152,77,50,LT}, {225,77,50,input::kBack}, {301,77,50,input::kStart}, {375,77,50,RT},
        {140,125,40,Forward}, {98,167,40,Left}, {140,167,40,Backward}, {182,167,40,Right},
        {228,173,40,input::kDpadUp}, {186,216,40,input::kDpadLeft},
        {228,216,40,input::kDpadDown}, {270,216,40,input::kDpadRight}, {314,216,44,Look},
        {327,133,48,input::kX}, {397,148,48,input::kY}, {353,185,48,input::kB}, {403,228,48,input::kA}
    };
    for (auto [x, y, size, action] : caps) {
        unsigned key = action == Look ? Look : layout[std::countr_zero(action)];
        const bool pad = style != input::PadType::Disconnected;
        if (pad && action >= Forward) {
            if (action != Backward) continue;
            action = Move;
            x = 107;
        }
        const bool usePad = pad && action > input::kDpadRight;
        const unsigned button = controller.Remap(action);
        for (int i = -size; i <= size; ++i) for (int j = -size; j <= size; ++j) {
            float u = i * 26.f / size, v = j * 26.f / size;
            if (Box(u, v, 26, 26, 6))
                plot(2*x+i, 2*y+j, (usePad ? PadInk(button, u, v) : key && Ink(key, u, v)) ? paper : ink);
        }
    }
}

bool Generate(uint32_t variant, uint64_t hash, const Level& original, Image& out) {
    if (!variant || variant != generation) return false;
    if (hash == 0xE87BFC01CAAC0B75 || hash == 0xBAF6CADF5A9C5CFC) {
        Controls(hash == 0xBAF6CADF5A9C5CFC, out);
        return true;
    }
    if (!hash || (original.pitch != 128 && original.pitch != 256)) return false;
    const auto& keys = context == Context::Gameplay ? layout : menu;
    const bool pad = style != input::PadType::Disconnected;
    unsigned key = 0, rgb = 0;
    for (const auto& glyph : glyphs) {
        auto it = std::find(std::begin(glyph.keys), std::end(glyph.keys), hash);
        if (it == std::end(glyph.keys)) continue;
        rgb = colors[it - glyph.keys];
        if (pad) {
            key = context == Context::Menu ? glyph.action : controller.Remap(glyph.action);
            // Keep the original stick, directional and unaffected Xbox glyphs.
            if (style == input::PadType::Xbox && key == glyph.action) return false;
            if (key <= input::kDpadRight || !std::has_single_bit(key)) return false;
            if (style == input::PadType::Switch && (key == input::kLeftThumb || key == input::kRightThumb))
                return false;
        } else if (context == Context::Cinematic && glyph.action == input::kB) key = 2; // Right mouse button.
        else if (context == Context::Cinematic && glyph.action == input::kStart) key = Escape;
        else key = std::has_single_bit(glyph.action) ? keys[std::countr_zero(glyph.action)] : glyph.action;
        break;
    }
    if (!key) return false;
    constexpr unsigned side = 64;
    out = {DXGI_FORMAT_R8G8B8A8_UNORM, side, side, std::vector<Level>(1)};
    auto& top = out.levels.front();
    top.pitch = side * 4;
    top.px.resize(side * top.pitch);
    for (unsigned i = 0; i < side * side; ++i) {
        unsigned samples = 0;
        for (unsigned s = 0; s < 4; ++s) {
            float x = (i % side + .25f + .5f * (s & 1)) * .75f - 24;
            float y = (i / side + .25f + .5f * (s >> 1)) * .75f - 24;
            samples += pad ? PadInk(key, x, y) : Ink(key, x, y);
        }
        // Slightly weather the print without thinning its edges.
        const auto tone = 255 - ((i * 2654435761u) >> 28);
        for (unsigned c = 0; c < 3; ++c)
            top.px[i*4+c] = uint8_t(((rgb >> (16 - 8*c)) & 255) * tone / 255);
        top.px[i*4+3] = uint8_t(samples * tone / 4);
    }
    return true;
}
}  // namespace

void Install() {
    gpu::texturedumper::SetRuntimePack({Variant, Covers, Generate});
}
void SetContext(Context value) {
    std::lock_guard lock(guard);
    current = value;
}
void SetBinding(unsigned button, unsigned vk) {
    if (!std::has_single_bit(button) || button > Right || vk > WheelDown) return;
    std::lock_guard lock(guard);
    playing[std::countr_zero(button)] = vk;
}
}  // namespace wet::prompts
