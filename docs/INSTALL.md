# Installing Wet: Wetter Edition 0.1

[Windows player guide](../tools/release/Read%20me.md) · [Linux player guide](../linux/README.md) · [Controls](../CONTROLS.md) · [Troubleshooting](#troubleshooting)

## Before installing

Use a writable folder. Keep the original disc image and any existing saves backed up. Check that you have the Xbox 360 base disc with title ID `425307DB`, media ID `666E3BB8`, revision 3. The launcher checks the files before building. Give setup one ISO or a complete extracted disc folder containing `default.xex`.

Download the [Windows ZIP](https://github.com/linkssy2/Wet-Wetter-Edition/releases/download/v0.1/WET-Windows.zip) or [Linux ZIP](https://github.com/linkssy2/Wet-Wetter-Edition/releases/download/v0.1/WET-Linux.zip) and the matching `.sha256` file from the [0.1 release](https://github.com/linkssy2/Wet-Wetter-Edition/releases/tag/v0.1). In PowerShell compare the output of `Get-FileHash .\WET-Windows.zip -Algorithm SHA256` with the Windows checksum. On Linux run `sha256sum -c WET-Linux.zip.sha256` from the download folder.

## Windows

1. Extract `WET-Windows.zip` and open the resulting `WET-Windows` folder. Keep `game`, `support`, `assets`, both executables and `recomplauncher.json` together.
2. Put your ISO in `assets` and open **WET Launcher.exe**. To select your files elsewhere, use **Game files → Choose ISO or extracted game** in the launcher.
3. Select **Install**, then confirm **Install** after verification. Setup prepares Direct3D 12, Direct3D 11 and Vulkan shaders. It also prepares pipelines on supported Direct3D 12 systems.
4. Choose **Play**. You can use **Play WET.exe** after the first installation. To exit in game, choose **Quit to Desktop** and confirm.

## Linux

Use an x86-64-v2 processor, Vulkan 1.3 driver, Python 3.10 or later, GTK 3 and PyGObject. Extract with `unzip` to a Linux filesystem that allows executables. Open the `WET-Linux` directory, place the ISO in `assets`, run `./WET.sh` and choose **Install**. The launcher prepares Vulkan shaders. Start with **Play** or run `"./Play WET.sh"` directly. The [Linux guide](../linux/README.md) covers terminal setup and restoring executable permissions.

## Updates

Close the game and back up `game/hdd` and `game/settings.toml` before updating. Public updates require no GitHub account or token.

**Coming from a 0.1 test build?** The launcher skips same-version releases, and early offline builds have no update feed. Extract the public ZIP into a **new folder** and install from your disc. With the game and launcher closed, copy your backed-up `game/hdd` and `game/settings.toml` into the same locations in the new installation. Keep the old installation until your saves load correctly.

**For future versions**, use the standalone launcher or let RecompLauncher manage installations it created.

1. Select **Settings → Check for updates**. The launcher looks for a newer stable build for your platform. Drafts, prereleases and older versions are skipped.
2. Choose **Install** on the offer. The launcher verifies the downloaded ZIP against GitHub's SHA-256 digest and checks its file inventory before replacing program files. It then restarts.
3. If **Prepare** appears, choose it to rebuild using the installed files. Your disc data, saves, preferences and learned shader caches stay local.

## Troubleshooting

- **Installation stopped** — Run Install again in the same directory. Completed shaders and verified game code can be reused. The launcher checks the original data before replacing files.
- **Game files fail verification** — Check the revision and select a single unmodified source. Move damaged files aside before retrying. New installs put the disc in `assets/installed/disc` and generated menus and shader inputs in `assets/installed/pc`.
- **Low frame rate** — Start with 100% scale and 2× MSAA. Higher scales and multisampling increase GPU memory use. New effects can cause a brief pause on first use.
- **Update could not be verified** — Retry from the launcher. Preserve any locally edited program files separately and restore their original versions before updating.

## Diagnostics

On Windows open **Settings → Diagnostics for the next game**, play until the issue occurs and close WET. On Linux run `./WET.sh --play --diagnostics`. Check `game/logs/wet.log` after that session. Normal play keeps diagnostic traces off. Setup, updates and errors can produce separate logs.

Include the edition version, operating system, graphics driver and renderer, chapter, action and whether the problem repeats. For sound issues include your speaker layout. Redact private details from logs. [Open an issue](https://github.com/linkssy2/Wet-Wetter-Edition/issues).
