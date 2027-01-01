# Building Wet: Wetter Edition 0.1.5

Use the 0.1.5 source tree, the [local source dependencies](third_party/SOURCE_REQUIRED.md) and your own supported disc. The source tree contains no installed media, translated game code, player profiles or compiled shader caches.

Build the host, compiler kit and menu tools from the same revision. Test a fresh installation and an upgrade from 0.1.4 with separate copies of your data. Verify that preparation rebuilds any outdated game module or menu overlays.

## Windows

Use Windows x64, Visual Studio 2022 C++ Build Tools with the Windows SDK and LLVM Clang tools, Ninja, CMake 3.25 or later, Python 3.12 and .NET Framework 4.8. Install Python for the current user at its default location for the development launcher. CMake can fetch dependencies when no local caches are available.

1. Restore the files in the [dependency list](third_party/SOURCE_REQUIRED.sha256). Put one matching ISO in the project root or in `assets`.
2. In a command prompt at the project root, run `prepare.cmd --verify`, then `prepare.cmd`. To verify an existing extraction run `prepare.cmd --verify-files`.
3. Run `build.cmd`. This generates menus and HUD data under `assets/pc`, translates the executable, builds the host and guest, and prepares local shaders. The development build reads from `assets/disc`. Portable installs use `assets/installed`.
4. Run `.\tools\build_launcher.ps1` in PowerShell. Open **WET Launcher.exe** at the repository root. See the [launcher notes](launcher/README.md).

## Linux host

Run `build.cmd --shipping` after disc preparation to generate the host inputs under `out/build/shipping/generated/game`. Make that local directory available on Linux. The native build uses CMake, Ninja, Clang 22, OpenSSL, libpng, FAudio, stb and SDL2. Set the following paths for [the Linux build](linux/CMakeLists.txt).

- `DEPS` holds `sdl3-src`, `imgui-src`, `vulkan_headers-src` and `tomlplusplus-src`.
- `NATIVE` holds `ffmpeg` with libavcodec 62 and libavutil 60, `dxc-1.8.2505.1` and `vkd3d-proton-3.0.1` with its generated headers.
- `HOST` points to the generated host inputs.

```sh
bash tools/build_linux.sh -Ddeps="$DEPS" -Dnative="$NATIVE" -DWET_HOST_SOURCE="$HOST"
```

The host is staged in `out/build/linux-native`. For a portable Windows build, compile the two shipping launchers using `.\tools\build_launcher.ps1 -Shipping` after building the shipping host. They are written to `out/build/shipping/launcher`.  Building portable distributions is a separate maintainer step. The packaging scripts also expect local compiler kits, dependency trees and license files at the paths in [package_windows.py](tools/package_windows.py) and [package_linux.py](tools/package_linux.py).

## Linux AppImage

Install `squashfs-tools`. Place the [x86-64 Type 2 runtime](https://github.com/AppImage/type2-runtime) and its license in `out/appimage-deps` as `runtime-x86_64` and `appimage-license.txt`. [The packager](tools/package_appimage.py) pins both hashes to runtime build `fedfad51acc2860b2916a1eef32ba4a500ff31ef`. It checks the unpacked file set and permissions, including the shared RecompLauncher profile.

Use fresh output directories. The tarball and SHA-256 sidecars are private build intermediates.

```sh
work=out/linux-intermediate
dist=out/linux-appimage
archive="$work/Wet-Wetter-Edition-0.1.5.tar.gz"
python3 -I -B tools/package_linux.py --output "$work"
python3 -I -B tools/package_appimage.py --archive "$archive" --output "$dist"
python3 -I -B tools/package_appimage.py --archive "$archive" --output "$dist" --verify
```

Stage only the verified `.AppImage`, the Windows ZIP and `Wet-Wetter-Edition-Source-0.1.5.zip`. Record the three SHA-256 digests. Name the Windows archive `Wet-Wetter-Edition-0.1.5-windows.zip` and keep its internal root folder `Wet-Wetter-Edition-0.1.5`. The 0.1.1 updater recognizes the lowercase `-windows.zip` suffix. When changing versions, update `tools/release/release.json` and the AppImage name in both commands in `recomplauncher.json`. Leave the optional `repo` out of that profile so both release hosts can use it. Keep the standalone feed identities and integrity checks in the updater. Run `python tools/test_package_windows.py` and `python tools/release/test_updates.py` before packaging.

## Offline checks

These Python 3.12 tests use synthetic inputs. They do not require disc data or contact a release feed.

```sh
python -I -B tools/extract_xdvdfs.py --self-test
python -I -B tools/test_prepare.py
python -I -B tools/test_package_windows.py
python -I -B tools/release/test_updates.py
```
