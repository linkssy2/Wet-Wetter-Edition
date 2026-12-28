"""Linux package paths shared by the standalone updater and packager."""
import re

PAYLOAD = "support/payload/"
SCRIPTS = {"WET.sh", "Play WET.sh", PAYLOAD + "linux/recomplauncher.sh"}
PROGRAMS = {"game/WET", "game/compiler/clang++", "game/compiler/ld.lld",
            "game/compiler/xex_recomp", "game/compiler/wet_extract"}
EXECUTABLES = SCRIPTS | PROGRAMS
REQUIRED = EXECUTABLES | {"recomplauncher.json", "assets/SETUP.txt", "game/linux/wet.cur",
                          "game/linux/WET.png", "game/compiler/config/game.toml",
                          "game/compiler/config/game.overrides", "game/compiler/xdk/7978/layout.toml",
                          *(PAYLOAD + name for name in ("release.json", "check_updates.py", "install_update.py",
                            "linux/update_layout.py", "linux/frontend.py", "linux/setup.py", "linux/language.py",
                            "linux/install_folder.py", "linux/build_guest.py", "tools/portable.py", "tools/portable_compile.py",
                            "tools/wet_shaders.py", "config/disc.sha256"))}


def owned(name):
    return (name in REQUIRED or name == "support/Read me.md"
            or name.startswith((PAYLOAD, "support/licenses/", "game/compiler/config/",
                                "game/compiler/include/", "game/compiler/xdk/"))
            or bool(re.fullmatch(r"game/lib/lib[\w.+-]+\.so(?:\.\d+)*", name)))


def mode(name):
    return 0o755 if name in EXECUTABLES else 0o644
