#pragma once

namespace wet::aim {
void Configure(unsigned sensitivity, bool invert_y);
void Motion(int dx, int dy);
void Reset();
bool Active();
}
