#include "ragdoll_push.h"
#include "settings.h"

void WetBodyShot(PPCContext& ctx, uint8_t* base) {
    using namespace wet::contact;
    if (!wet::pc::InteractableRagdolls() || !wet::pc::InGame()) return;
    const auto bullet = uint32_t(ctx.r[29]);
    const auto player = Controlled(base);
    if (!player.owner || PPC_LD32(bullet) != 0x822D8B34 || PPC_LD32(bullet + 92) != player.owner) return;
    const auto v = (PPCf32x4)ctx.v[127];
    const Vec3 delta{v[3], v[2], v[1]};
    const float length = Length(delta);
    const float fraction = (ctx.r[3] & 255) ? PPC_LDF32(ctx.r[1] + 144) : 1.f;
    if (!(fraction > 0 && fraction <= 1 && length > .001f && std::isfinite(length))) return;
    // 82B36D58 reads the object ID from the first obstruction.
    const uint32_t hit = (ctx.r[3] & 255) ? PPC_LD32(ctx.r[1] + 148) : 0;
    const uint64_t object = hit ? PPC_LD64(hit + 56) : 0;
    Attack(player, {Vector(base, bullet + 32), delta * (1.f / length), length * fraction, 0, false, object});
#ifdef WET_REPLAY
    const auto o = Vector(base, bullet + 32), d = delta * (1.f / length);
    LOGR("WET shot: origin %.3f %.3f %.3f dir %.3f %.3f %.3f reach %.3f object %016llX", o.x, o.y, o.z, d.x, d.y, d.z, length * fraction, (unsigned long long)object);
#endif
}

void WetBodySlash(PPCContext& ctx, uint8_t* base) {
    using namespace wet::contact;
    if (!wet::pc::InteractableRagdolls() || !wet::pc::InGame()) return;
    const auto logic = uint32_t(ctx.r[31]);
    const auto player = Controlled(base);
    if (!player.owner || PPC_LD32(logic + 16) != player.owner) return;
    const auto cone = PPC_LD32(logic + 116) + 3712;
    auto d = Vector(base, cone);
    d.y = 0;
    const auto origin = Vector(base, cone + 32);
    const float reach = std::sqrt(float(PPC_LDF32(cone + 48)));
    const float half = std::abs(float(PPC_LDF32(cone + 56)));
#ifdef WET_REPLAY
    LOGR("WET slash: %08X origin %.3f %.3f %.3f dir %.3f %.3f reach %.3f half %.3f",
         uint32_t(ctx.r[30]), origin.x, origin.y, origin.z, d.x, d.z, reach, half);
#endif
    if (!(Length(d) > .01f && reach > 0 && half > 0)) return;
    // Ordinary combo acquisition can look a full 360 degrees for an AI
    // target. Restrict ground contact to the forward blade sweep.
    const float arc = uint32_t(ctx.r[30]) == 0x8CDCCEB8 ? half : (std::min)(half, 1.4f);
    Attack(player, {origin, d * (1.f / Length(d)), (std::min)(reach, 1.9f), std::cos(arc), true});
}

namespace {
// DeathMsg enables VanishComponent (+105). Its owner and parts are still
// guest-owned. Recheck them on each visit, including after checkpoint loads.
uint32_t Corpse(PPCContext& ctx, uint8_t* base) {
    const auto v = uint32_t(ctx.r[31]);
    if (PPC_LD32(v) != 0x822D0A54 || PPC_LD8(v + 105) != 1 || PPC_LD32(v + 84)) return 0;
    const auto owner = PPC_LD32(v + 16);
    if (!owner || PPC_LD32(owner) != 0x82301E3C) return 0;
    const auto lip = wet::contact::Model(base, owner);
    if (!lip) return 0;

    // ModeledObject's component table (82B1FA10). Require both
    // UnregisterAI (8295EC60) and Targetable::Disable (8290C9F8). Scripts
    // can exempt enemies from either. Leave those and props entirely alone.
    const auto count = PPC_LD32(lip + 72), parts = PPC_LD32(lip + 68);
    if (!parts || count > 128) return 0;
    bool human = false, inactive = false, untargetable = false;
    for (unsigned i = 0; i < count; ++i) {
        const auto c = PPC_LD32(parts + 8 * i + 4);
        if (!c || PPC_LD32(c + 16) != owner) continue;
        switch (PPC_LD32(c)) {
        case 0x822CAC0C: human = true; break; // WetHumanoidLogicComponent
        case 0x822D6934:
            if (PPC_LD32(c + 56)) return 0;
            inactive = true;
            break;
        case 0x822CFC3C:
            if (PPC_LD8(c + 80)) return 0;
            untargetable = true;
            break;
        }
    }
    return human && inactive && untargetable ? owner : 0;
}
}

void WetFallenBody(PPCContext& ctx, uint8_t* base) {
    if (!wet::pc::InteractableRagdolls()) return;
    if (auto owner = Corpse(ctx, base)) wet::contact::PushBody(ctx, base, owner);
}

// The queued path still sends VanishMsg before admission. No edits to
// enemy counters, mission flags, death callbacks or the serialized object.
void WetBodyRoute(PPCContext& ctx, uint8_t* base) {
    if (wet::pc::ForeverRagdolls() && Corpse(ctx, base)) ctx.r[11] = 1;
}

void WetBodyPhysics(PPCContext& ctx, uint8_t* base) {
    // Only preserve limbs when 82914D40 was called by queue admission.
    // The two 112-byte frames place its caller's saved LR at SP + 216.
    if (wet::pc::InteractableRagdolls() && PPC_LD32(ctx.r[1] + 216) == 0x8291C144 &&
        Corpse(ctx, base)) ctx.r[3] = 0;
}

// Three ticks after admission WET normally frees the physics handler.
void WetBodyRelease(PPCContext& ctx, uint8_t* base) {
    if (wet::pc::InteractableRagdolls() && Corpse(ctx, base)) ctx.r[11] = 0;
}

void WetQueuedBody(PPCContext& ctx, uint8_t* base) {
    WetFallenBody(ctx, base);
}

// Relax only the count comparison for the oldest inactive body. Both
// low-memory exits occur earlier. Preserve explicit zero-limit flushes.
void WetBodyLimit(PPCContext& ctx, uint8_t* base) {
    if (!wet::pc::ForeverRagdolls() || !ctx.r[11]) return;
    const auto owner = Corpse(ctx, base);
    if (!owner) return;
#ifdef WET_REPLAY
    static thread_local unsigned samples;
    if (samples++ % 300 == 0)
        LOGR("WET retained: owner %08X agent 0 target 0 enemies %u queue %u limit %u", owner,
             PPC_LD32(0x834E1260), uint32_t(ctx.r[8]), uint32_t(ctx.r[11]));
#endif
    ctx.r[11] = UINT32_MAX;
}
