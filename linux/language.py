"""The Linux launcher and game share the Xbox language ID in game/settings.toml."""
import fcntl
import os
from pathlib import Path
import re
import tempfile

LANGUAGES = {0: "Auto", 1: "English", 4: "Français", 3: "Deutsch", 5: "Español", 6: "Italiano"}


def _select(game, step, defaults):
    path = game / "settings.toml"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("settings.toml must be a regular file.")
    if path.exists():
        data = path.read_bytes()
    elif not step:
        return "Auto"
    else:
        # Setup preserves an existing settings file, even when language is set before Install.
        data = (defaults or game.parent / "support/payload/config/windows-defaults.txt").read_bytes()

    # Edit only the root key written by the game. Keep tables, comments, spacing and line endings.
    text = data.decode("utf-8")
    root = re.split(r"(?m)^[ \t]*\[", text, maxsplit=1)[0]
    rows = list(re.finditer(r"""(?m)^[ \t]*(?:language|'language'|"language")[ \t]*=[ \t]*([^#\r\n]*)""", root))
    if ('"""' in root or "'''" in root or len(rows) > 1 or
            (rows and not re.fullmatch(r"[+-]?[0-9]+[ \t]*", rows[0][1]))):
        raise ValueError("Check the language entry in settings.toml.")
    value = int(rows[0][1]) if rows else 0
    if value not in LANGUAGES:
        value = 1  # The game falls back to English for unsupported languages.
    if step:
        keys = list(LANGUAGES)
        value = keys[(keys.index(value) + step) % len(keys)]
        if rows:
            start = rows[0].start(1)
            text = text[:start] + str(value) + text[start + len(rows[0][1].rstrip()):]
        else:
            newline = "\r\n" if "\r\n" in text else "\n"
            text = f"language = {value}" + newline + text
        with tempfile.TemporaryDirectory(dir=game) as tmp:
            pending = Path(tmp) / "settings.toml"
            pending.write_bytes(text.encode("utf-8"))
            pending.chmod(0o600)
            pending.replace(path)
    return LANGUAGES[value]


def game_language(game, step=0, defaults=None):
    if not game.is_dir() or game.resolve() != game:
        raise ValueError("Check the extracted WET folder.")
    if not step:
        return _select(game, 0, defaults)
    with os.fdopen(os.open(game / ".wet.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Close WET or wait for setup to finish.") from None
        return _select(game, step, defaults)
