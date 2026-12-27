# Wet: Wetter Edition for Linux · 0.1.1

The experimental Linux build uses Vulkan on x86-64 Linux. Use a writable location on a filesystem that allows executables. You need an x86-64-v2 CPU, a Vulkan 1.3 driver and Python 3.10 or later. The graphical launcher also needs GTK 3 and PyGObject. On Ubuntu these are available as `gir1.2-gtk-3.0` and `python3-gi`. The compiler and its libraries are included.

## AppImage

Make `Wet-Wetter-Edition-0.1.1-Linux-x86_64.AppImage` executable with `chmod +x` and run it. Choose **Game files** to select your WET disc, then **Install**. Use **Play** or pass `--play` next time. If FUSE is unavailable, pass `--appimage-extract-and-run` or use the tarball below. The same system requirements apply to both downloads.

The AppImage keeps writable files under `$XDG_DATA_HOME/Wet-Wetter-Edition`, normally `~/.local/share/Wet-Wetter-Edition`. Back up `hdd` and `settings.toml` there. Replace the AppImage to update. Reuse the same data folder and prepare again if requested.

## RecompLauncher

Use **Easy Setup** and select the ISO or extracted disc. **Play** launches the game. RecompLauncher manages updates and passes a separate `recompdata` folder for the installed files, settings, saves, logs and caches. Before upgrading from a different layout, make a save backup in RecompLauncher and restore it after setup.

## First run with the tarball

1. Run `tar -xzf Wet-Wetter-Edition-0.1.1.tar.gz` and then `cd Wet-Wetter-Edition-0.1.1`. A native Linux filesystem such as ext4 is recommended. When using WSL, extracting into your Linux home folder speeds up setup. Keep the contents of `Wet-Wetter-Edition-0.1.1` together.
2. Place your own WET Xbox 360 ISO or complete extracted disc folder in `assets`. The supported base disc has title ID `425307DB`, media ID `666E3BB8` and revision 3.
3. Choose **Run** on **WET.sh**. If it opens as text, run `./WET.sh` from the extracted folder in a terminal. Choose **Game files** to select a different ISO or the `default.xex` inside a complete extracted folder. **Verify source** checks the media before installation.
4. Choose **Install**. Leave setup open while it verifies the files, builds the game module and prepares Vulkan shaders. This can take several minutes.
5. Choose **Play**. For future launches, **Play WET.sh** opens the installed game directly.

The launcher reads its background from your local menu files. Keep your source backed up.

## Tarball updates

Close the game and open **WET.sh → Settings → Check for updates**. The standalone launcher checks stable GitHub releases for a newer Linux `.tar.gz` package. Drafts and prereleases are skipped. Public updates need no GitHub account or token. RecompLauncher manages its own updates.

Choose **Install** on the offered version to download the archive, verify its SHA-256 and file inventory, and restart the launcher. If **Prepare** appears, select it to rebuild from your installed disc files. Updates preserve your settings, saves and local caches. If an installed program file was modified, back up your edits and restore the original file before retrying.

## Game language

Open **Settings → Game language**. Click the arrows or focus the language and press Left or Right to choose Auto, English, Français, Deutsch, Español or Italiano. The choice applies on the next launch, including direct play. **Auto** follows the system’s `LANG` setting and falls back to English for unsupported locales. The disc includes localized text and voices. Some movie narration and the added PC options remain in English.

## Terminal

From the extracted folder, these commands also work without the graphical launcher.

```sh
./WET.sh --prepare --game "/path/to/WET.iso"
./WET.sh --verify-files
./WET.sh --play
```

You can pass an extracted disc folder instead of the ISO. Omit `--game` to look in `assets`. If an extraction tool dropped execution permissions, restore them with `chmod +x WET.sh "Play WET.sh" support/payload/linux/recomplauncher.sh game/WET game/compiler/{clang++,ld.lld,wet_extract,xex_recomp}` in Bash.

For a single session with diagnostic logging, run `./WET.sh --play --diagnostics`. Normal launches leave diagnostics off.

## Local data

For a custom data directory, set `WET_DATA` to the same absolute writable folder for every setup and launch. It must allow executables. `RECOMPLAUNCHER_DATA` takes priority. With either variable set, the folder contains `assets/installed`, `settings.toml`, `hdd`, `cache` and `logs`. The last three game reports are saved as `wet.1.log` through `wet.3.log`.

The paths below apply to the standalone tarball with neither variable set.

Back up `game/hdd` and `game/settings.toml` before changing installations. New installs keep the disc files in `assets/installed/disc` and the PC menus and shader inputs in `assets/installed/pc`. Older installations can still use `assets/disc` and `assets/pc`. Generated shaders stay in `game/cache`. If setup stops during shader preparation, run Install again in the same folder to reuse the verified game module and completed shaders. For troubleshooting, check `game/logs` and run **Verify files**.
