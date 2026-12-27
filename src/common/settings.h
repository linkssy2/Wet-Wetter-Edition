#pragma once
#include "app/app.h"

namespace wet::pc {
std::vector<app::Option> Options();
void LoadSettings(const void* table);
void SaveSettings(void* table);
void InitSettings();
bool ShowFps();
bool FilmGrain();
uint32_t FovPercent();
uint32_t ReticlePercent();
uint32_t AspectMode(); // 16:9, display, 21:9, 32:9
uint32_t ChestMotion();
uint32_t ButtMotion();
uint32_t Outfit();
bool InteractableRagdolls();
bool ForeverRagdolls();
void ToggleFps();
uint32_t Binding(unsigned button);
bool Capture(unsigned vk);
bool SettingsOpen();
bool ListeningForBinding();
void SettingsBack();
void SettingsAdjust(int direction);
#ifndef _WIN32
void DisplayTick();
#endif
void SettingsUpdate();
}
