# Wet: Wetter Edition

An unofficial native PC recompilation of **WET** for Windows and Linux, built with [Xbox360XEXRecomp](https://github.com/TGP482/Xbox360XEXRecomp). Aim with a mouse, switch to a controller during play, and adjust the camera, display and audio from the game's Options menu.

[Releases](https://github.com/linkssy2/Wet-Wetter-Edition/releases) · [Windows guide and controls](tools/release/Read%20me.md) · [Linux guide](linux/README.md) · [Building from source](BUILDING.md)

> **Bring your own Xbox 360 copy of WET.** Setup verifies the base disc with title ID `425307DB`, media ID `666E3BB8`, revision 3. No title update is required. Game content and the compiled game module stay on your computer.

## Play version 0.1

Choose the portable ZIP for your platform. Extract the entire folder somewhere writable, put the ISO in `assets`, then open the launcher. Choose **Install** and follow the verification prompts. Leave the launcher open while it builds the game and prepares shaders. A later install in the same folder can reuse completed work.

| Platform | Download | Install and configure | Play after setup |
| --- | --- | --- | --- |
| Windows x64 | `WET-Windows.zip` | `WET Launcher.exe` | `Play WET.exe` |
| Linux x86-64 | `WET-Linux.zip` | `./WET.sh` | `./Play WET.sh` |

Linux requires Vulkan 1.3, an x86-64-v2 CPU and Python 3.10 or later. The graphical launcher also uses GTK 3 and PyGObject. Back up `game/hdd` and `game/settings.toml` before switching installations.

## In the game

- **Keyboard & Mouse** lets you adjust aiming and rebind controls. The prompts follow the device you use. Start with WASD to move, left click to fire, R for the sword and F to interact.
- **Graphics** includes resolution scaling, MSAA, filtering, ultrawide framing, adjustable FOV and reticle size. Turn off Film Grain for a steady HUD. Press F2 for the frame-time graph.
- **Body Physics** includes separate motion sliders and optional ragdoll interaction. Enable it before a fight to move fallen enemies by walking into them, shooting them or swinging the sword. Scenes and checkpoints can clear bodies.
- **Audio** offers stereo, 5.1, expanded 7.1 and mono output.
- **Challenge Mode → Points Count** lets you try any of the 12 chapters without changing story progress.

## Test status

This is a private 0.1 build. Standalone update checks are disabled. Windows playtesting covered the opening fights and a checkpoint reload. The native Linux build reached the title screen under WSL with software Vulkan and simulated audio. Physical Linux hardware, Proton and full campaign progression still need testing.

## Credits

Thanks to [TGP482 and Xbox360XEXRecomp](sdk/README.md), the [RexLiveless contributors](third_party/rexliveless/README.md) and [pafuhana1213 for KawaiiPhysics](licenses/KawaiiPhysics.txt). See the [SDK notices](sdk/THIRD_PARTY.txt), [dependency licenses](licenses/) and [local build requirements](third_party/SOURCE_REQUIRED.md). This project is unaffiliated with the original game's developers and publishers.
