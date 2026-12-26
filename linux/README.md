# Wet: Wetter Edition for Linux · 0.1

This private build uses Vulkan on x86-64 Linux. Use a writable location on a filesystem that allows executables. You need an x86-64-v2 CPU, a Vulkan 1.3 driver and Python 3.10 or later. The graphical launcher also needs GTK 3 and PyGObject. On Ubuntu these are available as `gir1.2-gtk-3.0` and `python3-gi`. The compiler and its libraries are included.

## First run

1. Extract the entire ZIP with a utility that preserves Linux permissions, such as `unzip`. A native Linux filesystem such as ext4 is recommended. When using WSL, extracting into your Linux home folder speeds up setup. Keep the contents of `WET-Linux` together.
2. Place your own WET Xbox 360 ISO or complete extracted disc folder in `assets`. The supported base disc has title ID `425307DB`, media ID `666E3BB8` and revision 3.
3. Choose **Run** on **WET.sh**. If it opens as text, run `./WET.sh` from the extracted folder in a terminal. Choose **Game files** to select a different ISO or the `default.xex` inside a complete extracted folder. **Verify source** checks the media before installation.
4. Choose **Install**. Leave setup open while it verifies the files, builds the game module and prepares Vulkan shaders. This can take several minutes.
5. Choose **Play**. For future launches, **Play WET.sh** opens the installed game directly.

The launcher reads its background from your local menu files. Keep your source backed up.

## Updates

Close the game and open **WET.sh → Settings → Check for updates**. The standalone launcher checks stable GitHub releases for a newer `WET-Linux.zip`. Drafts and prereleases are skipped. While the repository is private, checking requires GitHub access. Authorized testers can set `WET_GITHUB_TOKEN` in the launcher's environment using a read-only token scoped to this repository. Keep credentials out of the game folder. RecompLauncher manages its own updates.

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

You can pass an extracted disc folder instead of the ISO. Omit `--game` to look in `assets`. If a ZIP utility dropped execution permissions, restore them with `chmod +x WET.sh "Play WET.sh" support/payload/linux/recomplauncher.sh game/WET game/compiler/{clang++,ld.lld,wet_extract,xex_recomp}` in Bash.

For a single session with diagnostic logging, run `./WET.sh --play --diagnostics`. Normal launches leave diagnostics off.

## Local data

Back up `game/hdd` and `game/settings.toml` before changing installations. New installs keep the disc files in `assets/installed/disc` and the PC menus and shader inputs in `assets/installed/pc`. Older installations can still use `assets/disc` and `assets/pc`. Generated shaders stay in `game/cache`. If setup stops during shader preparation, run Install again in the same folder to reuse the verified game module and completed shaders. For troubleshooting, check `game/logs` and run **Verify files**.
