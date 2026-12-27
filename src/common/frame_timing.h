#pragma once
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <string>

namespace wet::pc {

// The renderer samples every presentation. Scaleform reads the latest complete
// snapshot on its own timeline, so a slow movie tick cannot lose a short spike.
class FrameTiming {
public:
    using Clock = std::chrono::steady_clock;

    bool Recording() const { return recording; }

    void Sample(Clock::time_point now, bool active) {
        using namespace std::chrono;
        if (!active || !recording || now < last || now - last > seconds(1)) {
            recording = active;
            first = last = published = now;
            intervals = next = used = 0;
            text.clear();
            packet.clear();
            return;
        }
        const float ms = duration<float, std::milli>(now - last).count();
        last = now;
        samples[next] = ms;
        next = (next + 1) % samples.size();
        if (used < samples.size()) ++used;
        ++intervals;
        if (now - first >= milliseconds(500)) {
            const double rate = intervals / duration<double>(now - first).count();
            char label[48];
            std::snprintf(label, sizeof(label), "%.1f FPS   %.1f MS", rate, 1000.0 / rate);
            text = label;
            first = now;
            intervals = 0;
        }
        if (text.empty() || now - published < milliseconds(80)) return;
        published = now;
        // wet_hud.py decodes one printable byte per point, newest first.
        // Only the plotted height clips at 50 ms. The rate uses full intervals.
        packet = text;
        packet += '|';
        for (size_t i = 0; i < used; ++i) {
            const float value = samples[(next + samples.size() - 1 - i) % samples.size()];
            packet += char('A' + std::min(39, int(value * .78f + .5f)));
        }
    }

    const std::string& Read(bool graph) const { return graph ? packet : text; }

private:
    std::array<float, 72> samples{};
    size_t next = 0, used = 0;
    unsigned intervals = 0;
    Clock::time_point first{}, last{}, published{};
    bool recording = false;
    std::string text, packet;
};

}  // namespace wet::pc
