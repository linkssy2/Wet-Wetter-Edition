// Offline, from the project root in an x64 VS Developer Command Prompt:
// clang++ -std=c++20 -Isdk/runtime tools/test_ragdolls.cpp src/common/ragdolls.cpp -o test_ragdolls.exe && test_ragdolls.exe
#include "kernel/kernel.h"
#include "../src/common/ragdoll_contact.h"
#ifdef NDEBUG
#error Build this standalone check with assertions enabled.
#endif
#include <cassert>
#include <cstdio>
#include <limits>

void WetBodyRoute(PPCContext&, uint8_t*);
void WetBodyLimit(PPCContext&, uint8_t*);
void WetBodyPhysics(PPCContext&, uint8_t*);
void WetBodyRelease(PPCContext&, uint8_t*);

namespace wet::pc {
bool forever, interactable;
bool ForeverRagdolls() { return forever; }
bool InteractableRagdolls() { return interactable; }
bool InGame() { return false; }
}
bool mem::IsCommitted(uint32_t p) { return p >= 0x10000 && p < 0x11000; }
uint64_t kernel::CallGuest(PPCContext&, uint32_t, const uint32_t*, size_t) {
    assert(false && "disposal hooks must not invoke guest physics");
    return 0;
}

static void CheckContact() {
    using namespace wet::contact;
    constexpr Vec3 origin{2, 1, 3}, forward{0, 0, 1};
    const Strike shot{origin, forward, 4, 0, false};
    assert(shot.Score({2, 1, 7}) == 4);
    assert(shot.Score({2, 1, 7.01f}) == Miss); // Behind the first solid hit.
    assert(shot.Score({2, 1, 2}) == Miss);
    assert(shot.Score({2, 1.25f, 5}) == Miss);
    // A nearer off-axis limb wins over one directly on the ray.
    assert(shot.Score({2.125f, 1, 4}) == 1);
    assert(shot.Score({2.125f, 1, 4}) < shot.Score({2, 1, 5}));

    Strike direct = shot;
    direct.hitObject = 0x100000001ULL;
    assert(direct.Score({2, 1, 7.12f}, 1) == Miss);
    assert(direct.Score({2, 1, 7.12f}, direct.hitObject) < Miss); // Surface hit.
    assert(direct.Score({2, 1, 7.50f}, direct.hitObject) == Miss);
    const Strike sword{origin, forward, 2, .5f, true};
    assert(sword.Score({3, 0, 4}) == 2); // Prone, inside the forward arc.
    assert(sword.Score({2, 0, 5}) == 4);
    assert(sword.Score({2, 0, 5.1f}) == Miss);
    assert(sword.Score({2, 0, 2}) == Miss);
    assert(sword.Score({3, 0, 3}) == Miss);
    assert(sword.Score({2, 3, 4}) == Miss);

    // A limb crossed during the last step is outside the current foot radius.
    const Vec3 crossed{2.5f, 1.25f, 2.5f};
    assert(WalkScore(crossed, origin, forward, .625f) == .25f);
    assert(WalkScore(crossed, origin, forward, .125f) == Miss);
    assert(WalkScore({2.75f, 1, 3}, origin, forward, .5f) == Miss);
    assert(WalkScore({2, 2, 3}, origin, forward, .5f) == Miss);

    for (float bad : {std::numeric_limits<float>::quiet_NaN(), std::numeric_limits<float>::infinity()}) {
        assert(shot.Score({2, 1, bad}) == Miss);
        assert(sword.Score({2, bad, 4}) == Miss);
        assert(WalkScore({bad, 1, 3}, origin, forward, .5f) == Miss);
    }
}

int main() {
    CheckContact();
    constexpr uint32_t vanish = 0x10000, owner = 0x10100, lip = 0x10200, entries = 0x10300;
    constexpr uint32_t human = 0x10400, ai = 0x10500, target = 0x10600, stack = 0x10700;
    std::array<uint8_t, 0x11000> memory{};
    auto* base = memory.data();
    PPCContext ctx{};
    ctx.r[1] = stack;
    ctx.r[31] = vanish;
    PPC_ST32(stack + 216, 0x8291C144); // Queue entry.
    PPC_ST32(vanish, 0x822D0A54);
    PPC_ST32(vanish + 16, owner);
    PPC_ST8(vanish + 105, 1); // Received DeathMsg.
    PPC_ST8(vanish + 106, 1);
    PPC_ST32(owner, 0x82301E3C);
    PPC_ST32(owner + 60, lip);
    PPC_ST32(owner + 64, 0x80000000);
    PPC_ST32(lip, 0x8230257C);
    PPC_ST32(lip + 68, entries);
    PPC_ST32(lip + 72, 3);
    auto component = [&](unsigned i, uint32_t p, uint32_t vt) {
        PPC_ST32(entries + i * 8 + 4, p);
        PPC_ST32(p, vt);
        PPC_ST32(p + 16, owner);
    };
    component(0, human, 0x822CAC0C);
    component(1, ai, 0x822D6934);
    component(2, target, 0x822CFC3C);
    PPC_ST8(ai + 194, 1);

    auto check = [&](bool retain, bool physics) {
        const auto before = memory;
        ctx.r[11] = 0;
        WetBodyRoute(ctx, base);
        assert(ctx.r[11] == unsigned(retain));
        ctx.r[11] = 1;
        WetBodyRoute(ctx, base);
        assert(ctx.r[11] == 1);
        ctx.r[8] = 13;
        ctx.r[11] = 12;
        WetBodyLimit(ctx, base);
        assert(ctx.r[8] == 13 && (retain ? ctx.r[11] >= 13 : ctx.r[11] == 12));
        ctx.r[11] = 0; // An explicit script flush must win.
        WetBodyLimit(ctx, base);
        assert(ctx.r[11] == 0);
        ctx.r[11] = 1;
        WetBodyRelease(ctx, base);
        assert(ctx.r[11] == (physics ? 0 : 1));
        ctx.r[3] = 0x10800;
        WetBodyPhysics(ctx, base);
        assert(ctx.r[3] == (physics ? 0 : 0x10800));
        assert(memory == before); // No writes to AI, targets or the guest queue.
    };
    check(false, false);
    wet::pc::forever = true;
    check(true, false);
    wet::pc::forever = false;
    wet::pc::interactable = true;
    check(false, true);
    wet::pc::forever = true;
    check(true, true);

    auto reject = [&](uint32_t p, uint32_t value) {
        const auto saved = PPC_LD32(p);
        PPC_ST32(p, value);
        check(false, false);
        PPC_ST32(p, saved);
    };
    reject(ai + 56, 0x10900); // AI agent still registered.
    PPC_ST8(target + 80, 1);
    check(false, false);
    PPC_ST8(target + 80, 0);
    PPC_ST8(vanish + 105, 0);
    check(false, false);
    PPC_ST8(vanish + 105, 1);
    reject(vanish + 84, 1); // Detached part.
    reject(vanish, 0);
    reject(human, 0);       // Prop.
    reject(ai, 0);
    reject(target, 0);
    reject(target + 16, 0x10900);
    reject(owner, 0);
    reject(owner + 64, 0); // A direct model is not a valid level handle.
    // Chapter 1 sword tutorial uses indirect models for all three opponents.
    constexpr uint32_t handle = 0x10B00;
    PPC_ST32(owner + 64, 0x3197);
    PPC_ST32(owner + 60, handle);
    PPC_ST32(handle + 20, lip);
    check(true, true);
    reject(ai + 56, 0x10900);
    PPC_ST8(target + 80, 1);
    check(false, false);
    PPC_ST8(target + 80, 0);
    reject(vanish + 84, 1);
    reject(handle + 20, 0);
    reject(handle + 20, 0x20000);
    reject(handle + 20, 0xFFFFFFF0);
    reject(owner + 60, 0);
    reject(owner + 60, 0x10FF0);
    reject(owner + 60, 0xFFFFFFF0);
    wet::pc::interactable = false;
    check(true, false);
    wet::pc::interactable = true;
    wet::pc::forever = false;
    check(false, true);
    wet::pc::forever = true;
    PPC_ST32(owner + 64, 0x80000000);
    PPC_ST32(owner + 60, lip);
    reject(lip, 0);
    reject(lip + 72, 129);
    // A second active component overrides an inactive one.
    PPC_ST32(lip + 72, 4);
    component(3, 0x10900, 0x822D6934);
    PPC_ST32(0x10900 + 56, 0x10A00);
    check(false, false);
    component(3, 0x10900, 0x822CFC3C);
    PPC_ST8(0x10900 + 80, 1);
    check(false, false);
    PPC_ST32(lip + 72, 3);
    check(true, true);
    for (auto caller : {0x82916B34u, 0x8291C96Cu}) {
        PPC_ST32(stack + 216, caller);
        ctx.r[3] = 0x10800;
        WetBodyPhysics(ctx, base);
        assert(ctx.r[3] == 0x10800); // Fade and offscreen teardown still run.
    }
    std::puts("Ragdoll eligibility, queue limit and teardown checks passed.");
}
