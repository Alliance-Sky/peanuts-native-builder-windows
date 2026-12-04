# Developed by @davdxpx
import importlib.util
import json
import os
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
import control
import peanuts_gui_win as core
import tasks
import transfers
from fake_adb import FakeAdb, files
from test_control import FakeApp

GB = 1024 ** 3
ONE, TWO, THREE = "0100000000010000", "0100000000020000", "0100000000030000"
TEST = "dev.nxnative.android.test.peanuts"


def device(serial: str, name: str, free: int, games: list[dict], leftovers: list[dict] | None = None, speed=None) -> dict:
    return {"serial": serial, "name": name, "picture": "handheld", "package": TEST, "free": free, "speed": speed, "connected": True,
            "games": games, "leftovers": leftovers or []}


def record(ident: str, app: str, state: str, size: int, took=None, number=0, inputs=True) -> dict:
    return {"id": ident, "app": app, "name": app, "version": "1.0.0", "number": number, "state": state, "inputsOk": inputs,
            "copySize": size, "took": took, "pack": "", "game": "", "inputs": ["x.nup"], "kind": "nup", "options": {}}


class PlanTests(unittest.TestCase):
    """The plan of Bring it up to date, from what the inventory found."""

    def setUp(self):
        self.records = [record("r1", ONE, "old", 2 * GB, took=900), record("r2", TWO, "ready", 3 * GB, took=600), record("r3", THREE, "ready", GB)]
        self.devices = [
            device("thor", "Thor", 20 * GB, [{"title_id": ONE, "name": "One", "state": "build", "version": 0},
                                             {"title_id": TWO, "name": "Two", "state": "update_pc", "version": 0},
                                             {"title_id": THREE, "name": "Three", "state": "newer", "version": 0}],
                   [{"path": "/storage/emulated/0/Peanut Roms/x.tmp", "clean": True, "size": 5 * 1024 ** 2, "sizeWords": "5 MB",
                     "stat": {"size": 5 * 1024 ** 2, "mtime": 100}, "action": "clean"}], speed=50 * 1024 ** 2),
            device("pixel", "Pixel", 4 * GB, [{"title_id": ONE, "name": "One", "state": "build", "version": 0},
                                              {"title_id": TWO, "name": "Two", "state": "build", "version": 0},
                                              {"title_id": ONE.replace("1", "9"), "name": "Ready", "state": "ready", "version": 0}]),
        ]

    def test_one_build_for_two_devices(self):
        p = tasks.plan(self.devices, self.records)
        made = tasks.entries(p, iter(f"e{i}" for i in range(100)).__next__)
        builds = [e for e in made if e["kind"] == "build"]
        self.assertEqual([e["record"] for e in builds], ["r1"])
        copies = [e for e in made if e["kind"] == "copy" and e["title_id"] == ONE]
        self.assertEqual([c["serial"] for c in copies], ["thor", "pixel"])
        self.assertTrue(all(c["after"] == [builds[0]["id"]] for c in copies))
        two = next(e for e in made if e["kind"] == "copy" and e["title_id"] == TWO)
        self.assertEqual(two["after"], [])  # the library's pack is current: no build
        scans = [e for e in made if e["kind"] == "scan"]
        self.assertEqual([s["serial"] for s in scans], ["thor", "pixel"])
        self.assertEqual(scans[0]["after"], [e["id"] for e in made if e["kind"] == "copy" and e["serial"] == "thor"])
        self.assertEqual(two["doing"], "Copy to the Thor")

    def test_a_game_that_does_not_fit_and_the_unticked_lines(self):
        p = tasks.plan(self.devices, self.records)
        line = {x["key"]: x for x in p["lines"]}
        self.assertTrue(line[f"pixel/{ONE}"]["ticked"])
        self.assertFalse(line[f"pixel/{TWO}"]["ticked"])  # 3 GB after 2 GB on 4 GB free
        self.assertIn("Needs 1.3 GB more", line[f"pixel/{TWO}"]["why"])
        self.assertFalse(line[f"thor/{THREE}"]["ticked"])  # a newer build is possible: in the plan, unticked
        self.assertIn("newer build", line[f"thor/{THREE}"]["words"])
        self.assertFalse(line["thor/clean"]["ticked"])
        self.assertEqual(line["thor/clean"]["size"], 5 * 1024 ** 2)
        self.assertEqual(line["thor/clean"]["files"][0]["mtime"], 100)
        self.assertNotIn(f"pixel/{ONE.replace('1', '9')}", line)  # ready games are not in it

    def test_the_top_line(self):
        p = tasks.plan(self.devices[:1], self.records)
        self.assertEqual(tasks.summary(p), "Build 1 game (about 15 min) · Copy 2 games (5.0 GB, about 2 min) · 15.0 GB free afterwards")
        both = tasks.plan(self.devices, self.records)
        # the Pixel has no copy speed yet: no time for the copies
        self.assertEqual(tasks.summary(both), "Build 1 game (about 15 min) · Copy 3 games (7.0 GB) · Free afterwards: 15.0 GB on the Thor, 2.0 GB on the Pixel")
        for line in both["lines"]:
            line["ticked"] = False
        self.assertEqual(tasks.summary(both), "Nothing ticked")

    def test_no_files_on_the_pc_and_gone_inputs(self):
        recs = [record("r1", ONE, "old", GB, inputs=False)]
        p = tasks.plan([device("thor", "Thor", 20 * GB, [{"title_id": ONE, "name": "One", "state": "build", "version": 0},
                                                         {"title_id": TWO, "name": "Two", "state": "build", "version": 0}])], recs)
        one, two = p["lines"]
        self.assertFalse(one["can"] or one["ticked"])
        self.assertEqual(one["why"], "The files it was built from are gone")
        self.assertFalse(two["can"])
        self.assertIn("no files of this game", two["why"])

    def test_an_older_pack_never_replaces_a_newer_game(self):
        p = tasks.plan([device("thor", "Thor", 20 * GB, [{"title_id": ONE, "name": "One", "state": "build", "version": 393216}])],
                       [record("r1", ONE, "ready", GB, number=0)])
        self.assertFalse(p["lines"][0]["can"])


def rows(*specs) -> list[dict]:
    out = []
    for ident, kind, state, serial, *rest in specs:
        out.append({"id": ident, "kind": kind, "state": state, "serial": serial, "device": serial.title(), "after": rest[0] if rest else [],
                    "result": {"pack": "p"} if state == "ready" else {}})
    return out


class RuleTests(unittest.TestCase):
    """Which device task may start: one per device, two devices at once, a copy after its build."""

    def test_order_and_parallel(self):
        r = rows(("b", "build", "building", ""), ("c1", "copy", "waiting", "thor", ["b"]), ("c2", "copy", "waiting", "thor"),
                 ("c3", "copy", "waiting", "thor"), ("c4", "copy", "waiting", "pixel"), ("c5", "copy", "waiting", "odin"))
        start, waits, ends = tasks.next_steps(r, {"thor", "pixel", "odin"}, 0)
        self.assertEqual(start, ["c2", "c4"])  # beside the build; not more than two devices
        self.assertEqual(waits, {"c1": "Waits for its build", "c3": "Waiting", "c5": "Waiting"})
        self.assertEqual(ends, {})

    def test_a_failed_build_skips_its_copies(self):
        r = rows(("b", "build", "failed", ""), ("c1", "copy", "waiting", "thor", ["b"]), ("s", "scan", "waiting", "thor", ["c1"]))
        start, waits, ends = tasks.next_steps(r, {"thor"}, 0)
        self.assertEqual(ends, {"c1": ("skipped", "Not copied: the build failed"), "s": ("skipped", "Nothing new to tell the app")})
        self.assertEqual(start, [])
        r[0]["state"] = "stopped"
        self.assertEqual(tasks.next_steps(r, {"thor"}, 0)[2]["c1"], ("skipped", "Not copied: the build was stopped"))
        self.assertEqual(tasks.next_steps(r[1:], {"thor"}, 0)[2]["c1"], ("skipped", "Not copied: its build was taken off the list"))
        self.assertEqual(tasks.built({"state": "ready", "result": {"pack": "p", "game": "g.nup"}}), {"pack": "p", "nup": "g.nup", "after": []})

    def test_a_copy_takes_the_pack_of_a_ready_build_not_handed_over(self):
        r = rows(("b", "build", "ready", ""), ("c1", "copy", "waiting", "thor", ["b"]), ("s", "scan", "waiting", "thor", ["c1"]))
        r[0]["result"] = {"pack": "P", "game": "g.nup"}
        start, waits, ends = tasks.next_steps(r, {"thor"}, 0)
        self.assertEqual(start, ["c1"])
        self.assertEqual(ends, {"c1": {"pack": "P", "nup": "g.nup", "after": []}})
        self.assertEqual(waits, {"s": "After the copies"})  # the copy that takes its pack has not ended

    def test_waiting_for_a_device_and_for_a_running_game(self):
        r = rows(("c1", "copy", "waiting", "thor"), ("c2", "copy", "waiting", "pixel"))
        r[1]["retry"] = 50
        start, waits, _ = tasks.next_steps(r, {"pixel"}, 40)
        self.assertEqual(start, [])
        self.assertEqual(waits, {"c1": "Waits for the Thor", "c2": "Waits until the game is closed"})
        self.assertEqual(tasks.next_steps(r, {"thor", "pixel"}, 51)[0], ["c1", "c2"])

    def test_tell_the_app_after_its_copies(self):
        r = rows(("c1", "copy", "running", "thor"), ("s", "scan", "waiting", "thor", ["c1"]))
        self.assertEqual(tasks.next_steps(r, {"thor"}, 0)[1], {"s": "After the copies"})
        r[0]["state"] = "copied"
        r[1]["new"] = True  # the list marks it when the copy lands
        self.assertEqual(tasks.next_steps(r, {"thor"}, 0)[0], ["s"])
        self.assertEqual(tasks.next_steps(r[1:], {"thor"}, 0)[0], ["s"])  # the copy's row cleared, or a restart


class SavedListTests(unittest.TestCase):
    def test_a_1_0_queue_json_reads_as_builds(self):
        import importlib

        if not importlib.util.find_spec("PySide6"):
            self.skipTest("build_queue needs PySide6")
        import build_queue

        tmp = Path(tempfile.mkdtemp())
        path = tmp / "queue.json"
        old = [{"id": "a", "name": "First", "inputs": ["x.nup"], "game": {"app": ONE}, "options": {"push": False}, "state": "waiting"}]
        path.write_text(json.dumps(old), encoding="utf-8")
        got = build_queue.read_saved(path)
        self.assertEqual([(e["id"], e["kind"]) for e in got], [("a", "build")])
        path.write_text(json.dumps(old + [{"id": "c", "kind": "copy", "serial": "7f4b4626", "package": TEST, "pack": "p", "after": []}]), encoding="utf-8")
        self.assertEqual([e["kind"] for e in build_queue.read_saved(path)], ["build", "copy"])
        path.write_text(json.dumps([{"id": "c", "kind": "copy"}]), encoding="utf-8")  # no device: not a task
        self.assertEqual(build_queue.read_saved(path), [])
        self.assertTrue((tmp / "queue.json.broken").is_file())


class DeviceWorkTests(unittest.TestCase):
    """The device tasks' own work against a stand-in device."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {"PEANUTS_BUILDER_DATA": str(self.tmp / "data")})
        env.start()
        self.addCleanup(env.stop)
        self.app = FakeApp(self.tmp / "device")
        self.fake = FakeAdb(self.tmp / "device", shell=None)
        self.fake.shell = files(self.fake, self.app)
        self.fake.__enter__()
        self.addCleanup(self.fake.__exit__)
        self.root = "/sdcard/Peanut Roms"
        self.fake.path(self.root).mkdir(parents=True)
        self.app.knows = {"app": {"package": TEST, "folders": {"game": {"path": self.root}}}}

    def test_a_confirmed_removal_that_finds_the_file_changed_leaves_it_alone(self):
        from adb import stat

        a, b = f"{self.root}/a.tmp", f"{self.root}/b.tmp"
        for p in (a, b):
            self.fake.path(p).write_bytes(b"left by a copy")
        confirmed = [{"path": p, "size": stat("7f4b4626", p)[1], "mtime": stat("7f4b4626", p)[2]} for p in (a, b)]
        self.fake.path(b).write_bytes(b"written again after the plan")
        got = tasks.run({"kind": "clean", "package": TEST, "device": "Thor", "items": confirmed}, "7f4b4626")
        self.assertEqual(got["state"], "done")
        self.assertIn("1 changed since it was read", got["note"])
        self.assertFalse(self.fake.path(a).exists())
        self.assertTrue(self.fake.path(b).exists())

    def test_nothing_while_a_game_runs(self):
        self.app.game = True
        with self.assertRaises(control.GameRunning):
            tasks.run({"kind": "clean", "package": TEST, "device": "Thor", "items": []}, "7f4b4626")
        self.app.game, self.app.front = False, f"{TEST}/dev.nxnative.android.GameActivity"
        self.assertTrue(tasks.game_busy("7f4b4626", TEST))

    def test_an_old_status_json_saying_running_is_asked_again(self):
        self.app.status.parent.mkdir(parents=True, exist_ok=True)
        self.app.status.write_text(json.dumps({"schema": 1, "game": {"running": True}}), encoding="utf-8")
        self.assertFalse(tasks.game_busy("7f4b4626", TEST))  # the fresh status has no game running

    def test_words_for_an_end(self):
        self.assertEqual(tasks.ended(transfers.NoRoom(2 * GB, "the Thor"), {"kind": "copy"}), ("failed", "Not copied: Needs 2.0 GB more on the Thor"))
        self.assertEqual(tasks.ended(transfers.LowBattery("x"), {"kind": "copy"})[1], "Not copied: the battery is low and it is not charging")
        self.assertEqual(tasks.ended(transfers.Stopped("Stopped"), {"kind": "move"})[0], "stopped")


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "the list needs PySide6")
class ListTests(unittest.TestCase):
    """The Tasks list with a stand-in build script and a stand-in copy worker."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication

        import builder_app

        cls.messages = []
        qInstallMessageHandler(lambda _kind, _ctx, text: cls.messages.append(text))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.repo = Path(cls.tmp.name)
        script = cls.repo / "peanuts" / "scripts" / "peanuts_build.py"
        script.parent.mkdir(parents=True)
        script.write_text(
            "import sys, time\n"
            "PC_DECODE = {}\n"
            "def check_device_steps(app): pass\n"
            "if __name__ != '__main__': raise ImportError\n"
            "game = sys.argv[1]\n"
            "time.sleep(1.0 if 'Wait' in game else 0)\n"
            "if 'Broken' in game: sys.exit('[RED] no profile for X in dm/games: the pack cannot be made')\n"
            "print('game:   ' + game)\n"
            f"print('pack:   {cls.repo.as_posix()}')\n",
            encoding="utf-8",
        )
        (cls.repo / "prod.keys").write_text("x", encoding="utf-8")
        patches = [
            mock.patch.object(core, "CONFIG_PATH", cls.repo / "prefs.json"),
            mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(cls.repo / "data")}),
            mock.patch.object(builder_app, "run_quiet", side_effect=AssertionError("no tool runs here")),
            mock.patch.object(core, "importer_path", return_value=cls.repo / "nximport_cli.exe"),
        ]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)
        cls.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        cls.backend = builder_app.Backend(cls.repo)
        cls.backend.setPref("keys", str(cls.repo / "prod.keys"))
        cls.q = cls.backend.upNext
        cls.engine = builder_app.make_window(cls.backend)

    @classmethod
    def tearDownClass(cls):
        del cls.engine  # before the backend its bindings read
        cls.backend.close()

    def setUp(self):
        self.wait(lambda: not self.backend._job and not self.q.isRunning)
        for e in list(self.q.entries.rows):
            self.q.entries.take(e["id"])
        self.q._changed()
        self.q._recheck.setInterval(100)
        hub = self.backend.hub
        hub.records, hub.live = {}, {}
        for serial in ("thor", "pixel", "odin"):
            self.plug(serial)
        self.log: list[tuple] = []  # (what, entry id, serial, time)
        self.lock = threading.Lock()
        self.busy_once: set[str] = set()
        self.q.work = self.fake_work

    def plug(self, serial: str, on: bool = True) -> None:
        hub = self.backend.hub
        hub.records[serial] = {"serial": serial, "name": serial.title(), "app": TEST, "apps": [{"package": TEST, "version": "0.1.10"}], "free": 30 * GB}
        if on:
            hub.live[serial] = {"state": "device", "serial": serial}
        else:
            hub.live.pop(serial, None)

    def fake_work(self, e, transport, progress, stop, folder):
        """Stands in for the copy: each takes 0.3 s; a device in busy_once has a game running at the first try."""
        if e["serial"] in self.busy_once:
            self.busy_once.discard(e["serial"])
            raise control.GameRunning("A game is running on the device")
        with self.lock:
            self.log.append(("start", e["id"], e["serial"], time.monotonic(), e.get("pack")))
        progress({"step": "copy", "done": 1, "total": 2, "speed": 1.0, "left": 1})
        time.sleep(0.3)
        with self.lock:
            self.log.append(("end", e["id"], e["serial"], time.monotonic(), None))
        return {"state": "copied" if e["kind"] == "copy" else "done", "note": "Copied 1 GB"}

    def wait(self, done, seconds=20):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def start(self, games: dict[str, list[tuple]], records: list[dict]) -> None:
        """A plan as the sheet holds it: games per device as (title id, state), the library's records; then Start."""
        devs = [device(s, s.title(), 30 * GB, [{"title_id": t, "name": t, "state": st, "version": 0} for t, st in g]) for s, g in games.items()]
        p = tasks.plan(devs, records)
        self.q.plan = {**p, "busy": False, "top": tasks.summary(p), "records": {r["id"]: r for r in records}}
        self.q.startPlan()

    def lib(self, ident, app, state, name):
        nup = self.repo / f"{name} [{app}].nup"
        nup.write_bytes(b"NUP")
        return {**record(ident, app, state, GB), "name": name, "inputs": [str(nup)], "pack": str(self.repo), "game": str(nup)}

    def by(self, kind):
        return [e for e in self.q.entries.rows if e["kind"] == kind]

    def test_order_and_parallel_rules(self):
        recs = [self.lib("r1", ONE, "old", "Wait One"), self.lib("r2", TWO, "ready", "Two")]
        self.start({s: [(ONE, "build"), (TWO, "build")] for s in ("thor", "pixel", "odin")}, recs)
        self.assertEqual(len(self.by("build")), 1)  # one build for three devices
        self.assertTrue(self.q.isRunning)
        self.wait(lambda: not self.q.isRunning, 30)
        self.assertEqual({e["state"] for e in self.q.entries.rows if e["kind"] != "build"}, {"copied", "done"})
        # at most two devices at once, one task per device at a time
        running: dict[str, str] = {}
        build_end = next(e for e in self.by("build"))
        for what, ident, serial, _t, _pack in sorted(self.log, key=lambda x: x[3]):
            if what == "start":
                self.assertNotIn(serial, running)
                running[serial] = ident
                self.assertLessEqual(len(running), 2)
            else:
                running.pop(serial)
        # the copies of the built game came after the build and got its pack
        one = [e["id"] for e in self.q.entries.rows if e.get("title_id") == ONE]
        starts = [x for x in self.log if x[0] == "start" and x[1] in one]
        self.assertEqual(len(starts), 3)
        self.assertTrue(all(Path(x[4]) == self.repo for x in starts))
        self.assertEqual(build_end["state"], "ready")
        self.assertIn("done", self.q.summary["words"])

    def test_a_failed_build_skips_its_copies(self):
        self.start({"thor": [(ONE, "build")]}, [self.lib("r1", ONE, "old", "Broken One")])
        self.wait(lambda: not self.q.isRunning)
        self.assertEqual(self.by("build")[0]["state"], "failed")
        self.assertEqual([(e["state"], e["reason"]) for e in self.by("copy")], [("skipped", "Not copied: the build failed")])
        self.assertEqual(self.by("scan")[0]["state"], "skipped")
        self.assertEqual(self.log, [])

    def test_waiting_for_a_device(self):
        self.plug("odin", on=False)
        self.start({"odin": [(TWO, "build")]}, [self.lib("r2", TWO, "ready", "Two")])
        self.wait(lambda: self.by("copy")[0]["reason"] == "Waits for the Odin")
        self.assertTrue(self.q.isRunning)  # self-update and storage clean-up wait for the whole list
        self.assertTrue(self.backend.storage.building() and self.backend.updates._busy())
        self.plug("odin")
        self.q.came("odin", "odin", TEST)
        self.wait(lambda: not self.q.isRunning)
        self.assertEqual(self.by("copy")[0]["state"], "copied")

    def test_waiting_for_a_running_game(self):
        self.busy_once.add("thor")
        with mock.patch.object(tasks, "RECHECK", 0.2):
            self.start({"thor": [(TWO, "build")]}, [self.lib("r2", TWO, "ready", "Two")])
            self.wait(lambda: self.by("copy")[0]["reason"] == "Waits until the game is closed")
            self.wait(lambda: not self.q.isRunning)
        self.assertEqual(self.by("copy")[0]["state"], "copied")

    def test_a_copy_keeps_its_built_pack_after_clear_finished_and_a_restart(self):
        import build_queue

        self.plug("thor", on=False)
        self.start({"thor": [(ONE, "build")]}, [self.lib("r1", ONE, "old", "One")])
        self.wait(lambda: self.by("build")[0]["state"] == "ready")
        self.q.clearFinished()
        self.assertEqual(self.by("build"), [])
        copy = self.by("copy")[0]
        self.assertEqual((Path(copy["pack"]), copy["after"]), (self.repo, []))
        fresh = build_queue.BuildQueue(self.backend)  # what the next start reads from queue.json
        try:
            again = next(e for e in fresh.entries.rows if e["kind"] == "copy")
            self.assertEqual((Path(again["pack"]), again["after"], again["state"]), (self.repo, [], "waiting"))
        finally:
            fresh.setParent(None)
        self.plug("thor")
        self.q.came("thor", "thor", TEST)
        self.wait(lambda: not self.q.isRunning)
        self.assertEqual(self.by("copy")[0]["state"], "copied")
        self.assertEqual([Path(x[4]) for x in self.log if x[0] == "start" and x[1] == copy["id"]], [self.repo])
        self.assertEqual(self.by("scan")[0]["state"], "done")

    def test_device_tasks_are_kept_in_queue_json(self):
        self.plug("thor", on=False)
        self.start({"thor": [(TWO, "build")]}, [self.lib("r2", TWO, "ready", "Two")])
        saved = json.loads((self.repo / "data" / "queue.json").read_text(encoding="utf-8"))
        self.assertEqual([(e["kind"], e.get("serial")) for e in saved], [("copy", "thor"), ("scan", "thor")])
        self.q.stopAll()
        self.wait(lambda: not self.q.isRunning)

    def test_the_plan_sheet_and_the_rows_draw(self):
        window = self.engine.rootObjects()[0]
        self.plug("odin", on=False)
        recs = [self.lib("r1", ONE, "old", "Wait One"), self.lib("r2", TWO, "ready", "Two")]
        devs = [device(s, s.title(), 3 * GB, [{"title_id": ONE, "name": "One", "state": "build", "version": 0}, {"title_id": TWO, "name": "Two", "state": "newer", "version": 0}],
                       [{"path": "/storage/emulated/0/Peanut Roms/a.tmp", "clean": True, "size": 10, "sizeWords": "1 MB", "stat": {"size": 10, "mtime": 1}}])
                for s in ("thor", "odin")]
        p = tasks.plan(devs, recs)
        self.q.plan = {**p, "busy": False, "title": "Bring all devices up to date", "top": tasks.summary(p), "records": {r["id"]: r for r in recs}}
        self.q.planChanged.emit()
        from PySide6.QtCore import QObject

        sheet = window.findChild(QObject, "planSheet")
        self.wait(lambda: sheet.property("opened"))
        window.grabWindow()
        self.q.tick(f"thor/{TWO}", True)
        self.assertIn("Copy 3 games", self.q.planSheet["top"])
        self.q.closePlan()
        self.wait(lambda: not sheet.property("visible"))
        self.q.plan = {**p, "busy": False, "top": "", "records": {r["id"]: r for r in recs}}
        self.q.startPlan()  # odin is away: its tasks wait while the build runs
        for state in ("running", "copied", "done", "failed", "skipped", "stopped"):
            self.q.entries.change(self.by("copy")[0]["id"], state=state, reason="Why", note="Copied 1 GB", progress={"fraction": 0.5, "words": "30 MB/s"})
            window.grabWindow()
        self.q.stopAll()
        self.wait(lambda: not self.q.isRunning and not self.backend._job)
        self.assertEqual([m for m in self.messages if ".qml" in m], [])


if __name__ == "__main__":
    unittest.main()
