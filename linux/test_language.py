"""Run with python3 -I -B linux/test_language.py. Uses only a private test directory."""
import fcntl
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from language import game_language


class Language(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.game = root / "game"
        self.game.mkdir()
        self.settings = self.game / "settings.toml"
        source = root / "support/payload/config/windows-defaults.txt"
        source.parent.mkdir(parents=True)
        self.defaults = b"width = 1280\nheight = 720\n"
        source.write_bytes(self.defaults)

    def test_before_install_and_reload(self):
        self.assertEqual(game_language(self.game), "Auto")
        self.assertFalse(self.settings.exists())
        for code, name in [(1, "English"), (4, "Français"), (3, "Deutsch"), (5, "Español"),
                           (6, "Italiano"), (0, "Auto")]:
            self.assertEqual(game_language(self.game, 1), name)
            self.assertEqual(game_language(self.game), name)
            self.assertEqual(self.settings.read_bytes(), f"language = {code}\n".encode() + self.defaults)
        self.assertEqual(game_language(self.game, -1), "Italiano")

    def test_existing_settings(self):
        original = b'vsync = true\r\n  "language" = 3  # language\r\n[other]\r\nlanguage = 5\r\n'
        self.settings.write_bytes(original)
        self.assertEqual(game_language(self.game, -1), "Français")
        self.assertEqual(self.settings.read_bytes(), original.replace(b"3", b"4"))
        original = b'fps_cap = 120\r\n[profile]\r\nlanguage = 1\r\n'
        self.settings.write_bytes(original)
        self.assertEqual(game_language(self.game, 1), "English")
        self.assertEqual(self.settings.read_bytes(), b"language = 1\r\n" + original)
        self.settings.write_bytes(b"language = 2\n")
        self.assertEqual(game_language(self.game), "English")
        self.assertEqual(self.settings.read_bytes(), b"language = 2\n")

    def test_game_running_and_failed_save(self):
        data = b"language = 6\n"
        self.settings.write_bytes(data)
        with (self.game / ".wet.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(ValueError):
                game_language(self.game, 1)
        with patch.object(Path, "replace", side_effect=OSError()), self.assertRaises(OSError):
            game_language(self.game, -1)
        self.assertEqual(self.settings.read_bytes(), data)

    def test_damaged_and_redirected_settings(self):
        for data in (b"language = 'bad'\n", b"language = 1\nlanguage = 4\n", b"language = \xff\n",
                     b'x = """\nlanguage = 5\n"""\n'):
            self.settings.write_bytes(data)
            with self.assertRaises(ValueError):
                game_language(self.game, 1)
            self.assertEqual(self.settings.read_bytes(), data)
        original = self.settings.rename(self.game / "other")
        self.settings.symlink_to(original)
        with self.assertRaises(ValueError):
            game_language(self.game, 1)
        self.assertTrue(self.settings.is_symlink())


if __name__ == "__main__":
    unittest.main(verbosity=2)
