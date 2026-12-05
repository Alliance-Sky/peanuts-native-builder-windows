# Developed by @davdxpx
import hashlib
import http.server
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gui"))
HAS_QT = bool(importlib.util.find_spec("PySide6"))
if HAS_QT:
    from PySide6.QtCore import QObject, Signal

    import selfupdate as su

SHA = "a" * 64
GOOD = {"builder": "1.0.1", "peanuts": "0.1.12", "upstream": "abd711af", "files": {"PeanutsBuilder-Setup.exe": SHA, "PeanutsBuilder-Windows-Portable.zip": SHA}}
BODY = os.urandom(300_000)


class Server(http.server.BaseHTTPRequestHandler):
    """Serves BODY at any path, with Range like GitHub's download host; release.json from the class attribute."""

    release = b""

    def do_GET(self):
        if self.path.endswith("release.json"):
            data, start = self.release, 0
        else:
            data, start = BODY, int((self.headers.get("Range") or "bytes=0-")[6:].split("-")[0])
        if start >= len(data) and start:
            self.send_response(416)
            self.end_headers()
            return
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        self.wfile.write(data[start:])

    def log_message(self, *args):
        pass


@unittest.skipUnless(HAS_QT, "selfupdate needs PySide6")
class SelfUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(self.tmp / "data")})
        env.start()
        self.addCleanup(env.stop)

    def test_versioned_file_names_from_1_3(self) -> None:
        sha = GOOD["files"]["PeanutsBuilder-Setup.exe"]
        new = {**GOOD, "builder": "1.3.0", "files": {"PeanutsBuilder-Setup-1.3.0.exe": sha, "PeanutsBuilder-Windows-Portable-1.3.0.zip": sha}}
        self.assertEqual(su.parse_release(json.dumps(new).encode())["files"], new["files"])
        wrong = {**new, "files": {"PeanutsBuilder-Setup-1.2.9.exe": sha, "PeanutsBuilder-Windows-Portable-1.3.0.zip": sha}}
        self.assertIsNone(su.parse_release(json.dumps(wrong).encode()))  # another version's file

    def test_version_comparison(self):
        self.assertTrue(su.newer("1.0.1", "1.0.0"))
        self.assertTrue(su.newer("1.10.0", "1.9.9"))
        self.assertTrue(su.newer("2.0.0", "1.99.99"))
        self.assertFalse(su.newer("1.0.0", "1.0.0"))
        self.assertFalse(su.newer("0.9.9", "1.0.0"))
        self.assertFalse(su.newer("1.0.1", ""))  # a copy run from source
        self.assertFalse(su.newer("1.0.1-beta", "1.0.0"))

    def test_a_release_json_that_fails_any_check_is_ignored(self):
        self.assertEqual(su.parse_release(json.dumps(GOOD).encode()), GOOD)
        bad = [
            b"not json", b"\xff\xfe", b"[]",
            {**GOOD, "builder": "1.0"}, {**GOOD, "builder": 101}, {**GOOD, "peanuts": "0.1.12-1"}, {**GOOD, "upstream": "../x"},
            {**GOOD, "files": {**GOOD["files"], "other.exe": SHA}}, {**GOOD, "files": {"PeanutsBuilder-Setup.exe": SHA}},
            {**GOOD, "files": {**GOOD["files"], "PeanutsBuilder-Setup.exe": "A" * 64}},
            {**GOOD, "files": {**GOOD["files"], "PeanutsBuilder-Setup.exe": "a" * 63}},
            {k: v for k, v in GOOD.items() if k != "peanuts"},
        ]
        for raw in bad:
            with self.subTest(raw=raw):
                self.assertIsNone(su.parse_release(raw if isinstance(raw, bytes) else json.dumps(raw).encode()))

    def test_fetch_says_what_went_wrong(self):
        Server.release = json.dumps(GOOD).encode()
        self.assertEqual(su.fetch_release(self.url + "/release.json"), GOOD)
        Server.release = b"{}"
        with self.assertRaisesRegex(su.UpdateError, "could not be read"):
            su.fetch_release(self.url + "/release.json")
        with self.assertRaisesRegex(su.UpdateError, "internet connection"):
            su.fetch_release("http://127.0.0.1:9/release.json")

    def test_installed_and_portable_copies(self):
        root = self.tmp / "app"
        root.mkdir()
        (root / "PeanutsBuilder.exe").write_bytes(b"")
        self.assertEqual(su.copy_kind(root), "portable")
        (root / "unins000.exe").write_bytes(b"")
        self.assertEqual(su.copy_kind(root), "installed")

    def test_download_checks_and_resumes(self):
        sha = hashlib.sha256(BODY).hexdigest()
        dest = self.tmp / "update" / "1.0.1-PeanutsBuilder-Setup.exe"
        seen = []
        self.assertEqual(su.download(self.url + "/f", dest, sha, lambda d, t: seen.append((d, t))), dest)
        self.assertEqual(dest.read_bytes(), BODY)
        self.assertEqual(seen[-1], (len(BODY), len(BODY)))
        dest.unlink()
        # a cancelled download keeps its part, and the next one goes on from there
        with self.assertRaises(su.Cancelled):
            su.download(self.url + "/f", dest, sha, cancelled=lambda: True)
        part = dest.with_name(dest.name + ".part")
        part.write_bytes(BODY[:100_000])
        seen.clear()
        su.download(self.url + "/f", dest, sha, lambda d, t: seen.append((d, t)))
        self.assertEqual(dest.read_bytes(), BODY)
        self.assertEqual(seen[0][1], len(BODY))
        self.assertFalse(part.exists())

    def test_a_download_that_does_not_match_is_thrown_away(self):
        dest = self.tmp / "update" / "1.0.1-PeanutsBuilder-Setup.exe"
        with self.assertRaisesRegex(su.UpdateError, "thrown away"):
            su.download(self.url + "/f", dest, "0" * 64)
        self.assertEqual(list(dest.parent.iterdir()), [])

    def test_unpack_beside_the_program_folder(self):
        root = self.tmp / "PeanutsBuilder"
        good, bad = self.tmp / "good.zip", self.tmp / "bad.zip"
        with zipfile.ZipFile(good, "w") as z:
            z.writestr("PeanutsBuilder.exe", "new")
            z.writestr("gui/peanuts_gui_win.py", "new")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("other.txt", "x")
        self.assertEqual(su.unpack(good, root), self.tmp / "PeanutsBuilder.new")
        self.assertTrue((self.tmp / "PeanutsBuilder.new" / "gui" / "peanuts_gui_win.py").is_file())
        with self.assertRaises(su.UpdateError):
            su.unpack(bad, root)
        self.assertFalse((self.tmp / "PeanutsBuilder.new").exists())

    def test_tidy_after_an_update(self):
        root, folder = self.tmp / "PeanutsBuilder", self.tmp / "update"
        (self.tmp / "PeanutsBuilder.old").mkdir()
        (self.tmp / "PeanutsBuilder.old" / "PeanutsBuilder.exe").write_bytes(b"")
        folder.mkdir()
        for name in ("1.0.1-PeanutsBuilder-Setup.exe", "1.0.0-PeanutsBuilder-Setup.exe.part", "1.0.2-PeanutsBuilder-Setup.exe.part", "state.json"):
            (folder / name).write_bytes(b"")
        su.tidy(root, folder, "1.0.1")
        self.assertFalse((self.tmp / "PeanutsBuilder.old").exists())
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["1.0.2-PeanutsBuilder-Setup.exe.part", "state.json"])

    @unittest.skipUnless(sys.platform == "win32", "the helper is a Windows PowerShell script")
    def test_the_portable_swap(self):
        root, new = self.tmp / "PeanutsBuilder", self.tmp / "PeanutsBuilder.new"
        for folder, words in ((root, "old"), (new, "new")):
            (folder / "gui").mkdir(parents=True)
            (folder / "gui" / "file.txt").write_text(words)
        closing = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
        cmd = su.swap_command(root, new, closing.pid, su.SWAP)
        self.assertEqual(subprocess.run(cmd, creationflags=su.NO_WINDOW, timeout=60).returncode, 0)
        closing.wait()
        self.assertEqual((root / "gui" / "file.txt").read_text(), "new")
        self.assertEqual((self.tmp / "PeanutsBuilder.old" / "gui" / "file.txt").read_text(), "old")
        self.assertFalse(new.exists())

        # a folder that stays locked changes nothing
        (new / "gui").mkdir(parents=True)
        with (root / "gui" / "file.txt").open("rb"):
            got = subprocess.run(cmd[:-6] + ["-Root", str(root), "-New", str(new), "-Tries", "2"], creationflags=su.NO_WINDOW, timeout=60)
        self.assertEqual(got.returncode, 1)
        self.assertEqual((root / "gui" / "file.txt").read_text(), "new")
        self.assertTrue(new.is_dir())


if HAS_QT:

    class FakeQueue(QObject):
        changed = Signal()
        running = False

    class FakeBackend(QObject):
        stateChanged = Signal()

        def __init__(self):
            super().__init__()
            self._queue = FakeQueue()

        class _Now:
            @staticmethod
            def emit(fn):
                fn()

        _call = _Now()
        state = "empty"

        def _work(self, work, then):
            try:
                got = work()
            except Exception as exc:
                got = exc
            then(got)


@unittest.skipUnless(HAS_QT, "selfupdate needs PySide6")
class UpdatesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(self.tmp / "data")})
        env.start()
        self.addCleanup(env.stop)
        self.root = self.tmp / "PeanutsBuilder"
        self.root.mkdir()
        (self.root / "VERSION").write_text("1.0.0")
        (self.root / "PeanutsBuilder.exe").write_bytes(b"")
        self.backend = FakeBackend()
        self.patch("fetch_release", return_value=GOOD)

    def patch(self, name, **kw):
        p = mock.patch.object(su, name, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def updates(self):
        up = su.Updates(self.backend, self.root)
        self.left = []
        up.leave.connect(lambda: self.left.append(True))
        return up

    def test_a_newer_release_is_shown_and_can_be_put_away(self):
        up = self.updates()
        up.check()
        self.assertEqual((up.state, up.shown, up.release["builder"]), ("ready", True, "1.0.1"))
        up.dismiss()
        self.assertFalse(up.shown)
        self.assertEqual(json.loads((self.tmp / "data" / "update" / "state.json").read_text())["skipped"], "1.0.1")
        self.assertFalse(self.updates().shown)  # still put away after a restart

    def test_a_quiet_check_shows_nothing_when_offline(self):
        self.patch("fetch_release", side_effect=su.UpdateError(su.OFFLINE))
        up = self.updates()
        up.startup()
        self.assertEqual((up.state, up.message, up.shown), ("", "", False))
        up.check()
        self.assertEqual(up.message, su.OFFLINE)

    def test_on_start_at_most_once_a_day(self):
        fetch = su.fetch_release
        self.updates().startup()
        self.updates().startup()
        self.assertEqual(fetch.call_count, 1)
        up = self.updates()
        up.setOnStart(False)
        (self.tmp / "data" / "update" / "state.json").write_text(json.dumps({"onStart": False, "last": "2020-01-01T00:00:00"}))
        self.updates().startup()
        self.assertEqual(fetch.call_count, 1)

    def test_a_broken_state_file_is_set_aside(self):
        folder = self.tmp / "data" / "update"
        folder.mkdir(parents=True)
        (folder / "state.json").write_text("{nope")
        self.assertTrue(self.updates().onStart)
        self.assertTrue((folder / "state.json.broken").is_file())

    def test_no_update_starts_while_a_build_runs(self):
        download = self.patch("download", side_effect=lambda url, dest, *a, **k: dest)
        self.patch("unpack", return_value=self.tmp / "PeanutsBuilder.new")
        swap = self.patch("start_swap")
        up = self.updates()
        up.check()
        self.backend.state = "building"
        self.backend._queue.running = True
        up.update()
        self.assertEqual(up.state, "waiting")
        download.assert_not_called()
        self.backend.state = "done"  # one game of the list is done, the next one follows
        self.backend.stateChanged.emit()
        self.assertEqual(up.state, "waiting")
        download.assert_not_called()
        self.backend._queue.running = False  # the list is done
        self.backend._queue.changed.emit()
        download.assert_called_once()
        swap.assert_called_once()
        self.assertEqual(self.left, [True])

    def test_the_installed_copy_runs_the_setup(self):
        (self.root / "unins000.exe").write_bytes(b"")
        download = self.patch("download", side_effect=lambda url, dest, *a, **k: dest)
        setup = self.patch("start_installer")
        swap = self.patch("start_swap")
        up = self.updates()
        up.check()
        up.update()
        url, dest = download.call_args[0][:2]
        self.assertTrue(url.endswith("/v1.0.1/PeanutsBuilder-Setup.exe"))
        self.assertEqual(dest, self.tmp / "data" / "update" / "1.0.1-PeanutsBuilder-Setup.exe")
        setup.assert_called_once_with(dest)
        swap.assert_not_called()
        self.assertEqual(self.left, [True])

    def test_the_portable_copy_swaps_its_folder(self):
        download = self.patch("download", side_effect=lambda url, dest, *a, **k: dest)
        new = self.tmp / "PeanutsBuilder.new"
        self.patch("unpack", return_value=new)
        setup = self.patch("start_installer")
        swap = self.patch("start_swap")
        up = self.updates()
        up.check()
        up.update()
        self.assertTrue(download.call_args[0][0].endswith("/v1.0.1/PeanutsBuilder-Windows-Portable.zip"))
        swap.assert_called_once_with(self.root, new, self.tmp / "data" / "update")
        setup.assert_not_called()

    def test_a_failed_check_changes_nothing(self):
        self.patch("download", side_effect=su.UpdateError(su.MISMATCH))
        setup = self.patch("start_installer")
        swap = self.patch("start_swap")
        up = self.updates()
        up.check()
        up.update()
        self.assertEqual((up.state, up.message), ("failed", su.MISMATCH))
        setup.assert_not_called()
        swap.assert_not_called()
        self.assertEqual(self.left, [])

    def test_a_failed_start_changes_nothing(self):
        (self.root / "unins000.exe").write_bytes(b"")
        self.patch("download", side_effect=lambda url, dest, *a, **k: dest)
        self.patch("start_installer", side_effect=OSError("blocked"))
        up = self.updates()
        up.check()
        up.update()
        self.assertEqual(up.state, "failed")
        self.assertIn("could not be started", up.message)
        self.assertEqual(self.left, [])


if __name__ == "__main__":
    unittest.main()
