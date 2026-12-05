# Developed by @davdxpx
import json
import os
import re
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

HARBOR, MOSS = "0100AAAA00010000", "0100AAAA00020000"
RE_FAKE = re.compile(r"^(.+?) \[([0-9A-F]{16})\]\[(base|update|dlc)\]\[v(\d+)\]")


def fake_titles(path: str) -> list[dict]:
    """What the probe would say, from the file's name: "<name> [<game>][<kind>][v<n>].nsp"; [] for any other name."""
    m = RE_FAKE.match(Path(path).name)
    if not m:
        return []
    name, app, kind, version = m[1], m[2], m[3], int(m[4])
    title = {"base": app, "update": app[:-3] + "800", "dlc": app[:-3] + "001"}[kind]
    return [{"file": path, "title": title, "app": app, "kind": kind, "version": version, "name": name, "publisher": "", "size": 0, "unpack": 0}]


def put(folder: Path, name: str, size: int = 10) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"x" * size)
    return folder / name


class ReadTests(unittest.TestCase):
    """One read of the folders, without a window."""

    def setUp(self):
        import watched

        self.w = watched
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def look(self, folders, now, cache=None, seen=None, skip=()):
        return self.w.look([str(f) for f in folders], [str(s) for s in skip], cache or {}, seen or {}, now,
                           lambda paths: {p: fake_titles(p) for p in paths}, [], self.root)

    def test_the_builders_own_folders_and_work_folders_are_left_out(self):
        down, out = self.root / "Downloads", self.root / "Downloads" / "Packs"
        mine = put(down, f"Moss Knight [{MOSS}][base][v0].nsp")
        put(out, f"Moss Knight [{MOSS}][base][v0].xci")
        put(down / f"{MOSS}-work", "leftover.nsz")
        put(down / ".hidden", "x.nsp")
        got = self.look([down], 100, skip=[out])
        self.assertEqual(list(got["seen"]), [str(mine)])
        self.assertNotIn(str(out), got["dirs"][str(down)])

    def test_a_file_counts_once_it_kept_its_size_for_30_s(self):
        down = self.root / "Downloads"
        f = put(down, f"Moss Knight [{MOSS}][base][v0].nsp")
        got = self.look([down], 0)
        self.assertEqual((got["files"], got["waiting"]), ({}, 1))
        got = self.look([down], 29, seen=got["seen"])
        self.assertEqual(got["files"], {})
        got = self.look([down], 30, seen=got["seen"])
        self.assertEqual(got["files"][str(f)]["app"], MOSS)
        self.assertEqual((got["files"][str(f)]["kind"], got["waiting"], got["seen"]), ("base", 0, {}))
        again = self.look([down], 31, cache=got["files"])  # known by its size and time: not probed again
        self.assertEqual(again["files"], got["files"])

    def test_a_file_the_probe_cannot_read_is_kept_and_not_probed_again(self):
        down = self.root / "Downloads"
        f = put(down, "Random.nsp")
        got = self.look([down], 40, seen=self.look([down], 0)["seen"])
        self.assertEqual(got["files"][str(f)]["app"], "")
        self.assertEqual(self.w.groups(got["files"], got["facts"], []), [])

    def test_a_watched_json_that_cannot_be_read_is_set_aside(self):
        f = self.root / "watched.json"
        f.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.w.load(f), {"folders": [], "files": {}})
        self.assertTrue((self.root / "watched.json.broken").is_file())
        f.write_text(json.dumps({"folders": ["D:\\Downloads"], "files": {"a.nsp": {"size": 1}}}), encoding="utf-8")
        self.assertEqual(self.w.load(f), {"folders": ["D:\\Downloads"], "files": {}})  # an entry with less is read again

    def test_probe_groups_the_titles_by_file(self):
        import builder_app

        a, b = str(self.root / "A [x].nsp"), str(self.root / "B.nsp")
        out = (f"{a}  (2 titles, 0.1s)\n"
               f'  title {MOSS} app {MOSS} kind base version 0 name "Moss Knight" publisher "P"\n'
               f'  title {MOSS[:-3]}800 app {MOSS} kind update version 65536 name "Moss Knight" publisher "P"\n')
        run = mock.Mock(return_value=mock.Mock(stdout=out))
        with mock.patch.object(core, "importer_path", return_value=self.root / "nximport_cli.exe"), mock.patch.object(builder_app, "run_quiet", run):
            got = self.w.probe([a, b], str(self.root / "prod.keys"))
            self.assertEqual(self.w.probe([a], ""), {})  # no prod.keys: nothing is probed
        self.assertEqual(run.call_count, 1)
        self.assertEqual([t["kind"] for t in got[a]], ["base", "update"])
        self.assertEqual(got[b], [])
        self.assertEqual(self.w.describe(got[a])["kind"], "base")
        self.assertEqual(self.w.describe(got[a])["version"], 65536)


class WatchedTests(unittest.TestCase):
    """The watched folders in the window, with a stand-in probe and a clock the test moves."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication

        import builder_app

        cls.messages = []
        qInstallMessageHandler(lambda _kind, _ctx, text: cls.messages.append(text))
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.repo = Path(cls.tmp.name) / "repo"
        tsv = cls.repo / "dm" / "games" / HARBOR / "game.tsv"
        tsv.parent.mkdir(parents=True)
        tsv.write_text("name\tStar Harbor\nbuild\tv65536\t1.1.0\nbuild\tv131072\t1.2.0\n", encoding="utf-8")
        patches = [
            mock.patch.object(core, "CONFIG_PATH", cls.repo / "prefs.json"),
            mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(cls.repo / "data")}),
            mock.patch.object(builder_app, "run_quiet", side_effect=AssertionError("no tool runs here")),
        ]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)
        cls.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        cls.backend = builder_app.Backend(cls.repo)
        cls.w = cls.backend.watched
        cls.engine = builder_app.make_window(cls.backend)

    @classmethod
    def tearDownClass(cls):
        del cls.engine
        cls.backend.close()

    def setUp(self):
        from PySide6.QtCore import QUrl

        self.url = QUrl.fromLocalFile
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.down = self.root / "Downloads"
        self.down.mkdir()
        w = self.w
        self.addCleanup(lambda: [w.removeFolder(f) for f in list(w._folders)])  # before the folders go: Windows keeps a watched one open
        w._files, w._seen, w._taken, w._dirs = {}, {}, set(), {}
        self.now = 1000.0
        self.probed: list[str] = []
        w.clock = lambda: self.now
        w.probe = self.fake_probe
        # the library: Star Harbor 1.1.0, built from its base file and the update before
        games = self.root / "Games"
        self.base = put(games, f"Star Harbor [{HARBOR}][base][v0].nsp", 100)
        self.old = put(games, f"Star Harbor [{HARBOR}][update][v65536].nsp", 50)
        pack = games / f"{HARBOR}-work" / "android-pack"
        pack.mkdir(parents=True)
        self.backend._library._records = [{"id": "r1", "app": HARBOR, "name": "Star Harbor", "version": "1.1.0", "kind": "files", "dlc": 0,
                                           "inputs": [str(self.base), str(self.old)], "pack": str(pack), "game": "", "options": {"update": "65536"},
                                           "took": 600}]
        # Thor has 1.1.0, Pixel already 1.2.0, Odin has not got the game
        hub = self.backend.hub
        hub.records, hub.live, hub.extra = {}, {}, {}
        for serial, version in (("thor", 65536), ("pixel", 131072), ("odin", None)):
            games_on = [{"title_id": HARBOR, "name": "Star Harbor", "state": "ready", "version": version}] if version else []
            hub.records[serial] = {"serial": serial, "name": serial.title(), "app": "pkg", "apps": [], "free": 30 * 1024 ** 3,
                                   "inventory": {"lines": [], "games": games_on, "leftovers": []}}
        self.backend.upNext.closePlan()

    def fake_probe(self, paths, _keys):
        self.probed += paths
        return {p: fake_titles(p) for p in paths}

    def wait(self, done, seconds=10):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def read(self):
        self.w.read()
        self.wait(lambda: not self.w._reading)

    def watch(self, folder: Path) -> None:
        self.w.addFolder(self.url(str(folder)))
        self.wait(lambda: not self.w._reading)

    def settle(self):
        """A read, and one 30 s later: what is there now counts."""
        self.read()
        self.now += 31
        self.read()

    def test_a_file_that_is_still_growing_waits(self):
        f = put(self.down, f"Star Harbor [{HARBOR}][update][v131072].nsp")
        self.watch(self.down)
        self.assertEqual((self.w.notice, self.probed), ({}, []))
        self.now += 20
        with open(f, "ab") as grow:
            grow.write(b"more")
        self.read()
        self.now += 25  # 45 s after it appeared, 25 s after it last grew
        self.read()
        self.assertEqual((self.w.notice, self.probed), ({}, []))
        self.now += 6
        self.read()
        self.assertEqual(self.probed, [str(f)])
        self.assertEqual(self.w.notice["title"], "Update 1.2.0 for Star Harbor · on the Thor")
        self.assertEqual(self.w.folders, [{"path": str(self.down), "words": "1 game file"}])
        saved = json.loads((self.repo / "data" / "watched.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["folders"], [str(self.down)])
        self.assertEqual({k: saved["files"][str(f)][k] for k in ("size", "app", "kind", "version", "dismissed")},
                         {"size": 14, "app": HARBOR, "kind": "update", "version": 131072, "dismissed": False})

    def test_an_update_for_a_game_in_the_library_offers_the_right_devices(self):
        import inventory

        f = put(self.down, f"Star Harbor [{HARBOR}][update][v131072].nsp")
        self.watch(self.down)
        self.settle()
        self.assertTrue(self.w.notice["copy"])
        self.assertEqual(self.w.notice["detail"], f.name)
        # the inventory: the update in Downloads is the newest the PC knows of
        inv = {"package": "pkg", "app": {}, "games": [{"title_id": HARBOR, "name": "Star Harbor", "app_state": "ready", "game": "/g.nup",
                                                       "pack": "/p", "pack_info": {}, "version": 65536}]}
        found = self.backend.watch._findings(inv, self.backend.watch._context())
        self.assertEqual(found["games"][0]["state"], "update_pc")
        self.assertEqual(inventory.pc_versions(self.backend._library._records, self.repo), {HARBOR: 65536})  # the library alone: 1.1.0
        # Build and copy: the plan for the Thor, building the update with the files the library built from
        self.w.buildAndCopy()
        self.assertEqual(self.w.notice, {})
        q = self.backend.upNext
        self.wait(lambda: q.plan and not q.plan.get("busy"))
        self.assertEqual(q.plan["title"], "Bring the Thor up to date")
        lines = [line for line in q.plan["lines"] if line["kind"] == "game"]
        self.assertEqual([(line["serial"], line["record"], line["build"], line["ticked"]) for line in lines], [("thor", f"watched-{HARBOR}", True, True)])
        record = q.plan["records"][f"watched-{HARBOR}"]
        self.assertEqual(record["inputs"], [str(self.base), str(self.old), str(f)])
        self.assertEqual((record["version"], record["options"]["update"]), ("1.2.0", ""))  # the newest update, not the one before
        q.closePlan()

    def test_a_known_file_and_a_dismissed_one_are_ignored(self):
        put(self.down, self.old.name, 50)  # the update the library built from, downloaded again: same game and size
        self.watch(self.root / "Games")  # the library's own files
        self.watch(self.down)
        self.settle()
        self.assertEqual(self.w.notice, {})
        new = put(self.down / "later", f"Star Harbor [{HARBOR}][update][v131072].nsp", 70)
        self.settle()
        self.assertTrue(self.w.notice)
        self.w.dismiss()
        self.assertEqual(self.w.notice, {})
        self.settle()
        self.assertEqual(self.w.notice, {})
        saved = json.loads((self.repo / "data" / "watched.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["files"][str(new)]["dismissed"])
        self.assertEqual(self.w.versions(), {HARBOR: 131072})  # dismissed for the notice; the PC still has it

    def test_several_files_give_one_notice(self):
        for n in range(3):
            put(self.down / "Star Harbor DLC", f"Star Harbor [{HARBOR}][dlc][v{n}].nsp")
        self.watch(self.down)
        self.settle()
        self.assertEqual(self.w.notice["title"], "3 DLC for Star Harbor · on the Thor and the Pixel")
        self.assertEqual((self.w.notice["count"], self.w.notice["detail"]), (3, "3 files, in Star Harbor DLC"))
        put(self.down, f"Moss Knight [{MOSS}][base][v0].nsp")
        self.settle()
        self.assertEqual(self.w.notice["title"], "New files for 2 games: Moss Knight and Star Harbor · on the Thor and the Pixel")
        self.assertEqual(self.w.notice["count"], 4)

    def test_a_new_game_is_built_and_not_copied(self):
        f = put(self.down, f"Moss Knight [{MOSS}][base][v0].nsp")
        self.watch(self.down)
        self.settle()
        self.assertEqual(self.w.notice["title"], "New game found: Moss Knight")
        self.assertFalse(self.w.notice["copy"])
        with mock.patch.object(self.backend, "addFiles") as add:
            self.w.build()
        self.assertEqual([u.toLocalFile() for u in add.call_args[0][0]], [f.as_posix()])
        self.assertEqual(self.w.notice, {})
        self.assertEqual(self.backend.upNext.plan, {})
        self.w._go = False

    def test_a_removed_folder_stops_being_read(self):
        other = self.root / "Other"
        other.mkdir()
        self.watch(self.down)
        self.watch(other)
        self.assertIn(str(self.down), self.w._following)
        self.w.removeFolder(str(self.down))
        self.assertNotIn(str(self.down), self.w._following)
        self.assertEqual([f["path"] for f in self.w.folders], [str(other)])
        put(self.down, f"Moss Knight [{MOSS}][base][v0].nsp")
        self.settle()
        self.settle()
        self.assertEqual((self.w.notice, self.probed, self.w._seen), ({}, [], {}))
        saved = json.loads((self.repo / "data" / "watched.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["folders"], [str(other)])

    def test_a_change_windows_reports_starts_a_read(self):
        self.watch(self.down)
        put(self.down / "sub", "x.txt")  # a new folder is followed from the next read on
        self.wait(lambda: str(self.down / "sub") in self.w._following)
        f = put(self.down / "sub", f"Moss Knight [{MOSS}][base][v0].nsp")
        self.wait(lambda: str(f) in self.w._seen)

    def test_a_folder_with_too_many_folders_is_read_every_10_minutes(self):
        import watched

        for n in range(4):
            (self.down / f"d{n}").mkdir()
        with mock.patch.object(watched, "MOST", 3):
            self.watch(self.down)
        self.assertEqual(self.w._following, set())
        self.assertTrue(self.w._poll.isActive())
        self.assertIn("every 10 minutes", self.w.folders[0]["words"])
        self.w.removeFolder(str(self.down))
        self.assertFalse(self.w._poll.isActive())

    def test_the_window_shows_the_notice_and_the_list(self):
        self.assertEqual([m for m in self.messages if ".qml" in m], [])
        root = self.engine.rootObjects()[0]
        notices = [o for o in root.findChildren(object) if o.metaObject().className().startswith("WatchNotice")]
        self.assertEqual(len(notices), 2)  # the Build page and the Devices tab
        put(self.down, f"Star Harbor [{HARBOR}][update][v131072].nsp")
        self.watch(self.down)
        self.settle()
        self.wait(lambda: all(n.property("visible") is not None and n.property("offer")["title"] for n in notices))


if __name__ == "__main__":
    unittest.main()
