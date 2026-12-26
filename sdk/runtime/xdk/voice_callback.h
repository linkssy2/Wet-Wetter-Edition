#pragma once

#include <atomic>
#include <cstdint>
#include <mutex>

namespace xaudio2 {
// One registration per voice, even when several voices share a guest object.
// Snapshots can outlive the voice. Cancel under the mixer lock, then drain
// outside it so an in-flight guest call can reenter the engine.
class VoiceCallback {
    const uint32_t object;
    std::atomic<bool> active{true};
    std::recursive_mutex gate;

public:
    explicit VoiceCallback(uint32_t address) : object(address) {}
    void Cancel() { active = false; }
    void Drain() { std::lock_guard lock(gate); }

    template <typename F>
    void Invoke(F call) {
        std::lock_guard lock(gate);
        if (active) call(object);
    }
};
}  // namespace xaudio2
