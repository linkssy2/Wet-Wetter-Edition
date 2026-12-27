// Offline in an x64 VS developer prompt, from the project root:
// clang++ -std=c++20 -O2 -Isdk/runtime tools/test_kernel_events.cpp sdk/runtime/kernel/memory.cpp sdk/runtime/kernel/objects.cpp -o test_kernel_events.exe
#ifdef NDEBUG
#error Build this standalone check with assertions enabled.
#endif
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>
#include "kernel/kernel.h"

// Leave the title, other kernel exports and host thread scheduler offline.
namespace kernel {
uint8_t* g_base;
void RegisterExport(Library, uint32_t, ExportFn) {}
uint32_t RegisterData(Library, uint32_t, uint32_t) { return 0; }
uint32_t ExportAddress(Library, uint32_t) { std::abort(); }
void InitCriticalSection(uint32_t) { std::abort(); }
int64_t GuestNs() { std::abort(); }
void SuspendPoint() {}
bool RunApcs(Thread&) { std::abort(); }
void StartHostThread(const char*, std::function<void(PPCContext&)>) { std::abort(); }
void QueueApc(Thread&, uint32_t, uint32_t, uint32_t, uint32_t) { std::abort(); }
uint64_t CallGuest(PPCContext&, uint32_t, const uint32_t*, size_t) { std::abort(); }
Thread* Current() { return nullptr; }
ThreadRef CurrentRef() { return {}; }
void LogGuestStack(PPCContext&, int) { std::abort(); }
std::string ReadAnsiString(uint32_t p) {
    return {static_cast<const char*>(HostPtr(R32(p + 4))), R16(p)};
}
}
void logx::Write(Level, const char*, ...) {}

// Call the same guest entries used by the game, including argument decoding.
#include "kernel/xboxkrnl.cpp"
using namespace kernel;

static uint32_t Invoke(ExportFn entry, uint32_t a, uint32_t b = 0, uint32_t c = 0, uint32_t d = 0) {
    PPCContext ctx{};
    ctx.r[3] = a;
    ctx.r[4] = b;
    ctx.r[5] = c;
    ctx.r[6] = d;
    entry(ctx, g_base);
    return uint32_t(ctx.r[3]);
}

constexpr uint32_t out = mem::kVirtualBase;
static uint32_t CreateEvent() {
    assert(Invoke(gentry_NtCreateEvent, out, 0, 1) == kSuccess);
    return R32(out);
}

static void Close(uint32_t h) {
    assert(Invoke(gentry_NtClose, h) == kSuccess);
    assert(!FromHandle(h));
}

static void BlockedWait() {
    using namespace std::chrono;
    constexpr uint32_t timeout = out + 8;
    W64(timeout, uint64_t(-50'000'000LL)); // Five seconds in relative 100 ns units.
    auto h = CreateEvent();
    auto event = FromHandle(h);
    uint32_t body = event->guest, result = kPending;
    std::weak_ptr<Object> pending = event;
    std::thread waiter([&] { result = Invoke(gentry_NtWaitForSingleObjectEx, h, 0, 0, timeout); });

    // Wait for dispatcher registration so NtClose races neither startup nor the lookup.
    auto deadline = steady_clock::now() + seconds(2);
    for (;;) {
        {
            std::lock_guard lock(DispatchLock());
            if (!event->waiters.empty()) break;
        }
        assert(steady_clock::now() < deadline);
        std::this_thread::yield();
    }
    event.reset();
    Close(h);
    assert(!pending.expired() && mem::AllocationSize(body) == 16);
    assert(Invoke(gentry_KeSetEvent, body) == 0);
    waiter.join();
    assert(result == kWait0 && pending.expired() && mem::AllocationSize(body) == 0);
}

int main() {
#ifdef _WIN32
    _set_error_mode(_OUT_TO_STDERR);
#endif
    assert(mem::Init());
    g_base = mem::Base();
    assert(mem::Commit(out, mem::kPage));

    // Catch the original leak at capacity, before the next creation would write through NULL.
    constexpr unsigned capacity = (mem::kSystemEnd - mem::kSystemBase) / 16;
    constexpr unsigned iterations = 1'200'000;
    for (unsigned i = 1; i <= iterations; ++i) {
        Close(CreateEvent());
        if (i == capacity && mem::Query().system_used) {
            std::fprintf(stderr, "%u event cycles leaked %u system pages\n", i, mem::Query().system_used);
            return 1;
        }
    }
    std::printf("%u event cycles, %u system pages retained\n", iterations, mem::Query().system_used);

    uint32_t h = CreateEvent();
    assert(Invoke(gentry_NtDuplicateObject, h, out) == kSuccess);
    uint32_t alias = R32(out);
    Close(h);
    assert(Invoke(gentry_NtClose, h) == kInvalidHandle);
    assert(Invoke(gentry_NtSetEvent, alias) == kSuccess);
    auto active = FromHandle(alias);
    uint32_t body = active->guest;
    Close(alias);
    assert(mem::AllocationSize(body) == 16);
    assert(FromPointer(body) == active && R32(body + 4) == 1);
    std::weak_ptr<Object> old = active;
    active.reset();
    assert(old.expired() && mem::AllocationSize(body) == 0);
    BlockedWait();

    // Reopening an existing name shares its signal until the final close.
    constexpr uint32_t attrs = out + 16, name = attrs + 8, str = name + 8;
    W32(attrs + 4, name);
    W16(name, 4);
    W32(name + 4, str);
    std::memcpy(HostPtr(str), "test", 4);
    assert(Invoke(gentry_NtCreateEvent, out, attrs, 0, 1) == kSuccess);
    h = R32(out);
    assert(Invoke(gentry_NtCreateEvent, out, attrs) == kObjectNameExists);
    Close(h);
    assert(FromHandle(R32(out))->signal == 1);
    Close(R32(out));
    assert(Invoke(gentry_NtCreateEvent, out, attrs) == kSuccess);
    assert(FromHandle(R32(out))->signal == 0);
    Close(R32(out));

    // Each reference acquired by the guest must survive independently of handles.
    h = CreateEvent();
    body = FromHandle(h)->guest;
    for (int i = 0; i < 2; ++i) {
        assert(Invoke(gentry_ObReferenceObjectByHandle, h, 0, out) == kSuccess);
        assert(R32(out) == body);
    }
    Close(h);
    Invoke(gentry_ObDereferenceObject, body);
    assert(mem::AllocationSize(body) == 16);
    assert(Invoke(gentry_ObOpenObjectByPointer, body, out) == kSuccess);
    Invoke(gentry_ObDereferenceObject, body);
    assert(Invoke(gentry_NtSetEvent, R32(out)) == kSuccess && R32(body + 4) == 1);
    Close(R32(out));
    assert(mem::AllocationSize(body) == 0);

    // A guest dereference can itself be the last release, with no handle left.
    h = CreateEvent();
    assert(Invoke(gentry_ObReferenceObjectByHandle, h, 0, out) == kSuccess);
    body = R32(out);
    Close(h);
    assert(mem::AllocationSize(body) == 16);
    Invoke(gentry_ObDereferenceObject, body);
    assert(mem::AllocationSize(body) == 0);

    // Caller-owned dispatcher storage, even when allocated in the same pool.
    body = mem::AllocSystem(32);
    assert(Invoke(gentry_KeInitializeSemaphore, body, 1, 2) == kSuccess);
    assert(Invoke(gentry_ObOpenObjectByPointer, body, out) == kSuccess);
    Close(R32(out));
    assert(mem::AllocationSize(body) == 32 && FromPointer(body)->signal == 1);
    assert(Invoke(gentry_KeInitializeSemaphore, body, 2, 2) == kSuccess);
    assert(FromPointer(body)->signal == 2);
    mem::FreeSystem(body);

    // Prove the entire pool is available, then force a legitimate allocation failure.
    const ExportFn creates[] = {gentry_NtCreateEvent, gentry_NtCreateMutant, gentry_NtCreateSemaphore, gentry_NtCreateTimer};
    for (auto create : creates) {
        assert(Invoke(create, out, 0, 0, 2) == kSuccess);
        Close(R32(out));
    }
    uint32_t pool = mem::AllocSystem(mem::kSystemEnd - mem::kSystemBase);
    assert(pool == mem::kSystemBase);
    for (auto create : creates) {
        assert(Invoke(create, out, 0, 0, 2) == kNoMemory);
    }
    h = NewHandle(std::make_shared<Object>(ObjType::Other));
    assert(Invoke(gentry_ObReferenceObjectByHandle, h, 0, out) == kNoMemory);
    assert(!FromHandle(h)->guest);
    Close(h);
    mem::FreeSystem(pool);
    Close(CreateEvent());
    std::puts("PASS duplicate handles, blocked wait, names, guest references, guest storage, exhaustion and recovery");
}
