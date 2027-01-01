# Wet: Wetter Edition for Windows

Back up your saves and settings before updating. If your launcher cannot find 0.1.5, check the release pages on [GitHub](https://github.com/linkssy2/Wet-Wetter-Edition/releases) and [GitLab](https://gitlab.com/linkssy4/wet-wetter-edition/-/releases) for a manual download.

Wet: Wetter Edition 0.1.5 runs on 64-bit Windows. It requires your own WET Xbox 360 base disc, title ID `425307DB`, media ID `666E3BB8`, revision 3. Keep the original ISO and any existing saves backed up. No title update is required.

**Upgrading from 0.1.1, 0.1.2 or 0.1.3?** Choose **Prepare** or **Install** when prompted. Setup rebuilds the game code and the Extra Content menu from your verified disc files. Leave the old `WET.dll` and generated menus behind when moving saves to a new folder.

## RecompLauncher

Back up existing saves before updating. Use **Easy Setup** to select the ISO or complete disc folder, then **Play**. RecompLauncher manages updates. Its `recompdata` directory holds `assets/installed`, `settings.toml`, `hdd`, `cache` and `logs`. Restore your backup after setup if you used a different layout before.

## Moving from standalone 0.1

The 0.1 launcher cannot detect the new `-windows.zip` filename. Close WET and the launcher, then back up `game/hdd` and `game/settings.toml`. Follow the setup steps below in a separate folder. You can use your ISO or the old installation’s `assets/installed/disc/default.xex` if the complete disc is present.

After setup, close WET and the launcher. Copy the backed-up `hdd` folder and `settings.toml` into the new installation’s `game` folder or your custom data folder. Keep the old installation until you confirm your saves load. Starting with 0.1.1, the updater recognizes the new filename for future releases.

## Standalone first run

1. Extract `Wet-Wetter-Edition-0.1.5-windows.zip` to a new writable folder. Keep the six entries in `Wet-Wetter-Edition-0.1.5` together. To install on another drive or SD card, open **WET Launcher.exe → Game files → Choose install folder**. Select the drive or a parent folder, then confirm the displayed destination.
2. Open **WET Launcher.exe**. In **Game files**, choose your ISO or `default.xex` from a complete extracted disc folder. You can also put one matching ISO in `assets`. Choose **Install**.
3. After the disc passes verification, confirm **Install**. Leave the launcher open while it extracts the files, compiles the game and prepares shaders for Direct3D 11, Direct3D 12 and Vulkan. This can take several minutes. The bundled tools run locally.
4. Select **Play**. For later sessions, **Play WET.exe** opens the installed game directly.

Both Windows shortcuts remember your choice. Selecting a drive creates a `Wet-Wetter-Edition` folder there for game files, saves, settings and caches. You can also select an existing WET data folder. **Use portable folders** switches back to the original layout. Switching folders leaves existing files in place. Back up `hdd` and `settings.toml` before transferring progress. For managed installs, choose your drive in RecompLauncher. An explicit `WET_DATA` overrides the standalone choice, and `RECOMPLAUNCHER_DATA` takes priority.

Setup stores the verified disc under `assets/installed/disc` and generated files under `assets/installed/pc`. Older installations keep using their original folders. If you stop during shader preparation, run Install again in the same folder. Setup checks the compiled game and reuses finished shaders. Keep the shader cache on this computer.

The launcher reads its title screen and menu artwork directly from your verified WET menu files. It uses the built-in poster until the artwork is available. After installation the launcher can show the same art with the ISO removed. **Settings → Reduce motion** keeps the title still.

RecompLauncher users can select the ISO or a complete, unmodified extracted disc folder containing `default.xex`. Keep the source separate from the installation.

Choose **Settings → Game language** before starting WET. Click to cycle or use Left and Right. Auto follows your Windows display language and falls back to English. English, Français, Deutsch, Español and Italiano take effect the next time you start the game. The launcher and added PC controls use English.

The launcher’s **Skip intro logos** setting is off by default. It skips the first two logos on both launch paths and keeps the notice screens and story movies.

## Updates

Choose **Launcher Settings → Check for updates** to look for a newer stable Windows release. The launcher ignores drafts and prereleases. The launcher checks GitHub and GitLab without any account or token. If a download stops, the launcher can retry an identical verified copy from the other service. RecompLauncher manages its own installs.

Close the game before installing an update. Confirm **Install** to download the offered version, check its files and restart the launcher. If **Prepare** appears, use it to rebuild from the installed disc. The updater keeps saves, settings and local caches. If a package file has been edited, keep a copy of your change and restore the original before retrying. See `support/launcher/updates.log` for details.

## Playing

Click or press Enter at the title and autosave screens. On a fresh profile, point to **Create New Game** below **Select Another Device** and click it, then choose a difficulty. Use **Story Mode** to continue. Select **Challenge Mode → Points Count** to choose from all 12 chapters independently of story progress.

Use the wheel or arrow keys to navigate. Click or press Enter to select. Right-click or press Escape to go back.

Choose **Extra Content → Outfits** on the main menu. Confirm an outfit to save it immediately. **Equipped** marks the current choice. The change applies to gameplay and leaves prerecorded movies unchanged.

On the main menu, click **Quit to Desktop** beside **Navigate**, then **Confirm Quit**. You can also press F twice or use Y twice on an Xbox controller. Escape, right-click or B cancels.

| Action | Default controls |
| --- | --- |
| Move and aim | WASD and mouse |
| Shoot | Left mouse button |
| Wall run or Rubi Vision | Right mouse button |
| Jump and slide | Space and C |
| Sword and interact | R and F |
| Pause and moves list | Escape and Tab |
| FPS counter and frame-time graph | F2 |
| Guide | F10 |

Open **Options** on the main menu or while paused. Select a category and choose **Apply** to keep changes. If you back out with unsaved changes, choose **Apply**, **Discard** or **Keep Editing**. Display changes that need confirmation revert after 15 seconds.

| Category | Controls |
| --- | --- |
| Graphics | Display, Rendering, Body Physics and View & Effects. |
| Audio | Master volume, mute, Output and Mix & Subtitles. |
| Keyboard & Mouse | Mouse speed, invert Y and bindings. Escape cancels a key assignment. |
| Gameplay | Game settings, controller layout, defaults and storage. |

In **Graphics → Body Physics**, drag the Chest and Butt sliders independently, or use Left and Right. Each goes from 0% (off) through 100% (default) to 200%.

In **Graphics → View & Effects**, drag **FOV Scale** or tap Left and Right to adjust how much of the scene you see vertically. The range is 75% to 150%, with 100% matching the original camera. Set **Aspect** to **Display** to match your window from 4:3 through 32:9, or select 16:9 (default), 21:9 or 32:9. A wider frame reveals more scenery on both sides. Apply your changes, confirm the aspect if prompted, then resume gameplay to see the new framing. On ultrawide displays, health and the FPS graph stay near the left edge of the gameplay picture. Score and weapon information stay near the right edge. Prompts stay centered.

Adjust **Reticle Size** from 50% to 200% in 5% steps. The default is 100%. This changes the aiming ring and keeps lock-on markers at their original size. Go back to **Graphics** and choose **Apply** to save.

In **Gameplay → Controller**, choose automatic button prompts or select Xbox, PlayStation or Switch. You can swap A/B and X/Y during gameplay and timed events. Menu controls stay the same.

**Show FPS** displays the frame rate and a graph of recent frame times. The 16.7 and 33.3 ms guides correspond to 60 and 30 FPS. Higher spikes mean a frame took longer. F2 toggles both displays during gameplay.

On the same page, turn **Film Grain** off to remove grain, dust, scratches, flicker and camera weave during ordinary gameplay. Damage effects, menu art and prerecorded movies keep their original appearance.

**Audio → Output** opens the speaker list. Choose Auto, Stereo, 5.1 Surround, 7.1 Expanded or Mono, then select Apply in Audio. The 7.1 option spreads the 5.1 surround channels across the side and rear speakers. Use **Mix & Subtitles** for music, voices, effects and subtitles.

In **Graphics → Rendering**, Scale is a percentage of your selected output resolution. At 2560 × 1440, 150% renders a 3840 × 2160 scene. MSAA smooths geometry edges. Filter improves texture detail at oblique angles. Higher scale and MSAA together increase GPU memory use. If the frame rate drops, try 100% scale with MSAA off.

A fresh installation starts in a 1280 × 720 window with a 60 FPS limit, native resolution (100% scale) and MSAA off. New effects can pause briefly while shaders compile. Replaying the same scene can reuse the local cache.

## Local files and recovery

- Back up `game/hdd` and `game/settings.toml` with the game closed before replacing the installation. Keep the old folder until you have confirmed your saves work.
- Keep `support` intact. It contains the setup tools, licenses and a file inventory in `SHA256SUMS`. The installed game creates additional files locally, including `game/WET.dll`.
- Setup creates shaders in `game/cache` from your disc and prepares Direct3D 12 pipelines where supported. New combinations can still compile during play. For cache errors, close the game, move `game/cache` aside and run Install again. Setup reuses verified game code.
- If verification fails, check the disc revision, remove duplicate images from `assets` and retry. Move any reported damaged file aside before reinstalling. Use **Game files** in the launcher to verify installed content.
- For startup problems, enable diagnostics in the launcher and check `game/logs` after reproducing the issue. Review logs for private information before sharing them.
