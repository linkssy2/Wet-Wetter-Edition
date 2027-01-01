# Wet: Wetter Edition for Linux · 0.1.5

Back up your saves and settings before updating. If your launcher cannot find 0.1.5, check the release pages on [GitHub](https://github.com/linkssy2/Wet-Wetter-Edition/releases) and [GitLab](https://gitlab.com/linkssy4/wet-wetter-edition/-/releases) for a manual download.

The experimental Linux build uses Vulkan on x86-64 Linux. Use a writable location on a filesystem that allows executables. You need an x86-64-v2 CPU, a Vulkan 1.3 driver and Python 3.10 or later. The graphical launcher also needs GTK 3 and PyGObject. On Ubuntu these are available as `gir1.2-gtk-3.0` and `python3-gi`. The compiler and its libraries are included.

## First run

Use your own WET Xbox 360 base disc, title ID `425307DB`, media ID `666E3BB8`, revision 3. From the directory where you downloaded the AppImage, run the following commands.

```sh
chmod +x Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage
./Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage
```

Choose **Game files** and select the ISO or `default.xex` in a complete extracted disc folder. To change the destination, choose **Install folder** before installing. Choose **Install** and leave the launcher open while it verifies the files, compiles the game and prepares Vulkan shaders. This can take several minutes. Select **Play** when ready.

## Steam Deck and SD cards

1. Open the AppImage in Desktop Mode. Mount your microSD card and choose **Install folder → Browse**.
2. Select the card in the file chooser. If it is missing from the sidebar, press **Ctrl+L** and enter `/run/media/deck` or `/run/media`, then open the mounted card. Choose **Select**.
3. Check the displayed destination and free space, then choose **Use folder**. Choosing a drive creates a dedicated `Wet-Wetter-Edition` folder there. You can also select an existing WET installation.
4. Choose **Install**. The game files, compiled module, saves, settings and caches use this location. The AppImage stays where you put it. The card must allow writing and executing game code.

The launcher remembers the choice for direct play and later AppImages. If the card is missing, reconnect it and reopen WET or choose **Install folder → Use default**. Switching folders leaves your existing files in place. To transfer progress, close WET and back up `hdd` and `settings.toml` before copying them to the new installation.

If FUSE is unavailable, add `--appimage-extract-and-run` immediately after the AppImage filename. For example, run `./Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage --appimage-extract-and-run --play`.

A fresh installation uses native resolution (100% scale) with MSAA off. Adjust these settings under **Options → Graphics → Rendering**. To change Rubi’s outfit, open **Extra Content → Outfits** on the main menu and confirm a choice. The game saves it immediately.

## RecompLauncher

Use **Easy Setup** and select the ISO or extracted disc. **Play** starts WET. RecompLauncher manages updates and supplies `recompdata` for files, settings, saves, logs and caches. Before upgrading from a different layout, make a save backup in RecompLauncher and restore it after setup.

## Standalone data and updates

By default WET uses `$XDG_DATA_HOME/Wet-Wetter-Edition`, normally `~/.local/share/Wet-Wetter-Edition`. The standalone folder choice is stored in `$XDG_CONFIG_HOME/Wet-Wetter-Edition/install-folder.json`, normally under `~/.config`. An explicit `WET_DATA` overrides that choice. `RECOMPLAUNCHER_DATA` takes priority over both. For managed installations choose your drive in RecompLauncher.

**Moving from 0.1** · The old Linux updater cannot install the AppImage. Close WET and back up `game/hdd` and `game/settings.toml` from the old installation. Run the AppImage and complete setup in a new data folder. You can select the original ISO or the old installation’s `assets/installed/disc/default.xex` if the complete disc is present. Close WET and copy the backed-up `hdd` folder and `settings.toml` into the new data folder. Keep the old installation until you have checked your saves.

Choose **Settings → Check for updates** to check GitHub and GitLab for a newer stable AppImage. If one service is unavailable, the launcher uses the other. RecompLauncher manages its own installations. To update manually, close WET, back up your data and replace the AppImage. Make the new file executable and keep the same data folder. If prompted, run **Install** to rebuild `WET.so` and the Extra Content menu. You can select `assets/installed/disc/default.xex` in your data folder if the full disc is present.

## Game language

Open **Settings → Game language**. Click the arrows or focus the language and press Left or Right to choose Auto, English, Français, Deutsch, Español or Italiano. The choice applies on the next launch, including direct play. **Auto** follows the system’s `LANG` setting and falls back to English for unsupported locales. The disc includes localized text and voices. Some movie narration and the added PC options remain in English.

## Terminal

These commands use the standalone AppImage. You can pass a complete extracted disc directory in place of the ISO.

```sh
wet=./Wet-Wetter-Edition-0.1.5-Linux-x86_64.AppImage
"$wet" --prepare --game "/path/to/WET.iso"
"$wet" --verify-files
"$wet" --play
```

For one session of diagnostic logging, run `"$wet" --play --diagnostics`. Look for `logs/wet.log` under the data folder. WET keeps the three prior reports as `wet.1.log` through `wet.3.log`. Normal launches leave diagnostic logging off.
