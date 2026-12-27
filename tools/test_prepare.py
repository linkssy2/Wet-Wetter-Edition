"""Offline setup checks using a miniature synthetic XDVDFS disc."""
import hashlib
import io
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepare
import portable
from prepare import dvd


def image():
    sector = dvd.SECTOR
    data = bytearray(36 * sector)
    data[32 * sector:32 * sector + 20] = data[33 * sector - 20:33 * sector] = dvd.MAGIC
    struct.pack_into("<II", data, 32 * sector + 20, 33, 64)
    xex = bytearray(64)
    xex[:4] = b"XEX2"
    struct.pack_into(">IIIIIII", xex, 20, 1, 0x40006, 32, 0x666E3BB8, 3, 3, 0x425307DB)
    files = {}
    for i, (name, content) in enumerate((("default.xex", xex), ("sample.bin", b"test"))):
        pos = 33 * sector + 32 * i
        struct.pack_into("<HHIIBB", data, pos, 0, 8 if i == 0 else 0, 34 + i, len(content), 0x20, len(name))
        data[pos + 14:pos + 14 + len(name)] = name.encode("ascii")
        start = (34 + i) * sector
        data[start:start + len(content)] = content
        files[name] = len(content), hashlib.sha256(content).hexdigest()
    return data, files


class Setup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.iso = self.root / "assets/renamed.iso"
        self.iso.parent.mkdir()
        self.data, self.files = image()
        self.iso.write_bytes(self.data)
        self.disc = self.iso.parent / "disc"
        self.enterContext(patch.object(prepare, "DISC", self.disc))
        self.enterContext(patch.dict(os.environ, WET_CANCEL_FILE=""))

    def test_renamed_read_only_install_reuse_and_conflict(self):
        source, rows = prepare.select_iso(self.root, self.files)
        self.assertFalse(self.disc.exists())
        prepare.install(source, rows, self.files)
        prepare.installed(self.files)
        path = self.disc / "sample.bin"
        unrelated = self.disc / "user.txt"
        unrelated.write_bytes(b"user")
        before = path.stat().st_mtime_ns
        prepare.install(source, rows, self.files)
        self.assertEqual(path.stat().st_mtime_ns, before)
        path.write_bytes(b"mine")
        (self.disc / "default.xex").unlink()
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            prepare.install(source, rows, self.files)
        self.assertFalse((self.disc / "default.xex").exists())
        self.assertEqual(path.read_bytes(), b"mine")
        self.assertEqual(unrelated.read_bytes(), b"user")

    def test_missing_duplicate_bad_revision_corrupt_truncated(self):
        other = self.root / "second.iso"
        other.write_bytes(self.data)
        with self.assertRaisesRegex(ValueError, "Multiple"):
            prepare.select_iso(self.root, self.files)
        other.unlink()
        self.iso.unlink()
        with self.assertRaisesRegex(ValueError, "No ISO"):
            prepare.select_iso(self.root, self.files)
        for offset, reason in [(34 * dvd.SECTOR + 39, "Expected WET"), (35 * dvd.SECTOR, "SHA-256")]:
            bad = self.data.copy()
            bad[offset] ^= 1
            self.iso.write_bytes(bad)
            with self.assertRaisesRegex(ValueError, reason):
                prepare.select_iso(self.root, self.files)
        self.iso.write_bytes(self.data[:100])
        with self.assertRaisesRegex(ValueError, "XDVDFS"):
            prepare.select_iso(self.root, self.files)

    def test_changed_source_and_cancel(self):
        path, rows = prepare.select_iso(self.root, self.files)
        self.data[35 * dvd.SECTOR] ^= 1
        path.write_bytes(self.data)
        with self.assertRaisesRegex(ValueError, "Source changed"):
            prepare.install(path, rows, self.files)
        self.assertFalse((self.disc / "sample.bin").exists())
        self.assertFalse(list(self.disc.glob(".wet-*")))
        with patch.dict(os.environ, WET_CANCEL_FILE=str(path)):
            with self.assertRaises(InterruptedError):
                prepare.select_iso(self.root, self.files)


class Portable(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        assets, game = self.root / "assets", self.root / "game"
        assets.mkdir()
        game.mkdir()
        self.enterContext(patch.dict(os.environ, WET_CANCEL_FILE="", RECOMPLAUNCHER="", WET_APPIMAGE="",
                                     RECOMPLAUNCHER_DATA="", WET_DATA=""))
        self.enterContext(patch.object(prepare, "DISC", prepare.DISC))
        self.configure()
        self.data, self.files = image()

    def configure(self):
        game, assets = portable.storage(self.root)
        bundle = self.root / "game"
        self.enterContext(patch.multiple(portable, ROOT=self.root, ASSETS=assets, GAME=game, BUNDLE=bundle,
            DATA=None, PC=None, INPUTS=None, HOST=bundle / "WET.exe", GUEST=game / "WET.dll",
            STAMP=game / "built.txt", READY=game / ".wet-ready.json", RESUME=game / ".wet-compiled.json",
            PENDING=self.root / "support/.prepare-required"))
        portable.configure_install()

    def test_data_folder_validation_and_update_ownership(self):
        for invalid in ("relative", self.root, self.root / "game", self.root / "support/trap",
                        self.root / "assets/installed", self.root / "path/../game"):
            with self.subTest(path=invalid), patch.dict(os.environ, WET_DATA=str(invalid)):
                with self.assertRaisesRegex(ValueError, "separate WET data"):
                    portable.ensure_storage(self.root, *portable.storage(self.root))
        game = self.root / "custom"
        self.enterContext(patch.dict(os.environ, WET_DATA=str(game)))
        self.configure()
        self.assertEqual(portable.GAME, game)
        self.assertEqual(prepare.DISC, game / "assets/installed/disc")
        portable.PENDING.parent.mkdir()
        portable.PENDING.touch()
        self.assertTrue(portable.pending_update())
        for flag in ("WET_APPIMAGE", "RECOMPLAUNCHER"):
            with patch.dict(os.environ, {flag: "1"}):
                self.assertFalse(portable.pending_update())

    def test_nested_and_legacy_roots(self):
        assets = portable.ASSETS
        loose = assets / "disc"
        self.assertEqual(prepare.DISC, assets / "installed/disc")
        iso = assets / "Source.ISO"
        iso.write_bytes(self.data)
        path, rows = portable.source(self.files, None)
        self.assertEqual(path, iso)
        with patch.object(prepare, "DISC", loose):
            prepare.install(path, rows, self.files)
        iso.unlink()
        self.assertEqual(portable.configure_install(), assets / "installed")
        self.assertEqual(portable.source(self.files, None), (loose, None))
        portable.READY.write_bytes(b"{}")
        self.assertEqual(portable.configure_install(), assets)
        self.assertEqual(prepare.DISC, loose)
        (assets / "installed").mkdir()
        self.assertEqual(portable.configure_install(), assets / "installed")
        prepare.install(loose, None, self.files)
        self.assertEqual(portable.source(self.files, None), (assets / "installed/disc", None))
        self.assertEqual(portable.PC, assets / "installed/pc/lu0")

    def test_resume_is_checked_separately_from_ready(self):
        portable.HOST.write_bytes(b"host")
        (portable.GAME / "settings.toml").write_bytes(b"user")
        self.enterContext(patch.object(portable, "source", return_value=(prepare.DISC, None)))
        self.enterContext(patch.object(portable, "build_movies"))
        compile_game = self.enterContext(patch.object(portable, "compile_guest",
            side_effect=lambda root, disc, dest: dest.write_bytes(b"verified")))
        self.enterContext(patch.object(portable, "shaders", side_effect=[InterruptedError(), {}]))
        with self.assertRaises(InterruptedError):
            portable.install(self.files, "build", None)
        self.assertFalse(portable.READY.exists())
        with self.assertRaisesRegex(ValueError, "missing or stale"):
            portable.ready(self.files, "build", False)
        resume = portable.receipt(portable.RESUME)
        self.assertTrue(portable.current(resume, "build"))
        self.assertFalse(portable.current(resume, "other"))
        portable.GUEST.write_bytes(b"damaged")
        self.assertFalse(portable.current(resume, "build"))
        portable.GUEST.write_bytes(b"verified")
        portable.install(self.files, "build", None)
        compile_game.assert_called_once()
        self.assertFalse(portable.RESUME.exists())
        self.assertTrue(portable.current(portable.receipt(), "build"))
        self.assertEqual((portable.GAME / "settings.toml").read_bytes(), b"user")

    def test_managed_rebuild_without_original_copy(self):
        self.managed_rebuild()

    def test_relocated_managed_rebuild(self):
        data = self.root / "RecompLauncher data"
        ignored = self.root / "standalone"
        self.enterContext(patch.dict(os.environ, RECOMPLAUNCHER_DATA=str(data), WET_DATA=str(ignored)))
        (portable.GAME / "settings.toml").write_bytes(b"original")
        (portable.ASSETS / "old.iso").write_bytes(self.data)
        self.configure()
        self.assertEqual(portable.GAME, data)
        self.assertEqual(portable.PC, data / "assets/installed/pc/lu0")
        with self.assertRaisesRegex(ValueError, "Place your WET ISO"):
            portable.source(self.files, None)
        self.managed_rebuild()
        self.assertTrue((data / "assets/installed/disc/default.xex").is_file())
        self.assertFalse(ignored.exists())
        self.assertEqual((portable.BUNDLE / "settings.toml").read_bytes(), b"original")
        self.assertEqual({p.name for p in portable.BUNDLE.iterdir()}, {"WET.exe", "settings.toml"})

    def managed_rebuild(self):
        self.enterContext(patch.dict(os.environ, RECOMPLAUNCHER="1"))
        output = self.enterContext(patch("sys.stdout", new_callable=io.StringIO))
        iso = self.root / "WET disc.iso"
        iso.write_bytes(self.data)
        portable.HOST.write_bytes(b"host")
        settings = portable.GAME / "settings.toml"
        settings.write_bytes(b"user")
        self.enterContext(patch.object(portable, "build_movies"))
        self.enterContext(patch.object(portable, "movies_valid", return_value=True))
        self.enterContext(patch.object(portable, "inputs_valid", return_value=True))
        compile_game = self.enterContext(patch.object(portable, "compile_guest",
            side_effect=lambda root, disc, dest: dest.write_bytes(b"verified")))
        cache = portable.GAME / "cache"
        cache.mkdir()
        for name in portable.SHADERS:
            (cache / name).write_bytes(b"cache content")
        entries = {name: [13, portable.digest(cache / name)] for name in portable.SHADERS}
        shaders = self.enterContext(patch.object(portable, "shaders", return_value=entries))
        portable.install(self.files, "build", str(iso))
        self.assertIn("progress 1 WET is ready", output.getvalue())
        original = portable.READY.read_bytes()
        iso.unlink()
        portable.install(self.files, "build", None)
        self.assertIn("progress 1 Already built", output.getvalue())
        shaders.assert_called_once()
        compile_game.assert_called_once()
        with self.assertRaises(FileNotFoundError):
            portable.install(self.files, "build", str(iso))
        self.assertIn("wrong-input game ", output.getvalue())
        self.assertEqual(portable.READY.read_bytes(), original)
        # A new version should use the installed disc and survive a killed setup.
        shaders.side_effect = [InterruptedError(), entries]
        with self.assertRaises(InterruptedError):
            portable.install(self.files, "next", None)
        self.assertFalse(portable.READY.exists())
        self.assertTrue(portable.current(portable.receipt(portable.RESUME), "next"))
        portable.install(self.files, "next", None)
        self.assertEqual(compile_game.call_count, 2)
        self.assertEqual(settings.read_bytes(), b"user")
        portable.ready(self.files, "next", True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
