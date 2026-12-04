# Developed by @davdxpx
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gui"))
import peanuts_gui_win as core

ONE, TWO = "0100000000010000", "0100000000020000"


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "the window needs PySide6")
class QueueTests(unittest.TestCase):
    """The build queue with a stand-in build script: games in files and folders, order, a failed build, stopping, a restart."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication

        import build_queue
        import builder_app

        cls.bq = build_queue
        cls.messages = []
        qInstallMessageHandler(lambda _kind, _ctx, text: cls.messages.append(text))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.repo = Path(cls.tmp.name)
        for app, name in ((ONE, "First Game"), (TWO, "Second Game")):
            game = cls.repo / "dm" / "games" / app
            game.mkdir(parents=True)
            (game / "game.tsv").write_text(f"name\t{name}\nbuild\tv0\t1.0.0\tmain=00\nbuild\tv393216\t1.4.1\tmain=01\n", encoding="utf-8")
        script = cls.repo / "peanuts" / "scripts" / "peanuts_build.py"
        script.parent.mkdir(parents=True)
        # stands in for the build: a game named Slow takes long, Wait a moment, Broken fails
        script.write_text(
            "import sys, time\n"
            "PC_DECODE = {}\n"
            "def check_device_steps(app): pass\n"
            "if __name__ != '__main__': raise ImportError\n"
            "game = sys.argv[1]\n"
            "print('progress 500 1000 code', flush=True)\n"
            "for _ in range(600 if 'Slow' in game else 30 if 'Wait' in game else 0): time.sleep(0.05)\n"
            "if 'Broken' in game: sys.exit('[RED] no profile for X in dm/games: the pack cannot be made')\n"
            "print('game:   ' + game)\n"
            f"print('pack:   {cls.repo.as_posix()}')\n",
            encoding="utf-8",
        )
        cls.keys = cls.repo / "prod.keys"
        cls.keys.write_text("x", encoding="utf-8")
        cls.data = cls.repo / "data"
        patches = [
            mock.patch.object(core, "CONFIG_PATH", cls.repo / "prefs.json"),
            mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(cls.data)}),
            mock.patch.object(builder_app, "run_quiet", side_effect=cls.fake_tool),
            mock.patch.object(core, "importer_path", return_value=cls.repo / "nximport_cli.exe"),
        ]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)
        cls.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        cls.backend = builder_app.Backend(cls.repo)
        cls.backend.setPref("keys", str(cls.keys))
        cls.engine = builder_app.make_window(cls.backend)

    @classmethod
    def tearDownClass(cls):
        del cls.engine  # before the backend its bindings read
        cls.backend.close()

    @staticmethod
    def fake_tool(cmd, **_kw):
        """The importer's probe: each file is the base game its name says; no pictures. Nothing else runs (a stop falls back to killing the build)."""
        if "icon" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", "")
        if "probe" not in cmd:
            raise AssertionError("no tool runs here")
        out = []
        for f in cmd[cmd.index("probe") + 1:]:
            app, name = (TWO, "Second Game") if "Second" in f else (ONE, "First Game")
            kind, title = ("update", app[:-3] + "800") if "update" in f else ("base", app)
            out += [f"{f}  (1 title, 0.01s)", f'  title {title}  app {app}  kind {kind}  version {393216 if kind == "update" else 0}  name "{name}"  publisher "Maker"']
        return subprocess.CompletedProcess(cmd, 0, "\n".join(out) + "\n", "")

    def setUp(self):
        self.wait(lambda: not self.backend._job and not self.backend.upNext.isRunning)
        self.backend.clearGame()
        q = self.backend.upNext
        for e in list(q.entries.rows):
            q.entries.take(e["id"])
        q.summary = {}
        q._changed()

    def wait(self, done, seconds=20):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def drop(self, *paths):
        from PySide6.QtCore import QUrl

        self.backend.addFiles([QUrl.fromLocalFile(str(p)) for p in paths])
        self.wait(lambda: self.backend.state != "reading" and all(e["state"] != "reading" for e in self.rows()))

    def rows(self):
        return self.backend.upNext.entries.rows

    def nup(self, name, app=ONE):
        path = self.repo / f"{name} [{app}][v393216].nup"
        path.write_bytes(b"NUP")
        return path

    def file(self, name):
        path = self.repo / "files" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"NSP")
        return path

    def test_one_game_works_as_before(self):
        self.drop(self.file("First Game.nsp"), self.file("First Game update.nsp"))
        self.assertEqual((self.backend.state, self.backend.game["name"], self.rows()), ("ready", "First Game", []))
        self.backend.upNext.addCurrent()
        self.assertEqual(self.backend.state, "empty")
        self.assertEqual([(e["name"], e["state"], len(e["inputs"])) for e in self.rows()], [("First Game", "waiting", 2)])

    def test_files_of_two_games_become_two_entries(self):
        self.drop(self.file("First Game.nsp"), self.file("Second Game.nsp"), self.file("First Game update.nsp"))
        self.assertEqual(self.backend.state, "empty")
        got = {e["name"]: sorted(Path(p).name for p in e["inputs"]) for e in self.rows()}
        self.assertEqual(got, {"First Game": ["First Game update.nsp", "First Game.nsp"], "Second Game": ["Second Game.nsp"]})
        self.assertTrue(all(e["state"] == "waiting" and e["game"]["kind"] == "files" for e in self.rows()))

    def test_a_folder_is_looked_through_one_level(self):
        folder = self.repo / "games"
        (folder / f"Dumped [{TWO}]" / "exefs").mkdir(parents=True, exist_ok=True)
        (folder / "deeper").mkdir(exist_ok=True)
        (folder / "deeper" / f"Hidden [{ONE}][v393216].nup").write_bytes(b"NUP")
        (folder / f"Packed [{ONE}][v393216].nup").write_bytes(b"NUP")
        self.drop(folder)
        self.assertEqual(sorted((e["name"], e["game"]["kind"]) for e in self.rows()), [("Dumped", "dump"), ("Packed", "nup")])

    def test_a_game_that_cannot_be_built_is_marked(self):
        self.drop(self.nup("Unknown", "0100000000099000"), self.nup("Known"))
        self.assertEqual(sorted((e["name"], e["state"], e["reason"]) for e in self.rows()),
                         [("Known", "waiting", ""), ("Unknown", "skipped", "No profile for this game yet")])

    def test_the_order_changes(self):
        q = self.backend.upNext
        self.drop(self.nup("A"), self.nup("B"), self.nup("C"))
        a, b, c = (e["id"] for e in self.rows())
        q.moveDown(a)
        q.moveUp(c)
        self.assertEqual([e["name"] for e in self.rows()], ["B", "C", "A"])
        q.entries.change(b, state="failed")
        q.moveUp(c)  # never past a finished game
        self.assertEqual([e["name"] for e in self.rows()], ["B", "C", "A"])
        q.remove(a)
        self.assertEqual([e["name"] for e in self.rows()], ["B", "C"])
        self.assertEqual([e["name"] for e in json.loads((self.data / "queue.json").read_text(encoding="utf-8"))], ["C"])

    def test_a_failed_build_moves_on_and_each_build_has_its_log(self):
        self.drop(self.nup("Broken"), self.nup("Fine"))
        self.backend.upNext.start()
        self.wait(lambda: not self.backend.upNext.isRunning)
        self.assertEqual([(e["name"], e["state"]) for e in self.rows()], [("Broken", "failed"), ("Fine", "ready")])
        self.assertEqual(self.rows()[0]["reason"], "This game has no profile yet")
        self.assertEqual(self.backend.upNext.summaryCard["words"], "1 ready, 1 failed")
        log = (self.data / "logs" / f"{self.rows()[0]['id']}.log").read_text(encoding="utf-8")
        self.assertIn("[RED] no profile for X", log)
        self.backend.upNext.openEntry(self.rows()[0]["id"])
        self.assertEqual((self.backend.state, self.backend.game["name"]), ("failed", "Broken"))
        self.assertTrue(any("[RED]" in line for line in self.backend.log.lines))

    def test_only_the_newest_logs_are_kept(self):
        logs = self.data / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        for i in range(60):
            (logs / f"old-{i:02d}.log").write_text("x", encoding="utf-8")
            os.utime(logs / f"old-{i:02d}.log", (i, i))
        self.backend.upNext.open_log("new", "build")
        self.backend.upNext._close_log()
        kept = sorted(p.name for p in logs.glob("*.log"))
        self.assertEqual(len(kept), self.bq.KEEP_LOGS)
        self.assertIn("new.log", kept)
        self.assertNotIn("old-10.log", kept)

    def test_stop_this_game_against_stop_all(self):
        q = self.backend.upNext
        self.drop(self.nup("Slow one"), self.nup("Next"))
        q.start()
        self.wait(lambda: self.backend.state == "building" and self.backend._job is not None and not isinstance(self.backend._job, type(None)))
        self.backend.stop()
        self.wait(lambda: not q.isRunning)
        self.assertEqual([e["state"] for e in self.rows()], ["stopped", "ready"])

        q.clearFinished()
        self.drop(self.nup("Slow two"), self.nup("Later"))
        q.start()
        self.wait(lambda: self.backend.state == "building")
        q.stopAll()
        self.wait(lambda: not self.backend._job)
        self.assertEqual([e["state"] for e in self.rows()], ["stopped", "waiting"])
        self.assertFalse(q.isRunning)

    def test_the_waiting_games_come_back_after_a_restart(self):
        self.drop(self.nup("Kept"), self.nup("Also kept", TWO))
        again = self.bq.BuildQueue(self.backend)  # what the next start reads
        self.assertEqual([(e["name"], e["state"]) for e in again.entries.rows], [("Kept", "waiting"), ("Also kept", "waiting")])
        self.assertEqual(again.restoredCount, 2)
        self.assertFalse(again.isRunning)  # they never start by themselves
        (self.data / "queue.json").write_text("{half a fi", encoding="utf-8")
        self.assertEqual(self.bq.BuildQueue(self.backend).entries.rows, [])
        self.assertTrue((self.data / "queue.json.broken").is_file())

    def test_the_built_pack_names_its_own_game_while_another_is_read(self):
        got = []
        self.backend.packBuilt.connect(got.append)
        try:
            self.drop(self.nup("Wait for it"))
            self.backend.upNext.start()
            self.wait(lambda: self.backend.state == "building")
            self.drop(self.nup("Dropped meanwhile", TWO))  # read while the first one builds
            self.assertEqual(self.backend.game["name"], "Wait for it")
            self.assertEqual([e["state"] for e in self.rows()], ["building", "waiting"])
            self.wait(lambda: len(got) >= 1)
            self.assertEqual((got[0]["name"], got[0]["app"]), ("Wait for it", ONE))
            self.wait(lambda: not self.backend.upNext.isRunning)
        finally:
            self.backend.packBuilt.disconnect(got.append)
        self.assertEqual([(g["name"], g["app"]) for g in got], [("Wait for it", ONE), ("Dropped meanwhile", TWO)])

    def test_copy_to_the_phone_runs_after_the_build(self):
        import transfers

        got, calls = [], []
        self.backend.packBuilt.connect(got.append)
        no_phones = mock.patch.object(self.backend, "_find_phones", return_value=[])  # turning Copy to the phone on looks for phones
        no_phones.start()
        self.addCleanup(no_phones.stop)
        self.backend.setOption("push", True)
        try:
            for outcome in ({"files": 3, "sent": 30, "took": 2.0}, transfers.NoRoom(2254857830, "the AYN Thor")):
                def to_phone(serial, pack, game, adb_exe, progress, stop, outcome=outcome):
                    calls.append(pack)
                    progress({"step": "copy", "done": 10, "total": 30, "speed": 31 * 1048576, "left": 30, "file": "a"})
                    time.sleep(0.3)
                    if isinstance(outcome, Exception):
                        raise outcome
                    return outcome

                with mock.patch.object(transfers, "to_phone", side_effect=to_phone):
                    self.drop(self.nup(f"Copied {len(calls)}"))
                    self.backend.build()
                    self.wait(lambda: self.backend.progress.get("count") == "31 MB/s · 30 s left")
                    self.wait(lambda: self.backend.state in ("done", "failed"))
                if isinstance(outcome, Exception):
                    self.assertEqual(self.backend.state, "failed")
                    self.assertEqual(self.backend.problem["advice"], "The pack itself is finished. Needs 2.1 GB more on the AYN Thor.")
                else:
                    self.assertEqual((self.backend.state, self.backend.result["pushed"]), ("done", True))
        finally:
            self.backend.packBuilt.disconnect(got.append)
            self.backend.setOption("push", False)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(got), 2)  # the pack is in the library even when the copy failed
        self.assertFalse(any("--push" in line for line in self.backend.log.lines))

    def test_the_list_draws_in_every_state(self):
        window = self.engine.rootObjects()[0]
        q = self.backend.upNext
        self.drop(self.nup("Drawn"), self.nup("Also drawn", TWO))
        for state in ("waiting", "reading", "building", "ready", "copied", "stopped", "failed", "skipped"):
            q.entries.change(self.rows()[0]["id"], state=state, reason="Why", note="")
            window.grabWindow()
        q.summary = {"words": "1 ready, 1 failed", "bad": True, "games": [{"id": "x", "name": "Drawn", "state": "failed"}]}
        q.restored = 1
        q._changed()
        for theme in ("Light", "Dark"):
            self.backend.setPref("theme", theme)
            window.grabWindow()
        q.restored = 0
        self.assertEqual([m for m in self.messages if ".qml" in m], [])

    def test_the_taskbar_never_breaks_the_window(self):
        bar = self.bq.Taskbar(0)  # no window: it does nothing, or Windows says no and it stops trying
        for value in (0.25, 0.5, None):
            bar.progress(value)
        self.assertEqual(self.bq.summary_words(["ready", "copied", "failed", "skipped"]), "2 ready, 1 failed, 1 skipped")


if __name__ == "__main__":
    unittest.main()
