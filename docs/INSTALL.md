# Installing Wet: Wetter Edition 0.1.5

[Windows player guide](../tools/release/Read%20me.md) · [Linux player guide](../linux/README.md) · [Controls](../CONTROLS.md) · [Troubleshooting](#troubleshooting)

## Before installing

Use a writable folder. Keep the original disc image and any existing saves backed up. Check that you have the Xbox 360 base disc with title ID `425307DB`, media ID `666E3BB8`, revision 3. The launcher checks the files before building. Give setup one ISO or a complete extracted disc folder containing `default.xex`.

Compare your download’s SHA-256 with the 0.1.5 release notes on [GitHub](https://github.com/linkssy2/Wet-Wetter-Edition/releases) or [GitLab](https://gitlab.com/linkssy4/wet-wetter-edition/-/releases). Use `Get-FileHash .\Wet-Wetter-Edition-0.1.5-windows.zip -Algorithm SHA256` in PowerShell or `sha256sum Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage` on Linux.

## RecompLauncher

Install [Wet: Wetter Edition](https://recomplauncher.com/game/wet-wetter-edition) for Windows or Linux. In **Easy Setup**, select your ISO or the complete extracted disc folder. Leave setup running while it checks the files, builds the game and prepares shaders. A matching [Redump disc image](https://github.com/libretro/libretro-database/blob/75b018f679a938334ef4e3c4981e53ecfa6341fc/metadat/redump/Microsoft%20-%20Xbox%20360.dat#L24332-L24336) is 7,838,695,424 bytes with CRC32 `821080cf`. An extracted disc folder uses the same file checks without the ISO badge.

**Play** opens the game directly. Adjust display, graphics, audio, controller, mouse and language options on the game's page or in WET. Rebind keys inside WET. On Windows, choose your renderer in the game. Linux uses Vulkan.

Big Picture starts a windowed game in borderless mode and keeps the desktop preference for next time. RecompLauncher manages updates. If it asks you to build again, it can reuse the installed disc files. If setup was interrupted, start it again. Keep your original copy backed up for repairs.

**Upgrading from 0.1 in RecompLauncher** · Create a save backup before updating. If setup asks for your disc again, select it to build in the new folder. Restore the backup after setup, then check your campaign before removing any old installation.

RecompLauncher supplies the `recompdata` folder. Setup keeps its own verified copy in `recompdata/assets/installed`. Backups cover the campaign, local profile, local achievements and `recompdata/settings.toml` in the original order. Sign in to use cloud saves. The Guide account, game files and caches stay local. **Open Logs Folder** opens `recompdata/logs`.

## Standalone data

Windows keeps saves and settings in `game` by default. The Linux AppImage stores its data under `$XDG_DATA_HOME/Wet-Wetter-Edition`, normally `~/.local/share/Wet-Wetter-Edition`.

To install on an SD card or another drive, choose the destination before **Install**.

- **Steam Deck and Linux** · Open the AppImage in Desktop Mode and choose **Install folder → Browse**. Select the mounted card and confirm **Use folder**. If the card is missing from the sidebar, see [Steam Deck and SD cards](../linux/README.md#steam-deck-and-sd-cards).
- **Windows** · Open **WET Launcher.exe → Game files → Choose install folder**, select the drive or folder and confirm.

Selecting a parent folder creates a dedicated `Wet-Wetter-Edition` subfolder. The launcher also recognizes an existing WET data folder. The selected drive must allow writing and execution. The choice persists for direct play. The program stays in its original location. The chosen folder holds `settings.toml`, `hdd`, `cache`, `logs`, `assets/installed` and the compiled game. Switching locations leaves the previous files untouched. Back up `hdd` and `settings.toml` before transferring your progress.

If you unplug the drive, reconnect it before playing. To return to the original location, select **Use default** on Linux or **Use portable folders** on Windows. Setting `WET_DATA` explicitly overrides the saved folder. `RECOMPLAUNCHER_DATA` takes priority over both.

## Windows

1. Extract `Wet-Wetter-Edition-0.1.5-windows.zip` and open the resulting `Wet-Wetter-Edition-0.1.5` folder. Keep `game`, `support`, `assets`, both executables and `recomplauncher.json` together.
2. Put your ISO in `assets` and open **WET Launcher.exe**. To select your files elsewhere, use **Game files → Choose ISO or extracted game** in the launcher.
3. Select **Install**, then confirm **Install** after verification. Setup prepares Direct3D 12, Direct3D 11 and Vulkan shaders. It also prepares pipelines on supported Direct3D 12 systems.
4. Choose **Play**. You can use **Play WET.exe** after the first installation. To exit in game, choose **Quit to Desktop** and confirm.

## Linux

Use an x86-64-v2 processor, Vulkan 1.3 driver, Python 3.10 or later, GTK 3 and PyGObject.

If you use the old 0.1 Linux launcher, follow [Linux from 0.1](#linux-from-01) before starting. In the AppImage folder, run these commands.

```sh
chmod +x Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage
./Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage
```

Choose **Game files** and select your ISO or `default.xex` from a complete disc folder. Choose **Install** to build WET and prepare Vulkan shaders. Start with **Play** or pass `--play` next time. If FUSE is unavailable, add `--appimage-extract-and-run` as the first argument. See the [Linux guide](../linux/README.md) for terminal setup.

## Updates

For managed installations, follow the [RecompLauncher backup steps](#recomplauncher). The instructions below cover standalone installations.

**Upgrading to 0.1.5?** If an older launcher misses this release, download your platform file from [GitHub](https://github.com/linkssy2/Wet-Wetter-Edition/releases) or [GitLab](https://gitlab.com/linkssy4/wet-wetter-edition/-/releases). Back up `hdd` and `settings.toml` with WET closed. In the 0.1.5 launcher, choose **Prepare** or **Install** when prompted. Setup recompiles the game and regenerates the Extra Content menu. If asked for a source, select your ISO or `assets/installed/disc/default.xex` from a complete installation. When moving saves to a new folder, leave the old `WET.dll`, `WET.so` and generated menus behind.

### Linux from 0.1

The 0.1 Linux launcher cannot install the new AppImage. Make this one-time switch manually.

1. Close WET and both launchers. Back up `game/hdd` and `game/settings.toml` from your 0.1 installation.
2. Use the [Linux setup steps](#linux) above with a separate [data folder](#standalone-data). In **Game files**, select your ISO or the old installation's `assets/installed/disc/default.xex`. Let **Install** finish.
3. Before playing, close the launcher. Copy the backed-up `hdd` folder and `settings.toml` directly into the new data folder. The default paths are `~/.local/share/Wet-Wetter-Edition/hdd` and `~/.local/share/Wet-Wetter-Edition/settings.toml`.
4. Open the AppImage and load your campaign. Keep your old installation until you confirm your progress and settings are intact.

For later Linux updates, close WET, back up the data folder and replace the AppImage. Make the new file executable and keep the same data folder.

### Windows from 0.1

The 0.1 launcher cannot detect the new `-windows.zip` filename. Make this one-time upgrade manually.

1. Close WET and the launcher. Back up `game/hdd` and `game/settings.toml` from the 0.1 installation.
2. Extract `Wet-Wetter-Edition-0.1.5-windows.zip` into a new writable folder. Open `Wet-Wetter-Edition-0.1.5/WET Launcher.exe`.
3. In **Game files**, choose your original ISO or `default.xex` from the complete old disc folder, usually `assets/installed/disc`. Follow the [Windows installation steps](#windows).
4. After setup, close the launcher and game. Copy the backed-up `hdd` folder and `settings.toml` into the new installation’s `game` folder or your [custom data folder](#standalone-data).
5. Launch WET and confirm your campaign and settings are intact before removing the old installation.

### Later Windows updates

Starting with 0.1.1, the launcher recognizes the `-windows.zip` filename. Close WET and back up your saves and settings before updating. Starting with 0.1.5, the launcher checks GitHub and GitLab without an account or token. An interrupted download can switch hosts when the same version, filename, size and SHA-256 match.

1. Select **Settings → Check for updates**. The launcher looks for a newer stable build for your platform. Drafts, prereleases and older versions are skipped.
2. Choose **Install** on the offer. The launcher verifies the downloaded archive against the SHA-256 digest from GitHub or the pinned GitLab LFS pointer and checks its file inventory before replacing program files. It then restarts.
3. Choose **Prepare** when prompted. Your disc data, saves, preferences and learned shader caches stay local.

## Troubleshooting

- **Installation stopped** — Run Install again in the same directory. Completed shaders and verified game code can be reused. The launcher checks the original data before replacing files.
- **Game files fail verification** — Check the revision and select a single unmodified source. Move damaged files aside before retrying. New installs put the disc in `assets/installed/disc` and generated menus and shader inputs in `assets/installed/pc`.
- **Low frame rate** — Start with the default 100% scale and MSAA off. Higher scales and multisampling increase GPU memory use. New effects can cause a brief pause on first use.
- **Windows update could not be verified** — Retry from the launcher. Preserve any locally edited program files separately and restore their original versions before updating.

## Diagnostics

On Windows open **Settings → Diagnostics for the next game**. On Linux run `./Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage --play --diagnostics`. Play until the issue occurs, then close WET. Check `logs/wet.log` in your [data folder](#standalone-data). The previous three reports are kept as `wet.1.log` through `wet.3.log` alongside the current log. Normal play keeps diagnostic traces off. Setup, updates and errors can produce separate logs.

Include the edition version, operating system, graphics driver and renderer, chapter, action and whether the problem repeats. For sound issues include your speaker layout. Redact private details from logs. [Open an issue](https://github.com/linkssy2/Wet-Wetter-Edition/issues).
