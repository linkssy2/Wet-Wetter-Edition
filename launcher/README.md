# Wet: Wetter Edition Windows launcher

The launcher uses WET’s original title artwork, focus animation and torn-paper panels. It checks the two relevant menu archives on the installed disc or in a supported ISO or extracted folder. The image data stays in memory. The built-in poster works with no source or with damaged menu files. Adding a disc while the launcher is open refreshes the title. The full Install checks remain separate. Reduce motion keeps the title still. High contrast uses the system palette without poster art.

Open **WET Launcher.exe** at the project root. **Play WET.exe** starts the same game directly, waits for exit and returns its exit code. Both use the local build in `out/build/release` and verify the WET XEX hash, game file sizes and required binaries first.

Use the mouse, arrow keys or a controller. Press Enter or A to choose and Escape or B to return. Settings include minimize on play, reduced motion, a one-launch diagnostic log and shortcuts to the game, log and save folders. The launcher keeps its own preferences and setup log in `out/launcher`.

The two Windows entry points check the SHA-256 of the same disc inventory before reading it. Development builds use `config/disc.sha256`. Portable builds use `support/payload/config/disc.sha256`. If the file is missing or damaged, restore it from the matching ZIP.

## Game files

1. Place the base game ISO in the project root or `assets`. **Install** on a fresh copy or **Check source ISO** starts read-only verification. Only one matching image should be present.
2. After verification, **Install** rechecks the source, extracts missing files and runs `build.cmd`. Verification and extraction support cancellation between files. Let an active compile finish. View the setup log if a step fails.
3. **Verify installed files** checks all extracted file hashes. **Rebuild WET** uses the extracted files and local development toolchain. When an existing file fails verification, preserve it separately before reinstalling.

## Build and check

Run `.\tools\build_launcher.ps1` from PowerShell on Windows with .NET Framework 4.8. For packaging, use `-Shipping` to build only the portable code paths under `out/build/shipping/launcher`. The optional `-Testing` switch expects a built, installed game and its ISO. It checks both path contracts, the media and binaries, cancellation, controller navigation and offscreen WPF layouts. It never starts the game. Find the test log and stills in `launcher/test-output`. Run `.\launcher\art.ps1` only when regenerating the icon and cursor shared with the host.

The development launcher uses workspace scripts and developer tools for installation. The normal build prepares local shaders and a Direct3D 12 starter cache when available. No title update or DLC is required by this base-disc build.

## Portable build

The packaged launcher detects `support/payload/tools/portable.py` beside the `game` and `assets` folders. It uses the bundled Python and compiler kit. Put one base disc ISO in `assets`, select Install for the scan, then confirm Install. Setup checks the disc, extracts missing files, regenerates the menus and HUD, compiles `game/WET.dll` and prepares the shader caches. On success it writes `game/.wet-ready.json`. The two launch paths share the installation, checks and preferences under `support/launcher`. The opt-in Skip intro logos setting preserves both notice screens.

The manifest calls `Play WET.exe prepare --game=<path>` for an ISO or extracted directory and `Play WET.exe launch` for a prepared installation. No arguments start direct play.

## Portable updates

Use **Settings → Check for updates**. The standalone launcher checks GitHub and GitLab anonymously and offers the newest compatible stable version. If a download stops, the launcher can retry an identical verified package from the other host. Drafts and prereleases are skipped. When the launcher finds a new stable version, select **Install … and restart** to confirm. RecompLauncher handles updates for installations it manages.

After restart, select **Prepare** if prompted. WET verifies and reuses the installed disc files. If a download fails, check for updates again to retry. For details, see `support/launcher/updates.log` and the [Windows guide](../tools/release/Read%20me.md).
