# Developed by @davdxpx
import json
import shlex
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gui"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import adb
import control
from fake_adb import FakeAdb

SERIAL, TEST = "7f4b4626", "dev.nxnative.android.test.peanuts"


class FakeApp:
    """The app's side of the control interface: am start writes status.json the way the app does."""

    def __init__(self, root: Path, package: str = TEST, game: bool = False, has_control: bool = True, front: str = "") -> None:
        self.root, self.package, self.game, self.has_control = root, package, game, has_control
        self.front = front or f"{package}/dev.nxnative.android.MainActivity"
        self.status = root / control.app_dir(package).lstrip("/") / "ctl" / "status.json"
        self.knows: dict = {}  # what else the app writes into every status.json (folders, library)

    def __call__(self, serial: str, command: str) -> tuple[str, str, int]:
        words = shlex.split(command)
        if words[:3] == ["pm", "list", "packages"]:
            return "package:dev.nxnative.android.test.peanuts\npackage:dev.nxnative.android.peanuts\npackage:com.other\n", "", 0
        if words[0] == "dumpsys":
            return f"    topResumedActivity=ActivityRecord{{428d399 u0 {self.front} t16343}}\n", "", 0
        if words[0] == "pidof":
            return ("1635\n", "", 0) if self.game else ("", "", 1)
        if words[0] == "cat":
            p = self.root / words[1].lstrip("/")
            return (p.read_text(encoding="utf-8"), "", 0) if p.is_file() else ("", f"cat: {words[1]}: No such file or directory\n", 1)
        if words[:2] == ["am", "start"]:
            if not self.has_control:
                return "", f"Error type 3\nError: Activity class {{{words[3]}}} does not exist.\n", 0
            extras = dict(zip(words[5::3], words[6::3]))  # -e key value, from after -n <component>
            self.status.parent.mkdir(parents=True, exist_ok=True)
            self.status.write_text(json.dumps({"schema": 1, "app": {"package": self.package}, **self.knows,
                                               "last_result": {"id": extras["id"], "cmd": extras["cmd"], "ok": True, "pending": False,
                                                               "data": {k: v for k, v in extras.items() if k not in ("id", "cmd")}}}), encoding="utf-8")
            return "Starting: Intent { cmp=... }\n", "", 0
        return "", "unknown\n", 127


class ControlTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())

    def test_packages_release_first(self) -> None:
        with FakeAdb(self.tmp, shell=FakeApp(self.tmp)):
            self.assertEqual(control.packages(SERIAL), ["dev.nxnative.android.peanuts", "dev.nxnative.android.test.peanuts"])

    def test_no_status_before_the_first_command(self) -> None:
        with FakeAdb(self.tmp, shell=FakeApp(self.tmp)):
            self.assertIsNone(control.read_status(SERIAL, TEST))

    def test_a_command_and_its_answer(self) -> None:
        with FakeAdb(self.tmp, shell=FakeApp(self.tmp)) as fake:
            last = control.send(SERIAL, TEST, "nav", to="settings", section="Library", force=False)
            self.assertTrue(last["ok"])
            self.assertEqual(last["data"], {"to": "settings", "section": "Library", "force": "false"})
            self.assertEqual(control.read_status(SERIAL, TEST)["app"]["package"], TEST)
        sent = [r for r in fake.requests if r.startswith("shell:am start")]
        self.assertEqual(len(sent), 1)
        self.assertIn(f"{TEST}/dev.peanuts.ctl.Command", sent[0])

    def test_nothing_is_sent_while_a_game_runs(self) -> None:
        with FakeAdb(self.tmp, shell=FakeApp(self.tmp, game=True)) as fake:
            self.assertTrue(control.game_running(SERIAL, TEST))
            with self.assertRaises(control.GameRunning):
                control.send(SERIAL, TEST, "status")
        self.assertFalse([r for r in fake.requests if r.startswith("shell:am")])

    def test_nothing_is_sent_while_another_apps_game_is_in_front(self) -> None:
        front = "dev.nxnative.android.peanuts/dev.nxnative.android.GameActivity"
        with FakeAdb(self.tmp, shell=FakeApp(self.tmp, front=front)) as fake:
            self.assertFalse(control.game_running(SERIAL, TEST))
            self.assertTrue(control.game_in_front(SERIAL))
            with self.assertRaises(control.GameRunning):
                control.send(SERIAL, TEST, "scan")
        self.assertFalse([r for r in fake.requests if r.startswith("shell:am")])

    def test_an_app_without_the_interface(self) -> None:
        with FakeAdb(self.tmp, shell=FakeApp(self.tmp, has_control=False)):
            with self.assertRaises(control.NoControl):
                control.send(SERIAL, TEST, "status")

    def test_no_answer_in_time(self) -> None:
        app = FakeApp(self.tmp)
        with FakeAdb(self.tmp, shell=lambda s, c: ("Starting\n", "", 0) if c.startswith("am start") else app(s, c)):
            with self.assertRaisesRegex(adb.AdbError, "no answer"):
                control.send(SERIAL, TEST, "status", timeout=1.0)


    def test_an_answer_adb_may_not_read(self) -> None:
        app = FakeApp(self.tmp)
        closed = lambda s, c: ("", f"cat: {shlex.split(c)[1]}: Permission denied\n", 1) if c.startswith("cat ") else app(s, c)  # noqa: E731
        with FakeAdb(self.tmp, shell=closed):
            started = time.monotonic()
            with self.assertRaisesRegex(adb.AdbError, r"Permission denied.*chmod 2770 '/storage/emulated/0/Android/data/dev.nxnative.android.test.peanuts/files/ctl'"):
                control.send(SERIAL, TEST, "status", timeout=10.0)
            self.assertLess(time.monotonic() - started, 5)  # said at once, not after the wait

if __name__ == "__main__":
    unittest.main()
