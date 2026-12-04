# Developed by @davdxpx
import importlib.util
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
import peanuts_gui_win as core
from fake_adb import THOR, FakeAdb
from test_control import FakeApp

SERIAL, WIFI = "7f4b4626", "192.168.1.20:5555"
RELEASE, TEST = "dev.nxnative.android.peanuts", "dev.nxnative.android.test.peanuts"
THOR_WIFI = f"{WIFI}\tdevice product:kalama model:AYN_Thor device:kalama transport_id:2\n"


class Device:
    """A device's shell: who it is (getprop), its apps and their versions, its storage; the app's own side is test_control's FakeApp."""

    def __init__(self, root: Path, apps: dict[str, str] | None = None, game: bool = False, front: str = "") -> None:
        self.apps = {RELEASE: "0.1.11"} if apps is None else apps
        self.app = FakeApp(root, next(iter(self.apps), RELEASE), game=game, front=front)

    def __call__(self, transport: str, command: str) -> tuple[str, str, int]:
        words = shlex.split(command)
        if command == "getprop":
            return (f"[ro.serialno]: [{SERIAL}]\n[ro.product.model]: [AYN_Thor]\n[ro.product.manufacturer]: [AYN]\n"
                    "[ro.build.version.release]: [13]\n[ro.soc.model]: [SM8550]\n[ro.hardware.vulkan]: [adreno]\n", "", 0)
        if words[:3] == ["pm", "list", "packages"]:
            return "".join(f"package:{p}\n" for p in self.apps) + "package:com.other\n", "", 0
        if words[:2] == ["dumpsys", "package"]:
            return f"Packages:\n  Package [{words[2]}]\n    versionCode=110 minSdk=30\n    versionName={self.apps[words[2]]}\n", "", 0
        if words[0] == "df":
            return "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse 488378368 273678336 214700032 57% /storage/emulated\n", "", 0
        return self.app(transport, command)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "the devices need PySide6")
class DevicesTests(unittest.TestCase):
    """Devices through a stand-in adb server, in a temporary folder only, and the Devices tab and the panel without a QML error."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtGui import QGuiApplication

        import builder_app
        import devices

        cls.devices = devices
        cls.messages = []
        qInstallMessageHandler(lambda _kind, _ctx, text: cls.messages.append(text))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.repo = cls.root / "repo"
        (cls.repo / "peanuts").mkdir(parents=True)
        patches = [
            mock.patch.object(core, "CONFIG_PATH", cls.root / "prefs.json"),
            mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": "1", "PEANUTS_BUILDER_DATA": str(cls.root / "data")}),
            mock.patch.object(builder_app, "run_quiet", side_effect=AssertionError("no tool runs here")),
            mock.patch.object(devices.adb, "start_server", side_effect=AssertionError("no adb server is started here")),
        ]
        for p in patches:
            p.start()
            cls.addClassCleanup(p.stop)
        cls.app = QGuiApplication.instance() or builder_app.make_app(["test"])
        cls.backend = builder_app.Backend(cls.repo)
        cls.hub = cls.backend.hub
        cls.engine = builder_app.make_window(cls.backend)

    @classmethod
    def tearDownClass(cls):
        del cls.engine
        cls.backend.close()

    def setUp(self):
        self.case = Path(tempfile.mkdtemp(dir=self.root))
        self.hub.records, self.hub.live, self.hub.extra, self.hub.shown, self.hub.reads_inventory = {}, {}, {}, [], False
        self.devices.devices_file().unlink(missing_ok=True)
        self.backend.setPref("onConnect", self.devices.SHOW)
        self.ready = []
        self.hub.deviceReady.connect(self._ready)
        self.addCleanup(self.hub.deviceReady.disconnect, self._ready)

    def _ready(self, *args):
        self.ready.append(args)

    def wait(self, done, seconds=20):
        from PySide6.QtCore import QCoreApplication

        end = time.monotonic() + seconds
        while time.monotonic() < end and not done():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.assertTrue(done())

    def look(self, fake=None):
        """Look again, as the Build page's button does, until every connection is known."""
        self.backend.findDevices()
        self.wait(lambda: self.backend.devices["state"] != "looking" and not any(l.get("probing") for l in self.hub.live.values()))

    def card(self):
        cards = self.hub.cards
        self.assertEqual(len(cards), 1)
        return cards[0]

    def saved(self):
        return json.loads(self.devices.devices_file().read_text(encoding="utf-8"))["devices"]

    # -- connecting --

    def test_one_card_for_the_same_device_over_cable_and_wifi(self):
        with FakeAdb(self.case, devices=THOR + THOR_WIFI, shell=Device(self.case)) as fake:
            self.look()
            card = self.card()
            self.assertEqual((card["serial"], card["name"], card["seen"], card["state"], card["line"]), (SERIAL, "AYN Thor", "By cable", "ready", "Connected"))
            self.assertEqual((card["android"], card["gpu"], card["picture"], card["space"]), ("13", "SM8550 · adreno", "handheld", "204.8 GB free of 465.8 GB"))
            self.assertEqual([(d["serial"], d["name"]) for d in self.backend.devices["list"]], [(SERIAL, "AYN Thor"), (WIFI, "AYN Thor")])
            self.assertEqual(len(self.ready), 1)  # once for the device, not for each connection
            self.assertIn(self.ready[0], [(SERIAL, SERIAL, RELEASE), (SERIAL, WIFI, RELEASE)])
            fake.devices_text = THOR_WIFI
            self.look()
            self.assertEqual(self.card()["seen"], "Over Wi-Fi")
            fake.devices_text = ""
            self.look()
        card = self.card()
        self.assertEqual((card["connected"], card["state"], card["seen"]), (False, "away", "Last seen just now"))
        self.assertEqual(card["line"], "Turn on Wireless debugging on the device")
        records = self.saved()
        self.assertEqual([(r["serial"], r["name"], r["link"], r["app"], r["appVersion"]) for r in records], [(SERIAL, "AYN Thor", "wifi", RELEASE, "0.1.11")])
        self.assertTrue(self.devices.device_dir(SERIAL).is_dir())

    def test_a_device_that_has_not_allowed_this_pc(self):
        with FakeAdb(self.case, devices="R5CT30\tunauthorized transport_id:3\n", shell=Device(self.case)) as fake:
            self.look()
        card = self.card()
        self.assertEqual((card["name"], card["state"], card["line"], card["new"]), ("A new device", "unauthorized", "Allow USB debugging on the device", True))
        self.assertEqual(self.backend.devices["list"], [{"serial": "R5CT30", "name": "R5CT30", "ready": False}])
        self.assertFalse([r for r in fake.requests if r.startswith("shell:")])
        self.assertFalse(self.devices.devices_file().exists())  # a device that never allowed this PC gets no record
        self.assertFalse(self.hub.panel["open"])

    def test_a_running_server_is_used_and_the_bundled_one_starts_only_when_none_answers(self):
        hub = self.devices.Hub(self.backend)
        with FakeAdb(self.case, shell=Device(self.case)), mock.patch.object(self.devices.adb, "start_server") as start:
            hub.start()
            self.wait(lambda: any(l.get("serial") for l in hub.live.values()))
            hub.stop()
            hub._thread.join(5)
        start.assert_not_called()
        self.assertEqual([c["serial"] for c in hub.cards], [SERIAL])
        hub = self.devices.Hub(self.backend)
        started = threading.Event()
        with mock.patch.object(self.devices.adb, "start_server", side_effect=lambda exe: started.set() or False) as start, \
                mock.patch.object(self.devices, "bundled_adb", return_value=Path("tools/adb.exe")):
            hub.start()
            self.assertTrue(started.wait(10))
            hub.stop()
            hub._thread.join(5)
        start.assert_called_with(Path("tools/adb.exe"))
        self.wait(lambda: self.backend.devices["state"] == "gone")

    # -- the app on the device --

    def test_an_app_older_than_the_control_interface_and_no_app(self):
        with FakeAdb(self.case, shell=Device(self.case, apps={RELEASE: "0.1.9"})):
            self.look()
        self.assertEqual((self.card()["state"], self.card()["line"]), ("oldapp", "Update Peanuts Native on the device"))
        self.assertEqual(self.ready, [])
        self.hub.live = {}
        with FakeAdb(self.case, shell=Device(self.case, apps={})):
            self.look()
        self.assertEqual((self.card()["state"], self.card()["line"], self.card()["appWords"]), ("noapp", "Peanuts Native is not on this device", "No Peanuts Native"))

    def test_two_apps_on_one_device(self):
        with FakeAdb(self.case, shell=Device(self.case, apps={TEST: "0.1.11-test", RELEASE: "0.1.11"})):
            self.look()
            self.assertEqual(self.card()["app"], RELEASE)  # the release app unless another was picked
            self.assertEqual([a["label"] for a in self.card()["apps"]], ["Peanuts Native 0.1.11", "Peanuts Native (test) 0.1.11-test"])
            self.hub.chooseApp(SERIAL, TEST)
            self.assertEqual(self.card()["app"], TEST)
            self.assertEqual(self.ready[-1], (SERIAL, SERIAL, TEST))
            self.hub.live = {}
            self.look()  # plugged in again: the app picked stays
        self.assertEqual(self.card()["app"], TEST)
        self.assertEqual(self.saved()[0]["app"], TEST)

    def test_nothing_is_sent_while_a_game_runs(self):
        toasts = []
        self.backend.toast.connect(toasts.append)
        self.addCleanup(self.backend.toast.disconnect, toasts.append)
        with FakeAdb(self.case, shell=Device(self.case, game=True)) as fake:
            self.look()
            self.assertEqual(self.card()["state"], "game")
            self.assertEqual(self.hub.panel["rows"][0]["words"], "A game is running on the AYN Thor. The PC waits until you close it.")
            self.hub.openApp(SERIAL)
            self.wait(lambda: self.hub.busy == "")
        self.assertFalse([r for r in fake.requests if r.startswith("shell:am")])
        self.assertEqual(toasts[-1], "A game is running on the device. Close it first")

    def test_nothing_is_sent_while_another_apps_game_is_in_front(self):
        with FakeAdb(self.case, shell=Device(self.case, front=f"{TEST}/dev.nxnative.android.GameActivity")) as fake:
            self.look()
            self.assertEqual(self.card()["state"], "game")
            self.hub.openApp(SERIAL)
            self.wait(lambda: self.hub.busy == "")
        self.assertFalse([r for r in fake.requests if r.startswith("shell:am")])

    def test_open_peanuts_native_on_the_device(self):
        with FakeAdb(self.case, shell=Device(self.case)) as fake:
            self.look()
            self.hub.openApp(SERIAL)
            self.wait(lambda: self.hub.busy == "")
        sent = [r for r in fake.requests if r.startswith("shell:am start")]
        self.assertEqual(len(sent), 1)
        self.assertIn(f"{RELEASE}/dev.peanuts.ctl.Command -e cmd nav -e to home", sent[0])

    # -- the panel --

    def test_the_panel_says_what_the_device_needs(self):
        d = self.devices
        self.assertEqual([d.update_line(n) for n in (0, 1, 3)], ["", "1 game needs an update", "3 games need an update"])
        with FakeAdb(self.case, shell=Device(self.case)):
            self.look()
        self.assertEqual(self.hub.panel["rows"][0]["words"], "The AYN Thor is here")
        self.assertEqual(self.hub.panel["rows"][0]["detail"], "Connected, Peanuts Native 0.1.11")
        self.hub.reads_inventory = True  # the inventory has connected to deviceReady
        self.hub.panelChanged.emit()
        self.assertEqual(self.hub.panel["rows"][0]["words"], "Looking at the AYN Thor…")
        for count, words, lines in ((0, "The AYN Thor is up to date", []), (1, "The AYN Thor is here", ["1 game needs an update"]),
                                    (3, "The AYN Thor is here", ["3 games need an update"])):
            self.hub.setFindings(SERIAL, {"lines": [d.update_line(count)] if count else [], "games": []})
            row = self.hub.panel["rows"][0]
            self.assertEqual((row["words"], row["lines"]), (words, lines))
            self.assertEqual(self.hub.panel["quiet"], count == 0)  # nothing to do: it closes by itself
            self.assertEqual(self.card()["line"], lines[0] if lines else "Up to date")
        self.assertEqual(self.saved()[0]["inventory"]["lines"], ["3 games need an update"])
        self.hub.closePanel()
        self.assertFalse(self.hub.panel["open"])

    def test_do_nothing_when_a_device_connects(self):
        arrived = []
        self.hub.arrived.connect(lambda: arrived.append(1))
        self.backend.setPref("onConnect", self.devices.NOTHING)
        with FakeAdb(self.case, shell=Device(self.case)):
            self.look()
        self.assertFalse(self.hub.panel["open"])
        self.assertEqual(arrived, [])
        self.assertEqual(self.card()["state"], "ready")

    # -- records --

    def test_rename_and_forget(self):
        with FakeAdb(self.case, shell=Device(self.case)) as fake:
            self.look()
            self.hub.rename(SERIAL, "  Living room Thor ")
            self.assertEqual(self.card()["name"], "Living room Thor")
            self.assertEqual(self.backend.devices["list"][0]["name"], "Living room Thor")
            self.hub.forget(SERIAL)  # not while it is plugged in
            self.assertEqual(len(self.hub.cards), 1)
            fake.devices_text = ""
            self.look()
        self.assertEqual(self.devices.Hub(self.backend).records[SERIAL]["name"], "Living room Thor")  # kept while it is away
        self.hub.forget(SERIAL)
        self.assertEqual(self.hub.cards, [])
        self.assertEqual(self.saved(), [])
        self.assertFalse(self.devices.device_dir(SERIAL).exists())
        self.assertEqual([r for r in fake.requests if "rm " in r], [])  # nothing on the device changes

    def test_a_broken_record_file_is_set_aside(self):
        path = self.devices.devices_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.devices.load(path), [])
        self.assertTrue(path.with_name("devices.json.broken").is_file())
        path.with_name("devices.json.broken").unlink()

    def test_pairing_asks_the_server(self):
        with FakeAdb(self.case) as fake:
            self.hub.pair("12", "192.168.1.20:37123")  # not six digits: nothing is asked
            self.hub.pair("123456", "192.168.1.20:37123")
            self.wait(lambda: self.hub.busy == "")
        self.assertEqual([r for r in fake.requests if r.startswith("host:pair")], ["host:pair:123456:192.168.1.20:37123"])

    # -- the window --

    def test_the_tab_and_the_panel_draw_without_an_error(self):
        from PySide6.QtCore import QObject

        window = self.engine.rootObjects()[0]
        window.setProperty("page", "devices")
        page = window.findChild(QObject, "devices")
        for theme in ("Light", "Dark"):
            self.backend.setPref("theme", theme)
            self.hub.records, self.hub.live = {}, {}
            self.hub.cardsChanged.emit()
            window.grabWindow()  # no devices yet
            with FakeAdb(self.case, shell=Device(self.case, apps={RELEASE: "0.1.11", TEST: "0.1.11"})):
                self.look()
            self.hub.records["R5CT30"] = {"serial": "R5CT30", "name": "Pixel 8", "model": "Pixel 8", "lastSeen": time.time() - 3 * 86400, "link": "cable"}
            self.hub.cardsChanged.emit()
            for width in (1400, 900):
                window.setProperty("width", width)
                window.grabWindow()
                page.setProperty("picked", SERIAL)
                window.grabWindow()
                page.setProperty("picked", "")
            self.hub.closePanel()
        window.setProperty("page", "settings")
        window.grabWindow()
        window.setProperty("page", "build")
        self.assertEqual([m for m in self.messages if ".qml" in m], [])


if __name__ == "__main__":
    unittest.main()
