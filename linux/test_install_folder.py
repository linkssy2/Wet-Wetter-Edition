"""Run with python3 -I -B linux/test_install_folder.py."""
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import frontend
import install_folder as folders


class InstallFolder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.card = self.home / "SD Café 東京"
        self.card.mkdir()
        self.root = self.home / "app"
        self.root.mkdir()
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        contexts.enter_context(patch.dict(os.environ, HOME=str(self.home), WET_APPIMAGE="1",
                                     XDG_DATA_HOME="", XDG_CONFIG_HOME="", RECOMPLAUNCHER="",
                                     RECOMPLAUNCHER_DATA="", WET_DATA=""))
        contexts.enter_context(patch.multiple(frontend, ROOT=self.root, GAME=None, ASSETS=None))

    def test_select_reopen_reset(self):
        target = folders.destination(self.card)
        self.assertEqual(target, self.card / folders.NAME)
        frontend.use_folder(target, save=True)
        self.assertEqual(folders.selected(), target)
        self.assertEqual(folders.destination(target), target)
        self.assertEqual(frontend.game_environment()["WET_DATA"], str(target))
        self.assertFalse(folders.default().exists())
        (target / "settings.toml").write_text("outfit = 3")
        frontend.use_folder(None, save=True)
        self.assertEqual(folders.selected(), self.home / ".local/share" / folders.NAME)
        self.assertEqual((target / "settings.toml").read_text(), "outfit = 3")
        self.assertFalse(folders.preference().exists())

    def test_existing_install_and_overrides(self):
        (self.card / ".wet-ready.json").touch()
        self.assertEqual(folders.destination(self.card), self.card)
        frontend.use_folder(self.card, save=True)
        original = folders.preference().read_bytes()
        for key in ("WET_DATA", "RECOMPLAUNCHER_DATA"):
            path = self.home / key
            os.environ[key] = str(path)
            self.assertTrue(folders.fixed())
            frontend.use_folder(folders.selected())
            self.assertEqual(frontend.GAME, path)
            self.assertEqual(frontend.game_environment()["WET_DATA"], str(path))
        self.assertEqual(folders.preference().read_bytes(), original)

    def test_unmounted_and_reconnected(self):
        frontend.use_folder(folders.destination(self.card), save=True)
        away = self.card.rename(self.home / "unplugged")
        with self.assertRaisesRegex(ValueError, "Reconnect"):
            folders.selected()
        self.assertFalse(self.card.exists())
        self.assertFalse(folders.default().exists())
        away.rename(self.card)
        self.assertEqual(folders.selected(), self.card / folders.NAME)

    def test_rejected_redirect_keeps_previous_choice(self):
        frontend.use_folder(folders.destination(self.card), save=True)
        other = self.home / "new"
        other.mkdir()
        (other / folders.NAME).symlink_to(self.home)
        with self.assertRaises(ValueError):
            frontend.use_folder(folders.destination(other), save=True)
        self.assertEqual(folders.selected(), self.card / folders.NAME)
        self.assertFalse((self.home / "assets").exists())

    def test_config_and_data_overrides(self):
        os.environ.update(XDG_CONFIG_HOME=str(self.home / "cfg"), XDG_DATA_HOME=str(self.home / "data"))
        self.assertEqual(folders.selected(), self.home / "data" / folders.NAME)
        frontend.use_folder(folders.destination(self.card), save=True)
        self.assertEqual(folders.preference().parent.parent, self.home / "cfg")
        folders.preference().write_text('{"path":"../bad"}')
        with self.assertRaises(ValueError):
            folders.selected()
        frontend.use_folder(None, save=True)
        os.environ.pop("WET_APPIMAGE")
        frontend.use_folder(folders.selected())
        self.assertEqual((frontend.GAME, frontend.ASSETS), (self.root / "game", self.root / "assets"))


if __name__ == "__main__":
    unittest.main()
