// Standalone regression for queued and in-flight XAudio2 callbacks.
#include "xdk/voice_callback.h"
#include <cassert>
#include <chrono>
#include <cstdio>
#include <future>
#include <memory>
#include <thread>

int main() {
    using xaudio2::VoiceCallback;
    auto voice = std::make_shared<VoiceCallback>(42);
    auto pending = voice;
    VoiceCallback other(42);
    int calls = 0;
    auto count = [&](uint32_t cb) {
        assert(cb == 42);
        ++calls;
    };
    pending->Invoke(count);
    voice->Cancel();
    voice->Drain();
    voice.reset();
    pending->Invoke(count);
    pending->Invoke(count);
    other.Invoke(count);
    assert(calls == 2);

    // The guest can destroy this voice from its own callback.
    other.Invoke([&](uint32_t) {
        other.Cancel();
        other.Drain();
    });
    other.Invoke(count);
    assert(calls == 2);

    VoiceCallback active(42);
    std::promise<void> entered, resume, draining;
    bool finished = false;
    std::thread mixer([&] {
        active.Invoke([&](uint32_t) {
            entered.set_value();
            resume.get_future().wait();
            finished = true;
        });
    });
    entered.get_future().wait();
    auto destroy = std::async(std::launch::async, [&] {
        active.Cancel();
        draining.set_value();
        active.Drain();
        assert(finished);
    });
    draining.get_future().wait();
    assert(destroy.wait_for(std::chrono::milliseconds(10)) == std::future_status::timeout);
    resume.set_value();
    mixer.join();
    destroy.get();
    active.Invoke(count);
    assert(calls == 2);
    std::puts("Live, queued, reused, reentrant and in-flight voice callbacks passed.");
}
