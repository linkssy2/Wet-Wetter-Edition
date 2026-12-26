#pragma once

namespace wet::view {
constexpr float Native = 16.f / 9;
void Install();
float Aspect();
float FovScale();
void Activate(float aspect);
void Resize(unsigned width, unsigned height);
void StateChanged(unsigned state);
float PresentAspect();
}
