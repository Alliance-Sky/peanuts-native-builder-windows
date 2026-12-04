# Developed by @davdxpx
import importlib.util
import json
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gui"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import peanuts_gui_win as core
from fake_adb import FakeAdb, FolderShell

SERIAL, PKG, TID = "7f4b4626", "dev.nxnative.android.test.peanuts", "0100AAAA00010000"
APP = f"/storage/emulated/0/Android/data/{PKG}/files"
ROMS = "/storage/emulated/0/Games/Living Room Switch/builds"  # a folder name the user chose
PACK = f"{ROMS}/{TID}/pack"
GAME = f"{ROMS}/{TID}/Star Harbor Deluxe [{TID}][v65536].nup"
THOR = {"serial": SERIAL, "name": "The red one", "maker": "AYN", "model": "AYN Thor", "android": "13", "gpu": "SM8550 · adreno",
        "app": PKG, "apps": [{"package": PKG, "version": "0.1-bringup"}], "lastSeen": time.time()}


class Device(FolderShell):
    """The test app on a device's storage: FolderShell's commands, and share_build_log as the app answers it."""

    def _am(self, words):
        extras = dict(zip(words[5::3], words[6::3]))
        if extras.get("cmd") != "share_build_log":
            return super()._am(words)
        zip_file = self.path(f"{APP}/ctl/build-logs/build-log-{extras['title_id']}.zip")
        zip_file.parent.mkdir(parents=True, exist_ok=True)
        zip_file.write_bytes(b"PK\x05\x06" + b"\0" * 18)
        data = {"file": f"build-logs/{zip_file.name}", "bytes": zip_file.stat().st_size}
        last = {"id": extras["id"], "cmd": "share_build_log", "ok": True, "pending": False, "data": data}
        self.path(f"{APP}/ctl/status.json").write_text(json.dumps({**self.status, "last_result": last}), encoding="utf-8")
        return "Starting: Intent { cmp=... }\n", "", 0


class Storage:
    """A device's storage in a temporary folder: run logs, the app's status.json, a pack."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.status = {"schema": 1, "app": {"package": PKG, "version": "0.1-bringup", "commit": "719d4f7b6ffd",
                                            "folders": {"game": {"path": "/storage/emulated/0/Games/Living Room Switch"}}},
                       "library": [{"title_id": TID, "name": "Star Harbor: Deluxe", "state": "ready", "game": GAME, "pack": PACK}], "game": None}
        self.file(f"{PACK}/pack.tsv", f"format\t3\ntitle_id\t{TID}\nversion\t65536\nbuild\tmain=abc\nmade_by\tapp 0.1-bringup\n")
        self.file(f"{APP}/logs/selftest-20261117-171929.log", "a self test\n")

    def file(self, device: str, text: str, mtime: float | None = None) -> Path:
        p = self.root / device.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        if mtime:
            os.utime(p, (mtime, mtime))
        return p

    def run(self, when: str, lines: list[str] | None = None, digest: bool = True, tid: str = TID) -> str:
        name = f"{tid}-{when}"
        stamp = time.mktime(time.strptime(when, "%Y%m%d-%H%M%S"))
        self.file(f"{APP}/logs/{name}.log", "".join(f"{line}\n" for line in lines or [f"run {when}"]), stamp + 120)
        if digest:
            self.file(f"{APP}/logs/{name}.digest.txt", f"digest of {when}\n", stamp + 125)
        return name

    def ended(self, run: str, ended_as: str) -> None:
        self.status["game"] = {"running": False, "title_id": run[:16], "name": "Star Harbor: Deluxe", "pid": 24478, "since": 1796424004638,
                               "log": run + ".log", "ended_as": ended_as}
        self.file(f"{APP}/ctl/status.json", json.dumps(self.status))


class FetchTests(unittest.TestCase):
    def setUp(self) -> None:
        import reports

        self.reports = reports
        self.tmp = Path(tempfile.mkdtemp())
        data = mock.patch.dict(os.environ, {"PEANUTS_BUILDER_DATA": str(self.tmp / "data")})
        data.start()
        self.addCleanup(data.stop)
        self.device = Storage(self.tmp / "device")
        self.shell = Device(self.device.root, status=self.device.status, package=PKG)

    def fetch(self) -> list[str]:
        """Fetches as after Hub.settled; the files the PC asked adb for."""
        self.shell.status = self.device.status
        with FakeAdb(self.device.root, shell=self.shell) as fake:
            self.reports.fetch(SERIAL, SERIAL, PKG)
        return [r.split("/logs/")[-1] for r in fake.requests if r.startswith(("sync:RCV2", "sync:RECV")) and "/logs/" in r]

    def here(self) -> list[str]:
        return sorted(f.name for f in self.reports.logs_dir(SERIAL).iterdir() if self.reports.run_of(f.name))

    def test_new_logs_are_fetched_and_old_ones_not_again(self) -> None:
        old = [self.device.run(w) for w in ("20261203-234553", "20261204-113352")]
        self.device.run("20261204-143056", digest=False)
        self.device.ended(old[1], "stopped")
        got = self.fetch()
        self.assertEqual(sorted(got), self.here())
        self.assertEqual(len(got), 5)  # two runs with a digest, one without; the self test is not a game's run
        self.assertEqual(self.reports.stops(SERIAL), {})  # a normal end: no row
        self.assertEqual(self.fetch(), [])  # nothing new
        new = self.device.run("20261204-232658")
        self.assertEqual(sorted(self.fetch()), [new + ".digest.txt", new + ".log"])
        self.assertEqual((self.reports.logs_dir(SERIAL) / f"{new}.log").read_text(encoding="utf-8"), "run 20261204-232658\n")

    def test_a_log_adb_may_not_read_is_tried_again(self) -> None:
        run = self.device.run("20261204-232658", digest=False)
        (self.device.root / APP.lstrip("/") / "logs" / f"{TID}-20261204-234004.log").mkdir()  # the fake cannot send it
        self.assertEqual(len(self.fetch()), 2)
        self.assertEqual(self.here(), [run + ".log"])
        self.assertEqual(self.fetch(), [f"{TID}-20261204-234004.log"])

    def test_nothing_is_fetched_while_a_game_runs(self) -> None:
        self.device.run("20261204-232658")
        self.shell.game = True
        self.assertEqual(self.fetch(), [])

    def test_a_run_that_did_not_end_normally_gives_the_row_and_the_report(self) -> None:
        run = self.device.run("20261204-234004", [f"line {n}" for n in range(100)])
        self.device.ended(run, "running")  # its process was killed
        self.fetch()
        stop = self.reports.stops(SERIAL)[TID]
        self.assertEqual(stop["run"], run)
        self.assertEqual(stop["endedAs"], "running")
        self.assertRegex(stop["words"], r"^Stopped on 4 Dec at \d\d:\d\d$")
        self.assertEqual(sorted(f.name for f in self.reports.logs_dir(SERIAL).iterdir() if f.name.startswith(run)),
                         [f"{run}.build-log.zip", f"{run}.digest.txt", f"{run}.log", f"{run}.pack.tsv"])  # the device built the pack: its build log too

        folder = self.reports.make(SERIAL, run, THOR, [], "1.0.1")
        self.assertEqual(folder, self.reports.reports_dir(SERIAL) / "Star Harbor Deluxe-20261204-234004")
        self.assertEqual(sorted(f.name for f in folder.iterdir()), [f"{run}.build-log.zip", f"{run}.digest.txt", f"{run}.log", "report.md"])
        text = (folder / "report.md").read_text(encoding="utf-8")
        for words in ("## What happened\n\n\n\n## What you expected\n\n\n\n## Device", "- Model: AYN Thor", "- Android: 13", "- GPU: SM8550 · adreno",
                      "- Version: 0.1-bringup (commit 719d4f7b6ffd)", "- Name: Star Harbor: Deluxe", f"- Title ID: {TID}", "- Version: 1.0.1 (update 65536)",
                      "(`ended_as` running)", "Built by the device (Peanuts Native 0.1-bringup).", "made_by\tapp 0.1-bringup", "line 60\n", "line 99\n```"):
            self.assertIn(words, text)
        self.assertNotIn("line 59\n", text)  # the last 40 lines only
        self.assertNotIn("The red one", text)  # the name the user gave the device stays here

        (folder / "report.md").write_text(text.replace("## What happened\n\n", "## What happened\n\nIt froze on the title screen.\n"), encoding="utf-8")
        self.assertEqual(self.reports.make(SERIAL, run, THOR, []), folder)  # made before: what the user wrote stays
        self.assertIn("It froze", (folder / "report.md").read_text(encoding="utf-8"))

        later = self.device.run("20261205-101500")
        self.device.ended(later, "stopped")
        self.fetch()
        self.assertEqual(self.reports.stops(SERIAL), {})  # the game's newest run ended normally: the row goes

    def test_the_report_hides_the_users_folders_and_the_serial(self) -> None:
        run = self.device.run("20261204-234004", [
            f"[nxlaunch] game: {GAME}", f"[nxlaunch] pack: {PACK}", "[nxlaunch] dump: /sdcard/My Games/Some Game/exefs",
            f"[nxlaunch] save: {APP}/saves/{TID}", f"ro.serialno={SERIAL.upper()} adb {SERIAL}", "keys from C:\\Users\\Someone\\Downloads\\prod.keys",
            "a card at /storage/1A2B-3C4D/Switch/Game.nsp"])
        self.device.ended(run, "native")
        self.fetch()
        folder = self.reports.make(SERIAL, run, THOR, ["D:\\Peanut Builds"], "")
        for name in ("report.md", f"{run}.log"):
            text = (folder / name).read_text(encoding="utf-8")
            for private in ("Living Room Switch", "My Games", "Some Game", "Someone", "1A2B-3C4D", SERIAL, SERIAL.upper()):
                self.assertNotIn(private, text, name)
            self.assertIn(f"<your folder>/Star Harbor Deluxe [{TID}][v65536].nup", text)
            self.assertIn(f"{APP}/saves/{TID}", text)  # the app's own folder says where the app looked, and nothing of the user
            self.assertIn("<serial>", text)
            self.assertIn("<your folder>/Game.nsp", text)
            self.assertIn("dump: <your folder>\n", text)  # a folder with spaces in its name goes whole

    def test_only_the_newest_30_logs_are_kept(self) -> None:
        runs = [self.device.run(f"202611{day:02d}-120000") for day in range(1, 31)] + [self.device.run(f"202612{day:02d}-120000") for day in range(1, 6)]
        got = self.fetch()
        self.assertEqual(len(got), 60)
        self.assertEqual(self.here(), sorted(f"{r}{s}" for r in runs[5:] for s in (".digest.txt", ".log")))  # the 5 oldest were never fetched
        newest = self.device.run("20261206-120000")
        self.assertEqual(sorted(self.fetch()), [newest + ".digest.txt", newest + ".log"])
        self.assertEqual(len(self.here()), 60)
        self.assertNotIn(runs[5] + ".log", self.here())  # the oldest one kept before goes


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "the window needs PySide6")
class ReportsWindowTests(unittest.TestCase):
    """The game row's Stopped on… and Make a report, the report's popup and Copy text, and the live log, with the window drawn."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication

        import builder_app
        import devices
        import reports

        cls.reports = reports
        cls.messages = []
        qInstallMessageHandler(lambda _kind, _ctx, text: cls.messages.append(text))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        (cls.root / "repo" / "peanuts").mkdir(parents=True)
        cls.opened = []
        patches = [
            mock.patch.object(core, "CONFIG_PATH", cls.root / "prefs.json"),
            mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(cls.root / "data")}),
            mock.patch.object(builder_app, "run_quiet", side_effect=AssertionError("no tool runs here")),
            mock.patch.object(devices.adb, "start_server", side_effect=AssertionError("no adb server is started here")),
            mock.patch.object(reports.QDesktopServices, "openUrl", side_effect=lambda url: cls.opened.append(url.toLocalFile())),
        ]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)
        cls.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        cls.backend = builder_app.Backend(cls.root / "repo")
        cls.hub = cls.backend.hub
        cls.hub.deviceReady.disconnect(cls.backend.watch.look)
        cls.engine = builder_app.make_window(cls.backend)

    @classmethod
    def tearDownClass(cls):
        cls.backend.reports.watching = ""
        del cls.engine
        cls.backend.close()

    def wait(self, done, seconds=20):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def test_the_row_the_report_and_the_live_log(self):
        from PySide6.QtCore import QObject
        from PySide6.QtGui import QGuiApplication

        device = Storage(self.root / "device")
        run = device.run("20261204-234004", [f"line {n}" for n in range(50)])
        device.ended(run, "running")
        shell = Device(device.root, status=device.status, package=PKG)
        logcat, more, done = [], queue.Queue(), threading.Event()

        def stream():
            yield "12-04 23:41:00.100 I/peanuts( 1234): Home\n12-04 23:41:00.200 W/nxnative(24478): [RED] a shader was late\n12-04 23:41"
            yield ":00.300 E/nxnative(24478): CRASH sig=11\n"
            while not done.is_set():  # a command that goes on until the client goes
                try:
                    yield more.get(timeout=0.1)
                except queue.Empty:
                    yield ""

        def answer(serial, command):
            if command.startswith("logcat"):
                logcat.append(command)
                return stream(), "", 0
            return shell(serial, command)

        self.hub.records[SERIAL] = dict(THOR)
        self.hub.live[SERIAL] = {"state": "device", "serial": SERIAL}
        self.hub.extra[SERIAL] = {"findings": {"lines": [], "games": [{"title_id": TID, "name": "Star Harbor: Deluxe", "state": "ready",
                                                                        "line": "Ready · Built on the device", "action": ""}]}}
        self.hub.cardsChanged.emit()
        window = self.engine.rootObjects()[0]
        window.setProperty("page", "devices")
        page = window.findChild(QObject, "devices")
        page.setProperty("picked", SERIAL)
        with FakeAdb(device.root, shell=answer):
            self.hub.settled.emit(SERIAL, SERIAL, PKG)
            self.wait(lambda: TID in self.backend.reports.stops.get(SERIAL, {}))
            self.assertEqual(self.backend.reports.stops[SERIAL][TID]["run"], run)

            self.backend.reports.make(SERIAL, run)
            self.wait(lambda: bool(self.backend.reports.report.get("folder")))
            report = self.backend.reports.report
            self.assertEqual(self.opened[-1].replace("\\", "/"), report["folder"].replace("\\", "/"))
            self.assertIn("report.md", [f["name"] for f in report["files"]])
            self.wait(lambda: window.findChild(QObject, "report").property("opened"))
            (Path(report["folder"]) / "report.md").write_text(report["text"] + "\nWritten by the user.\n", encoding="utf-8")
            self.backend.reports.copyText()
            self.assertTrue(QGuiApplication.clipboard().text().endswith("Written by the user.\n"))  # as it is on disk now

            self.backend.setPref("liveLog", "on")
            self.wait(lambda: self.backend.reports.live.count == 3)
            self.assertIn("-s peanuts:V peanuts-ctl:V peanuts.build:V nxnative:V", logcat[0])
            self.assertEqual([self.backend.reports.live.tone(line) for line in self.backend.reports.live.lines], ["", "warn", "bad"])
            self.backend.reports.pauseLive(True)
            more.put("12-04 23:42:00.000 I/peanuts( 1234): while paused\n")
            self.wait(lambda: len(self.backend.reports._held) == 1)
            self.assertEqual(self.backend.reports.live.count, 3)
            self.backend.reports.pauseLive(False)
            self.assertEqual(self.backend.reports.live.lines[-1], "12-04 23:42:00.000 I/peanuts( 1234): while paused")
            saved = self.root / "live.txt"
            self.backend.reports.saveLive(str(saved))
            self.assertEqual(len(saved.read_text(encoding="utf-8").splitlines()), 4)

            for theme in ("Light", "Dark"):
                self.backend.setPref("theme", theme)
                for width in (1400, 900):
                    window.setProperty("width", width)
                    window.grabWindow()
            self.backend.reports.clearLive()
            self.assertEqual(self.backend.reports.live.count, 0)
            window.findChild(QObject, "report").close()
            self.assertEqual(self.backend.reports.report, {})
            self.backend.setPref("liveLog", "off")
            self.assertFalse(self.backend.reports.liveState["following"])
            window.setProperty("page", "settings")
            window.grabWindow()
            window.setProperty("page", "build")
            done.set()
        self.assertEqual([m for m in self.messages if ".qml" in m], [])


if __name__ == "__main__":
    unittest.main()
