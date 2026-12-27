"""Offline release tests with local, synthetic Windows packages and GitHub responses."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_updates as check
import install_update as update
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import portable

REPO = "example/WET"
TAG = "v1.2.0"


def package(version, extra=None):
    data = {name: b"same" for name in sorted(update.REQUIRED)}
    data[update.IDENTITY] = json.dumps({"repo": REPO, "version": version}).encode()
    data[update.HOST] = version.encode()
    data.update(extra or {})
    data[update.SUMS] = "".join(f"{hashlib.sha256(raw).hexdigest()}  {n}\n" for n, raw in data.items()).encode()
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, raw in data.items():
            archive.writestr(check.package_root(version) + "/" + name, raw)
    return stream.getvalue()


def release(data):
    return {"draft": False, "prerelease": False, "published_at": "2026-01-01", "tag_name": TAG,
            "assets": [{"name": check.package_name(TAG), "state": "uploaded", "size": len(data),
                        "digest": "sha256:" + hashlib.sha256(data).hexdigest()}]}


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.base, self.stage = work / "Test installation", work / "stage"
        self.stage.mkdir()
        self.data = package("1.2.0", {"support/payload/new.py": b"new"})
        self.release = release(self.data)
        update.extract(io.BytesIO(package("1.1.0", {"support/payload/old.py": b"old"})), self.base, "v1.1.0")
        self.identity = self.base / update.IDENTITY
        self.enterContext(patch.object(check, "RELEASE", self.identity))
        self.enterContext(patch.dict(os.environ, RECOMPLAUNCHER="0", WET_APPIMAGE="0", WET_GITHUB_TOKEN="",
                                     WET_CANCEL_FILE=""))

    def test_offline_and_managed(self):
        with patch.object(check, "HTTPSConnection") as network:
            self.identity.write_text('{"repo":null,"version":null}')
            self.assertEqual(check.check(), check.OFFLINE)
            self.identity.unlink()
            self.assertEqual(check.check(), check.OFFLINE)
            self.identity.write_text('{"repo":"example/game","version":"1.0"}')
            os.environ["RECOMPLAUNCHER"] = "1"
            self.assertIn("RecompLauncher", check.check())
            os.environ.update(RECOMPLAUNCHER="0", WET_APPIMAGE="1")
            self.assertIn("AppImage", check.check())
            with patch.object(sys, "argv", ["install_update.py", "--install", TAG]), self.assertRaisesRegex(ValueError, "AppImage"):
                update.main()
            network.assert_not_called()

    def test_offline_build_has_no_test_transport(self):
        self.identity.write_text('{"repo":null,"version":"0.1"}')
        with patch.object(check, "HTTPSConnection") as network:
            self.assertEqual(check.check(), check.OFFLINE)
            with self.assertRaisesRegex(ValueError, "No release feed"):
                update.download(None, TAG, {}, self.stage / "test.zip")
            network.assert_not_called()

    def test_private_draft_and_access_errors(self):
        self.identity.write_text(json.dumps({"repo": check.PROJECT, "version": "0.1"}))
        with patch.object(check, "HTTPSConnection") as conn:
            reply = conn.return_value.getresponse.return_value
            for status in (401, 404):
                reply.status = status
                self.assertEqual(check.check(), check.RESTRICTED)
            reply.status = 200
            reply.read.return_value = json.dumps([dict(self.release, draft=True)]).encode()
            self.assertIn("No numbered", check.check())
            os.environ["WET_GITHUB_TOKEN"] = "test-secret"
            self.assertIn("No numbered", check.check())
            self.assertEqual(conn.return_value.request.call_args.kwargs["headers"]["Authorization"], "Bearer test-secret")
            self.assertNotIn("Authorization", check.api_headers("other/WET"))

    def test_private_download_never_forwards_access(self):
        os.environ["WET_GITHUB_TOKEN"] = "test-secret"
        blob = self.stage / check.package_name(TAG)
        with patch.object(update, "HTTPSConnection") as conn:
            redirect, stream = unittest.mock.Mock(), io.BytesIO(self.data)
            redirect.status, stream.status, stream.length = 302, 200, len(self.data)
            redirect.getheader.return_value = "https://release-assets.githubusercontent.com/path?test=1"
            conn.return_value.getresponse.side_effect = (redirect, stream)
            update.download(check.PROJECT, TAG, dict(self.release["assets"][0], id=12), blob)
            api, cdn = conn.return_value.request.call_args_list
            self.assertEqual(api.args[1], f"/repos/{check.PROJECT}/releases/assets/12")
            self.assertEqual(api.kwargs["headers"]["Authorization"], "Bearer test-secret")
            self.assertNotIn("Authorization", cdn.kwargs["headers"])
            self.assertEqual(blob.read_bytes(), self.data)

    def test_metadata_only_preserves_ready_guest(self):
        self.enterContext(patch.multiple(portable, ROOT=self.base, HOST=self.base / update.HOST,
                                         GUEST=self.base / "game/WET.dll", READY=self.base / update.READY,
                                         STAMP=self.base / "game/compiler/work/WET/built.txt"))
        portable.GUEST.write_bytes(b"private compiled guest")
        portable.STAMP.parent.mkdir(parents=True)
        portable.STAMP.write_bytes((portable.stamp_for(portable.HOST) + "\n").encode("ascii"))
        receipt = {"package": portable.package(True), "guest": portable.digest(portable.GUEST)}
        portable.READY.write_text(json.dumps(receipt))
        self.assertTrue(portable.current(portable.receipt(), portable.package(False)))
        before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in (portable.GUEST, portable.STAMP, portable.READY)}
        new = self.stage / "new"
        data = package("1.2.0", {update.HOST: b"1.1.0", "support/payload/old.py": b"old"})
        update.extract(io.BytesIO(data), new, TAG)
        changes = update.plan(self.base, new)
        self.assertEqual(set(changes), {update.IDENTITY, update.SUMS})
        update.commit(self.base, self.stage, changes)
        self.assertEqual(check.release_info(self.identity)[2], (1, 2, 0))
        self.assertFalse((self.base / update.PREPARE).exists())
        self.assertTrue(portable.current(portable.receipt(), portable.package(True)))
        self.assertEqual(before, {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in before})

    def test_wrong_internal_release_identity(self):
        prior = update.inventory(self.base)
        for repo, version in ((REPO, "1.2.1"), ("other/WET", "1.2.0")):
            with self.subTest(repo=repo, version=version):
                identity = json.dumps({"repo": repo, "version": version}).encode()
                data = package("1.2.0", {update.IDENTITY: identity})
                with patch.object(update, "latest_release", return_value=release(data)), \
                        patch.object(update, "HTTPSConnection") as cdn, patch.object(update, "handoff") as handoff:
                    stream = io.BytesIO(data)
                    stream.status, stream.length = 200, len(data)
                    cdn.return_value.getresponse.return_value = stream
                    with self.assertRaisesRegex(ValueError, "Wrong game or version"):
                        update.install(self.base, TAG, 1)
                    handoff.assert_not_called()
                self.assertEqual(update.inventory(self.base), prior)
                self.assertFalse(list((self.base / update.DATA).glob(".wet-update-*")))

    def test_incomplete_inventory(self):
        sums = self.base / update.SUMS
        lines = sums.read_text().splitlines(keepends=True)
        sums.write_text("".join(line for line in lines if not line.rstrip().endswith("  game/compiler/WET.lib")))
        with self.assertRaisesRegex(ValueError, "Incomplete Windows package"):
            update.inventory(self.base)

    def test_check_and_download(self):
        rows = [self.release, dict(self.release, draft=True, tag_name="v4.0"),
                dict(self.release, prerelease=True, tag_name="v3.0")]
        with patch.object(check, "HTTPSConnection") as api:
            response = api.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(rows).encode()
            self.assertEqual(check.check(), "update|" + TAG)
            self.assertEqual(api.call_args.args[0], "api.github.com")
            self.assertEqual(api.return_value.request.call_args.args[1], f"/repos/{REPO}/releases?per_page=100")
        blob = self.stage / check.package_name(TAG)
        with patch.object(update, "HTTPSConnection") as cdn:
            redirect, stream = unittest.mock.Mock(), io.BytesIO(self.data)
            redirect.status, stream.status, stream.length = 302, 200, len(self.data)
            redirect.getheader.return_value = "https://release-assets.githubusercontent.com/test"
            cdn.return_value.getresponse.side_effect = (redirect, stream)
            update.download(REPO, TAG, self.release["assets"][0], blob)
            self.assertEqual(cdn.call_args.args[0], "release-assets.githubusercontent.com")
        self.assertEqual(blob.read_bytes(), self.data)

    def test_release_filename_and_wrapper_follow_offered_version(self):
        self.assertEqual(check.package_name("v0.1", "Windows"), "Wet-Wetter-Edition-0.1.zip")
        self.assertEqual(check.package_name("0.1", "Linux"), "Wet-Wetter-Edition-0.1.tar.gz")
        self.assertEqual(check.package_name("v0.1.1", "Windows"), "Wet-Wetter-Edition-0.1.1-windows.zip")
        self.assertEqual(check.install_asset(self.release)["name"], "Wet-Wetter-Edition-1.2.0-windows.zip")
        legacy = "Wet-Wetter-Edition-1.2.0.zip"
        with patch.dict(self.release["assets"][0], name=legacy):
            self.assertEqual(check.install_asset(self.release)["name"], legacy)
        qualified = "Wet-Wetter-Edition-1.2.0-Windows-x64.zip"
        with patch.dict(self.release["assets"][0], name=qualified):
            self.assertEqual(check.install_asset(self.release)["name"], qualified)
        self.assertEqual(check.package_name(TAG, "Linux", qualified=True), "Wet-Wetter-Edition-1.2.0-Linux-x86_64.tar.gz")
        with patch.dict(self.release, assets=self.release["assets"] + [dict(self.release["assets"][0], name=qualified)]):
            self.assertIsNone(check.install_asset(self.release))
        for item in ("Wet-Wetter-Edition-1.1.0.zip", "Wet-Wetter-Edition-1.2.0.tar.gz",
                     "Wet-Wetter-Edition-Source-1.2.0.zip", "WET-Windows.zip"):
            with patch.dict(self.release["assets"][0], name=item):
                self.assertIsNone(check.install_asset(self.release))
        with self.assertRaises(ValueError):
            update.extract(io.BytesIO(self.data), self.stage / "wrong", "v1.2.1")

    def test_invalid_asset_or_downgrade(self):
        for changes in ({"digest": None}, {"size": -1}, {"name": "other.zip"}, {"state": "pending"}):
            with patch.dict(self.release["assets"][0], changes):
                self.assertIsNone(check.install_asset(self.release))
        with patch.object(check, "latest_release", return_value=dict(self.release, tag_name="v1.0")):
            self.assertIn("up to date", check.check())
        with self.assertRaises(ValueError):
            update.install(self.base, "v1.0", 1)

    def test_bad_digest_and_redirect(self):
        for bad in ("http://github.com/download", "https://example.org/download", None):
            with patch.object(update, "HTTPSConnection") as cdn, self.assertRaises(ValueError):
                reply = cdn.return_value.getresponse.return_value
                if bad:
                    reply.status = 302
                    reply.getheader.return_value = bad
                else:
                    reply.status, reply.length = 200, len(self.data)
                    reply.read.side_effect = (b"X" * len(self.data), b"")
                update.download(REPO, TAG, self.release["assets"][0], self.stage / "test.zip")

    def test_scope_and_preservation(self):
        protected = ("game/hdd/profile.bin", "game/settings.toml", "game/cache/pipelines.bin", "game/WET.dll",
                     "game/compiler/work/WET/built.txt", "support/launcher/preferences.ini", "assets/disc/default.xex",
                     "assets/update/default.xex", "assets/pc/gui/menu.xml", "game/logs/wet.log",
                     "assets/installed/disc/default.xex", "assets/installed/update/default.xex",
                     "assets/installed/pc/gui/menu.xml")
        for name in protected:
            self.assertFalse(update.owned(name))
            path = self.base / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"private")
        (self.base / update.READY).write_bytes(b"ready")
        new = self.stage / "new"
        update.extract(io.BytesIO(self.data), new, TAG)
        update.commit(self.base, self.stage, update.plan(self.base, new))
        self.assertEqual(check.release_info(self.identity)[2], (1, 2, 0))
        self.assertTrue((self.base / update.PREPARE).exists())
        self.assertFalse((self.base / update.READY).exists())
        self.assertFalse((self.base / "support/payload/old.py").exists())
        for name in protected:
            self.assertEqual((self.base / name).read_bytes(), b"private")
        for name, expected in update.inventory(self.base)[0].items():
            self.assertEqual(update.digest(self.base / name), expected)

    def test_invalid_paths(self):
        for i, n in enumerate(("../test", "support/payload/../escape", "game/hdd/save", "game/settings.toml",
                  "support/payload/NUL", "support/payload/test:other", "support/payload/Name.")):
            with self.assertRaises(ValueError):
                update.extract(io.BytesIO(package("1.2.0", {n: b"x"})), self.stage / str(i), TAG)

    def test_conflict_and_rollback(self):
        new = self.stage / "new"
        update.extract(io.BytesIO(self.data), new, TAG)
        prior = {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}
        changes = update.plan(self.base, new)
        (new / update.IDENTITY).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            update.commit(self.base, self.stage, changes)
        # Force a late failure after replacing the executable and identity.
        update.extract(io.BytesIO(self.data), self.stage / "copy", TAG)
        (new / update.IDENTITY).write_bytes((self.stage / "copy" / update.IDENTITY).read_bytes())
        replace = Path.replace
        def fail_final_file(src, dst):
            if src == new / update.SUMS:
                raise PermissionError("locked")
            return replace(src, dst)
        with patch.object(Path, "replace", fail_final_file), self.assertRaises(PermissionError):
            update.commit(self.base, self.stage, changes)
        self.assertEqual(prior, {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()})
        (self.base / update.HOST).write_bytes(b"locally modified")
        with self.assertRaisesRegex(ValueError, "local edits"):
            update.plan(self.base, self.stage / "copy")


if __name__ == "__main__":
    unittest.main()
