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
            archive.writestr(update.PACKAGE[:-4] + "/" + name, raw)
    return stream.getvalue()


def release(data):
    return {"draft": False, "prerelease": False, "published_at": "2026-01-01", "tag_name": TAG,
            "assets": [{"name": update.PACKAGE, "state": "uploaded", "size": len(data),
                        "digest": "sha256:" + hashlib.sha256(data).hexdigest()}]}


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.base, self.stage = work / "Test installation", work / "stage"
        self.stage.mkdir()
        self.data = package("1.2.0", {"support/payload/new.py": b"new"})
        self.release = release(self.data)
        update.extract(io.BytesIO(package("1.1.0", {"support/payload/old.py": b"old"})), self.base)
        self.identity = self.base / update.IDENTITY
        self.enterContext(patch.object(check, "RELEASE", self.identity))
        self.enterContext(patch.dict(os.environ, RECOMPLAUNCHER="0", WET_QA_PORT="", WET_QA_INSTALL="",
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
            network.assert_not_called()

    def test_versioned_private_build_needs_scoped_test_feed(self):
        self.identity.write_text('{"repo":null,"version":"0.1.0"}')
        with patch.object(check, "HTTPConnection") as local, patch.object(check, "HTTPSConnection") as public:
            self.assertEqual(check.check(), check.OFFLINE)
            os.environ.update(WET_QA_INSTALL=str(self.base), WET_QA_PORT="18425")
            self.assertEqual(check.check(), check.OFFLINE)  # No external marker.
            marker = self.base.parent / ".wet-qa.json"
            marker.write_text(json.dumps({"port": 18425, "sha256": "1" * 64}))
            with patch.dict(os.environ, WET_QA_INSTALL=str(self.stage)):
                self.assertEqual(check.check(), check.OFFLINE)
            with patch.dict(os.environ, WET_QA_PORT="18426"), self.assertRaisesRegex(ValueError, "Invalid local test"):
                check.check()
            local.assert_not_called()
            public.assert_not_called()

    def test_private_digest_pin_rejected_before_download(self):
        self.identity.write_text('{"repo":null,"version":"0.1.0"}')
        os.environ.update(WET_QA_INSTALL=str(self.base), WET_QA_PORT="18425")
        (self.base.parent / ".wet-qa.json").write_text(json.dumps({"port": 18425, "sha256": "0" * 64}))
        target = self.stage / update.PACKAGE
        with patch.object(update, "HTTPConnection") as local, patch.object(update, "HTTPSConnection") as public:
            with self.assertRaisesRegex(ValueError, "Unexpected private archive digest"):
                update.download(None, TAG, self.release["assets"][0], target)
            local.assert_not_called()
            public.assert_not_called()
        self.assertFalse(target.exists())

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
        update.extract(io.BytesIO(data), new)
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
        blob = self.stage / update.PACKAGE
        with patch.object(update, "HTTPSConnection") as cdn:
            redirect, stream = unittest.mock.Mock(), io.BytesIO(self.data)
            redirect.status, stream.status, stream.length = 302, 200, len(self.data)
            redirect.getheader.return_value = "https://release-assets.githubusercontent.com/test"
            cdn.return_value.getresponse.side_effect = (redirect, stream)
            update.download(REPO, TAG, self.release["assets"][0], blob)
            self.assertEqual(cdn.call_args.args[0], "release-assets.githubusercontent.com")
        self.assertEqual(blob.read_bytes(), self.data)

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
        update.extract(io.BytesIO(self.data), new)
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
                update.extract(io.BytesIO(package("1.2.0", {n: b"x"})), self.stage / str(i))

    def test_conflict_and_rollback(self):
        new = self.stage / "new"
        update.extract(io.BytesIO(self.data), new)
        prior = {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}
        changes = update.plan(self.base, new)
        (new / update.IDENTITY).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            update.commit(self.base, self.stage, changes)
        # Force a late failure after replacing the executable and identity.
        update.extract(io.BytesIO(self.data), self.stage / "copy")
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
