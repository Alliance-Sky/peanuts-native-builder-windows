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

HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    import storage

A, B, C, D = "0100000000010000", "0100000000020000", "0100000000030000", "0100000000040000"


def put(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def junction(link: Path, target: Path) -> bool:
    try:
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        return True
    except (ImportError, AttributeError, OSError):
        try:
            link.symlink_to(target, target_is_directory=True)
            return True
        except OSError:
            return False


@unittest.skipUnless(HAS_QT, "the storage section needs PySide6")
class StorageTests(unittest.TestCase):
    """Only what the builder made is counted and deleted, in temporary folders only."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)
        self.save, self.games, self.data = root / "save", root / "games", root / "data"
        self.builder, self.temp, self.outside = root / "builder", root / "temp", root / "outside"
        # the save folder: an import with its icon and work folder, a stopped import, a .nup the builder did not name
        self.nup_a = put(self.save / f"Game A [{A}][v65536].nup", 1000)
        put(self.save / f"Game A [{A}][v65536].png", 5)
        work = self.save / f"{A}-work"
        self.pack_a = put(work / "android-pack" / "main.so", 300)
        put(work / "android-shaders" / "lib" / "v-1" / "dmsh_vk.lib", 200)
        put(work / "android-shaders" / "pkg" / "shaders.bin", 400)
        put(work / "android-shaders" / "work" / "dmshvk_1" / "t.spv", 20)
        put(work / "android-nro" / "nro.tsv", 7)
        put(work / "android-nro.key", 3)
        put(work / "nro_collect.log", 4)
        put(self.save / f"Game B [{B}][v0].nup.tmp", 600)
        put(self.save / f".Game B [{B}][v0].nup.tmp.unpack" / "base.nsp", 50)
        put(self.save / "Someone's own.nup", 70)
        # beside the game files of a library record: the user's own files stay out of every count
        self.nsp = put(self.games / f"Game C [{C}].nsp", 900)
        self.keys = put(self.games / "prod.keys", 2)
        self.nup_c = put(self.games / f"Game C [{C}][v0].nup", 800)
        put(self.games / f"{C}-work" / "android-pack" / "main.so", 100)
        put(self.games / f"{C}-work" / "android-shaders" / "pkg" / "s.bin", 90)
        put(self.games / f"Game D [{D}].xci", 9)
        put(self.games / f"Game D [{D}][v0].nup", 9)  # imported before the library knew it: listed, its folder is a known place
        self.data.mkdir()
        (self.data / "library.json").write_text(json.dumps({"packs": [
            {"app": C, "name": "Game C", "kind": "files", "game": str(self.nup_c), "pack": str(self.games / f"{C}-work" / "android-pack")},
            {"app": D, "name": "Game D", "kind": "nup", "game": str(self.root / "elsewhere" / f"Mine [{D}][v0].nup"), "pack": ""},
        ]}), encoding="utf-8")
        put(self.data / "logs" / "1.log", 11)
        put(self.data / "covers" / f"{C}.png", 5)
        put(self.builder / "peanuts" / ".build" / "pc-translator" / "abc" / "ready-1" / "dmsh_xlate.dll", 120)
        put(self.builder / "dm" / "gfx" / "peanuts_keep_x" / "a", 6)
        put(self.temp / "peanuts_cover_old" / f"{A}.png", 8)
        put(self.temp / "peanuts_cover_mine" / f"{A}.png", 8)
        put(self.temp / "someone_else" / "a", 8)

    def scan(self, **kw):
        return storage.scan(str(self.save), self.data, self.builder, self.temp, (str(self.temp / "peanuts_cover_mine"),), **kw)

    def kinds(self, lines):
        got: dict[str, list[str]] = {}
        for line in lines:
            got.setdefault(line["kind"], []).append(os.path.relpath(line["path"], self.root).replace("\\", "/"))
        return {k: sorted(v) for k, v in got.items()}

    def test_counting_each_kind(self):
        got = self.scan()
        self.assertEqual(self.kinds(got["lines"]), {
            "imports": sorted([f"save/Game A [{A}][v65536].nup", f"save/Game A [{A}][v65536].png", f"games/Game C [{C}][v0].nup", f"games/Game D [{D}][v0].nup"]),
            "packs": sorted([f"save/{A}-work/android-pack", f"games/{C}-work/android-pack"]),
            "caches": [f"save/{A}-work/android-shaders/lib"],
            "translator": ["builder/peanuts/.build/pc-translator"],
            "work": sorted([
                f"save/{A}-work/android-shaders/pkg", f"save/{A}-work/android-shaders/work", f"save/{A}-work/android-nro",
                f"save/{A}-work/android-nro.key", f"save/{A}-work/nro_collect.log", f"games/{C}-work/android-shaders/pkg",
            ]),
            "leftovers": sorted([
                f"save/Game B [{B}][v0].nup.tmp", f"save/.Game B [{B}][v0].nup.tmp.unpack", "temp/peanuts_cover_old", "builder/dm/gfx/peanuts_keep_x",
            ]),
            "logs": ["data/logs"],
        })
        sizes = {os.path.relpath(line["path"], self.root).replace("\\", "/"): line["size"] for line in got["lines"]}
        self.assertEqual((sizes[f"save/{A}-work/android-pack"], sizes[f"save/{A}-work/android-shaders/lib"], sizes["data/logs"]), (300, 200, 11))
        self.assertEqual(sum(line["size"] for line in got["lines"] if line["kind"] == "work" and A in line["path"]), 400 + 20 + 7 + 3 + 4)
        names = {line["app"]: line["name"] for line in got["lines"] if line["app"]}
        self.assertEqual((names[A], names[C]), ("Game A", "Game C"))
        self.assertEqual(set(got["pictures"]), {A, C})
        self.assertTrue(got["pictures"][C].endswith(f"covers\\{C}.png") or got["pictures"][C].endswith(f"covers/{C}.png"))

    def test_game_files_and_keys_are_never_listed(self):
        paths = {os.path.normcase(line["path"]) for line in self.scan()["lines"]}
        for p in (self.nsp, self.keys, self.games / f"Game D [{D}].xci", self.save / "Someone's own.nup"):
            self.assertNotIn(os.path.normcase(str(p)), paths)
        self.assertFalse(any(p.endswith((".nsp", ".xci", ".keys")) for p in paths))

    def test_a_junction_is_not_followed(self):
        target = put(self.outside / "keep" / "big.bin", 5000).parent
        put(self.outside / "work" / "android-pack" / "x", 5000)
        if not (junction(self.save / f"{A}-work" / "android-shaders" / "pkg" / "link", target)
                and junction(self.save / f"{D}-work", self.outside / "work")
                and junction(self.save / "linked", self.outside)):
            self.skipTest("this system makes no junctions or links")
        lines = self.scan()["lines"]
        self.assertFalse(any(f"{D}-work" in line["path"] or "outside" in line["path"] for line in lines))
        shaders = put(self.outside / "shaders" / "lib" / "v-1" / "dmsh_vk.lib", 5000).parents[2]
        put(self.save / f"{B}-work" / "android-pack" / "a", 1)
        if junction(self.save / f"{B}-work" / "android-shaders", shaders):
            lines = self.scan()["lines"]
            self.assertFalse(any("android-shaders" in line["path"] and B in line["path"] for line in lines))
        pkg = next(line for line in lines if line["path"].endswith("pkg") and A in line["path"])
        self.assertEqual(pkg["size"], 400)
        storage.delete([pkg["path"]], lines, lambda: False, lambda *a: None)
        self.assertTrue((target / "big.bin").is_file())

    def test_free_leaves_packs_and_imports_alone(self):
        lines = self.scan()["lines"]
        plan = storage.freeable(lines, caches=False)
        self.assertEqual({line["kind"] for line in plan}, {"work", "leftovers", "logs"})
        got = storage.delete([line["path"] for line in lines], plan, lambda: False, lambda *a: None)
        self.assertEqual(got["skipped"], [])
        self.assertTrue(self.pack_a.is_file() and self.nup_a.is_file() and self.nup_c.is_file())
        self.assertTrue((self.save / f"{A}-work" / "android-shaders" / "lib" / "v-1" / "dmsh_vk.lib").is_file())
        self.assertFalse((self.save / f"{A}-work" / "android-shaders" / "pkg").exists())
        self.assertFalse((self.temp / "peanuts_cover_old").exists())
        self.assertTrue((self.temp / "peanuts_cover_mine").exists() and (self.temp / "someone_else").exists())
        self.assertTrue((self.data / "logs").is_dir())
        self.assertEqual(list((self.data / "logs").iterdir()), [])
        self.assertTrue(self.nsp.is_file() and self.keys.is_file())
        # with caches: the shader library and the translator go too, the packs still stay
        lines = self.scan()["lines"]
        storage.delete([line["path"] for line in lines], storage.freeable(lines, caches=True), lambda: False, lambda *a: None)
        self.assertFalse((self.save / f"{A}-work" / "android-shaders" / "lib").exists())
        self.assertFalse((self.builder / "peanuts" / ".build" / "pc-translator").exists())
        self.assertTrue(self.pack_a.is_file())

    def test_a_pack_and_an_unlisted_path_are_never_deleted(self):
        lines = self.scan()["lines"]
        pack = next(line["path"] for line in lines if line["kind"] == "packs")
        got = storage.delete([pack, str(self.games), str(self.nsp)], lines, lambda: False, lambda *a: None)
        self.assertEqual(got["freed"], 0)
        self.assertTrue(Path(pack).is_dir() and self.nsp.is_file())

    @unittest.skipUnless(sys.platform == "win32", "an open file blocks its delete on Windows only")
    def test_a_file_in_use_is_skipped(self):
        lines = self.scan()["lines"]
        busy = self.save / f"{A}-work" / "nro_collect.log"
        paths = [line["path"] for line in storage.freeable(lines, False)]
        with busy.open("rb"):
            got = storage.delete(paths, lines, lambda: False, lambda *a: None)
        self.assertEqual(got["skipped"], [str(busy)])
        self.assertTrue(busy.is_file())
        self.assertFalse((self.save / f"{A}-work" / "android-nro").exists())

    def test_deleting_stops_between_files(self):
        lines = self.scan()["lines"]
        asked = []
        got = storage.delete([line["path"] for line in lines], storage.freeable(lines, False), lambda: asked.append(1) or len(asked) > 1, lambda *a: None)
        self.assertTrue(got["stopped"])
        left = [line for line in storage.freeable(self.scan()["lines"], False)]
        self.assertGreaterEqual(len(left), len(storage.freeable(lines, False)) - 1)


@unittest.skipUnless(HAS_QT, "the window needs PySide6")
class StorageSectionTests(unittest.TestCase):
    """The section in the window: it counts, asks, and deletes nothing while a build runs."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication

        import builder_app

        cls.messages = []
        qInstallMessageHandler(lambda _kind, _ctx, text: cls.messages.append(text))
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.save = cls.root / "save"
        (cls.root / "temp").mkdir()  # tempfile.gettempdir is patched below: the window's own cover folder lands here too
        patches = [
            mock.patch.object(core, "CONFIG_PATH", cls.root / "prefs.json"),
            mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(cls.root / "data")}),
            mock.patch.object(builder_app, "run_quiet", side_effect=AssertionError("no tool runs here")),
            mock.patch.object(storage.tempfile, "gettempdir", return_value=str(cls.root / "temp")),
        ]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)
        cls.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        cls.backend = builder_app.Backend(cls.root / "repo")
        cls.backend._prefs["output"] = str(cls.save)
        cls.engine = builder_app.make_window(cls.backend)

    @classmethod
    def tearDownClass(cls):
        del cls.engine
        cls.backend.close()

    def wait(self, done, seconds=20):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def count(self):
        store = self.backend.storage
        store.count()
        self.wait(lambda: store.state == "done")
        return store

    def test_counts_draws_and_frees(self):
        put(self.save / f"Game A [{A}][v0].nup", 100)
        put(self.save / f"{A}-work" / "android-pack" / "a", 50)
        put(self.save / f"{A}-work" / "android-shaders" / "pkg" / "a", 70)
        put(self.save / f"Game A [{A}][v0].png", 5)
        put(self.save / f"{A}-work" / "nro_collect.log", 4)
        store = self.count()
        self.assertEqual([g["name"] for g in store.summary["games"]], ["Game A"])
        rows = {r["kind"]: r for r in store.summary["games"][0]["lines"]}
        self.assertEqual(sorted(rows), ["imports", "packs", "work"])  # the icon joins its .nup, the work files are one row
        self.assertEqual((len(rows["imports"]["paths"]), rows["imports"]["size"]), (2, 105))
        self.assertEqual((len(rows["work"]["paths"]), rows["work"]["size"], rows["work"]["path"]), (2, 74, str(self.save / f"{A}-work")))
        window = self.engine.rootObjects()[0]
        window.setProperty("page", "tools")
        for theme in ("Light", "Dark"):
            self.backend.setPref("theme", theme)
            window.grabWindow()
        plan = store.plan(False)
        self.assertEqual(plan["count"], 2)
        store.remove(plan["paths"])
        self.wait(lambda: store.state == "done" and store.result.get("freedText"))
        self.assertEqual(store.result["freed"], 74)
        self.assertTrue((self.save / f"{A}-work" / "android-pack" / "a").is_file())
        window.grabWindow()
        self.assertEqual([m for m in self.messages if ".qml" in m], [])

    def test_nothing_is_deleted_during_a_build(self):
        junk = put(self.save / f"{A}-work" / "nro_collect.log", 5)
        store = self.count()
        self.backend._state = "building"
        try:
            self.assertTrue(store.blocked)
            store.remove([str(junk)])
            self.assertEqual(store.state, "done")
            # a build that starts while deleting stops it before the next file
            self.assertEqual(storage.delete([str(junk)], store._lines, store.building, lambda *a: None)["freed"], 0)
        finally:
            self.backend._state = "empty"
        self.assertTrue(junk.is_file())
        self.backend._queue.running = True  # between two builds of the list
        try:
            self.assertTrue(store.blocked)
        finally:
            self.backend._queue.running = False
        self.assertFalse(store.blocked)


if __name__ == "__main__":
    unittest.main()
