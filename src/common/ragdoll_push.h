#pragma once
#include "kernel/kernel.h"
#include "pc.h"
#include "ragdoll_contact.h"

namespace wet::contact {
inline Vec3 Vector(uint8_t* base, uint32_t p) {
    return {float(PPC_LDF32(p)), float(PPC_LDF32(p + 4)), float(PPC_LDF32(p + 8))};
}
// GetPhysicBody (82B23CA8) resolves the model directly for spawned
// actors and through a handle for actors placed in the level.
inline uint32_t Model(uint8_t* base, uint32_t owner) {
    auto valid = [](uint32_t p, uint32_t last) {
        return p >= 0x10000 && !(p & 3) && p <= UINT32_MAX - last &&
               mem::IsCommitted(p) && mem::IsCommitted(p + last);
    };
    uint32_t model = PPC_LD32(owner + 60);
    if (!(PPC_LD32(owner + 64) & 0x80000000u)) {
        if (!valid(model, 20)) return 0;
        model = PPC_LD32(model + 20);
    }
    return valid(model, 180) && PPC_LD32(model) == 0x8230257C ? model : 0;
}

struct Player {
    uint32_t game, owner;
    double time;
};
inline Player Controlled(uint8_t* base) {
    auto read = [base](uint32_t p) -> uint32_t {
        return p >= 0x10000 && !(p & 3) && mem::IsCommitted(p) ? PPC_LD32(p) : 0;
    };
    // 82955570 GetActivePlayerActor, 82955724 controlled GameObject.
    const auto game = read(0x834FB234), manager = read(0x834B9E08);
    const auto id = read(manager + 68);
    const auto begin = read(manager + 20), end = read(manager + 24);
    if (!game || !mem::IsCommitted(game + 192) || !mem::IsCommitted(game + 196) ||
        id == UINT32_MAX || !begin || end <= begin || end - begin > 16 || (end - begin) % 4) return {};
    for (auto p = begin; p < end; p += 4) {
        const auto actor = read(p), player = read(actor + 36);
        if (actor && read(actor + 8) == id && player && read(read(player) + 112) == 0x82B1E818)
            return {game, player, PPC_LDF64(game + 192)};
    }
    return {};
}

// All three hooks run on the game thread. Remember the clipped path and
// nearest owner's identity for one game tick, never a guest physics handle.
struct Pending {
    Player source;
    Strike strike;
    double scanned = -1;
    float best = Miss;
    uint32_t nearest = 0;
};
inline thread_local std::array<Pending, 16> attacks;
inline void Attack(Player player, Strike strike) {
    static thread_local unsigned next;
    attacks[next++ % attacks.size()] = {player, strike};
}

struct Limb {
    uint32_t rb = 0, hk = 0;
    float score = Miss;
};

inline void PushBody(PPCContext& ctx, uint8_t* base, uint32_t owner) {
    struct Sample {
        Player player;
        Vec3 feet, forward;
        float speed, step;
    };
    static thread_local Sample movement{};
    if (!pc::InGame()) {
        movement = {};
        attacks = {};
        return;
    }
    const auto player = Controlled(base);
    if (!player.owner || player.owner == owner) return;
    const auto now = player.time;
    PPCContext call = ctx;
    const bool same = movement.player.owner == player.owner && movement.player.game == player.game;
    if (!same || now != movement.player.time) {
        const auto p = uint32_t(kernel::CallGuest(call, 0x82B1E818, {player.owner}));
        if (!p || !mem::IsCommitted(p) || !mem::IsCommitted(p + 8)) return;
        const auto feet = Vector(base, p);
        const float dt = float(now - movement.player.time);
        auto step = feet - movement.feet;
        movement = {player, feet, {}, 0, 0};
        if (same && dt > 0 && dt < .2f && std::abs(step.y) < .45f) {
            step.y = 0;
            const float distance = Length(step);
            if (distance > .0001f && distance < .75f) {
                movement.forward = step * (1.f / distance);
                movement.step = distance;
                movement.speed = (std::min)(3.8f, distance / dt);
            }
        }
    }
    const auto feet = movement.feet, forward = movement.forward;
    std::array<Pending*, attacks.size()> active;
    unsigned nactive = 0;
    for (auto& a : attacks) {
        if (!a.source.owner) continue;
        const auto age = now - a.source.time;
        const double delay = a.strike.sword ? .11 : 0;
        if (a.source.game != player.game || a.source.owner != player.owner ||
            !(age >= 0 && age < delay + .12)) {
            a = {};
        } else if (age >= delay) {
            if (a.scanned < 0) a.scanned = now;
            if (a.scanned == now || a.nearest == owner) active[nactive++] = &a;
        }
    }
#ifdef WET_REPLAY
    struct Trace { uint32_t owner; double next; };
    static thread_local Trace traces[128]{};
    auto& slot = traces[(owner >> 5) % 128];
    const bool trace = slot.owner != owner || now >= slot.next || now < slot.next - .5;
    if (trace) slot = {owner, now + .5};
#else
    constexpr bool trace = false;
#endif
    if (!movement.speed && !trace && !nactive) return;

    auto read = [base](uint32_t p) -> uint32_t {
        return p >= 0x10000 && !(p & 3) && mem::IsCommitted(p) ? PPC_LD32(p) : 0;
    };
    // Resolve every modeled part through 82B1FCD8, including indirect parts.
    const auto model = Model(base, owner);
    if (!model) return;
    const auto parts = read(model + 180);
    if (parts > 64 || read(read(owner) + 192) != 0x82B23CA8) return;
    std::array<Limb, 3> walk{};
    std::array<Limb, attacks.size()> hits{};
#ifdef WET_REPLAY
    unsigned count = 0;
    Vec3 root{};
    float distance = Miss;
#endif
    for (unsigned part = 0; part < parts; ++part) {
        const auto physics = uint32_t(kernel::CallGuest(call, 0x82B23CA8, {owner, part}));
        if (!physics) continue;
        const auto sentinel = physics + 28;
        unsigned nodes = 0;
        for (auto n = read(sentinel); n && n != sentinel && nodes++ < 64; n = read(n)) {
            const auto rb = read(n - 4);
            if (!rb || read(read(rb) + 24) != 0x82E62650) continue;
            const auto hk = read(rb + 212);
            if (!hk || !mem::IsCommitted(hk + 304) || !mem::IsCommitted(hk + 424)) continue;
            if (read(rb + 296) != 1 || read(rb + 44) != 2 || !read(rb + 48)) continue;
            const auto center = Vector(base, hk + 304);
#ifdef WET_REPLAY
            if (!count) root = center;
            distance = (std::min)(distance, Length(center - feet));
            ++count;
#endif
            if (movement.speed) {
                Limb candidate{rb, hk, WalkScore(center, feet, forward, movement.step)};
                for (auto& limb : walk) {
                    if (limb.rb == candidate.rb) break;
                    if (candidate.score < limb.score) std::swap(limb, candidate);
                }
            }
            for (unsigned i = 0; i < nactive; ++i) {
                const auto score = active[i]->strike.Score(center, PPC_LD64(rb + 56));
                if (score < hits[i].score) hits[i] = {rb, hk, score};
            }
        }
    }
#ifdef WET_REPLAY
    if (trace)
        LOGR("WET body: owner %08X parts %u dynamic %u center %.3f %.3f %.3f feet %.3f %.3f %.3f near %.3f enemies %u",
             owner, parts, count, root.x, root.y, root.z, feet.x, feet.y, feet.z, distance, PPC_LD32(0x834E1260));
#endif
    // Use native ApplyImpulse to lock the world and wake sleeping limbs.
    auto push = [&](Limb limb, Vec3 direction, float target, float limit, const char* kind) {
        if (!limb.rb) return;
        const float invMass = PPC_LDF32(limb.hk + 412);
        const float speed = Dot(Vector(base, limb.hk + 416), direction);
        if (!(invMass > .005f && invMass < 50.f && speed > -12.f && speed < target - .08f)) return;
        const float impulse = (std::min)(limit, (target - speed) / invMass);
        const auto v = direction * impulse;
        call.v[1] = (PPCVec)PPCf32x4{0, v.z, v.y, v.x};
        kernel::CallGuest(call, 0x82C24338, {limb.rb});
#ifdef WET_REPLAY
        LOGR("WET impact: %s owner %08X rb %08X impulse %.3f speed %.3f -> %.3f enemies %u",
             kind, owner, limb.rb, impulse, speed, Dot(Vector(base, limb.hk + 416), direction),
             PPC_LD32(0x834E1260));
#endif
    };
    for (unsigned i = 0; i < nactive; ++i) {
        auto& a = *active[i];
        if (a.scanned == now) {
            if (hits[i].score < a.best) {
                a.best = hits[i].score;
                a.nearest = owner;
            }
        } else {
#ifdef WET_REPLAY
            if (hits[i].rb && !a.strike.sword)
                LOGR("WET shot contact: matched object %u", unsigned(a.strike.hitObject &&
                     a.strike.hitObject == PPC_LD64(hits[i].rb + 56)));
#endif
            auto d = a.strike.direction;
            const bool sword = a.strike.sword;
            d.y = sword ? .42f : (std::max)(.22f, d.y);
            push(hits[i], d * (1.f / Length(d)), sword ? 6.f : 5.f,
                 sword ? 38.f : 24.f, sword ? "sword" : "shot");
            a = {};
        }
    }
    for (auto limb : walk)
        push(limb, forward * .97f + Vec3{0, .24f, 0}, movement.speed, 16.f, "walk");
}
}
