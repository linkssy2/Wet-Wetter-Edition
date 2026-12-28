"""Standalone Linux installation choice shared by the launcher and terminal setup."""
import json
import os
from pathlib import Path
import tempfile

NAME = "Wet-Wetter-Edition"


def fixed():
    return bool(os.getenv("RECOMPLAUNCHER_DATA") or os.getenv("WET_DATA") or os.getenv("RECOMPLAUNCHER") == "1")


def xdg(key, fallback):
    base = Path(os.getenv(key, ""))
    return (base if base.is_absolute() else Path.home() / fallback) / NAME


def preference():
    return xdg("XDG_CONFIG_HOME", ".config") / "install-folder.json"


def default():
    if os.getenv("WET_APPIMAGE") == "1":
        return xdg("XDG_DATA_HOME", ".local/share")
    return None  # The unpacked archive keeps its original game/ and assets/ layout.


def destination(folder):
    if not folder.is_absolute() or folder.is_symlink() or not folder.is_dir():
        raise ValueError("Select a mounted drive or a local folder without redirects.")
    folder = folder.resolve(strict=True)
    if folder.name == NAME or any((folder / p).is_file() for p in
                                  (".wet-ready.json", ".wet-compiled.json", "assets/installed/disc/default.xex")):
        return folder
    return folder / NAME


def available(path):
    # Never recreate a saved directory on the filesystem underneath an absent mount.
    if not path.is_absolute() or path.parent == path or not path.is_dir() or path.resolve() != path:
        raise ValueError(f"Reconnect the drive or choose another install folder. Unavailable folder: {path}")
    if os.statvfs(path).f_flag & os.ST_NOEXEC:
        raise ValueError("This drive blocks executable game code. Choose a drive that allows execution.")


def selected():
    if os.getenv("RECOMPLAUNCHER_DATA") or os.getenv("WET_DATA"):
        return None
    if os.getenv("RECOMPLAUNCHER") != "1":
        try:
            value = json.loads(preference().read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        else:
            if not isinstance(value, dict) or not isinstance(value.get("path"), str):
                raise ValueError("Invalid install folder setting. Choose an install folder again.")
            path = Path(value["path"])
            available(path)
            return path
    return default()


def remember(path):
    config = preference()
    if path is None:
        config.unlink(missing_ok=True)
        return
    available(path)
    # Test actual writes before replacing a working preference.
    with tempfile.TemporaryDirectory(dir=path):
        pass
    config.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=config.parent) as tmp:
        pending = Path(tmp) / config.name
        pending.write_text(json.dumps({"path": str(path)}) + "\n", encoding="utf-8")
        pending.replace(config)
