# Wet: Wetter Edition

<a href="https://recomplauncher.com/game/wet-wetter-edition"><picture><source media="(prefers-color-scheme: dark)" srcset="https://recomplauncher.com/assets/press/launcher/badge-light.svg"><img alt="Get it on RecompLauncher" src="https://recomplauncher.com/assets/press/launcher/badge-dark.svg" height="48"></picture></a>

Play **WET** natively on Windows or Linux with mouse aiming, controller support and a wider view of the action. This unofficial PC recompilation uses [TGP482’s Xbox360XEXRecomp](https://github.com/TGP482/Xbox360XEXRecomp) to translate the game from your own Xbox 360 disc during setup.

**[GitHub releases](https://github.com/linkssy2/Wet-Wetter-Edition/releases)** · **[GitLab releases](https://gitlab.com/linkssy4/wet-wetter-edition/-/releases)** · **[Installation and updates](docs/INSTALL.md)** · **[Controls](CONTROLS.md)** · **[Building from source](BUILDING.md)** · **[Credits](docs/CREDITS.md)**

[![Rubi in an ultrawide courtyard firefight with a keyboard prompt and the frame-time graph](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/ultrawide.jpg)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/ultrawide.jpg)

*Courtyard fight at 1720 × 720 with FOV Scale at 125% and Reticle Size at 200%. Select any screenshot to open it at full size.*

> [!IMPORTANT]
> **You need your own WET Xbox 360 base disc.** Supported title ID `425307DB`, media ID `666E3BB8`, revision 3. No title update is required. The game files, translated game module and shader caches are built locally.

## Start playing

**Using RecompLauncher?** Open [Wet: Wetter Edition](https://recomplauncher.com/game/wet-wetter-edition), choose **Easy Setup** and select your ISO or the folder containing `default.xex`. When setup finishes, **Play** starts WET directly. [Launcher settings and save backups](docs/INSTALL.md#recomplauncher)

**New in 0.1.5** · Standalone launchers check GitHub and GitLab for the newest compatible release. If one service is down, the other can still provide the update. Packages from either host use the same RecompLauncher profile. RecompLauncher handles updates for games it manages.

**Upgrading?** [Back up your saves and settings](docs/INSTALL.md#updates) first. If an older launcher misses the release, download the matching file from either release page. Follow any **Prepare** or **Install** prompt.

On Windows, extract the entire ZIP into a writable folder. On Linux, [make the AppImage executable](docs/INSTALL.md#linux).

| Platform | GitHub download | First run | Direct play |
| --- | --- | --- | --- |
| Windows x64 | [Wet-Wetter-Edition-0.1.5-windows.zip](https://github.com/linkssy2/Wet-Wetter-Edition/releases/download/v0.1.5/Wet-Wetter-Edition-0.1.5-windows.zip) | `WET Launcher.exe` | `Play WET.exe` |
| Linux x86-64-v2 · experimental | [Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage](https://github.com/linkssy2/Wet-Wetter-Edition/releases/download/v0.1.5/Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage) | Open the AppImage | Add `--play` |

If the GitHub download is unavailable, look for the same filename on [GitLab](https://gitlab.com/linkssy4/wet-wetter-edition/-/releases).

1. Open the launcher. To install on a [microSD card or another drive](docs/INSTALL.md#standalone-data), choose **Install folder** on Linux or **Game files → Choose install folder** on Windows. In **Game files**, select your ISO or `default.xex` from a complete, unmodified extracted disc.
2. Choose **Install**. Follow the prompts to verify the disc and start installation. Setup compiles the game and prepares shaders. Leave the launcher open until **Play** appears.
3. Pick **Settings → Game language** before starting. Choose Auto, English, Français, Deutsch, Español or Italiano.
4. Select **Play**. On a fresh profile choose **Create New Game** at the save prompt. Continue through **Story Mode**, or use **Challenge Mode → Points Count** to try any of the 12 chapters separately.

| Windows · disc detected | Linux · ready to play |
| --- | --- |
| [![Windows launcher showing Install, Game Files, Settings and Exit](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/windows-launcher.jpg)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/windows-launcher.jpg) | [![Native Linux launcher showing Play, Game files, Verify files and Settings](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/linux-launcher.png)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/linux-launcher.png) |

The launchers read title artwork from your own verified media. Before setup they can display a built-in fallback. If you interrupt shader preparation, run **Install** again in the same folder to reuse completed work.

## What Wetter Edition adds

### Choose an outfit

Open **Extra Content → Outfits** from the main menu. Choose **Default**, **Tortured**, **Workout** or **Wounded** and confirm. **Equipped** marks the saved choice. Workout and Wounded are reconstructions using the models and textures from your own disc. Outfits change gameplay only. Prerecorded scenes keep their original appearance.

### Aim, dive and switch devices

Aim with the mouse and fire with left click. Jump with **Space**, slide with **C**, use the sword with **R** and interact with **F**. Move the mouse or use the controller to switch prompts. **Gameplay → Controller** lets you choose Xbox, PlayStation or Switch prompts and swap face buttons. Change bindings under **Options → Keyboard & Mouse**.

| Dive through a firefight | Freefall |
| --- | --- |
| [![A dive and multiplier during the fountain fight with the optional frame graph](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/dive.jpg)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/dive.jpg) | [![Rubi fires while falling through burning wreckage](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/freefall.jpg)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/freefall.jpg) |

### Tune the picture

Open **Options → Graphics** from the main menu or while paused. Choose **Apply** to keep changes. Unconfirmed display changes revert after 15 seconds.

- **Rendering** controls resolution scale, MSAA and filtering. Fresh installations use native resolution (100% scale) with MSAA off. Windows supports Direct3D 12, Direct3D 11 and Vulkan. Linux uses Vulkan.
- **View & Effects** lets you choose **Display** for the current aspect ratio, change FOV Scale from 75% to 150% and adjust Reticle Size from 50% to 200%. Health and ammunition move toward the edges on ultrawide displays while aiming stays centered.
- Turn **Film Grain** off to remove grain, scratches, film flicker and HUD movement during normal gameplay. Press **F2** to toggle the FPS counter and frame-time graph.

| View & Effects | Body Physics |
| --- | --- |
| [![Pause menu with reticle size, film grain, aspect ratio and FPS settings](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/view-effects.jpg)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/view-effects.jpg) | [![Body Physics settings with controller prompts and both ragdoll options enabled](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/body-physics.jpg)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/body-physics.jpg) |

### Physics and sound

- **Interactable Ragdolls** lets you move fallen enemies by walking into them, firing at them or using the sword. Enable it before a fight. **Forever Ragdolls** keeps eligible bodies in the current area. Checkpoint reloads, scripted cleanup and memory limits can still remove them. Both options start off. Two independent motion sliders range from 0% to 200%.
- **Audio → Output** offers Auto, Stereo, 5.1 Surround, 7.1 Expanded and Mono. Expanded 7.1 distributes the two 5.1 surround channels across the side and rear pairs. Adjust master volume under **Audio** or change music, speech and effects separately under **Mix & Subtitles**.

| Speaker layout | Boneyard challenge |
| --- | --- |
| [![Speaker options with 5.1 Surround selected](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/surround.jpg)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/surround.jpg) | [![An F key prompt at the start of a Boneyard challenge](https://github.com/linkssy2/Wet-Wetter-Edition/raw/screenshots/boneyard.jpg)](https://github.com/linkssy2/Wet-Wetter-Edition/blob/screenshots/boneyard.jpg) |

## Updates and feedback

- **RecompLauncher** manages updates. [Back up your saves before updating and restore them after setup](docs/INSTALL.md#recomplauncher).
- **Windows** users on 0.1 need to [install the new ZIP in a separate folder and restore their saves](docs/INSTALL.md#windows-from-01). The 0.1 launcher cannot detect the new `-windows.zip` filename.
- **Linux** users on 0.1 need to [move their saves to the AppImage data folder](docs/INSTALL.md#linux-from-01). The old launcher cannot install an AppImage.

Windows tests covered early combat. Native Linux and the Windows build under Proton reached Chapter 1 gameplay, pause and resume in WSL2 with software Vulkan. Both had long delays entering the scene. These checks do not measure performance on a physical Linux GPU. Hardware graphics and audio on Linux, Steam Deck and full story progression still need testing.

[Report a problem](https://github.com/linkssy2/Wet-Wetter-Edition/issues) with the chapter, steps to reproduce, operating system, GPU, renderer, resolution and input device. Use [one-run diagnostics](docs/INSTALL.md#diagnostics) to collect a log if needed. Remove personal details before sharing. Keep disc images, installed game files, saves and credentials private.

## Credits

**Artificial Mind & Movement** developed WET and **Bethesda Softworks** published it. Thanks to **TGP482** for Xbox360XEXRecomp, the **RexLiveless** contributors for the Guide, **pafuhana1213** for KawaiiPhysics and **elripalda** for RecompLauncher. See [credits and notices](docs/CREDITS.md) for details. This independent fan project is unaffiliated with the original developers and publishers.
