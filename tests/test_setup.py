# Developed by @davdxpx
import hashlib
import io
import json
import os
import shlex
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
import adb
import control
import peanuts_gui_win as core
import saves
import selfupdate
import setup
import tasks
from fake_adb import FakeAdb, files
from test_control import FakeApp

GB = 1024 ** 3
RELEASE = control.RELEASE
PIXEL = "pixel1"
PIXEL_LINE = f"{PIXEL}\tdevice product:shiba model:Pixel_8 device:shiba transport_id:2\n"
ROMS = "/storage/emulated/0/Peanut Roms"
APK = b"PK\x03\x04 the official release"
ENTRY = setup.apk_entry({"peanuts_apk": {"name": "PeanutsNative-0.1.11.apk", "tag": "v0.1.11-1", "sha256": hashlib.sha256(APK).hexdigest()}})
ONE, TWO, THREE, FOUR = "0100000000010000", "0100000000020000", "0100000000030000", "0100000000040000"


class Phone:
    """A new phone's shell: its Peanuts Native (none, or a version), getprop, the screen in front, and the app's side of the control
    interface (test_control's FakeApp, for the release app)."""

    def __init__(self, root: Path, have: str = "", game: bool = False) -> None:
        self.have, self.front = have, f"{RELEASE}/dev.nxnative.android.MainActivity"
        self.app = FakeApp(root, package=RELEASE, game=game)
        self.status = self.app.status

    def __call__(self, serial: str, command: str) -> tuple[str, str, int]:
        words = shlex.split(command.split(" | ")[0])
        if words[:3] == ["pm", "list", "packages"]:
            return (f"package:{RELEASE}\n" if self.have else ""), "", 0
        if words[:2] == ["dumpsys", "package"]:
            return f"Packages:\n  Package [{words[2]}]\n    versionName={self.have}\n", "", 0
        if words[:2] == ["dumpsys", "activity"]:
            return f"    topResumedActivity=ActivityRecord{{428d399 u0 {self.front} t16343}}\n", "", 0
        if words == ["getprop", "ro.serialno"]:
            return f"{PIXEL}\n", "", 0
        if words == ["getprop"]:
            return f"[ro.serialno]: [{PIXEL}]\n[ro.product.model]: [Pixel_8]\n[ro.product.manufacturer]: [Google]\n", "", 0
        if words[0] == "monkey":
            return "Events injected: 1\n", "", 0
        return self.app(serial, command)

    def install(self, version: str = "0.1.11", answer: str = "Success\n"):
        def handle(serial: str, apk: bytes) -> str:
            if answer.startswith("Success"):
                self.have = version
            return answer
        return handle

    def picks_folder(self) -> None:
        """What the user does on the device: the app's first start sets the game folder."""
        self.app.knows = {"app": {"package": RELEASE, "version": self.have, "folders": {"game": {"path": ROMS}}}}


class Device(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.data = self.tmp / "data"
        env = mock.patch.dict(os.environ, {"PEANUTS_BUILDER_DATA": str(self.data)})
        env.start()
        self.addCleanup(env.stop)
        self.cached = self.data / "setup" / ENTRY["name"]

    def fake(self, phone: Phone) -> FakeAdb:
        fake = FakeAdb(self.tmp / "device", devices=PIXEL_LINE)
        fake.shell = files(fake, phone)
        return fake

    def cache_apk(self) -> None:
        self.cached.parent.mkdir(parents=True, exist_ok=True)
        self.cached.write_bytes(APK)


class AppStepTests(Device):
    """Step 2 and the card's Update Peanuts Native."""

    def test_no_app_gets_the_official_release(self):
        self.cache_apk()
        phone = Phone(self.tmp)
        with self.fake(phone) as fake:
            fake.install = phone.install()
            got = setup.app_step(PIXEL, ENTRY)
        self.assertEqual(got, {"done": "installed", "version": "0.1.11"})
        self.assertEqual(len(fake.installs), 1)
        serial, words, data = fake.installs[0]
        self.assertEqual((serial, data), (PIXEL, APK))
        self.assertEqual(words[:4], ["cmd", "package", "install", "-r"])

    def test_an_older_app_is_updated_in_place(self):
        self.cache_apk()
        phone = Phone(self.tmp, have="0.1.10")
        with self.fake(phone) as fake:
            fake.install = phone.install()
            got = setup.app_step(PIXEL, ENTRY)
        self.assertEqual(got["done"], "updated")
        self.assertEqual(phone.have, "0.1.11")
        self.assertIn("-r", fake.installs[0][1])  # in place: the app's data stays
        self.assertFalse([r for r in fake.requests if "uninstall" in r or "pm clear" in r])

    def test_an_app_up_to_date_gets_nothing(self):
        phone = Phone(self.tmp, have="0.1.11")
        with self.fake(phone) as fake:
            self.assertEqual(setup.app_step(PIXEL, ENTRY)["done"], "already")
        self.assertEqual(fake.installs, [])

    def test_an_app_signed_with_another_key_is_refused_and_never_uninstalled(self):
        self.cache_apk()
        phone = Phone(self.tmp, have="0.1.10")
        with self.fake(phone) as fake:
            fake.install = phone.install(answer="Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: Package dev.nxnative.android.peanuts signatures "
                                                "do not match previously installed version; ignoring!]\n")
            with self.assertRaises(setup.SetupError) as said:
                setup.app_step(PIXEL, ENTRY)
        self.assertEqual(str(said.exception), setup.OTHER_KEY)
        self.assertIn("never uninstalls", str(said.exception))
        self.assertEqual(phone.have, "0.1.10")
        self.assertEqual(len(fake.installs), 1)
        self.assertFalse([r for r in fake.requests if "uninstall" in r or "pm clear" in r or r.startswith("shell:rm")])

    def test_a_device_without_arm_says_so(self):
        self.cache_apk()
        phone = Phone(self.tmp)
        with self.fake(phone) as fake:
            fake.install = phone.install(answer="Failure [INSTALL_FAILED_NO_MATCHING_ABIS: Failed to extract native libraries, res=-113]\n")
            with self.assertRaisesRegex(setup.SetupError, "64-bit ARM"):
                setup.app_step(PIXEL, ENTRY)

    def test_no_update_while_a_game_runs_or_the_app_builds(self):
        self.cache_apk()
        phone = Phone(self.tmp, have="0.1.10", game=True)
        with self.fake(phone) as fake:
            with self.assertRaises(control.GameRunning):
                setup.app_step(PIXEL, ENTRY)
            phone.app.game = False
            phone.status.parent.mkdir(parents=True, exist_ok=True)
            phone.status.write_text(json.dumps({"build": {"running": True}}), encoding="utf-8")
            with self.assertRaises(saves.AppBuilding):
                setup.app_step(PIXEL, ENTRY)
            phone.status.write_text(json.dumps({"job": {"state": "running"}}), encoding="utf-8")
            with self.assertRaises(saves.AppBuilding):
                setup.app_step(PIXEL, ENTRY)
        self.assertEqual(fake.installs, [])

    def test_a_download_that_does_not_match_is_not_installed(self):
        class Answer(io.BytesIO):
            status, headers = 200, {"Content-Length": "11"}

        phone = Phone(self.tmp)
        with self.fake(phone) as fake, mock.patch.object(selfupdate.urllib.request, "urlopen", lambda *a, **k: Answer(b"not the apk")):
            fake.install = phone.install()
            with self.assertRaisesRegex(setup.SetupError, "did not match"):
                setup.app_step(PIXEL, ENTRY)
            self.cached.parent.mkdir(parents=True, exist_ok=True)
            self.cached.write_bytes(b"changed on the PC")  # a file in the cache that no longer matches is fetched again, and refused again
            with self.assertRaisesRegex(setup.SetupError, "did not match"):
                setup.app_step(PIXEL, ENTRY)
        self.assertEqual(fake.installs, [])
        self.assertEqual([p.name for p in self.cached.parent.iterdir() if p.name.endswith(".part")], [])

    def test_the_release_entry(self):
        self.assertEqual(ENTRY["url"], "https://github.com/igawa6/peanuts-native/releases/download/v0.1.11-1/PeanutsNative-0.1.11.apk")
        self.assertEqual(ENTRY["version"], "0.1.11")
        good = {"name": "PeanutsNative-0.1.11.apk", "tag": "v0.1.11-1", "sha256": "a" * 64}
        self.assertIsNotNone(setup.apk_entry({"peanuts_apk": good}))
        for bad in ({"name": "Other.apk"}, {"tag": "../x"}, {"sha256": "A" * 64}, {"sha256": "a" * 63}):
            self.assertIsNone(setup.apk_entry({"peanuts_apk": {**good, **bad}}))
        self.assertIsNone(setup.apk_entry({"builder": "1.2.0"}))


class FirstStartTests(Device):
    def test_waits_for_the_game_folder_and_sends_nothing_over_androids_screen(self):
        phone = Phone(self.tmp, have="0.1.11")
        phone.front = "com.android.settings/.Settings$AppManageExternalStorageActivity"  # the permission's screen
        with self.fake(phone) as fake:
            got = {}
            run = threading.Thread(target=lambda: got.update(folder=setup.first_start(PIXEL, RELEASE, every=0.05)))
            run.start()
            time.sleep(0.4)
            self.assertFalse([r for r in fake.requests if r.startswith("shell:am start")])
            phone.front = f"{RELEASE}/dev.nxnative.android.MainActivity"
            time.sleep(0.3)
            self.assertTrue(run.is_alive())  # the app answers, but no folder yet
            phone.picks_folder()
            run.join(10)
        self.assertEqual(got["folder"], ROMS)
        sent = [r for r in fake.requests if r.startswith("shell:am start")]
        self.assertIn("-e to settings -e section Library", sent[-1])
        self.assertTrue([r for r in fake.requests if r.startswith("shell:monkey -p dev.nxnative.android.peanuts")])


class TemplateTests(unittest.TestCase):
    def record(self, ident, app, size):
        return {"id": ident, "app": app, "name": f"Game {app[-5]}", "version": "1.0.0", "number": 0, "state": "ready", "inputsOk": True,
                "copySize": size, "took": None, "pack": "", "game": "", "inputs": ["x.nup"], "kind": "nup", "options": {}}

    def test_a_template_with_limited_space(self):
        thor = {"serial": "thor", "name": "Thor", "inventory": {"games": [{"title_id": t, "name": n} for t, n in
                                                                         ((FOUR, "Four"), (ONE, "One"), (TWO, "Two"), (THREE, "Three"))]}}
        played = {ONE: 300.0, TWO: 200.0, THREE: 100.0}  # Four has no backup: it comes last
        games = setup.template_games(thor, played)
        self.assertEqual([g["title_id"] for g in games], [ONE, TWO, THREE, FOUR])
        records = [self.record("r1", ONE, 5 * GB), self.record("r2", TWO, 6 * GB), self.record("r3", THREE, 4 * GB)]  # no files of Four
        pixel = {"serial": PIXEL, "name": "Pixel", "picture": "phone", "package": RELEASE, "free": 20 * GB, "whole": 64 * GB, "speed": None}
        p = setup.games_plan(pixel, games, records)
        lines = {line["title_id"]: line for line in p["lines"]}
        # 6.4 GB (10 % of 64 GB) stay free: One and Two fit, Three would leave less
        self.assertTrue(lines[ONE]["ticked"] and lines[TWO]["ticked"])
        self.assertFalse(lines[THREE]["ticked"])
        self.assertTrue(lines[THREE]["can"])
        self.assertEqual(lines[THREE]["why"], "Would leave less than 10 % free")
        self.assertFalse(lines[FOUR]["ticked"] or lines[FOUR]["can"])
        used = sum(line["size"] for line in p["lines"] if line["ticked"])
        self.assertGreaterEqual(20 * GB - used, 6.4 * GB)
        self.assertIn("Copy 2 games (11.0 GB)", tasks.summary(p))
        by_hand = setup.games_plan(pixel, setup.library_games(records), records, ticked=False)
        self.assertEqual([line["name"] for line in by_hand["lines"]], ["Game 1", "Game 2", "Game 3"])
        self.assertFalse(any(line["ticked"] for line in by_hand["lines"]))

    def test_templates_are_the_other_known_devices(self):
        records = {"thor": {"serial": "thor", "name": "Thor", "lastSeen": 2, "inventory": {"games": [{"title_id": ONE}]}},
                   "odin": {"serial": "odin", "name": "Odin", "lastSeen": 3, "inventory": {"games": [{"title_id": ONE}]}},
                   "empty": {"serial": "empty", "name": "Empty", "inventory": {"games": []}}, PIXEL: {"serial": PIXEL, "name": "Pixel"}}
        self.assertEqual(setup.templates(records, PIXEL), [{"key": "odin", "label": "Like my Odin"}, {"key": "thor", "label": "Like my Thor"}])

    def test_a_game_that_needs_the_firmwares_fonts_says_so(self):
        line = {"kind": "game", "ticked": True, "title_id": "01008CF01BAAC000", "name": "Echoes"}
        self.assertEqual(setup.fonts_notes([line, {**line, "title_id": ONE}]), ["Echoes needs the console's own fonts. The app asks for the firmware when you start it."])


class BringMySavesTests(Device):
    """Step 5 and its task: a save the device has is never replaced."""

    def setUp(self):
        super().setUp()
        self.phone = Phone(self.tmp, have="0.1.11")
        for tid, data in ((ONE, b"thor save one"), (TWO, b"thor save two")):
            sha = hashlib.sha256(data).hexdigest()
            saves.objects().mkdir(parents=True, exist_ok=True)
            (saves.objects() / sha).write_bytes(data)
            saves._write(saves.store() / tid / "thor" / "20261201-120000.json",
                         {"title_id": tid, "serial": "thor", "package": RELEASE, "made": 1764590000.0, "changed": 1764580000.0, "why": "",
                          "files": {f"{tid}/save.dat": {"sha256": sha, "size": len(data), "time": 1764580000}}})
        self.own = self.tmp / "device" / saves.saves_dir(RELEASE).lstrip("/") / ONE / "save.dat"
        self.own.parent.mkdir(parents=True)
        self.own.write_bytes(b"the pixel's own save")

    def lines(self):
        return [{"kind": "game", "ticked": True, "can": True, "title_id": t, "name": t, "serial": PIXEL, "device": "Pixel", "picture": "phone"}
                for t in (ONE, TWO, THREE)]

    def test_ticked_only_where_the_device_has_no_save(self):
        with self.fake(self.phone):
            got = {line["title_id"]: line for line in setup.saves_lines(PIXEL, RELEASE, self.lines())}
        self.assertEqual(set(got), {ONE, TWO})  # Three has no backup on the PC
        self.assertFalse(got[ONE]["ticked"] or got[ONE]["can"])
        self.assertTrue(got[TWO]["ticked"])
        self.assertEqual(got[TWO]["backup"], "thor/20261201-120000")

    def test_never_replaces_a_save(self):
        made = tasks.entries({"lines": [{**line, "package": RELEASE, "size": 0, "ticked": True, "can": True, "backup": "thor/20261201-120000", "kind": "saves"}
                                        for line in self.lines()[:2]]}, iter(f"e{i}" for i in range(9)).__next__)
        self.assertEqual([e["kind"] for e in made], ["saves", "saves"])
        with self.fake(self.phone) as fake:
            fake.shell = files(fake, self.phone)
            first = tasks.run(made[0], PIXEL)  # ONE: the device has its own save
            self.own.parent.with_name(TWO).mkdir(exist_ok=True)
            second = tasks.run(made[1], PIXEL)  # TWO: none yet
        self.assertEqual(first["state"], "skipped")
        self.assertEqual(self.own.read_bytes(), b"the pixel's own save")
        self.assertEqual(second["state"], "done")
        self.assertEqual((self.own.parent.with_name(TWO) / "save.dat").read_bytes(), b"thor save two")
        self.assertEqual(saves.records(ONE, PIXEL), [])  # nothing was replaced, so nothing was kept "before"
        self.assertEqual(tasks.doing(made[0]), "Bring my saves to the Pixel")


class SheetTests(Device):
    """The sheet in a window that is never shown: a setup that loses the device carries on when it comes back, steps and tasks alike."""

    def setUp(self):
        super().setUp()
        from PySide6.QtGui import QGuiApplication

        import builder_app

        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        for p in (mock.patch.object(core, "CONFIG_PATH", self.repo / "prefs.json"), mock.patch.object(setup, "fetch_entry", return_value=ENTRY),
                  mock.patch.object(setup, "EVERY", 0.05)):
            p.start()
            self.addCleanup(p.stop)
        self.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        self.backend = builder_app.Backend(self.repo)
        self.addCleanup(self.backend.close)
        self.su, self.hub, self.q = self.backend.setup, self.backend.hub, self.backend.upNext
        self.cache_apk()

    def wait(self, done, seconds=20):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done(), self.su.sheet)

    def plug(self, fake: FakeAdb, on: bool) -> None:
        fake.set_devices(PIXEL_LINE if on else "")
        if on:
            self.hub.live[PIXEL] = {"state": "device", "serial": PIXEL}
        else:
            self.hub.live.pop(PIXEL, None)
        self.hub._changed()

    def test_a_setup_carries_on_after_the_device_comes_back(self):
        phone = Phone(self.tmp)
        with self.fake(phone) as fake:
            fake.install = phone.install()
            self.hub.records[PIXEL] = {"serial": PIXEL, "name": "Pixel", "model": "Pixel 8", "maker": "Google", "apps": [], "app": "", "free": 20 * GB, "whole": 64 * GB}
            self.plug(fake, True)
            self.assertTrue(self.hub._card(self.hub.records[PIXEL])["setup"])
            self.su.open(PIXEL)
            self.wait(lambda: self.su.sheet["step"] == 3)
            self.assertEqual(self.su.sheet["steps"][1]["words"], "Peanuts Native 0.1.11 is installed")
            self.assertEqual(len(fake.installs), 1)

            self.plug(fake, False)  # the cable is pulled during the app's first start
            self.wait(lambda: self.su.sheet["step"] == 1 and not self.su.sheet["busy"])
            self.assertIn("carries on", self.su.sheet["steps"][0]["words"])
            self.plug(fake, True)
            self.wait(lambda: self.su.sheet["step"] == 3 and self.su.sheet["busy"])
            self.assertEqual(self.su.sheet["steps"][1]["words"], "Peanuts Native 0.1.11 is on it already")
            phone.picks_folder()
            self.wait(lambda: self.su.sheet["step"] == 4 and not self.su.sheet["busy"])
            self.assertEqual(self.su.sheet["steps"][2]["words"], "Game folder: Peanut Roms")
            self.assertEqual(len(fake.installs), 1)  # installed once
            self.wait(lambda: self.hub.records[PIXEL]["app"] == RELEASE)  # its card now has the app

            self.su.next()  # no games: no saves
            self.wait(lambda: self.su.sheet["step"] == 5 and not self.su.sheet["busy"])
            self.su.s["saves"] = [{"key": f"{PIXEL}/saves/{ONE}", "kind": "saves", "serial": PIXEL, "device": "Pixel", "picture": "phone",
                                   "package": RELEASE, "title_id": ONE, "name": "One", "backup": "thor/1", "size": 0, "ticked": True, "can": True}]
            ran = []
            self.q.work = lambda e, transport, progress, stop, folder: ran.append(e["kind"]) or {"state": "done", "note": "The save is on the device"}
            self.plug(fake, False)  # gone again before Start: the task waits for it
            self.su.next()
            self.assertEqual(self.su.sheet["step"], 6)
            ident = self.su.sheet["ids"][0]
            self.wait(lambda: self.q.entries.get(ident)["reason"] == "Waits for the Pixel")
            self.assertEqual(ran, [])
            self.plug(fake, True)
            self.q.came(PIXEL)
            self.wait(lambda: self.su.sheet["done"] != "")
            self.assertEqual(ran, ["saves"])
            self.assertEqual(self.su.sheet["done"], "The Pixel is ready")
            self.assertTrue(all(st["state"] == "done" for st in self.su.sheet["steps"]))


if __name__ == "__main__":
    unittest.main()
