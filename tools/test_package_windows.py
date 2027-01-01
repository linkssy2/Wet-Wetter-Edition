"""Offline checks for WET's two release identities and shipping host."""
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_windows as package
import portable_compile
import check_updates as check


class Metadata(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.manager = self.root / "recomplauncher.json"
        self.release = self.root / "release.json"

    def stage(self):
        files = {self.manager.name: self.manager, package.PAYLOAD + "/release.json": self.release}
        package.package(self.root, files, {name: package.digest(path) for name, path in files.items()})
        return self.root / package.NAME

    def test_private_package_stays_offline(self):
        self.manager.write_text('{"format":1}')
        self.release.write_text('{"repo":null,"version":"0.1"}')
        stage = self.stage()
        self.assertTrue((self.root / (package.NAME + "-windows.zip")).is_file())
        self.assertFalse((self.root / (package.NAME + ".zip")).exists())
        manager = stage / self.manager.name
        release = stage / package.PAYLOAD / "release.json"
        self.assertEqual(manager.read_bytes(), self.manager.read_bytes())
        self.assertEqual(release.read_bytes(), self.release.read_bytes())
        with patch.object(check, "RELEASE", release), patch.dict(os.environ, clear=True), \
                patch.object(check, "HTTPSConnection") as public:
            self.assertEqual(check.check(), check.OFFLINE)
            public.assert_not_called()

    def test_connected_package_keeps_updater_identity_separate(self):
        self.manager.write_text('{"format":1}')
        self.release.write_text('{"repo":"example/WET","version":"1.0"}')
        self.stage()

    def test_shared_launcher_profile(self):
        profile = json.loads((package.ROOT / "recomplauncher.json").read_bytes())
        package.check_manager(profile)
        self.assertNotIn("repo", profile)
        self.assertEqual(profile["inputs"][0]["check"]["ids"], ["425307DB"])
        self.assertEqual(profile["config"][0]["file"], [{"path": "{data}/settings.toml"}])
        self.assertIn("{data}/hdd/hdd/Content/E000000000000001/425307DB/00000001", profile["saves"])
        ids = [setting["id"] for setting in profile["settings"]]
        self.assertTrue(ids and len(ids) == len(set(ids)))
        for action in ("prepare", "start"):
            with self.subTest(action=action), patch.dict(profile[action], program=["Play WET.exe"]):
                with self.assertRaisesRegex(ValueError, "Unexpected RecompLauncher"):
                    package.check_manager(profile)

    def test_profile_must_omit_repo_on_both_hosts(self):
        for repo, manager in ((None, {"repo": "example/WET"}), (None, {"repo": None}),
                              ("example/WET", {"repo": "example/WET"}), ("example/WET", {"repo": None}),
                              ("example/WET", {"repo": "example/Other"})):
            with self.subTest(repo=repo, manager=manager), self.assertRaises(ValueError):
                self.manager.write_text(json.dumps(manager))
                self.release.write_text(json.dumps({"repo": repo, "version": "1.0"}))
                package.release_metadata(self.manager, self.release)

    def test_missing_or_malformed_identity(self):
        self.manager.write_text('{}')
        for release in ('{"version":"1.0"}', '{"repo":null,"version":null}', '{"repo":null,"version":"x"}',
                        '{"repo":"example/WET","repo":null,"version":"1.0"}'):
            with self.subTest(release=release), self.assertRaises(ValueError):
                self.release.write_text(release)
                package.release_metadata(self.manager, self.release)
        for repo in ("", "example", "example/..", "https://example/WET", ["example/WET"]):
            with self.subTest(repo=repo), self.assertRaises(ValueError):
                self.manager.write_text('{"format":1}')
                self.release.write_text(json.dumps({"repo": repo, "version": "1.0"}))
                package.release_metadata(self.manager, self.release)

    def test_ambiguous_manager_rejected_even_with_valid_hashes(self):
        self.manager.write_text('{"repo":"other/WET","repo":"example/WET"}')
        self.release.write_text('{"repo":"example/WET","version":"1.0"}')
        with self.assertRaisesRegex(ValueError, "Duplicate key"):
            self.stage()
        self.assertFalse((self.root / package.ARCHIVE).exists())

    def test_translation_rejects_one_changed_unit(self):
        names = ("host_bodies.cpp", "ppc_recomp_shared.h", "exports.def",
                 *(unit + ".cpp" for unit in portable_compile.UNITS))
        digest = hashlib.sha256()
        for name in names:
            data = name.encode("ascii")
            (self.root / name).write_bytes(data)
            digest.update(hashlib.sha256(data).digest())
        with patch.object(portable_compile, "TRANSLATION_SHA256", digest.hexdigest()):
            package.check_translation(self.root)
            (self.root / "ppc_recomp.7.cpp").write_bytes(b"damaged")
            with self.assertRaisesRegex(ValueError, "translation"):
                package.check_translation(self.root)

    def test_stale_scene_pipelines(self):
        keys = (17, 29, 91)
        header = ", ".join(f"0x{k:016x}ULL" for k in keys)
        table = b"".join(k.to_bytes(8, "little") for k in keys)
        package.check_scene_pipelines(b"MZ" + table + b"end", header)
        with self.assertRaisesRegex(ValueError, "Stale WET"):
            package.check_scene_pipelines(table[:-8], header)
        with self.assertRaisesRegex(ValueError, "Invalid WET"):
            package.check_scene_pipelines(table, "")

    def test_host(self):
        host = "--prepare-shaders".encode("utf-16-le")
        with self.assertRaisesRegex(ValueError, "disc identity"):
            package.check_host(host + b"0" * 40 + b"\0")
        host += package.XEX_SHA1.encode("ascii") + b"\0"
        package.check_host(host)
        with self.assertRaisesRegex(ValueError, "shader preparation"):
            package.check_host(b"MZ")
        for switch in ("WET_PAD", "BODYCOUNT_VERIFY_SYNC", "REXLIVELESS_LOOPBACK_SLOT",
                       "WET_VIEW_CAPTURE", "WET_FRAME_TIMES"):
            for encoding in ("utf-8", "utf-16-le"):
                with self.subTest(switch=switch, encoding=encoding), self.assertRaisesRegex(ValueError, switch):
                    package.check_host(host + switch.encode(encoding))


if __name__ == "__main__":
    unittest.main()
