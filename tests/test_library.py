# Developed by @davdxpx
import importlib.util
import json
import os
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

APP = "0100000000010000"


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "the library needs PySide6")
class LibraryTests(unittest.TestCase):
    """The library's records and actions, in a temporary folder only, and its page in every state without a QML error."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication

        import builder_app
        import library

        cls.lib_module = library
        cls.messages = []
        qInstallMessageHandler(lambda _kind, _ctx, text: cls.messages.append(text))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.repo = cls.root / "repo"
        (cls.repo / "dm" / "games" / APP).mkdir(parents=True)
        (cls.repo / "peanuts").mkdir()
        (cls.repo / "peanuts" / "VERSION").write_text("0.1.11\n", encoding="utf-8")
        cls.profile = cls.repo / "dm" / "games" / APP / "game.tsv"
        cls.profile.write_text("name\tSample Game\nbuild\tv393216\t1.4.1\tmain=00\n", encoding="utf-8")
        cls.data = cls.root / "data"
        patches = [
            mock.patch.object(core, "CONFIG_PATH", cls.root / "prefs.json"),
            mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(cls.data)}),
            mock.patch.object(builder_app, "run_quiet", side_effect=AssertionError("no tool runs here")),
            mock.patch.object(library, "run_quiet", side_effect=AssertionError("no tool runs here")),
        ]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)
        cls.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        cls.backend = builder_app.Backend(cls.repo)
        cls.lib = cls.backend.library
        cls.engine = builder_app.make_window(cls.backend)

    @classmethod
    def tearDownClass(cls):
        del cls.engine
        cls.backend.close()

    def setUp(self):
        self.case = Path(tempfile.mkdtemp(dir=self.root))
        self.lib._records, self.lib._states = [], {}

    def wait(self, done, seconds=20):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def built(self, folder: Path, **more) -> dict:
        """A game file and its pack in folder, and what Backend.packBuilt says about them."""
        folder.mkdir(parents=True, exist_ok=True)
        game = folder / f"Sample Game [{APP}][v393216].nup"
        game.write_bytes(b"NUP")
        pack = folder / f"{APP}-work" / "android-pack"
        pack.mkdir(parents=True, exist_ok=True)
        (pack / "pack.tsv").write_text(f"title_id\t{APP}\n", encoding="utf-8")
        (pack / "code.bin").write_bytes(b"x" * 4096)
        return {
            "app": APP, "name": "Sample Game", "version": "1.4.1", "kind": "nup", "dlc": 0, "inputs": [str(game)], "pack": str(pack),
            "game": str(game), "options": {}, "took": 75, "finished": "2026-12-04T10:00:00", "builder": "1.0.0", "peanuts": "0.1.11", **more,
        }

    def refreshed(self) -> list:
        self.lib._states = {}
        self.lib.refresh()
        self.wait(lambda: len(self.lib._states) == len(self.lib._records))
        return self.lib.packs

    def test_a_built_pack_becomes_a_record(self):
        built = self.built(self.case)
        Path(built["game"]).with_suffix(".png").write_bytes(b"")  # not a picture: no cover
        self.backend.packBuilt.emit(built)
        packs = self.lib.packs
        self.assertEqual(len(packs), 1)
        self.assertEqual((packs[0]["name"], packs[0]["version"], packs[0]["state"], packs[0]["took"]), ("Sample Game", "1.4.1", "ready", "1 min 15 s"))
        saved = json.loads((self.data / "library.json").read_text(encoding="utf-8"))["packs"]
        self.assertEqual(saved[0]["profile"], self.lib_module.profile_hash(self.repo, APP))
        self.assertEqual(saved[0]["inputs"], built["inputs"])
        self.assertTrue(self.refreshed()[0]["size"])

    def test_a_cover_is_kept(self):
        from PySide6.QtGui import QImage

        built = self.built(self.case)
        image = QImage(8, 8, QImage.Format.Format_ARGB32)
        image.fill(0xFFFFD43B)
        image.save(str(Path(built["game"]).with_suffix(".png")))
        self.backend.packBuilt.emit(built)
        self.assertTrue((self.data / "covers" / f"{APP}.png").is_file())
        self.assertTrue(self.lib.packs[0]["cover"].startswith("image://shelf/"))

    def test_the_same_game_in_the_same_folder_replaces_its_record(self):
        built = self.built(self.case)
        self.backend.packBuilt.emit(built)
        self.backend.packBuilt.emit({**built, "finished": "2026-12-04T11:00:00"})
        self.assertEqual(len(self.lib.packs), 1)
        other = self.built(self.case / "other")
        self.backend.packBuilt.emit(other)
        self.assertEqual(len(self.lib.packs), 2)

    def test_out_of_date_after_a_profile_change_and_a_new_peanuts_native(self):
        old = self.profile.read_text(encoding="utf-8")
        self.backend.packBuilt.emit(self.built(self.case))
        try:
            self.profile.write_text(old + "build\tv458752\t1.5.0\tmain=00\n", encoding="utf-8")
            packs = self.refreshed()
            self.assertEqual((packs[0]["state"], packs[0]["why"]), ("old", "New profile since you built it"))
        finally:
            self.profile.write_text(old, encoding="utf-8")
        self.assertEqual(self.refreshed()[0]["state"], "ready")
        record = self.lib._records[0]
        self.assertEqual(self.lib_module.judge(record, self.repo, "0.1.12"), ("old", "Built for Peanuts Native 0.1.11"))

    def test_a_pack_folder_that_is_gone_is_missing(self):
        built = self.built(self.case)
        self.backend.packBuilt.emit(built)
        os.rename(built["pack"], built["pack"] + "-moved")
        self.assertEqual(self.refreshed()[0]["state"], "missing")

    def test_build_again_puts_the_files_on_the_build_page_or_names_the_gone_ones(self):
        built = self.built(self.case)
        self.backend.packBuilt.emit(built)
        ident = self.lib.packs[0]["id"]
        self.backend.clearGame()
        self.assertEqual(self.lib.buildAgain(ident), [])
        self.wait(lambda: self.backend.state != "reading")
        self.assertEqual(self.backend._inputs, built["inputs"])
        self.assertEqual(self.backend.state, "ready")
        self.backend.clearGame()
        os.remove(built["game"])
        self.assertEqual(self.lib.buildAgain(ident), [built["game"]])
        self.assertEqual(self.backend.state, "empty")

    def test_remove_keeps_the_pack_and_delete_takes_only_the_pack(self):
        built = self.built(self.case)
        self.backend.packBuilt.emit(built)
        self.lib.remove(self.lib.packs[0]["id"], False)
        self.assertEqual(self.lib.packs, [])
        self.assertTrue(Path(built["pack"]).is_dir())
        self.backend.packBuilt.emit(built)
        self.lib.remove(self.lib.packs[0]["id"], True)
        self.wait(lambda: self.lib.packs == [])
        self.assertFalse(Path(built["pack"]).exists())
        self.assertTrue(Path(built["game"]).is_file())

    def test_a_pack_that_holds_its_own_game_files_is_never_deleted(self):
        built = self.built(self.case)
        inside = Path(built["pack"]) / "game.nsp"
        inside.write_bytes(b"NSP")
        with self.assertRaises(ValueError):
            self.lib_module.delete_pack({**built, "inputs": [str(inside)]})
        self.assertTrue(inside.is_file())
        with self.assertRaises(ValueError):
            self.lib_module.delete_pack({**built, "pack": str(self.case)})  # not a pack folder
        self.assertTrue(Path(built["game"]).is_file())

    def test_a_broken_library_file_is_set_aside(self):
        path = self.case / "library.json"
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.lib_module.load(path), ([], True))
        self.assertFalse(path.exists())
        self.assertEqual((self.case / "library.json.broken").read_text(encoding="utf-8"), "{not json")
        self.assertEqual(self.lib_module.load(self.case / "none.json"), ([], False))

    def test_copy_to_the_phone_runs_the_copy_a_build_ends_with(self):
        built = self.built(self.case)
        cmd = self.lib_module.push_command("python.exe", self.repo, built, "SERIAL1")
        self.assertEqual(cmd, [
            "python.exe", str(self.repo / "peanuts" / "scripts" / "push-pack.py"), built["pack"],
            "--game", built["game"], "--dest", "/sdcard/Peanut Roms/Sample Game", "--serial", "SERIAL1",
        ])
        dump = {**built, "game": str(self.case), "kind": "dump"}
        self.assertEqual(self.lib_module.push_command("py", self.repo, dump)[-2:], ["--dest", "/sdcard/Peanut Roms"])

    def test_packs_built_before_the_library_are_found(self):
        built = self.built(self.case)
        (self.case / "Other-work" / "android-pack").mkdir(parents=True)  # no title ID: it cannot be named
        found = self.lib_module.find_old_packs(str(self.case), self.repo)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["app"], found[0]["name"], found[0]["version"], found[0]["game"]), (APP, "Sample Game", "1.4.1", built["game"]))
        self.assertTrue(found[0]["before"])
        self.assertEqual(self.lib_module.judge(found[0], self.repo, "0.1.12"), ("ready", ""))

    def test_the_page_draws_in_every_state_without_an_error(self):
        from PySide6.QtCore import QObject

        window = self.engine.rootObjects()[0]
        window.setProperty("page", "library")
        page = window.findChild(QObject, "library")
        for theme in ("Light", "Dark"):
            self.backend.setPref("theme", theme)
            self.lib._records = []
            self.lib.packsChanged.emit()
            window.grabWindow()
            self.backend.packBuilt.emit(self.built(self.case))
            self.backend.packBuilt.emit(self.built(self.case / "b", name="Another Game", app="0100000000020000"))
            for width in (1400, 900):
                window.setProperty("width", width)
                window.grabWindow()
                page.setProperty("picked", self.lib.packs[0]["id"])  # the details: beside the grid, or on their own
                window.grabWindow()
                page.setProperty("picked", "")
        self.assertEqual([m for m in self.messages if ".qml" in m], [])


if __name__ == "__main__":
    unittest.main()
