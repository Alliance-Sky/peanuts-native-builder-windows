# Developed by @davdxpx
import importlib.util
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


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "the window needs PySide6")
class WindowTests(unittest.TestCase):
    """The window in every state it has, without showing it: no QML error, and what it starts ends where it should."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import qInstallMessageHandler

        import builder_app

        cls.messages = []
        qInstallMessageHandler(lambda _kind, _ctx, text: cls.messages.append(text))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.repo = Path(cls.tmp.name)
        game = cls.repo / "dm" / "games" / APP
        game.mkdir(parents=True)
        (game / "game.tsv").write_text("name\tSample Game\nbuild\tv393216\t1.4.1\tmain=00\n", encoding="utf-8")
        cls.nup = cls.repo / f"Sample Game [{APP}][v393216].nup"
        cls.nup.write_bytes(b"NUP")
        script = cls.repo / "peanuts" / "scripts" / "peanuts_build.py"
        script.parent.mkdir(parents=True)
        # stands in for the build: it prints what the real one prints, and stops with an error when told to skip shaders
        script.write_text(
            "import sys\n"
            "PC_DECODE = {}\n"
            "def check_device_steps(app): pass\n"
            "if __name__ != '__main__': raise ImportError\n"
            "print('+ python pack_android.py', flush=True)\n"
            "print('progress 500 1000 code', flush=True)\n"
            "print('shaders: building the Vulkan library', flush=True)\n"
            "print('progress 30 40 check', flush=True)\n"
            "if '--no-shaders' in sys.argv: sys.exit('[RED] no profile for X in dm/games: the pack cannot be made')\n"
            "print('done: pack (1.0 MiB)')\n"
            "print('game:   ' + sys.argv[1])\n"
            f"print('pack:   {cls.repo.as_posix()}')\n",
            encoding="utf-8",
        )
        patches = [
            mock.patch.object(core, "CONFIG_PATH", cls.repo / "prefs.json"),
            mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(cls.repo / "data")}),
            mock.patch.object(builder_app, "run_quiet", side_effect=AssertionError("no tool runs here")),
        ]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)
        from PySide6.QtGui import QGuiApplication

        cls.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        cls.backend = builder_app.Backend(cls.repo)
        cls.engine = builder_app.make_window(cls.backend)

    @classmethod
    def tearDownClass(cls):
        del cls.engine  # before the backend its bindings read
        cls.backend.close()

    def wait(self, done, seconds=20):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def choose(self):
        from PySide6.QtCore import QUrl

        self.backend.clearGame()
        self.backend.addFiles([QUrl.fromLocalFile(str(self.nup))])
        self.wait(lambda: self.backend.state != "reading")

    def test_the_window_loads(self):
        self.assertTrue(self.engine.rootObjects(), self.messages)

    def test_a_game_is_recognised(self):
        self.choose()
        self.assertEqual(self.backend.state, "ready")
        self.assertEqual(self.backend.game["name"], "Sample Game")
        self.assertEqual(self.backend.game["version"], "1.4.1")
        self.assertEqual(self.backend.game["support"], "ready")

    def test_a_build_ends_done_and_a_stopped_one_says_why(self):
        self.choose()
        self.backend.build()
        self.assertEqual(self.backend.state, "building")
        self.wait(lambda: self.backend.state != "building")
        self.assertEqual(self.backend.state, "done", self.backend.log.lines)
        self.assertTrue(self.backend.result["ready"])
        self.assertEqual([r["state"] for r in self.backend.progress["rows"]][-1], "now")
        self.choose()
        self.backend.setOption("noShaders", True)
        self.backend.build()
        self.wait(lambda: self.backend.state != "building")
        self.assertEqual(self.backend.state, "failed")
        self.assertEqual(self.backend.problem["title"], "This game has no profile yet")

    def test_a_built_pack_is_announced_once(self):
        got = []
        self.backend.packBuilt.connect(got.append)
        try:
            self.choose()
            self.backend.setOption("noShaders", False)
            self.backend.build()
            self.wait(lambda: self.backend.state != "building")
        finally:
            self.backend.packBuilt.disconnect(got.append)
        self.assertEqual(self.backend.state, "done", self.backend.log.lines)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["app"], got[0]["name"], got[0]["pack"]), (APP, "Sample Game", self.repo.as_posix()))
        self.assertEqual(got[0]["builder"], core.builder_version())

    def test_every_page_and_state_draws_without_an_error(self):
        window = self.engine.rootObjects()[0]
        self.choose()
        for theme in ("Light", "Dark"):
            self.backend.setPref("theme", theme)
            for support in ("ready", "version", "profile", "phone"):
                self.backend._set("game", {**self.backend.game, "support": support, "updates": [{"version": 1, "label": "1"}] * 2})
                window.grabWindow()
            for state in ("empty", "reading", "ready", "building", "done", "failed"):
                self.backend._set("state", state)
                window.grabWindow()
            up = self.backend.updates
            up._release = {"builder": "9.0.1", "peanuts": "0.1.12", "upstream": "abd711af", "files": {}}
            for state, message in (("ready", ""), ("waiting", ""), ("downloading", ""), ("unpacking", ""), ("failed", "It did not work."), ("", "")):
                up._done, up._total = 12 << 20, 210 << 20
                up._set(state, message)
                window.setProperty("page", "settings")
                window.grabWindow()
                window.setProperty("page", "build")
                window.grabWindow()
            for page in ("games", "tools", "settings", "build"):
                if page != "tools":  # opening it runs the tool check
                    window.setProperty("page", page)
                window.grabWindow()
        self.assertEqual([m for m in self.messages if ".qml" in m], [])

    def test_a_setting_keeps_the_window_size(self):
        window = self.engine.rootObjects()[0]
        window.setProperty("width", 1001)
        self.backend.setPref("theme", "Light")
        self.backend.setPref("window", "1400,900,0")
        self.assertEqual(window.property("width"), 1001)

    def read(self, path):
        from PySide6.QtCore import QUrl

        self.backend.clearGame()
        self.backend.addFiles([QUrl.fromLocalFile(str(path))])
        self.wait(lambda: self.backend.state != "reading")
        return self.backend.game

    def test_a_nup_keeps_its_version_after_a_profile_update(self):
        nup = self.repo / f"Sample Game [{APP}][v1].nup"
        nup.write_bytes(b"NUP")
        self.assertEqual(self.read(nup)["support"], "version")
        self.backend._refresh_support()  # what Update profiles runs; it answers on a thread
        end = time.monotonic() + 1.5
        self.wait(lambda: time.monotonic() > end)
        self.assertEqual(self.backend.game["support"], "version")

    def test_a_flat_dump_and_only_hex_title_ids(self):
        dump = self.repo / f"Sample Game [{APP}]"
        (dump / "exefs").mkdir(parents=True, exist_ok=True)
        game = self.read(dump)
        self.assertEqual((self.backend.state, game["kind"], game["app"]), ("ready", "dump", APP))
        odd = self.repo / "Sample Game [NOTAHEXTITLEID!!][v1].nup"
        odd.write_bytes(b"NUP")
        self.assertEqual(self.read(odd)["app"], "")

    def test_a_count_replaces_its_last_line(self):
        log = self.backend.log
        log.clear()
        for line in ("progress: 1/9", "progress: 2/9"):
            log.add(line, "find")
        log.add("done")
        self.assertEqual(log.lines, ["progress: 2/9", "done"])


if __name__ == "__main__":
    unittest.main()
