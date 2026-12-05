# Developed by @davdxpx
"""Devices: every phone or handheld that plays Peanuts Native, known by its ro.serialno while it is plugged in and while it
is away (docs/plan/devices.md). It reaches devices only through adb.py and control.py.

backend.hub is the Hub below. The inventory (docs/plan/inventory.md) hooks in through Hub.deviceReady and Hub.setFindings.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import adb
import control
import peanuts_gui_win as core

FIRST_CONTROL = (0, 1, 10)  # the first Peanuts Native with the control interface
SHOW, BRING, NOTHING = "Show what it needs", "Bring it up to date without asking", "Do nothing"  # Settings › Devices › When a device connects


# ---- Records, without a window ----


def devices_file() -> Path:
    return core.data_dir() / "devices.json"


def device_dir(serial: str) -> Path:
    """devices/<serial>/: copy records and fetched logs of one device (transfers, problem report)."""
    return core.data_dir() / "devices" / re.sub(r"[^\w.-]", "_", serial)


def load(path: Path) -> list[dict]:
    """The records. A file that cannot be read is set aside as <name>.broken and the list starts empty."""
    if not path.is_file():
        return []
    try:
        found = json.loads(path.read_text(encoding="utf-8"))["devices"]
        if not isinstance(found, list) or not all(isinstance(d, dict) and d.get("serial") for d in found):
            raise ValueError("not a list of devices")
        return found
    except (OSError, ValueError, KeyError, TypeError):
        try:
            os.replace(path, path.with_name(path.name + ".broken"))
        except OSError:
            pass
        return []


def save(path: Path, records: list[dict]) -> None:
    """Written whole beside it, then put in its place, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"devices": records}, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ---- What a device says ----


def over_wifi(transport: str) -> bool:
    """192.168.1.5:5555 or adb-<id>._adb-tls-connect._tcp: a connection over the network, not the cable."""
    return ":" in transport or "._adb-tls" in transport


def props(text: str) -> dict[str, str]:
    """getprop's lines, [ro.serialno]: [7f4b4626]."""
    return dict(re.findall(r"^\[([^\]]+)\]: \[(.*)\]\s*$", text, re.M))


def version_of(name: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", name)[:3])


def app_version(transport: str, package: str) -> str:
    out = adb.shell(transport, f"dumpsys package {shlex.quote(package)}").out
    m = re.search(r"versionName=(\S+)", out)
    return m.group(1) if m else ""


def free_space(transport: str) -> tuple[int, int]:
    """(free, whole) bytes of internal storage, from df's 1K blocks; (0, 0) when df says nothing useful."""
    lines = adb.shell(transport, "df -k /storage/emulated/0").out.strip().splitlines()
    f = lines[-1].split() if len(lines) > 1 else []
    try:
        return int(f[3]) * 1024, int(f[1]) * 1024
    except (IndexError, ValueError):
        return 0, 0


def choose_app(apps: list[dict], wanted: str = "") -> str:
    """The app the card looks after: the one picked before, else the only one, else the release app, else the first."""
    names = [a["package"] for a in apps]
    if wanted in names:
        return wanted
    if len(names) == 1:
        return names[0]
    return control.RELEASE if control.RELEASE in names else (names[0] if names else "")


def probe(transport: str, wanted: str = "") -> dict:
    """On a thread: who the device is, its Peanuts Native apps and whether a game runs. Sends no command to the app."""
    p = props(adb.shell(transport, "getprop").out)
    apps = [{"package": pkg, "version": app_version(transport, pkg)} for pkg in control.packages(transport)]
    app = choose_app(apps, wanted)
    free, whole = free_space(transport)
    return {
        "serial": p.get("ro.serialno") or transport, "model": (p.get("ro.product.model") or transport).replace("_", " "),
        "maker": p.get("ro.product.manufacturer", ""), "android": p.get("ro.build.version.release", ""),
        "gpu": " · ".join(v for v in (p.get("ro.soc.model", ""), p.get("ro.hardware.vulkan", "")) if v),
        "apps": apps, "app": app, "free": free, "whole": whole,
        "game": (bool(app) and control.game_running(transport, app)) or control.game_in_front(transport),  # any Peanuts Native game in front waits too
    }


# ---- Words ----


def app_state(record: dict) -> str:
    """noapp, oldapp (older than 0.1.10, no control interface) or ready."""
    app = next((a for a in record.get("apps", []) if a["package"] == record.get("app")), None)
    if not app:
        return "noapp"
    return "ready" if version_of(app["version"]) >= FIRST_CONTROL else "oldapp"


def ago(seconds: float) -> str:
    minutes, hours, days = int(seconds // 60), int(seconds // 3600), int(seconds // 86400)
    if minutes < 1:
        return "just now"
    if hours < 1:
        return "1 minute ago" if minutes == 1 else f"{minutes} minutes ago"
    if days < 1:
        return "1 hour ago" if hours == 1 else f"{hours} hours ago"
    return "yesterday" if days == 1 else f"{days} days ago"


def as_of(read: str) -> str:
    """"As of 3 days ago" for an inventory read at read (%Y-%m-%dT%H:%M:%S); "" when unknown."""
    try:
        return "As of " + ago(time.time() - time.mktime(time.strptime(read, "%Y-%m-%dT%H:%M:%S")))
    except (TypeError, ValueError, OverflowError):
        return ""


def size_words(n: int) -> str:
    return f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f} MB"


def update_line(count: int) -> str:
    """The inventory's line for games with an update waiting; "" for none."""
    return "" if count <= 0 else "1 game needs an update" if count == 1 else f"{count} games need an update"


def headline(name: str, state: str, lines: list[str] | None) -> str:
    """The panel's words for one device. lines: what the inventory found, None while it was not read."""
    if state == "game":
        return f"A game is running on the {name}. The PC waits until you close it."
    if state == "looking":
        return f"Looking at the {name}…"
    if lines == []:
        return f"The {name} is up to date"
    return f"The {name} is here"


STATE_LINES = {
    "game": "A game is running. The PC waits until you close it.",
    "unauthorized": "Allow USB debugging on the device",
    "offline": "Unplug it and plug it in again",
    "looking": "Looking at it…",
    "noapp": "Peanuts Native is not on this device",
    "oldapp": "Update Peanuts Native on the device",
    "broken": "It does not answer. Unplug it and plug it in again",
}


# ---- The window's side ----


class Hub(QObject):
    """The devices the adb server sees, joined with the ones the PC remembers. Only the window's thread changes it."""

    cardsChanged = Signal()
    panelChanged = Signal()
    busyChanged = Signal()
    arrived = Signal()  # a device came: the window lights its taskbar button when it is not in front
    # The inventory's hook: a device is allowed and its app found (serial, adb's name for the connection, package).
    # The inventory reads it on a thread and answers with setFindings(serial, {"lines": [...], "games": [...]}).
    deviceReady = Signal(str, str, str)
    found = Signal(str)  # setFindings was called for this device
    # (serial, adb's name for the connection, package): the device was read and no game runs on it, after it came, after Look again,
    # and when a game on it was closed. Work that must not run during a game (save backups, log fetches) starts from here.
    settled = Signal(str, str, str)
    paired = Signal(bool)

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.b = backend
        self.records: dict[str, dict] = {d["serial"]: d for d in load(devices_file())}
        self.live: dict[str, dict] = {}  # adb's name for each connection -> {"state", "serial" once known}
        self.extra: dict[str, dict] = {}  # serial -> {"game", "findings", "error"}: what is not kept on disk
        self.shown: list[str] = []  # the panel's devices, in the order they came
        self.reads_inventory = False  # the inventory sets it when it connects to deviceReady
        self._busy = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- tracking --

    def start(self) -> None:
        """Follows the adb server on a thread from now until stop(). Starts the bundled server only when none answers."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._follow, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _follow(self) -> None:
        while not self._stop.is_set():
            try:
                if not adb.running():
                    adb.start_server(bundled_adb(self.b.repo_dir))
                adb.track(lambda found: self.b._call.emit(lambda f=found: self.seen(f)), self._stop.is_set)
            except (adb.AdbError, OSError, ValueError):  # the server went away, or its socket broke
                self.b._call.emit(lambda: self.seen([], gone=True))
            self._stop.wait(2)  # look again soon

    def seen(self, found: list[dict], gone: bool = False) -> None:
        """The whole list of connections, after every change."""
        before = self.live
        self.live = {d["serial"]: {**before.get(d["serial"], {}), "state": d.get("state", "device" if d["ready"] else "offline")} for d in found}
        for transport, l in self.live.items():
            if l["state"] != "device":
                l.pop("serial", None)
            elif "serial" not in l and not l.get("probing"):
                self._probe(transport)
        for transport, l in before.items():
            if transport not in self.live and l.get("serial") in self.records:
                self.records[l["serial"]]["lastSeen"] = time.time()
                self._save()
        for serial, record in self.records.items():  # how it is connected now; while it is away, how it was last
            if self._transport(serial):
                record["link"] = "wifi" if over_wifi(self._transport(serial)) else "cable"
        self.shown = [s for s in self.shown if self._transport(s)]
        self.b._set("devices", {"state": "gone" if gone else "done", "list": self._phones()})
        if self.b.options.get("serial") and self.b.options["serial"] not in self.live:
            self.b.setOption("serial", "")
        self._changed()

    def _probe(self, transport: str) -> None:
        self.live[transport]["probing"] = True
        wanted = next((r.get("app", "") for r in self.records.values() if r["serial"] == transport), "")

        def then(got) -> None:
            l = self.live.get(transport)
            if l is None:
                return  # it went away meanwhile
            l.pop("probing", None)
            if isinstance(got, Exception):
                l["state"] = "broken"
                self._changed()
                return
            serial, now = got["serial"], time.time()
            record = self.records.get(serial) or {"serial": serial, "name": got["model"], "firstSeen": now}
            app = choose_app(got["apps"], record.get("app", wanted))
            record.update({k: got[k] for k in ("model", "maker", "android", "gpu", "apps", "free", "whole")})
            record.update({"app": app, "appVersion": next((a["version"] for a in got["apps"] if a["package"] == app), ""),
                           "lastSeen": now})
            record.setdefault("inventory", None)
            self.records[serial] = record
            came = not self._transport(serial)  # its first connection: a second one (cable and Wi-Fi) is the same device
            l["serial"] = serial
            record["link"] = "wifi" if over_wifi(self._transport(serial)) else "cable"
            self.extra[serial] = {**self.extra.get(serial, {}), "game": got["game"]}
            self._save()
            device_dir(serial).mkdir(parents=True, exist_ok=True)
            if came and self.b.prefs.get("onConnect", SHOW) != NOTHING and serial not in self.shown:
                self.shown.append(serial)
                self.arrived.emit()
            self.b._set("devices", {**self.b.devices, "list": self._phones()})
            self._changed()
            if came and app_state(record) == "ready":
                self.deviceReady.emit(serial, transport, app)

        self.b._work(lambda: probe(transport, wanted), then)

    def _transport(self, serial: str) -> str:
        """The connection to talk to the device over: the cable before Wi-Fi."""
        ours = sorted((t for t, l in self.live.items() if l.get("serial") == serial), key=over_wifi)
        return ours[0] if ours else ""

    def _phones(self) -> list[dict]:
        """The 1.0 phone picker's list: adb's name for each connection, the device's name, ready."""
        names = {t: self.records[l["serial"]]["name"] for t, l in self.live.items() if l.get("serial") in self.records}
        return [{"serial": t, "name": names.get(t, t), "ready": l["state"] == "device"} for t, l in self.live.items()]

    # -- what QML reads --

    def _changed(self) -> None:
        self.cardsChanged.emit()
        self.panelChanged.emit()

    def _card(self, record: dict) -> dict:
        serial = record["serial"]
        transport, extra = self._transport(serial), self.extra.get(serial, {})
        raw = self.live.get(serial, {}).get("state", "")  # a cable connection is named by the serial: its state before it is allowed
        findings = extra.get("findings") or (None if transport else record.get("inventory"))  # away: what was found last time
        if extra.get("game") and transport:
            state = "game"
        elif transport:
            state = app_state(record)
        elif raw in ("unauthorized", "offline", "broken"):
            state = raw
        elif self.live.get(serial, {}).get("probing"):
            state = "looking"
        else:
            state = "away"
        if state == "away":
            line = "Turn on Wireless debugging on the device" if record.get("link") == "wifi" else "Plug it in to see what it needs"
            seen = "Last seen " + ago(time.time() - record.get("lastSeen", time.time()))
        else:
            line = STATE_LINES.get(state) or (findings["lines"][0] if findings and findings.get("lines") else "Up to date" if findings else "Connected")
            seen = "Over Wi-Fi" if over_wifi(transport) else "By cable"
        app = next((a for a in record.get("apps", []) if a["package"] == record.get("app")), {})
        whole, free = record.get("whole") or 0, record.get("free") or 0
        older = app.get("package") == control.RELEASE and () < version_of(app.get("version", "")) < version_of(self.b.version)
        return {
            **{k: record.get(k, "") for k in ("serial", "name", "model", "maker", "android", "gpu", "app")},
            "picture": picture(record.get("maker", "") + " " + record.get("model", "")),
            "apps": [{"key": a["package"], "label": app_label(a)} for a in record.get("apps", [])],
            "appWords": app_label(app) if app else "No Peanuts Native",
            "state": state, "line": line, "seen": seen, "connected": bool(transport),
            "used": (whole - free) / whole if whole else 0, "space": f"{size_words(free)} free of {size_words(whole)}" if whole else "",
            "games": (findings or {}).get("games", []), "leftovers": (findings or {}).get("leftovers", []),
            "cleanSize": (findings or {}).get("cleanSize", ""), "stale": (findings or {}).get("stale", ""),
            "asOf": as_of(findings.get("read", "")) if findings and not transport else "",
            # setup.md: Set up for a device with no Peanuts Native or no games in it; Update for a release app older than the builder's
            "setup": bool(transport) and (state == "noapp" or (state == "ready" and findings is not None and not findings.get("games") and not findings.get("stale"))),
            "update": older,
        }

    def _cards(self) -> list[dict]:
        records = list(self.records.values())
        records.sort(key=lambda r: (not self._transport(r["serial"]), -(r.get("lastSeen") or 0)))
        cards = [self._card(r) for r in records]
        # connections not known yet: not allowed, offline, or being looked at for the first time
        for transport, l in self.live.items():
            if transport not in self.records and not l.get("serial"):
                state = "looking" if l.get("probing") else l["state"]
                cards.append({"serial": transport, "name": "A new device", "state": state, "line": STATE_LINES.get(state, ""),
                              "seen": "Over Wi-Fi" if over_wifi(transport) else "By cable", "connected": False, "new": True, "picture": "phone",
                              "apps": [], "appWords": "", "used": 0, "space": "", "games": []})
        return cards

    cards = Property("QVariantList", _cards, notify=cardsChanged)

    def _panel(self) -> dict:
        rows = []
        for serial in self.shown:
            card = self._card(self.records[serial])
            findings = self.extra.get(serial, {}).get("findings")
            state = "game" if card["state"] == "game" else "looking" if self.reads_inventory and findings is None else card["state"]
            lines = findings.get("lines", []) if findings else None
            rows.append({"serial": serial, "name": card["name"], "words": headline(card["name"], state, lines),
                         "lines": lines or [], "state": state, "detail": "" if self.reads_inventory else "Connected" + (f", {card['appWords']}" if card["app"] else "")})
        return {"open": bool(rows), "rows": rows, "quiet": bool(rows) and all(r["state"] == "ready" and r["words"].endswith("up to date") for r in rows)}

    panel = Property("QVariantMap", _panel, notify=panelChanged)
    busy = Property(str, lambda self: self._busy, notify=busyChanged)

    # -- the inventory's way in --

    @Slot(str, "QVariantMap")
    def setFindings(self, serial: str, findings: dict) -> None:
        """What the inventory found on the device: {"lines": the panel's and card's lines, "games": the device's games}."""
        if serial not in self.records:
            return
        self.extra.setdefault(serial, {})["findings"] = findings
        self.records[serial]["inventory"] = {**findings, "read": time.strftime("%Y-%m-%dT%H:%M:%S")}
        self._save()
        self._changed()
        self.found.emit(serial)

    # -- actions --

    @Slot()
    def closePanel(self) -> None:
        self.shown = []
        self.panelChanged.emit()

    @Slot(str, str)
    def rename(self, serial: str, name: str) -> None:
        name = name.strip()
        if serial in self.records and name:
            self.records[serial]["name"] = name
            self._save()
            self.b._set("devices", {**self.b.devices, "list": self._phones()})
            self._changed()

    @Slot(str)
    def forget(self, serial: str) -> None:
        """The PC's record and its folder go. Nothing on the device changes."""
        if serial not in self.records or self._transport(serial):
            return
        del self.records[serial]
        self.extra.pop(serial, None)
        self._save()
        shutil.rmtree(device_dir(serial), ignore_errors=True)
        self._changed()

    @Slot(str, str)
    def chooseApp(self, serial: str, package: str) -> None:
        record = self.records.get(serial)
        if not record or package not in [a["package"] for a in record.get("apps", [])]:
            return
        record["app"] = package
        record["appVersion"] = next(a["version"] for a in record["apps"] if a["package"] == package)
        self.extra.get(serial, {}).pop("findings", None)  # what was found was for the other app
        self._save()
        self._changed()
        transport = self._transport(serial)
        if transport and app_state(record) == "ready":
            self.deviceReady.emit(serial, transport, package)

    @Slot(str)
    def openApp(self, serial: str) -> None:
        """Peanuts Native's home on the device, through its control interface. control.send refuses while a game runs."""
        transport, record = self._transport(serial), self.records.get(serial)
        if not transport or not record or self._busy:
            return
        self._set_busy("open")

        def then(got) -> None:
            self._set_busy("")
            if isinstance(got, control.GameRunning):
                self.extra.setdefault(serial, {})["game"] = True
                self._changed()
                self.b.toast.emit("A game is running on the device. Close it first")
            elif isinstance(got, Exception):
                self.b.toast.emit("Peanuts Native did not open. Look at the device")
            elif not got.get("ok"):
                self.b.toast.emit(got.get("message") or "Peanuts Native did not open")

        self.b._work(lambda: control.send(transport, record["app"], "nav", to="home"), then)

    @Slot(str, str)
    def pair(self, code: str, address: str) -> None:
        """Android's Pair device with pairing code: the server's own pairing (adb pair), host:pair:<code>:<ip:port>."""
        code, address = code.strip(), address.strip()
        if self._busy or not re.fullmatch(r"\d{6}", code) or not re.fullmatch(r"[\w.\-\[\]:%]+:\d{1,5}", address):
            self.b.toast.emit("Type the six digits and the IP address and port the device shows")
            return
        self._set_busy("pair")

        def then(got) -> None:
            self._set_busy("")
            ok = isinstance(got, str) and got.startswith("Successfully paired")
            self.b.toast.emit("Paired. It connects by itself while Wireless debugging is on" if ok else "Not paired. Check the code and try again")
            if not ok:
                self.b.log.add(f"[ERROR] Pairing: {got}")
            self.paired.emit(ok)

        self.b._work(lambda: adb.host(f"host:pair:{code}:{address}", timeout=40), then)

    def _set_busy(self, word: str) -> None:
        self._busy = word
        self.busyChanged.emit()

    def _save(self) -> None:
        try:
            save(devices_file(), list(self.records.values()))
        except OSError:
            pass  # the record waits for the next change; the window goes on


def picture(model: str) -> str:
    """The drawing for the card: a handheld for the game handhelds the builder knows, otherwise a plain phone."""
    return "handheld" if re.search(r"\b(AYN|Thor|Odin|Retroid|AYANEO|Anbernic)\b", model, re.I) else "phone"


def app_label(app: dict) -> str:
    kind = "" if app["package"] == control.RELEASE else f" ({app['package'].rsplit('.', 2)[-2]})"
    return f"Peanuts Native{kind} {app['version']}".strip()


def bundled_adb(repo_dir: Path) -> Path | None:
    """The adb that comes with the builder (tools/ beside it); only its server is ever started, and only when none answers."""
    found = shutil.which("adb", path=core.tool_env(repo_dir).get("PATH"))
    return Path(found) if found else None
