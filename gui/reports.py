# Developed by @davdxpx
"""The problem report (docs/plan/problem-report.md): the game logs the PC fetches from a device, how each run ended, the report the
user reads and posts themself, and the live log for testers. It reaches devices only through adb.py and control.py.

devices/<serial>/logs/ holds the newest KEEP runs: <TITLE ID>-<date>-<time>.log and the app's .digest.txt beside it, as the app names
them, plus, for a run that did not end normally, its pack's .pack.tsv and (for a pack the device built) its .build-log.zip. runs.json
there keeps what status.json said of each run the PC saw end. Reports go to devices/<serial>/reports/<game>-<time>/.

Logs are fetched after Hub.settled (the device was read and no game runs), and each file only while no game runs. The live log is
the one thing read during a game: it follows logcat, which is Android's own and asks nothing of the app.
"""
from __future__ import annotations

import json
import os
import queue
import re
import shlex
import shutil
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication

import adb
import control
import devices
import inventory
import peanuts_gui_win as core
from builder_app import Log  # builder_app loads this module only once it is loaded itself

KEEP = 30  # runs kept for each device
RUN = re.compile(r"^[0-9A-Fa-f]{16}-\d{8}-\d{6}$")  # a run: <TITLE ID>-<date>-<time>
FETCHED = (".log", ".digest.txt")
# ended_as on an AYN Thor (2026-12-04): the game panel's Stop and `ctl game -e do stop -e confirm true` write "stopped"; a game whose
# process was killed leaves "running". The app's other states: java (the app's error), native (a crash), host_exit (the game's own end).
NORMAL = {"stopped"}
ENDS = {"stopped": "Stopped by the player", "running": "The game's process ended without the app seeing it (Android closed it, or it was killed)",
        "java": "The app ran into an error and closed the game", "native": "The game crashed", "host_exit": "The game ended by itself"}
TAIL = 40
TAGS = ("peanuts", "peanuts-ctl", "peanuts.build", "nxnative")  # the app's tags; nxlaunch writes the game's own lines as nxnative
LIVE_LINES = 5000
YOURS = "<your folder>"
# a path on shared storage outside the apps' own folders, to the end of the line or a quote: a folder's name may hold spaces, so this
# hides too much rather than too little
STORAGE = re.compile(r"(?:/storage/emulated/0|/storage/self/primary|/sdcard|/storage/[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4})(?!/Android/(?:data|obb)/)"
                     r"(?:/[^/\r\n\t\"'<>|:]*)*")
PC_HOME = re.compile(r"[A-Za-z]:[\\/](?:Users|Documents and Settings)[\\/][^\\/\s\"'<>|]+", re.I)


def logs_dir(serial: str) -> Path:
    return devices.device_dir(serial) / "logs"


def reports_dir(serial: str) -> Path:
    return devices.device_dir(serial) / "reports"


def run_of(name: str) -> str:
    """The run a fetched file belongs to ("" for none): 0100F43008C44000-20261204-234004.digest.txt -> 0100F43008C44000-20261204-234004."""
    stem = name.split(".", 1)[0]
    return stem if RUN.match(stem) else ""


def read_runs(serial: str) -> dict[str, dict]:
    try:
        found = json.loads((logs_dir(serial) / "runs.json").read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def write_runs(serial: str, runs: dict) -> None:
    path = logs_dir(serial) / "runs.json"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(runs, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _game_runs(transport: str, package: str) -> bool:
    return control.game_running(transport, package) or control.game_in_front(transport)


# ---- Fetching, on a thread ----


def fetch(serial: str, transport: str, package: str) -> dict:
    """After Hub.settled: the logs of the newest KEEP runs the PC does not have yet, and what status.json says of the last run. For a
    run that did not end normally, also its pack.tsv and, for a pack the device built, the app's build log. A file adb may not read
    stays on the device and is tried again the next time. Stops when a game starts. {"fetched": [...], "skipped": [...]}"""
    here = logs_dir(serial)
    here.mkdir(parents=True, exist_ok=True)
    folder = control.app_dir(package) + "/logs"
    try:
        listed = adb.listdir(transport, folder)
    except adb.AdbError:
        listed = []  # the app has not written a log yet
    on_device: dict[str, dict[str, tuple[int, int]]] = {}
    for name, _mode, size, mtime in listed:
        if run_of(name) and name.endswith(FETCHED):
            on_device.setdefault(run_of(name), {})[name] = (size, mtime)
    fetched, skipped = [], []
    for run in sorted(on_device, key=lambda r: r[17:], reverse=True)[:KEEP]:
        for name, (size, mtime) in sorted(on_device[run].items()):
            local = here / name
            if local.is_file() and local.stat().st_size == size:
                continue
            if _game_runs(transport, package):
                return {"fetched": fetched, "skipped": skipped, "game": True}
            try:
                adb.pull(transport, f"{folder}/{name}", local)
                os.utime(local, (mtime, mtime))
                fetched.append(name)
            except adb.AdbError:
                skipped.append(name)  # on an AYN Thor, logs the app wrote without the folder's group could not be read

    runs = read_runs(serial)
    status = control.read_status(transport, package) or {}
    game = status.get("game") or {}
    run = (game.get("log") or "").removesuffix(".log")
    if RUN.match(run) and not game.get("running") and game.get("ended_as") and run not in runs:
        app, tid = status.get("app") or {}, run[:16].upper()
        row = next((r for r in status.get("library") or [] if isinstance(r, dict) and (r.get("title_id") or "").upper() == tid), {})
        tag = inventory.RE_VERSION_TAG.search(row.get("game") or "")
        runs[run] = {"title_id": tid, "name": game.get("name") or row.get("name") or tid, "ended_as": game["ended_as"],
                     "ended": on_device.get(run, {}).get(run + ".log", (0, (game.get("since") or 0) // 1000))[1],
                     "app": {"version": app.get("version") or "", "commit": app.get("commit") or ""},
                     "version": int(tag[1]) if tag else None, "pack": row.get("pack") or "", "folders": user_folders(status)}
    for run, rec in runs.items():
        if rec["ended_as"] not in NORMAL and not rec.get("gathered"):
            rec["gathered"] = gather(transport, package, run, rec, here)
    prune(serial, runs)
    write_runs(serial, runs)
    return {"fetched": fetched, "skipped": skipped, "game": False}


def gather(transport: str, package: str, run: str, rec: dict, here: Path) -> bool:
    """A run that did not end normally: its pack's pack.tsv, and for a pack the device built, the build log the app's
    share_build_log writes (ctl/build-logs/<file>.zip). True when nothing is left to fetch."""
    try:
        if not rec["pack"]:
            return True
        tsv = here / f"{run}.pack.tsv"
        if _game_runs(transport, package):
            return False
        adb.pull(transport, rec["pack"].rstrip("/") + "/pack.tsv", tsv)
        info = inventory.parse_pack_tsv(tsv.read_text(encoding="utf-8", errors="replace"))
        if str(info.get("version", "")).isdigit():
            rec["version"] = int(info["version"])
        if not (info.get("made_by") or "").startswith("app "):
            return True
        last = control.send(transport, package, "share_build_log", timeout=60.0, title_id=rec["title_id"])
        made = (last.get("data") or {}).get("file") if last.get("ok") else ""
        if made:
            adb.pull(transport, f"{control.app_dir(package)}/ctl/{made}", here / f"{run}.build-log.zip")
        return True
    except (adb.AdbError, OSError):
        return False  # tried again when the device next settles


def prune(serial: str, runs: dict) -> None:
    """Only the newest KEEP runs stay: their files and their records."""
    here = logs_dir(serial)
    files = [f for f in here.iterdir() if run_of(f.name)]
    keep = set(sorted({run_of(f.name) for f in files} | set(runs), key=lambda r: r[17:], reverse=True)[:KEEP])
    for f in files:
        if run_of(f.name) not in keep:
            f.unlink(missing_ok=True)
    for run in [r for r in runs if r not in keep]:
        del runs[run]


def user_folders(status: dict) -> list[str]:
    """The device folders the user picked or keeps games in (the app's folders, each game's and pack's), in every spelling."""
    app = status.get("app") or {}
    found = {f.get("path") or "" for f in (app.get("folders") or {}).values() if isinstance(f, dict)}
    for row in status.get("library") or []:
        if isinstance(row, dict):
            found |= {row[k].rstrip("/").rsplit("/", 1)[0] for k in ("game", "pack") if row.get(k)}
    out = set()
    for f in filter(None, map(inventory._norm, filter(None, found))):
        root = re.match(r"/storage/emulated/0/|/storage/[^/]+/", f)
        if root and len(f) > root.end() and "/Android/data/" not in f:  # inside a storage, and not an app's own folder
            out |= {f, *(link + f[len(inventory.INTERNAL):] for link in ("/sdcard", "/storage/self/primary") if f.startswith(inventory.INTERNAL + "/"))}
    return sorted(out)


# ---- The report ----


def stops(serial: str) -> dict[str, dict]:
    """{title ID: {"run", "words", "endedAs"}} for each game whose newest run the PC saw did not end normally."""
    newest: dict[str, tuple[str, dict]] = {}
    for run, rec in read_runs(serial).items():
        if rec.get("title_id") not in newest or run[17:] > newest[rec["title_id"]][0][17:]:
            newest[rec["title_id"]] = (run, rec)
    return {tid: {"run": run, "words": "Stopped on " + day(rec.get("ended") or 0), "endedAs": rec["ended_as"]}
            for tid, (run, rec) in newest.items() if rec.get("ended_as") not in NORMAL}


def day(t: float) -> str:
    """3 Dec at 21:14"""
    return time.strftime("%d %b at %H:%M", time.localtime(t)).lstrip("0")


def private(text: str, folders: list[str], serial: str) -> str:
    """The user's own folders become <your folder> (a file keeps its name), and the device's serial goes."""
    for f in sorted({f.rstrip("/\\") for f in folders if len(f.rstrip("/\\")) > 3}, key=len, reverse=True):
        text = text.replace(f, YOURS)
    text = STORAGE.sub(lambda m: YOURS + ("/" + m[0].rsplit("/", 1)[1] if "." in m[0].rsplit("/", 1)[1] else ""), text)  # a file keeps its name
    text = PC_HOME.sub(YOURS, text)
    return re.sub(re.escape(serial), "<serial>", text, flags=re.I) if serial else text


def size_words(n: int) -> str:
    return f"{n} bytes" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1024 ** 2 else f"{n / 1024 ** 2:.1f} MB"


def safe_name(name: str) -> str:
    """A game's name as a Windows folder name."""
    return re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)).strip(" .") or "Game"


def made_words(made_by: str) -> str:
    if made_by.startswith("Peanuts Native Builder"):
        return f"this builder ({made_by})"
    if made_by.startswith("app "):
        return f"the device (Peanuts Native {made_by[4:]})"
    return made_by or "not recorded in the pack"


def report_text(rec: dict, device: dict, tsv: str, tail: list[str], label: str) -> str:
    """report.md: the template's two headings left empty, then what the PC knows."""
    model = device.get("model", "")
    model = model if model.lower().startswith(device.get("maker", "").lower()) else f"{device.get('maker', '')} {model}".strip()
    app = rec.get("app") or {}
    version = rec.get("version")
    words = f"{label} (update {version})" if label and version is not None else f"update {version}" if version is not None else "unknown"
    made = made_words(inventory.parse_pack_tsv(tsv).get("made_by", "")) if tsv else "unknown: the pack's pack.tsv was not fetched"
    return "\n".join([
        f"# {rec['name']} stopped", "",
        "## What happened", "", "", "",
        "## What you expected", "", "", "",
        "## Device", "",
        f"- Model: {model or 'unknown'}", f"- Android: {device.get('android') or 'unknown'}", f"- GPU: {device.get('gpu') or 'unknown'}", "",
        "## Peanuts Native", "",
        f"- Version: {app.get('version') or 'unknown'}" + (f" (commit {app['commit']})" if app.get("commit") else ""), "",
        "## Game", "",
        f"- Name: {rec['name']}", f"- Title ID: {rec['title_id']}", f"- Version: {words}",
        f"- How it ended: {ENDS.get(rec['ended_as'], rec['ended_as'])} (`ended_as` {rec['ended_as']}), {day(rec.get('ended') or 0)}", "",
        "## Pack", "",
        f"Built by {made}.", "", "```text", tsv.rstrip() or "(no pack.tsv)", "```", "",
        f"## The last {TAIL} lines of the log", "",
        "```text", *(tail or ["(the log was not fetched from the device)"]), "```", "",
    ])


def make(serial: str, run: str, device: dict, pc_folders: list[str], label: str = "") -> Path:
    """reports/<game>-<time>/ for one run: its log and digest, the build log when there is one, and report.md. Made whole beside it,
    then put in place. A report made before is left as it is: the user may have written in it."""
    rec, here = read_runs(serial)[run], logs_dir(serial)
    folder = reports_dir(serial) / f"{safe_name(rec['name'])}-{run[17:]}"
    if folder.exists():
        return folder
    hide = lambda text: private(text, rec.get("folders", []) + pc_folders, serial)
    tmp = folder.with_name(folder.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    tail: list[str] = []
    for suffix in FETCHED:
        if (here / (run + suffix)).is_file():
            text = hide((here / (run + suffix)).read_text(encoding="utf-8", errors="replace"))
            (tmp / (run + suffix)).write_text(text, encoding="utf-8")
            if suffix == ".log":
                tail = text.splitlines()[-TAIL:]
    if (here / f"{run}.build-log.zip").is_file():
        shutil.copy2(here / f"{run}.build-log.zip", tmp / f"{run}.build-log.zip")  # as the app made it for sharing
    tsv = (here / f"{run}.pack.tsv").read_text(encoding="utf-8", errors="replace") if (here / f"{run}.pack.tsv").is_file() else ""
    (tmp / "report.md").write_text(hide(report_text(rec, device, tsv, tail, label)), encoding="utf-8")
    os.replace(tmp, folder)
    return folder


# ---- The window's side ----


class Live(Log):
    """The live log's lines: errors and warnings in their colours."""

    @staticmethod
    def tone(line: str) -> str:
        m = re.match(r"^\S+ \S+ ([VDIWEF])/", line)
        return "bad" if m and m[1] in "EF" else "warn" if m and m[1] == "W" else ""


class Reports(QObject):
    """Fetches a device's logs when the hub says it settled, makes reports, and follows the live log of the device the Devices tab shows."""

    stopsChanged = Signal()
    reportChanged = Signal()
    liveChanged = Signal()
    watchingChanged = Signal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.b, self.hub = backend, backend.hub
        self._stops = {serial: stops(serial) for serial in self.hub.records}
        self._report: dict = {}
        self.fetching: set[str] = set()
        self._live = Live(self)
        self._state = {"serial": "", "paused": False, "following": False}
        self._held: list[str] = []
        self._lines: queue.Queue = queue.Queue()
        self._stop: threading.Event | None = None
        self._watching = ""
        self._drain = QTimer(self, interval=150, timeout=self._take)
        self.hub.settled.connect(self.fetch)
        self.hub.cardsChanged.connect(self._follow)  # a device that went
        backend.prefsChanged.connect(self._follow)

    stops = Property("QVariantMap", lambda self: self._stops, notify=stopsChanged)
    report = Property("QVariantMap", lambda self: self._report, notify=reportChanged)
    live = Property(QObject, lambda self: self._live, constant=True)
    liveState = Property("QVariantMap", lambda self: self._state, notify=liveChanged)

    # -- logs --

    @Slot(str, str, str)
    def fetch(self, serial: str, transport: str, package: str) -> None:
        if serial in self.fetching:
            return
        self.fetching.add(serial)

        def then(_got) -> None:  # a failed fetch is tried again when the device next settles
            self.fetching.discard(serial)
            self._stops[serial] = stops(serial)
            self.stopsChanged.emit()

        self.b._work(lambda: fetch(serial, transport, package), then)

    # -- reports --

    @Slot(str, str)
    def make(self, serial: str, run: str) -> None:
        record = self.hub.records.get(serial)
        if not record or run not in read_runs(serial):
            return
        device = {k: record.get(k, "") for k in ("maker", "model", "android", "gpu")}
        pc = [str(Path.home()), self.b.prefs.get("output", ""), str(core.data_dir())]
        tid, repo = run[:16].upper(), self.b.repo_dir

        def work() -> dict:
            version = read_runs(serial)[run].get("version")
            label = core.profile_builds(repo, tid).get(version, "") if version is not None else ""
            folder = make(serial, run, device, pc, label)
            files = [{"name": f.name, "size": size_words(f.stat().st_size)} for f in sorted(folder.iterdir()) if f.is_file()]
            return {"folder": str(folder), "name": read_runs(serial)[run]["name"], "files": files,
                    "text": (folder / "report.md").read_text(encoding="utf-8") if (folder / "report.md").is_file() else ""}

        def then(got) -> None:
            if isinstance(got, Exception):
                self.b.toast.emit(f"The report was not made. {got}")
                return
            self._report = got
            self.reportChanged.emit()
            QDesktopServices.openUrl(QUrl.fromLocalFile(got["folder"]))

        self.b._work(work, then)

    @Slot()
    def copyText(self) -> None:
        """report.md as it is now on disk, with what the user wrote in it."""
        try:
            QGuiApplication.clipboard().setText((Path(self._report["folder"]) / "report.md").read_text(encoding="utf-8"))
            self.b.toast.emit("Report copied. Nothing was posted")
        except (KeyError, OSError):
            self.b.toast.emit("The report is gone from its folder")

    @Slot()
    def openFolder(self) -> None:
        if self._report.get("folder"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._report["folder"]))

    @Slot()
    def closeReport(self) -> None:
        self._report = {}
        self.reportChanged.emit()

    # -- the live log --

    def _get_watching(self) -> str:
        return self._watching

    def _set_watching(self, serial: str) -> None:
        if serial != self._watching:
            self._watching = serial
            self.watchingChanged.emit()
            self._follow()

    watching = Property(str, _get_watching, _set_watching, notify=watchingChanged)  # the device the Devices tab shows, "" for none

    def _follow(self) -> None:
        """Follows the watched device's logcat while Show the device's live log is on and it is connected; stops otherwise."""
        want = self._watching if self.b.prefs.get("liveLog") == "on" else ""
        transport = self.hub._transport(want) if want else ""
        target = want if transport else ""
        if target == self._state["serial"] and (self._stop is not None) == bool(target):
            return  # follows it already, or follows nothing and should not
        if self._stop:
            self._stop.set()
            self._stop = None
        if target != self._state["serial"]:
            self.clearLive()
        self._state = {**self._state, "serial": target, "following": bool(target)}
        self.liveChanged.emit()
        if not target:
            self._drain.stop()
            return
        stop, lines = threading.Event(), queue.Queue()
        self._stop, self._lines = stop, lines
        part = [""]

        def out(text: str) -> None:
            *whole, part[0] = (part[0] + text).split("\n")
            for line in whole:
                lines.put(line.rstrip("\r"))

        def run() -> None:
            command = "logcat -v time -T 200 -s " + " ".join(shlex.quote(f"{t}:V") for t in TAGS)
            try:
                adb.stream(transport, command, out, stop.is_set)
            except (adb.AdbError, OSError) as e:
                lines.put(f"[The live log stopped: {e}]")
            if not stop.is_set():
                self.b._call.emit(lambda: self._ended(stop))

        threading.Thread(target=run, daemon=True).start()
        self._drain.start()

    def _ended(self, stop: threading.Event) -> None:
        if stop is self._stop:
            self._stop = None
            self._take()
            self._state = {**self._state, "following": False}
            self.liveChanged.emit()

    def _take(self) -> None:
        got = []
        while len(got) < 2000:
            try:
                got.append(self._lines.get_nowait())
            except queue.Empty:
                break
        if self._state["paused"]:
            self._held = (self._held + got)[-LIVE_LINES:]
        else:
            self._show(got)

    def _show(self, lines: list[str]) -> None:
        for line in lines:
            self._live.add(line)
        if len(self._live.lines) > LIVE_LINES:
            self._live.beginResetModel()
            del self._live.lines[:-LIVE_LINES]
            self._live.endResetModel()
            self._live.countChanged.emit()

    @Slot(bool)
    def pauseLive(self, paused: bool) -> None:
        """Pause holds the lines that come; going on shows them."""
        self._state = {**self._state, "paused": paused}
        self.liveChanged.emit()
        if not paused:
            held, self._held = self._held, []
            self._show(held)
            self._take()

    @Slot()
    def clearLive(self) -> None:
        self._held = []
        self._live.clear()

    @Slot("QVariant")
    def saveLive(self, url) -> None:
        path = QUrl(url).toLocalFile() if not isinstance(url, str) or url.startswith("file:") else url
        try:
            Path(path).write_text("\n".join(self._live.lines) + "\n", encoding="utf-8")
            self.b.toast.emit("Live log saved")
        except OSError as e:
            self.b.toast.emit(f"Not saved. {e.strerror or e}")
