#pragma once

#include <string>
#include <string_view>
#include <variant>

namespace wet {
// ExternalInterface.call("wetPC", operation [, row [, value]]).
using MenuResult = std::variant<double, std::string>;
MenuResult ExternalCall(std::string_view operation, int row, double value);

// Pointer positions are in the 1280x720 guest viewport. Pass (-1, -1, false) to deactivate.
void Pointer(float x, float y, bool down);
bool PointerActive();
bool Interactive();
bool Carousel();
unsigned MenuShortcut(unsigned state, float x, float y);
}
