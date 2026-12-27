# Installing Wet: Wetter Edition 0.1.1

[Windows player guide](../tools/release/Read%20me.md) · [Linux player guide](../linux/README.md) · [Controls](../CONTROLS.md) · [Troubleshooting](#troubleshooting)

## Before installing

Use a writable folder. Keep the original disc image and any existing saves backed up. Check that you have the Xbox 360 base disc with title ID `425307DB`, media ID `666E3BB8`, revision 3. The launcher checks the files before building. Give setup one ISO or a complete extracted disc folder containing `default.xex`.

Download the [Windows ZIP](https://github.com/linkssy2/Wet-Wetter-Edition/releases/download/v0.1.1/Wet-Wetter-Edition-0.1.1.zip) or [Linux tar.gz](https://github.com/linkssy2/Wet-Wetter-Edition/releases/download/v0.1.1/Wet-Wetter-Edition-0.1.1.tar.gz). Compare the output of `Get-FileHash .\Wet-Wetter-Edition-0.1.1.zip -Algorithm SHA256` in PowerShell or `sha256sum Wet-Wetter-Edition-0.1.1.tar.gz` on Linux with the SHA-256 printed in the [release notes](https://github.com/linkssy2/Wet-Wetter-Edition/releases/tag/v0.1.1).

## RecompLauncher

Install [Wet: Wetter Edition](https://recomplauncher.com/game/wet-wetter-edition) for Windows or Linux. In **Easy Setup**, select your ISO or the complete extracted disc folder. Leave setup running while it checks the files, builds the game and prepares shaders. A matching [Redump disc image](https://github.com/libretro/libretro-database/blob/75b018f679a938334ef4e3c4981e53ecfa6341fc/metadat/redump/Microsoft%20-%20Xbox%20360.dat#L24332-L24336) is 7,838,695,424 bytes with CRC32 `821080cf`. An extracted disc folder uses the same file checks without the ISO badge.

**Play** opens the game directly. Adjust display, graphics, audio, controller, mouse and language options on the game's page or in WET. Rebind keys inside WET. On Windows, choose your renderer in the game. Linux uses Vulkan.

Big Picture starts a windowed game in borderless mode and keeps the desktop preference for next time. RecompLauncher manages updates. If it asks you to build again, it can reuse the installed disc files. If setup was interrupted, start it again. Keep your original copy backed up for repairs.

**Upgrading from 0.1 in RecompLauncher** · Create a save backup before updating. If setup asks for your disc again, select it to build in the new folder. Restore the backup after setup, then check your campaign before removing any old installation.

RecompLauncher supplies the `recompdata` folder. Setup keeps its own verified copy in `recompdata/assets/installed`. Backups cover the campaign, local profile, local achievements and `recompdata/settings.toml` in the original order. Sign in to use cloud saves. The Guide account, game files and caches stay local. **Open Logs Folder** opens `recompdata/logs`.

## Standalone data

The Windows ZIP and Linux tarball keep the original portable layout by default. To use a separate folder, set `WET_DATA` to the same absolute writable directory before setup and each launch. Choose an empty folder on a drive that allows executables. This directory holds `settings.toml`, `hdd`, `cache`, `logs`, `assets/installed` and the compiled game. Back up `hdd` and `settings.toml` before moving. `RECOMPLAUNCHER_DATA` takes priority when both variables are set.

## Windows

1. Extract `Wet-Wetter-Edition-0.1.1.zip` and open the resulting `Wet-Wetter-Edition-0.1.1` folder. Keep `game`, `support`, `assets`, both executables and `recomplauncher.json` together.
2. Put your ISO in `assets` and open **WET Launcher.exe**. To select your files elsewhere, use **Game files → Choose ISO or extracted game** in the launcher.
3. Select **Install**, then confirm **Install** after verification. Setup prepares Direct3D 12, Direct3D 11 and Vulkan shaders. It also prepares pipelines on supported Direct3D 12 systems.
4. Choose **Play**. You can use **Play WET.exe** after the first installation. To exit in game, choose **Quit to Desktop** and confirm.

## Linux

Use an x86-64-v2 processor, Vulkan 1.3 driver, Python 3.10 or later, GTK 3 and PyGObject.

**AppImage** · Run `chmod +x Wet-Wetter-Edition-0.1.1-Linux-x86_64.AppImage` and open it. Choose **Game files** to select the disc and **Install**. Launch again with **Play** or `--play`. Data defaults to `$XDG_DATA_HOME/Wet-Wetter-Edition` or `~/.local/share/Wet-Wetter-Edition`. To update, replace the AppImage and keep your data folder. If FUSE is unavailable, run with `--appimage-extract-and-run` or use the tarball.

**Tarball** · Extract with `tar -xzf Wet-Wetter-Edition-0.1.1.tar.gz` to a Linux filesystem that allows executables. Open the `Wet-Wetter-Edition-0.1.1` directory, place the ISO in `assets`, run `./WET.sh` and choose **Install**. The launcher prepares Vulkan shaders. Start with **Play** or run `"./Play WET.sh"` directly. The [Linux guide](../linux/README.md) covers terminal setup and restoring executable permissions.

## Updates

Close the game and back up `game/hdd` and `game/settings.toml` before updating. Public updates require no GitHub account or token.

**Did you download an unversioned 0.1 archive?** Those early launchers may look for old filenames or have no update feed. If the launcher cannot find 0.1.1, extract it into a **new folder** and install from your disc. With both launchers and the game closed, copy your backed-up `game/hdd` and `game/settings.toml` into the same locations in the new installation. Keep the old installation until your saves load correctly.

**Updating from the versioned 0.1 release** keeps your existing folder, even if its name still ends in `0.1`. Let RecompLauncher manage installations it created. For standalone installations, follow these steps.

1. Select **Settings → Check for updates**. The launcher looks for a newer stable build for your platform. Drafts, prereleases and older versions are skipped.
2. Choose **Install** on the offer. The launcher verifies the downloaded archive against GitHub's SHA-256 digest and checks its file inventory before replacing program files. It then restarts.
3. Choose **Prepare** when prompted. Both platforms need to prepare the game for the new runtime. Your disc data, saves, preferences and learned shader caches stay local. If Linux asks for a source, choose `assets/installed/disc/default.xex` under **Game files**.

## Troubleshooting

- **Installation stopped** — Run Install again in the same directory. Completed shaders and verified game code can be reused. The launcher checks the original data before replacing files.
- **Game files fail verification** — Check the revision and select a single unmodified source. Move damaged files aside before retrying. New installs put the disc in `assets/installed/disc` and generated menus and shader inputs in `assets/installed/pc`.
- **Low frame rate** — Start with 100% scale and 2× MSAA. Higher scales and multisampling increase GPU memory use. New effects can cause a brief pause on first use.
- **Update could not be verified** — Retry from the launcher. Preserve any locally edited program files separately and restore their original versions before updating.

## Diagnostics

On Windows open **Settings → Diagnostics for the next game**, play until the issue occurs and close WET. On Linux run `./WET.sh --play --diagnostics`. Check `game/logs/wet.log` after that session. The previous three reports are kept as `wet.1.log` through `wet.3.log` alongside the current log. Normal play keeps diagnostic traces off. Setup, updates and errors can produce separate logs.

Include the edition version, operating system, graphics driver and renderer, chapter, action and whether the problem repeats. For sound issues include your speaker layout. Redact private details from logs. [Open an issue](https://github.com/linkssy2/Wet-Wetter-Edition/issues).
