#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "audio/xaudio2.h"

#include <windows.h>
#include <wrl/client.h>
#include <xapo.h>
#include <xaudio2.h>
#include <xaudio2fx.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <chrono>
#ifdef WET_REPLAY
#include <cmath>
#include <cstdlib>
#endif
#include <cstring>
#include <iterator>
#include <mutex>
#include <utility>
#include <vector>

#include "core/log.h"

using Microsoft::WRL::ComPtr;

namespace audio {

namespace {

constexpr uint32_t kRing = 16;
constexpr uint32_t kMaxFrames = 1024;
constexpr uint32_t kQueueMin = 3, kQueueMax = 10;
constexpr auto kSettle = std::chrono::minutes(2);
constexpr auto kRetry = std::chrono::seconds(1);
using Clock = std::chrono::steady_clock;

using Slot = std::array<float, kMaxFrames * kChannels>;

struct DeviceWatch final : IXAudio2EngineCallback {
    std::atomic<HRESULT> error{S_OK};
    void STDMETHODCALLTYPE OnProcessingPassStart() noexcept override {}
    void STDMETHODCALLTYPE OnProcessingPassEnd() noexcept override {}
    // XAudio's callback thread must never take the mixer's lock.
    void STDMETHODCALLTYPE OnCriticalError(HRESULT hr) noexcept override { error = hr; }
};

struct Device {
    DeviceWatch watch;
    ComPtr<IXAudio2> x2;
    IXAudio2MasteringVoice* master = nullptr;
    IXAudio2SourceVoice* voice = nullptr;
    std::vector<Slot> ring = std::vector<Slot>(kRing);
    uint32_t next = 0;
    bool fed = false;
    uint32_t target = kQueueMin, least = kQueueMin;
    Clock::time_point changed = Clock::now();
    Clock::time_point matrix_retry{};
    ~Device() {
        if (x2) x2->UnregisterForCallbacks(&watch);
        if (voice) voice->DestroyVoice();
        if (master) master->DestroyVoice();
    }
};

std::mutex g_lock;
Device* g_device = nullptr;
bool g_paused = false;
Clock::time_point g_retry;
float g_master_volume = 1.0f;
std::atomic<uint32_t> g_mode{kOutputAuto};
std::atomic<bool> g_mode_changed{false};

// the console's stereo downmix: centre and back pair at -3 dB, no sub
constexpr float kCentreFold = 0.7071f;
constexpr float kBackFold = 0.7071f;
constexpr DWORD kFront = SPEAKER_FRONT_LEFT | SPEAKER_FRONT_RIGHT | SPEAKER_FRONT_CENTER | SPEAKER_LOW_FREQUENCY;
constexpr DWORD kBack = SPEAKER_BACK_LEFT | SPEAKER_BACK_RIGHT;
constexpr DWORD kSide = SPEAKER_SIDE_LEFT | SPEAKER_SIDE_RIGHT;
// the speaker of each master channel, in its order
constexpr DWORD kSourceSpeaker[kChannels] = {SPEAKER_FRONT_LEFT, SPEAKER_FRONT_RIGHT, SPEAKER_FRONT_CENTER,
                                             SPEAKER_LOW_FREQUENCY, SPEAKER_BACK_LEFT, SPEAKER_BACK_RIGHT};

WAVEFORMATEXTENSIBLE FloatFormat(uint32_t channels) {
    static const DWORD kMasks[] = {0, SPEAKER_FRONT_CENTER, SPEAKER_FRONT_LEFT | SPEAKER_FRONT_RIGHT, 0, 0, 0,
                                   SPEAKER_FRONT_LEFT | SPEAKER_FRONT_RIGHT | SPEAKER_FRONT_CENTER |
                                       SPEAKER_LOW_FREQUENCY | SPEAKER_BACK_LEFT | SPEAKER_BACK_RIGHT};
    WAVEFORMATEXTENSIBLE f{};
    f.Format.wFormatTag = WAVE_FORMAT_EXTENSIBLE;
    f.Format.nChannels = WORD(channels);
    f.Format.nSamplesPerSec = kOutputRate;
    f.Format.wBitsPerSample = 32;
    f.Format.nBlockAlign = WORD(channels * 4);
    f.Format.nAvgBytesPerSec = kOutputRate * channels * 4;
    f.Format.cbSize = sizeof(WAVEFORMATEXTENSIBLE) - sizeof(WAVEFORMATEX);
    f.Samples.wValidBitsPerSample = 32;
    f.dwChannelMask = channels < std::size(kMasks) ? kMasks[channels] : 0;
    f.SubFormat = {0x00000003, 0x0000, 0x0010, {0x80, 0x00, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71}};  // IEEE float
    return f;
}

class HostReverb final : public Reverb {
public:
    ComPtr<IXAPO> apo;
    ComPtr<IXAPOParameters> params;
    uint32_t in = 0;
    uint32_t out = 0;

    uint32_t InChannels() const override { return in; }
    uint32_t OutChannels() const override { return out; }

    void Set(const I3dl2& p) override {
        XAUDIO2FX_REVERB_I3DL2_PARAMETERS i{100,
                                            p.room,
                                            p.room_hf,
                                            p.rolloff,
                                            p.decay,
                                            p.decay_hf,
                                            p.reflections,
                                            p.reflections_delay,
                                            p.reverb,
                                            p.reverb_delay,
                                            p.diffusion,
                                            p.density,
                                            p.hf_reference};
        XAUDIO2FX_REVERB_PARAMETERS native{};
        ReverbConvertI3DL2ToNative(&i, &native);
        params->SetParameters(&native, sizeof native);
    }

    void Process(const float* src, float* dst, uint32_t frames) override {
        XAPO_PROCESS_BUFFER_PARAMETERS pin{const_cast<float*>(src), XAPO_BUFFER_VALID, frames};
        XAPO_PROCESS_BUFFER_PARAMETERS pout{dst, XAPO_BUFFER_VALID, frames};
        apo->Process(1, &pin, 1, &pout, TRUE);
    }
};

uint32_t OutputLayout(uint32_t mode, DWORD mask, uint32_t outputs) {
    if (outputs == 1 || mode == kOutputMono) return kOutputMono;
    if (mode == kOutputStereo || uint32_t(std::popcount(mask)) != outputs || (mask & kFront) != kFront)
        return kOutputStereo;
    bool back = (mask & kBack) == kBack;
    bool side = (mask & kSide) == kSide;
    if (back && side && (mode == kOutputAuto || mode == kOutputSurround71)) return kOutputSurround71;
    return back || side ? kOutputSurround : kOutputStereo;
}

// output index of a speaker in a channel mask, outputs follow the mask's bit order
uint32_t OutputOf(DWORD mask, DWORD speaker) {
    return std::popcount(mask & (speaker - 1));
}

std::vector<float> SurroundMatrix(DWORD mask, uint32_t outputs, bool expand) {
    std::vector<float> m(outputs * kChannels, 0.0f);
    for (uint32_t s = 0; s < kChannels; s++) {
        DWORD speaker = kSourceSpeaker[s];
        if (speaker & kBack) {
            DWORD side = speaker == SPEAKER_BACK_LEFT ? SPEAKER_SIDE_LEFT : SPEAKER_SIDE_RIGHT;
            if (expand) {
                // Preserve the power of each console surround channel across its two speakers.
                constexpr float gain = 0.70710678f;
                m[OutputOf(mask, side) * kChannels + s] = gain;
                m[OutputOf(mask, speaker) * kChannels + s] = gain;
                continue;
            }
            if ((mask & kBack) != kBack) speaker = side;
        }
        m[OutputOf(mask, speaker) * kChannels + s] = 1.0f;
    }
    return m;
}

// L = FL + kCentreFold C + kBackFold BL and R = FR + kCentreFold C + kBackFold BR without the sub, on the first two
// outputs. Mono, or a mono device, hears the average of the two, as the console's mono downmix.
std::vector<float> FoldToStereo(uint32_t outputs, bool mono) {
    static const float kLeft[kChannels] = {1, 0, kCentreFold, 0, kBackFold, 0};
    static const float kRight[kChannels] = {0, 1, kCentreFold, 0, 0, kBackFold};
    std::vector<float> m(outputs * kChannels, 0.0f);
    bool average = mono || outputs == 1;
    for (uint32_t s = 0; s < kChannels; s++) {
        float left = kLeft[s];
        float right = kRight[s];
        if (average) {
            left = (kLeft[s] + kRight[s]) * 0.5f;
            right = left;
        }
        m[s] = left;
        if (outputs > 1) m[kChannels + s] = right;
    }
    return m;
}

void ApplyMatrix(Device& d) {
    XAUDIO2_VOICE_DETAILS details{};
    d.master->GetVoiceDetails(&details);
    uint32_t outputs = details.InputChannels;
    DWORD mask = 0;
    d.master->GetChannelMask(&mask);
    uint32_t layout = OutputLayout(g_mode, mask, outputs);
    bool expand = layout == kOutputSurround71;
    auto m = expand || layout == kOutputSurround ? SurroundMatrix(mask, outputs, expand)
                                                 : FoldToStereo(outputs, layout == kOutputMono);
    HRESULT hr = d.voice->SetOutputMatrix(d.master, kChannels, outputs, m.data());
    if (FAILED(hr)) {
        // Keep playing through the previous matrix until the endpoint accepts the new one.
        if (d.matrix_retry == Clock::time_point{})
            LOGE("audio: SetOutputMatrix failed %08lX for mask %08lX, retrying", DWORD(hr), mask);
        d.matrix_retry = Clock::now() + kRetry;
        return;
    }
    d.matrix_retry = {};
    constexpr const char* names[] = {"auto", "stereo", "5.1", "mono", "7.1"};
    LOGR("audio: %s output, %u device channels (mask %08lX)", names[layout], outputs, mask);
}

// the next ring slot, the audio output setting applied first
float* NextSlot(Device& d) {
    if (g_mode_changed.exchange(false) || (d.matrix_retry != Clock::time_point{} && Clock::now() >= d.matrix_retry))
        ApplyMatrix(d);
    float* slot = d.ring[d.next].data();
    d.next = (d.next + 1) % kRing;
    return slot;
}

// After a starvation, keep an extra pass queued. A stable queue can give
// back unused latency without losing its last buffer of headroom.
void SetTarget(Device& d, uint32_t queued) {
    if (!d.fed) return;
    d.least = std::min(d.least, queued);
    const bool starved = !queued && d.target < kQueueMax;
    const auto now = Clock::now();
    if (!starved && now - d.changed < kSettle) return;
    const auto previous = d.target;
    if (starved) ++d.target;
    else if (d.least) d.target = std::max(kQueueMin, d.target - (d.least - 1));
    if (previous != d.target)
        LOGR("audio: queue %s, target %u -> %u", starved ? "starved" : "settled", previous, d.target);
    d.least = d.target;
    d.changed = now;
}

#ifdef WET_REPLAY
// Only the muted replay can inject a critical error. Keep the actual
// engine teardown, silent clock, retry, mode, volume and submissions live.
uint32_t g_silent_frames = 0;
bool g_injected = false;
void ProbeRecovery(Device& d, const float* slot, uint32_t frames) {
    static uint32_t until_loss = [] {
        const char* value = std::getenv("WET_AUDIO_RECOVERY");
        if (!value) return 0u;
        char* end;
        const long seconds = std::strtol(value, &end, 10);
        return !*end && seconds > 0 && seconds <= 3600 ? uint32_t(seconds) * kOutputRate : 0u;
    }();
    if (!until_loss || g_master_volume != 0) return;
    static float before = 0, after = 0;
    static uint32_t resumed = 0;
    static bool settled = false;
    // One second of the game's mix on each side, before the muted host voice.
    if (g_injected || until_loss <= kOutputRate) {
        float& peak = g_injected ? after : before;
        for (uint32_t i = 0; i < frames * kChannels; ++i)
            peak = std::max(peak, std::abs(slot[i]));
    }
    if (!g_injected && until_loss > frames) {
        until_loss -= frames;
        return;
    }
    float volume;
    d.voice->GetVolume(&volume);
    if (volume != 0) return;
    if (!g_injected) {
        LOGR("WET audio recovery: injecting muted device loss, pre-master peak %.6f", before);
        g_injected = true;
        d.watch.OnCriticalError(XAUDIO2_E_DEVICE_INVALIDATED);
        g_retry = Clock::now() + kRetry;
        return;
    }
    if (!resumed) {
        const auto initial = d.target;
        SetTarget(d, 0);
        const auto raised = d.target;
        d.changed -= kSettle;
        SetTarget(d, 2);
        settled = initial == kQueueMin && raised == initial + 1 && d.target == initial;
        LOGR("WET audio recovery: simulated queue %u -> %u -> %u (120 s settle accelerated)",
             initial, raised, d.target);
    }
    resumed += frames;
    if (resumed >= kOutputRate) {
        const bool ok = g_silent_frames && settled && before > 0 && after > 0;
        LOGR("WET audio recovery %s: %u silent frames, reopened muted, submitted %u frames, "
             "pre-master peaks %.6f -> %.6f", ok ? "PASS" : "FAIL", g_silent_frames, resumed, before, after);
        until_loss = 0;
        g_injected = false;
    }
}
#endif

void Queue(Device& d, const float* slot, uint32_t frames) {
    XAUDIO2_BUFFER b{};
    b.AudioBytes = frames * kChannels * sizeof(float);
    b.pAudioData = reinterpret_cast<const BYTE*>(slot);
    const HRESULT hr = d.voice->SubmitSourceBuffer(&b);
    if (FAILED(hr)) {
        d.watch.error = hr;
        return;
    }
    d.fed = true;
#ifdef WET_REPLAY
    ProbeRecovery(d, slot, frames);
#endif
}

Device* Open() {
    auto d = std::make_unique<Device>();
    WAVEFORMATEXTENSIBLE f = FloatFormat(kChannels);
    if (FAILED(XAudio2Create(&d->x2, 0, XAUDIO2_DEFAULT_PROCESSOR)) ||
        FAILED(d->x2->RegisterForCallbacks(&d->watch)) || FAILED(d->x2->CreateMasteringVoice(&d->master)) ||
        FAILED(d->x2->CreateSourceVoice(&d->voice, &f.Format)) || FAILED(d->voice->SetVolume(g_master_volume)))
        return nullptr;
    g_mode_changed = false;
    ApplyMatrix(*d);
    if (!g_paused && FAILED(d->voice->Start())) return nullptr;
    return d.release();
}

}  // namespace

bool OpenOutput() {
    std::lock_guard lock(g_lock);
    if (!g_device) g_device = Open();
    if (!g_device) {
        g_retry = Clock::now() + kRetry;
        LOGE("audio: no host audio device, mixing silently until one opens");
    }
    return g_device != nullptr;
}

uint32_t QueuedBuffers() {
    std::lock_guard lock(g_lock);
    if (!g_device) return 0;
    XAUDIO2_VOICE_STATE st{};
    g_device->voice->GetState(&st, XAUDIO2_VOICE_NOSAMPLESPLAYED);
    return st.BuffersQueued;
}

OutputState PollOutput() {
    std::lock_guard lock(g_lock);
    if (g_device && FAILED(g_device->watch.error.load())) {
        LOGR("audio: output lost %08lX, reopening", DWORD(g_device->watch.error.load()));
        delete std::exchange(g_device, nullptr);
    }
    if (!g_device && Clock::now() >= g_retry) {
        g_retry = Clock::now() + kRetry;
        g_device = Open();
        if (g_device) LOGR("audio: output reopened, volume %.2f, paused %d", g_master_volume, int(g_paused));
    }
    if (g_paused) return OutputState::Wait;
    if (!g_device) return OutputState::Silent;
    XAUDIO2_VOICE_STATE st{};
    g_device->voice->GetState(&st, XAUDIO2_VOICE_NOSAMPLESPLAYED);
    SetTarget(*g_device, st.BuffersQueued);
    return st.BuffersQueued < g_device->target ? OutputState::Ready : OutputState::Wait;
}

void Submit(const float* samples, uint32_t frames) {
    std::lock_guard lock(g_lock);
#ifdef WET_REPLAY
    if (!g_device && g_injected) g_silent_frames += frames;
#endif
    if (!g_device || frames > kMaxFrames) return;
    float* slot = NextSlot(*g_device);
    std::memcpy(slot, samples, frames * kChannels * sizeof(float));
    Queue(*g_device, slot, frames);
}

void SubmitStereo(const float* samples, uint32_t frames) {
    std::lock_guard lock(g_lock);
    if (!g_device || frames > kMaxFrames) return;
    float* slot = NextSlot(*g_device);
    std::fill(slot, slot + frames * kChannels, 0.0f);
    for (uint32_t i = 0; i < frames; i++) {
        slot[i * kChannels] = samples[i * 2];
        slot[i * kChannels + 1] = samples[i * 2 + 1];
    }
    Queue(*g_device, slot, frames);
}

void SetOutputMode(uint32_t mode) {
    if (g_mode.exchange(mode) != mode) g_mode_changed = true;
}

void SetMasterVolume(uint32_t percent) {
    std::lock_guard lock(g_lock);
    g_master_volume = std::min(percent, 100u) / 100.0f;
    if (g_device) g_device->voice->SetVolume(g_master_volume);
}

void SetPaused(bool paused) {
    std::lock_guard lock(g_lock);
    g_paused = paused;
    if (!g_device) return;
    const HRESULT hr = paused ? g_device->voice->Stop() : g_device->voice->Start();
    if (FAILED(hr)) g_device->watch.error = hr;
}

std::unique_ptr<Reverb> MakeReverb(uint32_t in_channels, uint32_t out_channels, uint32_t frames) {
    auto r = std::make_unique<HostReverb>();
    ComPtr<IUnknown> unknown;
    if (FAILED(XAudio2CreateReverb(&unknown)) || FAILED(unknown.As(&r->apo)) || FAILED(unknown.As(&r->params))) {
        LOGE("audio: the host reverb could not be made");
        return nullptr;
    }
    // the shapes the host reverb takes, nearest the console's first
    const std::pair<uint32_t, uint32_t> shapes[] = {
        {in_channels, out_channels}, {1, out_channels}, {2, out_channels}, {1, 2}, {2, 2}};
    for (auto [in, out] : shapes) {
        WAVEFORMATEXTENSIBLE fin = FloatFormat(in);
        WAVEFORMATEXTENSIBLE fout = FloatFormat(out);
        XAPO_LOCKFORPROCESS_BUFFER_PARAMETERS pin{&fin.Format, frames};
        XAPO_LOCKFORPROCESS_BUFFER_PARAMETERS pout{&fout.Format, frames};
        if (FAILED(r->apo->LockForProcess(1, &pin, 1, &pout))) continue;
        r->in = in;
        r->out = out;
        return r;
    }
    LOGE("audio: no host reverb shape for %u to %u channels", in_channels, out_channels);
    return nullptr;
}

}  // namespace audio
