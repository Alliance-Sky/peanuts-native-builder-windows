# Developed by @davdxpx
"""Set up a device in one go (docs/plan/setup.md): the official Peanuts Native, its first start, the games that fit and the saves, in one
sheet; and the device card's Update Peanuts Native, which is the app step alone. Through gui/adb.py and gui/control.py only.

Without Qt, on a thread:
    apk_entry(release) -> dict | None       release.json's peanuts_apk ({name, tag, sha256}), checked, with its version and download address
    fetch_entry(builder) -> dict            that entry from the builder's own release.json on GitHub
    get_apk(entry) -> Path                  the APK, downloaded once into core.data_dir()/setup/ and checked against its SHA-256
    app_step(transport, entry) -> dict      step 2: installs the app, updates it in place, or finds it up to date; never uninstalls
    first_start(transport, package) -> str  step 3: opens the app and waits for its first start on the device to set the game folder
    template_games(record, played)          a template's games, the one played last first
    games_plan(device, games, records)      step 4: the plan sheet's lines for the new device, ticked until 10 % of its space is left
    saves_lines(transport, package, lines)  step 5: Bring my saves for every chosen game with a backup, ticked where the device has no save
The work of steps 4 and 5 runs as tasks (tasks.py, kinds copy and saves), so it waits for a device that was unplugged.
"""
from __future__ import annotations

import json
import re
import shlex
import time
import urllib.error
import urllib.request
from pathlib import Path

import adb
import control
import devices
import peanuts_gui_win as core
import saves
import selfupdate
import tasks

NEED_FONTS = ("01008CF01BAAC000", "01006B601380E000")  # FontGate upstream: these stop at startup without the firmware's own fonts
KEEP = 0.10  # a template leaves this share of the new device's space free
EVERY = 3.0  # seconds between two looks at the app's first start
RE_APK = re.compile(r"^PeanutsNative-(\d+\.\d+\.\d+)\.apk$")
RE_TAG = re.compile(r"^v[0-9A-Za-z.-]{1,40}$")

NO_APK = "This builder's release names no Peanuts Native app to install. Install it on the device yourself, then plug it in again."
OTHER_KEY = ("The Peanuts Native on the device was signed with another key, so it cannot be updated in place. Nothing was changed. "
             "The PC never uninstalls it: that would delete its saves and packs.")
PICKS = ("Allow access to all files", "Game folder: Peanut Roms")  # what the app's first start asks, in its order


class SetupError(adb.AdbError):
    """A step that did not happen; the text is for the screen."""


# ---- Step 2: the app ----


def apk_entry(release: dict) -> dict | None:
    """release.json's peanuts_apk, every field checked, with "version" and "url" (always the upstream release); None when anything fails."""
    e = release.get("peanuts_apk") if isinstance(release, dict) else None
    if not isinstance(e, dict):
        return None
    name, tag, sha = e.get("name"), e.get("tag"), e.get("sha256")
    m = RE_APK.match(name) if isinstance(name, str) else None
    if not (m and isinstance(tag, str) and RE_TAG.match(tag) and isinstance(sha, str) and selfupdate.RE_SHA.match(sha)):
        return None
    return {"name": name, "tag": tag, "sha256": sha, "version": m[1], "url": f"https://github.com/{core.UPSTREAM_REPO}/releases/download/{tag}/{name}"}


def fetch_entry(builder: str) -> dict:
    """The peanuts_apk of this builder's own release.json; a copy run from source, whose version has no release, reads the latest one."""
    urls = [selfupdate.DOWNLOAD.format(version=builder, name="release.json")] if selfupdate.version_key(builder) else []
    for url in urls + [selfupdate.LATEST]:
        try:
            with urllib.request.urlopen(url, timeout=selfupdate.TIMEOUT) as r:
                raw = r.read(65536)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            raise SetupError(selfupdate.UNREADABLE) from exc
        except OSError as exc:
            raise SetupError(selfupdate.OFFLINE) from exc
        try:
            entry = apk_entry(json.loads(raw.decode("utf-8")))
        except (UnicodeDecodeError, ValueError):
            entry = None
        if not entry:
            raise SetupError(NO_APK)
        return entry
    raise SetupError(NO_APK)


def get_apk(entry: dict, folder: Path | None = None, progress=lambda done, total: None) -> Path:
    """The APK in core.data_dir()/setup/, downloaded once. A download that does not match its SHA-256 is thrown away."""
    dest = (folder or core.data_dir() / "setup") / entry["name"]
    if dest.is_file() and selfupdate.sha256(dest) == entry["sha256"]:
        return dest
    try:
        return selfupdate.download(entry["url"], dest, entry["sha256"], progress)
    except selfupdate.UpdateError as exc:
        raise SetupError(str(exc)) from exc


def refusal(answer: str) -> str:
    """The package manager's Failure [...] in words."""
    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in answer:
        return OTHER_KEY
    if "NO_MATCHING_ABIS" in answer:
        return "Peanuts Native does not run on this device: it is made for 64-bit ARM processors, and this one is not. Nothing was installed."
    if "USER_RESTRICTED" in answer:
        return "The device did not allow the install. On Xiaomi devices, turn on Developer options › Install via USB, then try again."
    if "INSUFFICIENT_STORAGE" in answer:
        return "The device has no room for the app. Free some space on it, then try again."
    if "VERSION_DOWNGRADE" in answer:
        return "The device has a newer Peanuts Native. Nothing was changed."
    return f"Peanuts Native was not installed. The device said: {answer}"


def wait_free(transport: str, package: str) -> None:
    """Raises control.GameRunning while a game runs and saves.AppBuilding while the app builds (build.running, a running job)."""
    if tasks.game_busy(transport, package):
        raise control.GameRunning("A game is running on the device. The PC waits until it is closed.")
    if saves.app_builds(control.read_status(transport, package) or {}):
        raise saves.AppBuilding("The app is building a game on the device. The PC waits until it is done.")


def app_step(transport: str, entry: dict, apk=get_apk, say=lambda words: None) -> dict:
    """Step 2. Returns {"done": "installed", "updated" or "already", "version"}. Installs only the APK of entry, after its SHA-256 matched
    right before the install. Raises SetupError with the device's refusal (another key: nothing changed, nothing uninstalled), and
    control.GameRunning or saves.AppBuilding before an update that would close the app during a game or a build."""
    pkg = control.RELEASE
    have = devices.app_version(transport, pkg) if pkg in control.packages(transport) else ""
    if have and devices.version_of(have) >= devices.version_of(entry["version"]):
        return {"done": "already", "version": have}
    if have:
        wait_free(transport, pkg)
    say(f"Getting Peanuts Native {entry['version']}")
    path = apk(entry)
    if selfupdate.sha256(path) != entry["sha256"]:
        path.unlink(missing_ok=True)
        raise SetupError(selfupdate.MISMATCH)
    if have:
        wait_free(transport, pkg)  # once more: the download may have taken a while
    say(f"{'Updating' if have else 'Installing'} Peanuts Native {entry['version']}")
    try:
        adb.install(transport, path)
    except adb.InstallFailed as exc:
        raise SetupError(refusal(str(exc))) from exc
    return {"done": "updated" if have else "installed", "version": entry["version"]}


# ---- Step 3: the app's first start ----


def game_folder(status: dict) -> str:
    return (((status.get("app") or {}).get("folders") or {}).get("game") or {}).get("path") or ""


def in_front(transport: str, package: str) -> bool:
    """The app's own screen is in front: not Android's (the permission's), not a game."""
    r = adb.shell(transport, "dumpsys activity activities | grep -m1 topResumedActivity")
    return f" {package}/" in r.out and "GameActivity" not in r.out


def first_start(transport: str, package: str, stop=lambda: False, every: float | None = None) -> str:
    """Step 3: opens the app when it has no game folder yet and waits until its first start on the device set one; then opens
    Settings › Library for a check. Returns the folder. The app writes status.json only after a command, so the PC sends status, but
    only while the app's own screen is in front: never over Android's permission screen, which it would push aside. Raises
    adb.AdbError when the device goes away, and SetupError("Stopped") when stop() is true."""
    status = control.read_status(transport, package) or {}
    if not game_folder(status):
        adb.shell(transport, f"monkey -p {shlex.quote(package)} -c android.intent.category.LAUNCHER 1")
    while not game_folder(status):
        if stop():
            raise SetupError("Stopped")
        time.sleep(every or EVERY)
        if in_front(transport, package):
            try:
                control.send(transport, package, "status", timeout=10)
            except adb.AdbError:
                pass  # no answer in time: asked again; a device that went away fails the read below
        status = control.read_status(transport, package) or {}
    control.send(transport, package, "nav", to="settings", section="Library")
    return game_folder(status)


# ---- Steps 4 and 5: the games and the saves ----


def templates(records: dict, serial: str) -> list[dict]:
    """"Like my Thor" for every other known device whose games were read, the one seen last first: [{key (its serial), label}]."""
    known = [r for s, r in records.items() if s != serial and ((r.get("inventory") or {}).get("games"))]
    known.sort(key=lambda r: -(r.get("lastSeen") or 0))
    return [{"key": r["serial"], "label": f"Like my {r.get('name') or r['serial']}"} for r in known]


def template_games(record: dict, played: dict[str, float]) -> list[dict]:
    """The games of a template (its last inventory), the one whose save changed last first; games without a backup after, as listed."""
    games = list((record.get("inventory") or {}).get("games") or [])
    games.sort(key=lambda g: -played.get(g["title_id"].upper(), 0))
    return [{"title_id": g["title_id"].upper(), "name": g.get("name") or g["title_id"], "state": "build", "version": None} for g in games]


def library_games(records: list[dict]) -> list[dict]:
    """Every game the PC has a pack or files of, by name: for picking by hand."""
    seen: dict[str, dict] = {}
    for r in records:
        app = (r.get("app") or "").upper()
        if app and app not in seen:
            seen[app] = {"title_id": app, "name": r.get("name") or app, "state": "build", "version": None}
    return sorted(seen.values(), key=lambda g: g["name"].lower())


def games_plan(device: dict, games: list[dict], records: list[dict], ticked: bool = True) -> dict:
    """Step 4: tasks.plan for the new device. ticked: in the order given, each game that fits while KEEP of the device's space stays free
    (a template); otherwise none (picked by hand). A game that needs the firmware's fonts gets a note."""
    p = tasks.plan([{**device, "games": games, "leftovers": [], "keep": int((device.get("whole") or 0) * KEEP)}], records)
    for line in p["lines"]:
        if line["why"].startswith("Needs "):
            line["why"] = "Would leave less than 10 % free" if ticked else ""
        line["ticked"] = line["ticked"] and ticked
        size = tasks.transfers.size_words(line["size"]) if line["size"] else ""
        line["words"] = " · ".join(w for w in (line["why"], ("Build and copy" if line["build"] else "Copy") if line["can"] else "", size if line["can"] else "") if w)
    p["notes"] = fonts_notes(p["lines"])
    return p


def fonts_notes(lines: list[dict]) -> list[str]:
    return [f"{line['name']} needs the console's own fonts. The app asks for the firmware when you start it." for line in lines
            if line.get("kind") == "game" and line["ticked"] and line["title_id"] in NEED_FONTS]


def saves_lines(transport: str, package: str, lines: list[dict]) -> list[dict]:
    """Step 5, on a thread: Bring my saves for each ticked game with a backup on the PC, the newest save of any device. Ticked only when the
    device has no save of that game; one it has can not be ticked at all, so it is never replaced."""
    out = []
    for line in lines:
        if line.get("kind") != "game" or not (line["ticked"] and line["can"]):
            continue
        found = saves.backups(line["title_id"])
        if not found:
            continue
        has = saves.has_save(transport, package, line["title_id"])
        b = found[0]
        out.append({"key": f"{line['serial']}/saves/{line['title_id']}", "kind": "saves", "serial": line["serial"], "device": line["device"],
                    "picture": line["picture"], "package": package, "title_id": line["title_id"], "name": line["name"], "backup": b["id"],
                    "size": 0, "ticked": not has, "can": not has, "why": "The device has a save of its own. It stays as it is" if has else "",
                    "words": "The device has a save of its own. It stays as it is" if has else f"From the {b['device']}, {saves.when(b['changed'])[0].lower()}{saves.when(b['changed'])[1:]}"})
    return out


def saves_top(lines: list[dict]) -> str:
    n = sum(line["ticked"] and line["can"] for line in lines)
    return f"Bring {n} save{'s' if n != 1 else ''}" if n else "No saves to bring" if lines else ""


def done_words(name: str, rows: list[dict]) -> str:
    """Step 6: "The Pixel is ready: 6 games, 41.0 GB", from the setup's tasks once they settled."""
    copies = [r for r in rows if r.get("kind") == "copy"]
    ok = [r for r in copies if r["state"] == "copied"]
    if len(ok) < len(copies):
        return f"The {name} is set up with {len(ok)} of {len(copies)} games. The Tasks list says why the others did not finish"
    n = len(ok)
    return f"The {name} is ready: {n} game{'s' if n != 1 else ''}, {tasks.gb(sum(r.get('size') or 0 for r in ok))}" if n else f"The {name} is ready"


# ---- The window's side ----

try:
    from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
except ImportError:  # the functions above need no Qt
    QObject = object

TITLES = ("The device is ready", "The app", "The app's first start", "The games", "The saves", "Done")


class Setup(QObject):
    """backend.setup: the setup sheet of one device at a time, and the cards' Update Peanuts Native. Device work runs on the backend's
    threads; a step that loses the device goes back to step 1 and carries on when it comes back."""

    changed = Signal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.b, self.hub, self.q = backend, backend.hub, backend.upNext
        self.s: dict = {}  # the open sheet
        self.updates: dict[str, str] = {}  # serial -> the card's words while Update Peanuts Native runs or waits
        self._waiting: set[str] = set()  # of those, the ones that wait for a game or a build to end
        self.entry: dict | None = None  # peanuts_apk, once read
        self._token = 0  # a new sheet makes the answers for an older one go nowhere
        self._retry = QTimer(self, singleShot=True, interval=int(tasks.RECHECK * 1000), timeout=self._go)
        self.hub.cardsChanged.connect(self._go)
        self.q.changed.connect(self._tasks_changed)

    def _sheet(self) -> dict:
        s = self.s
        if not s:
            return {}
        steps = []
        for i, title in enumerate(TITLES, 1):
            state = "done" if i < s["step"] or (i == 6 and s.get("done")) else ("bad" if s.get("bad") else "now") if i == s["step"] else "next"
            steps.append({"n": i, "title": title, "words": s["words"].get(i, ""), "state": state})
        return {**{k: v for k, v in s.items() if k not in ("words", "plan", "rows")}, "steps": steps}

    sheet = Property("QVariantMap", _sheet, notify=changed)
    updating = Property("QVariantMap", lambda self: self.updates, notify=changed)

    def _say(self, step: int, words: str) -> None:
        if self.s:
            self.s["words"][step] = words
            self.changed.emit()

    def _work(self, work, then) -> None:
        """Device work for the open sheet; then runs only while that sheet is open."""
        token = self._token
        self.s["busy"] = True
        self.changed.emit()

        def back(got) -> None:
            if self.s and token == self._token:
                self.s["busy"] = False
                then(got)
                self.changed.emit()

        self.b._work(work, back)

    # -- the sheet --

    @Slot(str)
    def open(self, serial: str) -> None:
        record = self.hub.records.get(serial)
        if not record:
            return
        self._token += 1
        name = record.get("name") or serial
        picks = templates(self.hub.records, serial)
        self.s = {"serial": serial, "name": name, "step": 1, "busy": False, "bad": "", "words": {}, "templates": picks + [{"key": "", "label": "Pick by hand"}],
                  "template": picks[0]["key"] if picks else "", "lines": [], "saves": [], "notes": [], "top": "", "picks": list(PICKS), "done": "", "ids": []}
        self._go()

    @Slot()
    def close(self) -> None:
        self._token += 1
        self.s = {}
        self._retry.stop()
        self.changed.emit()

    def _go(self, *_args) -> None:
        """Runs the step the sheet is at, when it runs by itself (1 to 3) and nothing runs yet."""
        s = self.s
        if not s or s["busy"] or s["bad"] or s["step"] > 3:
            return
        name, transport = s["name"], self.hub._transport(s["serial"])
        if not transport:
            if s["step"] > 1:
                s["step"] = 1
                s["words"][1] = f"Plug the {name} in again. The setup carries on from here"
            elif not s["words"].get(1):
                s["words"][1] = f"Plug the {name} in and allow USB debugging on it"
            self.changed.emit()
            return
        if s["step"] == 1:
            s["step"] = 2
            s["words"][1] = "USB debugging is on and this PC is allowed"
        if s["step"] == 2:
            self._app(transport)
        elif s["step"] == 3:
            self._first_start(transport)

    def _gone(self, got: Exception) -> bool:
        """The device went away during a step: back to step 1, which carries on when it comes back."""
        if isinstance(got, adb.AdbError) and not isinstance(got, SetupError) and not self.hub._transport(self.s["serial"]):
            QTimer.singleShot(0, self._go)  # it says so, and carries on once the device is back
            return True
        return False

    def _app(self, transport: str) -> None:
        say = lambda words: self.b._call.emit(lambda: self._say(2, words))  # noqa: E731

        def work():
            if self.entry is None:
                say("Looking for this builder's Peanuts Native")
                self.entry = fetch_entry(core.builder_version())
            return app_step(transport, self.entry, say=say)

        def then(got) -> None:
            s = self.s
            if isinstance(got, (control.GameRunning, saves.AppBuilding)):
                s["words"][2] = str(got)
                self._retry.start()
            elif self._gone(got):
                pass
            elif isinstance(got, Exception):
                s["bad"] = str(got)
                s["words"][2] = str(got)
            else:
                s["words"][2] = {"installed": f"Peanuts Native {got['version']} is installed", "updated": f"Updated to Peanuts Native {got['version']}",
                                 "already": f"Peanuts Native {got['version']} is on it already"}[got["done"]]
                s["step"] = 3
                if got["done"] != "already":
                    self._refresh(s["serial"])
                QTimer.singleShot(0, self._go)

        self._work(work, then)

    def _first_start(self, transport: str) -> None:
        token = self._token
        self._say(3, f"On the {self.s['name']}, go through the app's first start")

        def then(got) -> None:
            s = self.s
            if self._gone(got):
                pass
            elif isinstance(got, Exception):
                s["bad"] = str(got)
                s["words"][3] = f"The app's first start could not be followed. {str(got).rstrip('.')}"
            else:
                s["words"][3] = f"Game folder: {got.rstrip('/').rsplit('/', 1)[-1]}"
                s["step"] = 4
                self._plan()

        self._work(lambda: first_start(transport, control.RELEASE, stop=lambda: token != self._token), then)

    @Slot()
    def retry(self) -> None:
        """Try again, after a step said why it did not happen."""
        if self.s and self.s["bad"]:
            self.s["bad"] = ""
            self.changed.emit()
            self._go()

    def _refresh(self, serial: str) -> None:
        """The device's apps read again after an install, and its games after the inventory read it (as when it came)."""
        transport = self.hub._transport(serial)
        if not transport:
            return

        def then(got) -> None:
            record = self.hub.records.get(serial)
            if isinstance(got, Exception) or not record:
                return
            app = devices.choose_app(got["apps"], control.RELEASE)
            record.update({k: got[k] for k in ("apps", "free", "whole")}, app=app,
                          appVersion=next((a["version"] for a in got["apps"] if a["package"] == app), ""))
            self.hub._save()
            self.hub._changed()
            if devices.app_state(record) == "ready":
                self.hub.deviceReady.emit(serial, transport, app)

        self.b._work(lambda: devices.probe(transport, control.RELEASE), then)

    # step 4

    @Slot(str)
    def pick(self, key: str) -> None:
        """A template ("Like my Thor") or "" to pick by hand."""
        if self.s and self.s["step"] == 4:
            self.s["template"] = key
            self._plan()

    def _plan(self) -> None:
        s = self.s
        record = self.hub.records.get(s["serial"], {})
        device = {"serial": s["serial"], "name": s["name"], "picture": devices.picture(record.get("maker", "") + " " + record.get("model", "")),
                  "package": control.RELEASE, "free": record.get("free") or 0, "whole": record.get("whole") or 0, "speed": None, "connected": True}
        template = self.hub.records.get(s["template"]) if s["template"] else None
        played = saves.last_played(s["template"]) if template else {}
        token = self._token
        s.update(busy=True, top="Looking at what fits")
        self.changed.emit()

        def make(records):
            games = template_games(template, played) if template else library_games(records)
            return games_plan(device, games, records, ticked=template is not None)

        def then(got) -> None:
            if not self.s or token != self._token:
                return
            s["busy"] = False
            if isinstance(got, Exception):
                s.update(lines=[], top=f"The games could not be read. {got}")
            else:
                s.update(plan=got, lines=got["lines"], notes=got["notes"], top=tasks.summary(got))
            self.changed.emit()

        self.q.judged(make, then)

    @Slot(str, bool)
    def tick(self, key: str, on: bool) -> None:
        s = self.s
        if not s or s["busy"] or s["step"] not in (4, 5):
            return
        which = "lines" if s["step"] == 4 else "saves"
        s[which] = [{**line, "ticked": on and line["can"]} if line["key"] == key else line for line in s[which]]
        if s["step"] == 4:
            s["notes"] = fonts_notes(s["lines"])
        s["top"] = tasks.summary({**s["plan"], "lines": s[which]}) if s["step"] == 4 else saves_top(s[which])
        self.changed.emit()

    @Slot()
    def next(self) -> None:
        """Step 4 to 5 (the saves of the chosen games, read on the device), or 5 to 6 (Start: the tasks go on the list)."""
        s = self.s
        if not s or s["busy"]:
            return
        if s["step"] == 4 and s.get("plan"):
            transport = self.hub._transport(s["serial"])
            n = sum(line["ticked"] and line["can"] for line in s["lines"])
            s["words"][4] = f"{n} game{'s' if n != 1 else ''}" + (f", {tasks.gb(sum(line['size'] for line in s['lines'] if line['ticked'] and line['can']))}" if n else "")
            s["step"] = 5

            def then(got) -> None:
                if isinstance(got, Exception):
                    s.update(saves=[], top=f"The saves on the {s['name']} could not be read, so none are brought. {got}")
                else:
                    s.update(saves=got, top=saves_top(got))

            if not transport:
                then(adb.AdbError("It is not plugged in"))
                self.changed.emit()
                return
            lines = list(s["lines"])
            self._work(lambda: saves_lines(transport, control.RELEASE, lines), then)
        elif s["step"] == 5:
            s["words"][5] = saves_top(s["saves"]) or "No saves to bring"
            s["ids"] = self.q.run_plan({**s["plan"], "lines": s["lines"] + s["saves"]})
            s["step"] = 6
            s["rows"] = {}
            self._tasks_changed()
            self.changed.emit()

    def _tasks_changed(self) -> None:
        """Step 6 follows the setup's tasks; once all settled, it says how the device came out."""
        s = self.s
        if not s or s["step"] != 6 or s["done"]:
            return
        for ident in s["ids"]:
            row = self.q.entries.get(ident)
            if row:
                s["rows"][ident] = {"kind": row["kind"], "state": row["state"], "size": row.get("size") or 0}
        rows = list(s["rows"].values())
        if all(r["state"] in tasks.SETTLED for r in rows):
            s["done"] = done_words(s["name"], rows)
            s["words"][6] = s["done"]
        else:
            left = sum(r["state"] not in tasks.SETTLED for r in rows)
            s["words"][6] = f"{left} task{'s' if left != 1 else ''} to go. The Tasks list carries on when you close this, also after the cable was pulled"
        self.changed.emit()

    # -- the card's Update Peanuts Native --

    @Slot(str)
    def update(self, serial: str) -> None:
        """Step 2 alone. It waits while a game runs or the app builds, and tries again every 10 s while the device is plugged in."""
        transport = self.hub._transport(serial)
        if serial in self.updates and serial not in self._waiting:
            return  # it runs
        self._waiting.discard(serial)
        if not transport:
            self.updates.pop(serial, None)
            self.changed.emit()
            return
        name = self.hub.records.get(serial, {}).get("name", "device")
        self.updates[serial] = "Updating"
        self.changed.emit()

        def work():
            if self.entry is None:
                self.entry = fetch_entry(core.builder_version())
            return app_step(transport, self.entry)

        def then(got) -> None:
            if isinstance(got, (control.GameRunning, saves.AppBuilding)):
                self.updates[serial] = "Waits until the game is closed" if isinstance(got, control.GameRunning) else "Waits until the app's build is done"
                self._waiting.add(serial)
                QTimer.singleShot(int(tasks.RECHECK * 1000), lambda: self.update(serial))
            else:
                self.updates.pop(serial, None)
                if isinstance(got, Exception):
                    self.b.toast.emit(f"Peanuts Native was not updated. {str(got).rstrip('.')}")
                else:
                    self.b.toast.emit(f"Peanuts Native {got['version']} is on the {name}")
                    if got["done"] != "already":
                        self._refresh(serial)
            self.changed.emit()

        self.b._work(work, then)
