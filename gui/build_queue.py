# Developed by @davdxpx
"""The build queue (docs/specs/build-queue.md): games that build one after another, their order, queue.json, the logs, the taskbar."""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

from PySide6.QtCore import Property, QAbstractListModel, QByteArray, QModelIndex, QObject, Qt, Signal, Slot
from PySide6.QtGui import QImage

import peanuts_gui_win as core

FINISHED = ("ready", "copied", "stopped", "failed", "skipped")
KEEP_LOGS = 50


def is_dump(path: Path) -> bool:
    return path.is_dir() and ((path / "base" / "exefs").is_dir() or (path / "exefs").is_dir())


def sort_inputs(inputs: list[str]) -> tuple[list[str], list[str], list[str]]:
    """What was dropped, by kind: .nup files, dump folders and game files. A folder that is no dump is looked through one level deep."""
    nups: list[str] = []
    dumps: list[str] = []
    files: list[str] = []

    def take(p: Path, deeper: bool) -> None:
        if is_dump(p):
            dumps.append(str(p))
        elif p.is_dir() and deeper:
            for child in sorted(p.iterdir()):
                if not child.name.startswith("."):
                    take(child, False)
        elif p.is_file() and p.suffix.lower() == ".nup":
            nups.append(str(p))
        elif p.is_file() and p.suffix.lower() in core.IMPORT_EXTS:
            files.append(str(p))

    for raw in inputs:
        take(Path(raw), True)
    return list(dict.fromkeys(nups)), list(dict.fromkeys(dumps)), list(dict.fromkeys(files))


def group_titles(titles: list[dict], files: list[str]) -> list[tuple[list[dict], list[str]]]:
    """The probe's titles by base game (their application id), each with the files they are in, in the order they came."""
    groups: dict[str, list[dict]] = {}
    for t in titles:
        groups.setdefault(t["app"], []).append(t)
    named = {os.path.normcase(os.path.normpath(f)): f for f in files}
    out = []
    for group in groups.values():
        own = dict.fromkeys(named.get(os.path.normcase(os.path.normpath(t["file"])), t["file"]) for t in group)
        out.append((group, list(own)))
    return out


def space(game: dict, output: str) -> dict:
    """What an import of these files writes against what is free where it writes."""
    need = game.get("size", 0) + game.get("unpack", 0)
    try:
        free = shutil.disk_usage(output or str(Path(game["baseFile"]).parent)).free
    except (OSError, KeyError):
        free = None
    words = lambda n: f"{n / 1073741824:.1f} GB"  # noqa: E731
    return {"need": words(need), "free": words(free) if free is not None else "", "tight": free is not None and free < need}


def skip_reason(game: dict, options: dict) -> str:
    """Why a game cannot be built here, in the list's words ("" = it can)."""
    support = game.get("support")
    if support == "profile":
        return "No profile for this game yet"
    if support == "phone":
        return "Has to be built on the device"
    if support == "version" and not options.get("anyVersion"):
        return "This version is not supported yet"
    if game.get("tight"):
        return "Not enough space"
    return ""


def summary_words(states: list[str]) -> str:
    """4 ready, 1 failed."""
    counts = [
        (sum(s in ("ready", "copied") for s in states), "ready"), (states.count("failed"), "failed"),
        (states.count("stopped"), "stopped"), (states.count("skipped"), "skipped"),
    ]
    return ", ".join(f"{n} {word}" for n, word in counts if n) or "Nothing was built"


def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def write_json(path: Path, data) -> None:
    """Whole or not at all: a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_saved(path: Path) -> list[dict]:
    """The waiting games of queue.json; a file that cannot be read is set aside as queue.json.broken and the list starts empty."""
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list) or not all(
            isinstance(e, dict) and isinstance(e.get("id"), str) and isinstance(e.get("inputs"), list)
            and isinstance(e.get("game"), dict) and isinstance(e.get("options"), dict) for e in data
        ):
            raise ValueError("not a list of games")
        return data
    except (OSError, ValueError):
        try:
            os.replace(path, path.with_name(path.name + ".broken"))
        except OSError:
            pass
        return []


class Entries(QAbstractListModel):
    """The list's rows: one dict per game (id, name, version, cover, state, reason, note, inputs, options, game, result, problem)."""

    ENTRY = Qt.ItemDataRole.UserRole + 1
    countChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows: list[dict] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def roleNames(self) -> dict:
        return {self.ENTRY: QByteArray(b"entry")}

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        return self.rows[index.row()] if role == self.ENTRY else None

    count = Property(int, rowCount, notify=countChanged)

    def at(self, ident: str) -> int:
        return next((i for i, e in enumerate(self.rows) if e["id"] == ident), -1)

    def get(self, ident: str) -> dict | None:
        i = self.at(ident)
        return self.rows[i] if i >= 0 else None

    def insert(self, entry: dict, row: int | None = None) -> None:
        row = len(self.rows) if row is None else row
        self.beginInsertRows(QModelIndex(), row, row)
        self.rows.insert(row, entry)
        self.endInsertRows()
        self.countChanged.emit()

    def change(self, ident: str, **changes) -> None:
        i = self.at(ident)
        if i >= 0:
            self.rows[i] = {**self.rows[i], **changes}
            self.dataChanged.emit(self.index(i), self.index(i))

    def take(self, ident: str) -> None:
        i = self.at(ident)
        if i >= 0:
            self.beginRemoveRows(QModelIndex(), i, i)
            del self.rows[i]
            self.endRemoveRows()
            self.countChanged.emit()

    def move(self, ident: str, by: int) -> bool:
        """A waiting game one place up (-1) or down (1), past another waiting game only."""
        i = self.at(ident)
        j = i + by
        if i < 0 or not 0 <= j < len(self.rows) or self.rows[i]["state"] != "waiting" or self.rows[j]["state"] != "waiting":
            return False
        self.beginMoveRows(QModelIndex(), i, i, QModelIndex(), j + 1 if by > 0 else j)
        self.rows.insert(j, self.rows.pop(i))
        self.endMoveRows()
        return True


class BuildQueue(QObject):
    """The list beside the running build. The Backend reads the games; this keeps their order, starts the next and records how each went."""

    changed = Signal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.b = backend
        self.entries = Entries(self)
        self.running = False  # Start was pressed and the list goes on by itself
        self.current = ""  # the entry that builds now
        self.restored = 0  # games still waiting from the last time, until Start or Clear
        self.summary: dict = {}
        self.taskbar = None
        self._run: list[str] = []  # the entries this run started
        self._log = None
        self.pictures: dict[str, QImage] = {}
        for entry in read_saved(self.path):
            # shortcut: a picture from the Build page's temporary folder is gone after a restart, the row shows the first letter then
            self._put({**entry, "state": "waiting"}, QImage(entry["picture"]) if entry.get("picture") else None)
        self.restored = len(self.entries.rows)
        backend.progressChanged.connect(self._show_progress)

    # -- what QML reads --

    def _count(self, *states: str) -> int:
        return sum(e["state"] in states for e in self.entries.rows)

    model = Property(QObject, lambda self: self.entries, constant=True)
    waiting = Property(int, lambda self: self._count("waiting"), notify=changed)
    finishedCount = Property(int, lambda self: self._count(*FINISHED), notify=changed)
    isRunning = Property(bool, lambda self: self.running, notify=changed)
    restoredCount = Property(int, lambda self: self.restored, notify=changed)
    summaryCard = Property("QVariantMap", lambda self: self.summary, notify=changed)
    building = Property(str, lambda self: self.current, notify=changed)

    @property
    def path(self) -> Path:
        return core.data_dir() / "queue.json"

    @property
    def logs(self) -> Path:
        return core.data_dir() / "logs"

    def _changed(self) -> None:
        try:
            write_json(self.path, [
                {k: v for k, v in e.items() if k not in ("cover", "result", "problem")}
                for e in self.entries.rows if e["state"] == "waiting"
            ])
        except OSError:
            pass  # the list still works, it is only not kept for the next start
        self.changed.emit()
        self._show_progress()

    # -- adding --

    def _put(self, entry: dict, picture: QImage | None) -> dict:
        entry = {"reason": "", "note": "", "cover": "", "picture": "", "name": "", "version": "", **entry}
        if picture is not None and not picture.isNull():
            self.pictures[entry["id"]] = picture
            entry["cover"] = f"image://cover/q{entry['id']}"
        self.entries.insert(entry)
        return entry

    def add(self, game: dict, inputs: list[str], options: dict, picture: QImage | None = None) -> dict:
        """A game on the list with the options it was added with; one that cannot be built here is marked and skipped."""
        game = {k: v for k, v in game.items() if k not in ("picture", "inputs", "cover", "checked")}
        if game.get("kind") == "files" and "need" not in game:
            game.update(space(game, self.b._prefs["output"]))
        reason = skip_reason(game, options)
        entry = self._put({
            "id": new_id(), "name": game.get("name") or Path(inputs[0]).name, "version": game.get("version", ""),
            "picture": game.get("pictureFile", ""), "inputs": list(inputs), "options": dict(options), "game": game,
            "state": "skipped" if reason else "waiting", "reason": reason,
        }, picture)
        self._changed()
        return entry

    def add_found(self, got, inputs: list[str], options: dict) -> None:
        """What a read found: one entry per game, a game that could not be read marked with why."""
        if isinstance(got, Exception):
            got = {"problem": ("The game files could not be read", str(got))}
        for game in got.get("games") or [{"inputs": inputs, "name": Path(inputs[0]).name, **got}]:
            game = dict(game)
            if game.get("problem"):
                self._put({
                    "id": new_id(), "name": game.get("name", ""), "inputs": game["inputs"], "options": dict(options),
                    "game": {}, "state": "skipped", "reason": game["problem"][0],
                }, None)
                self._changed()
            else:
                self.add(game, game["inputs"], options, game.get("picture"))

    def read(self, paths: list[str]) -> None:
        """A drop while a build runs: read on a thread, a Reading row meanwhile. It never touches the running build."""
        b = self.b
        reading = self._put({
            "id": new_id(), "name": Path(paths[0]).name, "inputs": list(paths), "options": {}, "game": {}, "state": "reading",
        }, None)
        options, keys = dict(b._options, update=""), b.keysFile
        self._changed()

        def then(got) -> None:
            self.entries.take(reading["id"])
            self.add_found(got, paths, options)
            self._changed()

        b._work(lambda: b._inspect(list(paths), keys), then)

    @Slot()
    def addCurrent(self) -> None:
        """Add to queue: the game on the Build page goes on the list without starting."""
        b = self.b
        if b._state != "ready" or not b._game:
            return
        self.add(dict(b._game), list(b._inputs), dict(b._options), QImage(b.covers.picture))
        b.clearGame()

    # -- the list --

    @Slot(str)
    def moveUp(self, ident: str) -> None:
        if self.entries.move(ident, -1):
            self._changed()

    @Slot(str)
    def moveDown(self, ident: str) -> None:
        if self.entries.move(ident, 1):
            self._changed()

    @Slot(str)
    def remove(self, ident: str) -> None:
        entry = self.entries.get(ident)
        if entry and entry["state"] not in ("building", "reading"):
            self.entries.take(ident)
            self.pictures.pop(ident, None)
            self._changed()

    @Slot()
    def clearFinished(self) -> None:
        for e in [e for e in self.entries.rows if e["state"] in FINISHED]:
            self.entries.take(e["id"])
        self.summary = {}
        self._changed()

    @Slot()
    def clearWaiting(self) -> None:
        for e in [e for e in self.entries.rows if e["state"] == "waiting"]:
            self.entries.take(e["id"])
        self.restored = 0
        self._changed()

    @Slot()
    def dismissSummary(self) -> None:
        self.summary = {}
        self.changed.emit()

    @Slot(str)
    def openEntry(self, ident: str) -> None:
        """A finished row on the Build page: the result card of a ready game, the problem card of a failed one, with its log."""
        b, entry = self.b, self.entries.get(ident)
        if not entry or entry["state"] not in FINISHED or self.running or b._job:
            return
        b._inputs = list(entry["inputs"])
        b._set("options", dict(b._options, **entry["options"]))
        self._show_game(entry)
        b._set("result", dict(entry.get("result") or {}))
        problem = dict(entry.get("problem") or {})
        if entry["state"] == "skipped" and not entry["game"]:
            problem = {"title": entry["reason"], "advice": "Your files are unchanged. Drop them again once that is fixed."}
        b._set("problem", problem)
        b._log.clear()
        try:
            for line in (self.logs / f"{ident}.log").read_text(encoding="utf-8", errors="replace").splitlines()[-2000:]:
                b._log.add(line)
        except OSError:
            pass
        state = {"ready": "done", "copied": "done", "skipped": "ready" if entry["game"] else "empty"}.get(entry["state"], "failed")
        if state == "empty":
            b._set("game", {})
        b._set("state", state)

    def _show_game(self, entry: dict) -> None:
        b = self.b
        b._read_number += 1  # a read of the Build page that still runs is not shown over it
        picture = self.pictures.get(entry["id"])
        b.covers.picture = QImage(picture) if picture is not None else QImage()
        b._cover_number += 1
        b._set("game", {**entry["game"], "cover": f"image://cover/{b._cover_number}" if picture is not None else ""})

    # -- running --

    @Slot()
    def start(self) -> None:
        """Start: the list builds one game after another. A game on the Build page joins it at the end."""
        b = self.b
        if self.running or b._job or b._busy:
            return
        if b._state == "ready" and b._game:
            self.addCurrent()
        self.running, self.restored, self.summary, self._run = True, 0, {}, []
        self._next()

    @Slot()
    def stopAll(self) -> None:
        """Stop this game and the rest of the list: the games that wait stay on it."""
        self.running = False
        self.changed.emit()
        self.b.stop()

    def _next(self) -> bool:
        """Starts the next waiting game; False when the list is done."""
        while True:
            entry = next((e for e in self.entries.rows if e["state"] == "waiting"), None)
            if entry is None:
                self._finish()
                return False
            self._run.append(entry["id"])
            self.current = entry["id"]
            self.entries.change(entry["id"], state="building")
            self._changed()
            o = entry["options"]
            if o.get("push") and not o.get("dryRun"):

                def found(got, e=entry) -> None:
                    if not self._launch(e, isinstance(got, list) and any(d["ready"] for d in got)) and self.running:
                        self._next()

                self.b._work(self.b._find_phones, found)
                return True
            if self._launch(entry, True):
                return True

    def _launch(self, entry: dict, phone: bool) -> bool:
        b, ident = self.b, entry["id"]
        if self.current != ident:
            return False  # the window closes meanwhile
        if not self.running:
            self.current = ""
            self.entries.change(ident, state="waiting")
            self._changed()
            return False
        options = dict(entry["options"])
        if options.get("push") and not phone and not options.get("dryRun"):
            options["push"] = False  # the pack is kept; the row says it was not copied
            self.entries.change(ident, note="Built, not copied: no phone found")
        b._inputs = list(entry["inputs"])
        b._set("options", options)
        self._show_game(entry)
        b._set("problem", {})
        b._set("result", {})
        b._set("state", "ready")
        b.build(ident)
        if b._state == "building":
            return True
        self.current = ""
        self.entries.change(ident, state="failed", reason="The build could not start")  # build() said why in a toast
        self._changed()
        return False

    def after_build(self, ident: str, code: int | None) -> bool:
        """A build ended (any build: one of the list's or the Build page's own). True when the list goes on with the next game."""
        self._close_log()
        entry = self.entries.get(ident)
        if entry:
            result, problem = dict(self.b._result), dict(self.b._problem)
            if code == 0:
                state, reason = ("copied" if result.get("pushed") and result.get("ready") else "ready"), ""
            else:
                state, reason = ("stopped", "") if problem.get("stopped") else ("failed", problem.get("title", ""))
            self.entries.change(ident, state=state, reason=reason, result=result, problem=problem)
        if ident == self.current:
            self.current = ""
        self._changed()
        return bool(self.running and entry) and self._next()

    def _finish(self) -> None:
        was = self.running
        self.running, self.current = False, ""
        if was and self._run:
            games = [e for e in self.entries.rows if e["id"] in self._run]
            self.summary = {
                "words": summary_words([e["state"] for e in games]),
                "bad": any(e["state"] == "failed" for e in games),
                "games": [{"id": e["id"], "name": e["name"], "state": e["state"]} for e in games],
            }
        self._changed()

    def closing(self) -> None:
        """The window closes over the list: the game that builds waits again for the next start."""
        self.running = False
        if self.current:
            self.entries.change(self.current, state="waiting")
            self.current = ""
        self._changed()
        self._close_log()

    # -- logs --

    def open_log(self, ident: str, cmd: str) -> None:
        """Each build's whole log in logs/<entry id>.log; only the newest KEEP_LOGS are kept."""
        self._close_log()
        try:
            self.logs.mkdir(parents=True, exist_ok=True)
            for old in sorted(self.logs.glob("*.log"), key=lambda p: p.stat().st_mtime)[:-(KEEP_LOGS - 1)]:
                old.unlink(missing_ok=True)
            self._log = open(self.logs / f"{ident}.log", "w", encoding="utf-8")
            self._log.write(f"$ {cmd}\n")
        except OSError:
            self._log = None  # the build runs without its file

    def log_line(self, line: str) -> None:
        if self._log:
            try:
                self._log.write(line + "\n")
            except OSError:
                self._close_log()

    def _close_log(self) -> None:
        if self._log:
            try:
                self._log.close()
            except OSError:
                pass
            self._log = None

    # -- the taskbar --

    def _show_progress(self) -> None:
        """The whole list on the taskbar button: games done plus the share of the one running."""
        if not self.taskbar:
            return
        if not self.running:
            self.taskbar.progress(None)
            return
        total = len(self._run) + self._count("waiting")
        share = self.b._progress.get("overall", 0) if self.b._state == "building" else 0
        done = len(self._run) - (1 if self.current else 0) + share
        self.taskbar.progress(done / total if total else None)


class Taskbar:
    """The window's taskbar button as a progress bar, through ITaskbarList3 (Qt 6 has no taskbar extras). Does nothing where it cannot."""

    CLSID = "{56FDF344-FD6D-11d0-958A-006097C9A090}"
    IID = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"

    def __init__(self, hwnd: int) -> None:
        self.hwnd, self.ptr, self.shown = hwnd, None, None
        if sys.platform != "win32":
            return
        try:
            ole = ctypes.oledll.ole32
            clsid, iid, ptr = (ctypes.c_byte * 16)(), (ctypes.c_byte * 16)(), ctypes.c_void_p()
            ole.CLSIDFromString(self.CLSID, ctypes.byref(clsid))
            ole.IIDFromString(self.IID, ctypes.byref(iid))
            ole.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr))  # CLSCTX_INPROC_SERVER
            self.ptr = ptr
            self._call(3, ())  # HrInit
        except OSError:
            self.ptr = None

    def _call(self, slot: int, types: tuple, *args) -> None:
        table = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[slot])(self.ptr, *args)

    def progress(self, fraction: float | None) -> None:
        """A share of the bar, or None for no bar."""
        value = None if fraction is None else int(min(1.0, max(0.0, fraction)) * 1000)
        if not self.ptr or value == self.shown:
            return
        self.shown = value
        try:
            if value is None:
                self._call(10, (ctypes.c_void_p, ctypes.c_int), self.hwnd, 0)  # SetProgressState: TBPF_NOPROGRESS
            else:
                self._call(10, (ctypes.c_void_p, ctypes.c_int), self.hwnd, 2)  # TBPF_NORMAL
                self._call(9, (ctypes.c_void_p, ctypes.c_ulonglong, ctypes.c_ulonglong), self.hwnd, value, 1000)  # SetProgressValue
        except OSError:
            self.ptr = None  # it said no once: no half-shown bar after that
