#include <algorithm>
#include <chrono>
#include <queue>
#include <thread>

#include "kernel/kernel.h"

namespace kernel {

struct Waiter {
    std::condition_variable cv;
    const std::vector<ObjectRef>& objects;
    bool all;
    uint32_t owner;
    bool alertable;
    uint32_t result = kPending;
};

namespace {

std::mutex g_dispatch;
std::vector<Waiter*> g_waiters;  // blocked waits that can receive a user APC

std::mutex g_ptr_lock;
struct PtrEntry {
    ObjectRef obj;
    uint32_t serial;
};
std::unordered_map<uint32_t, PtrEntry> g_by_ptr;
// NtCreate* owns its pool allocation. Unlike guest-initialized headers,
// indexing these bodies must not keep them alive after the last user exits.
std::unordered_map<uint32_t, std::weak_ptr<Object>> g_dispatchers;
struct Dispatcher final : Object {
    using Object::Object;
    ~Dispatcher() override {
        if (!guest) return;
        {
            std::lock_guard lock(g_ptr_lock);
            g_dispatchers.erase(guest);
        }
        mem::FreeSystem(guest);
    }
};
struct PointerRef {
    ObjectRef obj;
    uint32_t count = 0;
};
std::unordered_map<uint32_t, PointerRef> g_references;

std::mutex g_handles_lock;
std::unordered_map<uint32_t, ObjectRef> g_handles;
uint32_t g_next_handle = 0x1000;

uint32_t g_serial = 1;
constexpr uint32_t kStamp = 0x4A424F4Bu;  // written into WaitListHead.Blink of objects the host tracks

// DISPATCHER_HEADER and the objects that start with one
constexpr uint32_t kHeaderSignal = 0x04;
constexpr uint32_t kHeaderWaitFlink = 0x08;
constexpr uint32_t kHeaderWaitBlink = 0x0C;
constexpr uint32_t kSemaphoreLimit = 0x10;
enum : uint8_t {
    kNotificationEvent = 0,
    kSynchronizationEvent = 1,
    kMutantObject = 2,
    kSemaphoreObject = 5,
    kThreadObject = 6,
    kNotificationTimer = 8,
    kSynchronizationTimer = 9,
};

std::mutex g_names_lock;
std::unordered_map<std::string, std::weak_ptr<Object>> g_names;

}  // namespace

std::mutex& DispatchLock() { return g_dispatch; }
void WakeApc(uint32_t owner) {
    for (Waiter* w : g_waiters) {
        if (w->owner == owner) w->cv.notify_one();
    }
}

// only the threads blocked on this object; waking every waiter on each signal kept file reader threads busy
void Wake(Object& o) {
    for (Waiter* w : o.waiters) w->cv.notify_one();
}

// a Wait's place on its objects' waiter lists while it blocks, under the dispatcher lock
struct Queued {
    Waiter w;
    bool on = false;
    void Add() {
        for (auto& o : w.objects) {
            if (o) o->waiters.push_back(&w);
        }
        if (w.alertable) g_waiters.push_back(&w);
        on = true;
    }
    void Remove() {
        if (!on) return;
        for (auto& o : w.objects) {
            if (o) std::erase(o->waiters, &w);
        }
        if (w.alertable) std::erase(g_waiters, &w);
        on = false;
    }
    ~Queued() { Remove(); }
};

uint32_t NewHandle(ObjectRef obj) {
    std::lock_guard<std::mutex> lock(g_handles_lock);
    uint32_t h = g_next_handle;
    g_next_handle += 4;
    g_handles[h] = std::move(obj);
    return h;
}

ObjectRef FromHandle(uint32_t handle) {
    if (handle == 0xFFFFFFFE) return CurrentRef();  // NtCurrentThread pseudo handle
    std::lock_guard<std::mutex> lock(g_handles_lock);
    auto it = g_handles.find(handle);
    return it == g_handles.end() ? nullptr : it->second;
}

bool CloseHandle(uint32_t handle) {
    std::lock_guard<std::mutex> lock(g_handles_lock);
    return g_handles.erase(handle) != 0;
}

uint32_t DuplicateHandle(uint32_t handle) {
    ObjectRef o = FromHandle(handle);
    return o ? NewHandle(o) : 0;
}

// serial in WaitListHead.Flink, stamp in Blink
static void Stamp(uint32_t guest, uint32_t serial) {
    W32(guest + kHeaderWaitFlink, serial);
    W32(guest + kHeaderWaitBlink, kStamp);
}

void Bind(ObjectRef obj, uint32_t guest) {
    obj->guest = guest;
    std::lock_guard<std::mutex> lock(g_ptr_lock);
    uint32_t serial = g_serial++;
    g_by_ptr[guest] = {obj, serial};
    Stamp(guest, serial);
}

ObjectRef NewDispatcher(ObjType type, uint32_t bytes) {
    auto obj = std::make_shared<Dispatcher>(type);
    obj->guest = mem::AllocSystem(bytes);
    if (!obj->guest) return {};
    std::lock_guard lock(g_ptr_lock);
    g_dispatchers[obj->guest] = obj;
    return obj;
}

// A guest pointer obtained through ObReferenceObjectByHandle can outlive
// every handle. Other bindings already have their own lifetime in g_by_ptr.
void ReferenceDispatcher(const ObjectRef& obj) {
    std::lock_guard lock(g_ptr_lock);
    if (!g_dispatchers.contains(obj->guest)) return;
    auto& ref = g_references[obj->guest];
    if (!ref.count++) ref.obj = obj;
}

void DereferenceDispatcher(uint32_t guest) {
    ObjectRef release;  // final destruction also takes g_ptr_lock
    std::lock_guard lock(g_ptr_lock);
    auto it = g_references.find(guest);
    if (it == g_references.end() || --it->second.count) return;
    release = std::move(it->second.obj);
    g_references.erase(it);
}

ObjectRef FromPointer(uint32_t guest) {
    if (!guest) return nullptr;
    std::lock_guard<std::mutex> lock(g_ptr_lock);
    if (auto d = g_dispatchers.find(guest); d != g_dispatchers.end()) return d->second.lock();
    auto it = g_by_ptr.find(guest);
    bool stamped = R32(guest + kHeaderWaitBlink) == kStamp;
    if (it != g_by_ptr.end() && stamped && R32(guest + kHeaderWaitFlink) == it->second.serial) return it->second.obj;
    // first sight, or the guest reinitialised the structure: build from the header
    uint8_t type = R8(guest);
    int32_t state = int32_t(R32(guest + kHeaderSignal));
    ObjectRef o;
    switch (type) {
        case kNotificationEvent:
        case kSynchronizationEvent:
            o = std::make_shared<Object>(ObjType::Event);
            o->notification = type == kNotificationEvent;
            o->signal = state;
            break;
        case kMutantObject:
            o = std::make_shared<Object>(ObjType::Mutant);
            o->signal = state;
            break;
        case kSemaphoreObject:
            o = std::make_shared<Object>(ObjType::Semaphore);
            o->signal = state;
            o->limit = int32_t(R32(guest + kSemaphoreLimit));
            break;
        case kNotificationTimer:
        case kSynchronizationTimer:
            o = std::make_shared<Object>(ObjType::Timer);
            o->notification = type == kNotificationTimer;
            o->signal = state;
            break;
        case kThreadObject:
            if (it != g_by_ptr.end()) return it->second.obj;  // threads keep their object
            o = std::make_shared<Object>(ObjType::Other);
            break;
        default:
            LOGR("objects: unknown dispatcher type %u at %08X", type, guest);
            if (Current()) LogGuestStack(*Current()->ctx, 32);
            o = std::make_shared<Object>(ObjType::Event);
            o->notification = true;
            o->signal = state;
            break;
    }
    o->guest = guest;
    uint32_t serial = g_serial++;
    g_by_ptr[guest] = {o, serial};
    Stamp(guest, serial);
    return o;
}

ObjectRef FindNamed(const std::string& name) {
    std::lock_guard<std::mutex> lock(g_names_lock);
    auto it = g_names.find(name);
    return it == g_names.end() ? nullptr : it->second.lock();
}

void AddNamed(const std::string& name, ObjectRef obj) {
    std::lock_guard<std::mutex> lock(g_names_lock);
    obj->name = name;
    g_names[name] = obj;
}

void SetSignal(Object& o, int32_t v) {
    o.signal = v;
    if (o.guest) W32(o.guest + kHeaderSignal, uint32_t(v));
}

static uint32_t Me() {
    Thread* t = Current();
    return t ? t->kthread : 1;
}

static bool Satisfied(Object& o, uint32_t me) {
    if (o.type == ObjType::Mutant) return o.signal > 0 || o.owner == me;
    return o.signal > 0;
}

static void Consume(Object& o, uint32_t me) {
    switch (o.type) {
        case ObjType::Event:
        case ObjType::Timer:
            if (!o.notification) SetSignal(o, 0);
            break;
        case ObjType::Semaphore:
            SetSignal(o, o.signal - 1);
            break;
        case ObjType::Mutant:
            if (o.owner == me) {
                o.recursion++;
            } else {
                o.owner = me;
                o.recursion = 1;
                SetSignal(o, 0);
            }
            break;
        default:
            break;
    }
}

int64_t Now100ns() {
    using namespace std::chrono;
    // 1601 to 1970 in 100 ns units
    auto t = duration_cast<nanoseconds>(system_clock::now().time_since_epoch()).count();
    return t / 100 + 116444736000000000ll;
}

int64_t ToDeadline(int64_t due) {
    using namespace std::chrono;
    int64_t now = duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
    if (due < 0) return now + (-due) * 100;  // negative due is relative, positive is absolute system time
    int64_t rel = due - Now100ns();
    return now + std::max<int64_t>(rel, 0) * 100;
}

static uint32_t TryWait(Waiter& w) {
    if (w.all) {
        for (auto& o : w.objects)
            if (!o || !Satisfied(*o, w.owner)) return kPending;
        for (auto& o : w.objects) Consume(*o, w.owner);
        return kWait0;
    }
    for (size_t i = 0; i < w.objects.size(); ++i) {
        auto& o = w.objects[i];
        if (o && Satisfied(*o, w.owner)) {
            Consume(*o, w.owner);
            return kWait0 + uint32_t(i);
        }
    }
    return kPending;
}

// Reserve each released permit under the dispatcher lock. Two quick posts
// must wake two eligible workers even if the first hasn't run yet.
static void CompleteWaits(Object& o) {
    for (auto* w : o.waiters) {
        if (o.signal <= 0) break;
        if (w->result != kPending) continue;
        w->result = TryWait(*w);
        if (w->result != kPending) w->cv.notify_one();
    }
}

static uint32_t WaitFor(const std::vector<ObjectRef>& objs, bool wait_all, int64_t timeout, bool alertable) {
    using namespace std::chrono;
    Thread* self = Current();
    uint32_t me = Me();
    bool infinite = timeout == INT64_MAX;
    int64_t deadline = infinite ? 0 : ToDeadline(timeout);
    std::unique_lock<std::mutex> lock(g_dispatch);
    Queued queued{{{}, objs, wait_all, me, alertable && self}};
    for (;;) {
        if (queued.w.result != kPending) return queued.w.result;
        if (auto result = TryWait(queued.w); result != kPending) return result;
        if (alertable && self) {
            bool pending;
            {
                std::lock_guard<std::mutex> al(self->apc_lock);
                pending = !self->apcs.empty();
            }
            if (pending) {
                queued.Remove();
                lock.unlock();
                RunApcs(*self);
                return kUserApc;
            }
        }
        if (!infinite) {
            int64_t now = duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
            if (now >= deadline) return kTimeout;
            if (!queued.on) queued.Add();
            queued.w.cv.wait_for(lock, nanoseconds(deadline - now));
        } else {
            if (!queued.on) queued.Add();
            queued.w.cv.wait(lock);
        }
    }
}

uint32_t Wait(const std::vector<ObjectRef>& objs, bool wait_all, int64_t timeout, bool alertable) {
    SuspendPoint();
    uint32_t r = WaitFor(objs, wait_all, timeout, alertable);
    SuspendPoint();
    return r;
}

int32_t SetEvent(Object& o) {
    std::lock_guard<std::mutex> lock(g_dispatch);
    int32_t old = o.signal;
    SetSignal(o, 1);
    Wake(o);
    return old;
}

int32_t PulseEvent(Object& o) {
    std::lock_guard lock(g_dispatch);
    int32_t previous = o.signal;
    SetSignal(o, 1);
    // Complete eligible waits before clearing the signal. New arrivals must miss this pulse.
    CompleteWaits(o);
    SetSignal(o, 0);
    return previous;
}

int32_t ResetEvent(Object& o) {
    std::lock_guard<std::mutex> lock(g_dispatch);
    int32_t old = o.signal;
    SetSignal(o, 0);
    return old;
}

int32_t ReleaseSemaphore(Object& o, int32_t count, uint32_t& status) {
    std::lock_guard<std::mutex> lock(g_dispatch);
    int32_t old = o.signal;
    if (count <= 0) {
        status = kInvalidParameter;
        return old;
    }
    if (int64_t(old) + count > (o.limit ? o.limit : INT32_MAX)) {
        status = kSemaphoreLimitExceeded;
        return old;
    }
    SetSignal(o, old + count);
    status = kSuccess;
    CompleteWaits(o);
    return old;
}

int32_t ReleaseMutant(Object& o, uint32_t& status) {
    std::lock_guard<std::mutex> lock(g_dispatch);
    uint32_t me = Me();
    if (o.owner != me) {
        status = kMutantNotOwned;
        return o.signal;
    }
    int32_t old = o.signal;
    if (--o.recursion == 0) {
        o.owner = 0;
        SetSignal(o, 1);
        Wake(o);
    }
    status = kSuccess;
    return old;
}

// timers and DPCs

namespace {

struct TimerEntry {
    int64_t deadline;
    uint64_t seq;
    ObjectRef timer;
    int32_t period_ms;
    uint32_t dpc;
    TimerApc apc;
    bool operator>(const TimerEntry& o) const { return deadline > o.deadline; }
};

std::mutex g_timer_lock;
std::condition_variable g_timer_cv;
std::priority_queue<TimerEntry, std::vector<TimerEntry>, std::greater<TimerEntry>> g_timers;
std::unordered_map<Object*, uint64_t> g_timer_seq;  // latest arm per timer, older entries are stale
uint64_t g_seq = 1;
bool g_timer_thread = false;

std::mutex g_dpc_lock;
std::condition_variable g_dpc_cv;
std::deque<std::array<uint32_t, 3>> g_dpcs;
bool g_dpc_thread = false;

}  // namespace

// KDPC
constexpr uint32_t kDpcInserted = 0x02;
constexpr uint32_t kDpcRoutine = 0x0C;
constexpr uint32_t kDpcContext = 0x10;
constexpr uint32_t kDpcArgument1 = 0x14;
constexpr uint32_t kDpcArgument2 = 0x18;

void RunDpcs(PPCContext& ctx) {
    for (;;) {
        std::array<uint32_t, 3> d;
        {
            std::unique_lock<std::mutex> lock(g_dpc_lock);
            g_dpc_cv.wait(lock, [] { return !g_dpcs.empty(); });
            d = g_dpcs.front();
            g_dpcs.pop_front();
        }
        uint32_t dpc = d[0];
        W8(dpc + kDpcInserted, 0);
        uint32_t routine = R32(dpc + kDpcRoutine);
        uint32_t context = R32(dpc + kDpcContext);
        if (routine) CallGuest(ctx, routine, {dpc, context, d[1], d[2]});
    }
}

void QueueDpc(uint32_t dpc, uint32_t arg1, uint32_t arg2) {
    std::lock_guard<std::mutex> lock(g_dpc_lock);
    W32(dpc + kDpcArgument1, arg1);
    W32(dpc + kDpcArgument2, arg2);
    g_dpcs.push_back({dpc, arg1, arg2});
    g_dpc_cv.notify_one();
    if (!g_dpc_thread) {
        g_dpc_thread = true;
        StartHostThread("dpc", [](PPCContext& ctx) { RunDpcs(ctx); });
    }
}

static void TimerLoop() {
    using namespace std::chrono;
    std::unique_lock<std::mutex> lock(g_timer_lock);
    for (;;) {
        if (g_timers.empty()) {
            g_timer_cv.wait(lock);
            continue;
        }
        int64_t now = duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
        TimerEntry e = g_timers.top();
        if (e.deadline > now) {
            g_timer_cv.wait_for(lock, nanoseconds(e.deadline - now));
            continue;
        }
        g_timers.pop();
        auto it = g_timer_seq.find(e.timer.get());
        if (it == g_timer_seq.end() || it->second != e.seq) continue;
        {
            std::lock_guard<std::mutex> dl(g_dispatch);
            SetSignal(*e.timer, 1);
            Wake(*e.timer);
        }
        if (e.dpc) {
            int64_t now100 = Now100ns();
            QueueDpc(e.dpc, uint32_t(now100), uint32_t(now100 >> 32));
        }
        if (e.apc.thread && e.apc.routine) {
            int64_t now100 = Now100ns();
            QueueApc(*e.apc.thread, e.apc.routine, e.apc.context, uint32_t(now100), uint32_t(now100 >> 32));
        }
        if (e.period_ms > 0) {
            e.deadline += int64_t(e.period_ms) * 1000000;
            g_timers.push(e);
        } else {
            g_timer_seq.erase(e.timer.get());
        }
    }
}

void SetTimer(ObjectRef timer, int64_t due, int32_t period_ms, uint32_t dpc, TimerApc apc) {
    std::lock_guard<std::mutex> lock(g_timer_lock);
    if (!g_timer_thread) {
        g_timer_thread = true;
        std::thread(TimerLoop).detach();
    }
    {
        std::lock_guard<std::mutex> dl(g_dispatch);
        SetSignal(*timer, 0);
    }
    uint64_t seq = g_seq++;
    g_timer_seq[timer.get()] = seq;
    g_timers.push({ToDeadline(due), seq, timer, period_ms, dpc, std::move(apc)});
    g_timer_cv.notify_all();
}

bool CancelTimer(Object& timer) {
    std::lock_guard<std::mutex> lock(g_timer_lock);
    return g_timer_seq.erase(&timer) != 0;
}

}  // namespace kernel
