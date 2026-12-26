#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>

// Adapted from Darkwatch's character_secondary.cpp and KawaiiPhysics
// SimulateModifyBones (pafuhana1213, MIT, see licenses/KawaiiPhysics.txt).
// KawaiiPhysics-SB revision 7e7eddb843fa12986a42b93b1af73e24abe9318a.
namespace wet::secondary {
struct Vec3 { float x = 0, y = 0, z = 0; };
inline Vec3 operator+(Vec3 a, Vec3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline Vec3 operator-(Vec3 a, Vec3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline Vec3 operator*(Vec3 a, float k) { return {a.x * k, a.y * k, a.z * k}; }
inline float Dot(Vec3 a, Vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline float Length(Vec3 v) { return std::sqrt(Dot(v, v)); }

using Points = std::array<Vec3, 4>; // left/right chest, left/right hip

// Use Motion<2> and Motion<2, true> when chest and hips update independently.
template<std::size_t Count = 4, bool Hip = false>
class Motion {
    using Pose = std::array<Vec3, Count>;
    struct Spring { Vec3 anchor, offset, velocity; };
    std::array<Spring, Count> springs{};
    Pose lastAnchors{}, lastRests{};
    double pending = 0;
    bool ready = false;

    // Keep the animated radius and limit the swing to 30 degrees.
    static Vec3 Project(Vec3 offset, Vec3 rest) {
        const float radius = Length(rest), length = Length(rest + offset);
        if (radius <= 1e-6f || length <= 1e-6f) return {};
        const auto projected = (rest + offset) * (radius / length);
        constexpr float axialLimit = .8660254038f;
        const float axial = Dot(projected, rest) / radius;
        if (axial >= radius * axialLimit) return projected - rest;
        const auto tangent = projected - rest * (axial / radius);
        const float side = Length(tangent);
        return side > 1e-6f ? rest * (axialLimit - 1.f) + tangent * (.5f * radius / side) : Vec3{};
    }

    static Vec3 RestAt(Vec3 a, Vec3 b, float t) {
        const Vec3 direction = a + (b - a) * t;
        const float length = Length(direction);
        if (length <= 1e-6f) return b;
        const float radius = Length(a);
        return direction * ((radius + (Length(b) - radius) * t) / length);
    }

    static void Step(Spring& s, Vec3 anchor, Vec3 rest, bool hip) {
        constexpr float h = 1.f / 240.f;
        // Darkwatch's standard response, converted from 60 Hz to each substep.
        const float damping = hip ? .095f : .12f;
        const float stiffness = hip ? .014f : .018f;
        const float inertia = hip ? .04f : .075f;
        const float retain = std::pow(1.f - damping, 60.f * h);
        const float attraction = std::pow(1.f - stiffness, 60.f * h);
        const Vec3 previous = s.offset;
        const Vec3 next = previous + s.velocity * (h * retain) - (anchor - s.anchor) * inertia;
        s.offset = Project(next * attraction, rest);
        s.velocity = (s.offset - previous) * (1.f / h);
        s.anchor = anchor;
    }

public:
    void Reset() { *this = {}; }

    // Supply unmodified animated positions and pivot-to-point vectors in the
    // same space, in metres. Add the returned offsets to the original pose.
    // A repeated pose (dt == 0 seconds) only refreshes the output constraints.
    Pose Advance(const Pose& anchors, const Pose& rests, float dt) {
        bool reset = !ready || !std::isfinite(dt) || dt < 0 || dt > .15f || (dt > 0 && dt < 1e-6f);
        for (unsigned i = 0; i < springs.size(); ++i) {
            if (!std::isfinite(Dot(anchors[i], anchors[i])) || !std::isfinite(Dot(rests[i], rests[i]))) {
                Reset();
                return {};
            }
            if (Length(anchors[i] - springs[i].anchor) > .75f) reset = true;
        }
        if (reset) {
            Reset();
            ready = true;
            lastAnchors = anchors;
            lastRests = rests;
            for (unsigned i = 0; i < springs.size(); ++i) springs[i].anchor = anchors[i];
            return {};
        }
        if (dt > 0) {
            constexpr double tick = 1. / 240.;
            double next = tick - pending;
            unsigned steps = 0;
            while (next <= dt + 1e-8 && steps < 37) {
                const float t = std::clamp(float(next / dt), 0.f, 1.f);
                for (unsigned i = 0; i < springs.size(); ++i) {
                    const Vec3 anchor = lastAnchors[i] + (anchors[i] - lastAnchors[i]) * t;
                    Step(springs[i], anchor, RestAt(lastRests[i], rests[i], t), Hip || i >= 2);
                }
                next += tick;
                ++steps;
            }
            pending = (std::max)(0., pending + dt - steps * tick);
            lastAnchors = anchors;
            lastRests = rests;
        }
        Pose result;
        for (unsigned i = 0; i < springs.size(); ++i) result[i] = Project(springs[i].offset, rests[i]);
        return result;
    }
};
} // namespace wet::secondary
