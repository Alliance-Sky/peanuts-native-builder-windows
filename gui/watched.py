# Developed by @davdxpx
"""Watched folders (docs/plan/watch-folders.md): game files that land in folders the user picked, such as Downloads, read with the
importer's probe once they stopped growing and offered once: an update or DLC for a game in the library to the devices that have the
game, a new game to build.

watched.json in core.data_dir() keeps the folders and every game file seen: {"folders": [...], "files": {path: {size, mtime, app,
title, kind, version, name, dismissed}}}. The reads and the probe run on the backend's threads; QFileSystemWatcher reports changes.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from PySide6.QtCore import Property, QFileSystemWatcher, QObject, QStandardPaths, QTimer, QUrl, Signal, Slot

import peanuts_gui_win as core
from build_queue import write_json
from storage import is_link

STILL = 30.0  # seconds a file must keep its size before it counts: a download that still runs is left alone
MOST = 2000  # subfolders Windows' change reports follow for one folder; a folder with more is read every 10 minutes
EVERY = 600_000  # ms between two reads of such a folder
CALM = 2000  # ms after the last change report before the folders are read
PROBE_AT_ONCE = 20  # files per probe call, so its command line stays short
RE_WORK = re.compile(r"^[0-9A-Fa-f]{16}-work$")


def watched_file() -> Path:
    return core.data_dir() / "watched.json"


def downloads() -> str:
    """The user's Downloads folder (only when the user taps Watch Downloads)."""
    return os.path.normpath(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))


def key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def inside(path: str, folders) -> bool:
    k = key(path)
    return any(k == f or k.startswith(f.rstrip("\\/") + os.sep) for f in (key(x) for x in folders if x))


def load(path: Path) -> dict:
    """The folders and the files seen. A file that cannot be read is set aside as watched.json.broken and the list starts empty."""
    if not path.is_file():
        return {"folders": [], "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        folders, files = data["folders"], data["files"]
        if not (isinstance(folders, list) and all(isinstance(f, str) for f in folders) and isinstance(files, dict)):
            raise ValueError("not a list of folders and files")
        need = ("size", "mtime", "app", "kind", "version", "name")  # an entry with less is read again
        return {"folders": folders, "files": {p: f for p, f in files.items() if isinstance(f, dict) and all(k in f for k in need)}}
    except (OSError, ValueError, KeyError, TypeError):
        try:
            os.replace(path, path.with_name(path.name + ".broken"))
        except OSError:
            pass
        return {"folders": [], "files": {}}


# ---- A read, on a thread ----


def walk(folder: str, skip: list[str]) -> tuple[dict[str, tuple[int, float]], list[str]]:
    """Every game file under folder with its size and time, and every folder under it (itself first). The builder's own folders,
    <title ID>-work folders, hidden folders, links and junctions are left out."""
    files, dirs, todo = {}, [], [folder]
    while todo:
        d = todo.pop()
        if inside(d, skip):
            continue
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue  # gone, or a drive that is not there now
        dirs.append(d)
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if not RE_WORK.match(e.name) and not is_link(Path(e.path)):
                        todo.append(e.path)
                elif os.path.splitext(e.name)[1].lower() in core.IMPORT_EXTS and not e.is_symlink():
                    st = os.stat(e.path)  # the file itself: a folder listing's size lags behind a file that is being written
                    files[e.path] = (st.st_size, st.st_mtime)
            except OSError:
                continue
    return files, dirs


def probe(paths: list[str], keys: str) -> dict[str, list[dict]]:
    """The importer's probe of each file: {path: its titles}; a file it cannot read has none. {} while there is no importer or no
    prod.keys: the files are probed at a later read."""
    importer = core.importer_path()
    if not importer or not keys:
        return {}
    from builder_app import run_quiet  # it loads this module

    titles = []
    for i in range(0, len(paths), PROBE_AT_ONCE):
        titles += core.parse_probe(run_quiet([str(importer), "--keys", keys, "probe", *paths[i:i + PROBE_AT_ONCE]]).stdout)
    by: dict[str, list[dict]] = {}
    for t in titles:
        by.setdefault(key(t["file"]), []).append(t)
    return {p: by.get(key(p), []) for p in paths}


def describe(titles: list[dict]) -> dict:
    """What one file is: its game (app), its main title, kind (base, update, dlc), version and name; app "" when it cannot be read.
    A file with a base game is the game; one with updates is the newest of them."""
    base = next((t for t in titles if t["kind"] == "base"), None)
    updates = [t for t in titles if t["kind"] == "update"]
    main = base or (max(updates, key=lambda t: t["version"]) if updates else titles[0] if titles else None)
    if main is None:
        return {"app": "", "title": "", "kind": "", "version": 0, "name": ""}
    kind = "base" if base else "update" if updates else "dlc"
    version = max((t["version"] for t in updates), default=0) if kind != "dlc" else main["version"]
    name = next((t["name"] for t in (base, *updates, main) if t and t["name"]), "")
    return {"app": main["app"], "title": main["title"], "kind": kind, "version": version, "name": name}


def library_facts(records: list[dict], repo: Path) -> dict:
    """What the library knows: every input file it built from by path, their sizes by game, and for each game the newest record
    whose files are all still there (what an update is built with)."""
    paths, sizes, games = set(), {}, {}
    for r in records:  # newest first
        app = (r.get("app") or "").upper()
        if not app:
            continue
        for f in core.collect_import_files(r.get("inputs") or []):
            paths.add(key(f))
            try:
                sizes.setdefault(app, set()).add(os.path.getsize(f))
            except OSError:
                pass
        inputs = list(r.get("inputs") or [])
        ok = r.get("kind") == "files" and bool(inputs) and all(Path(p).exists() for p in inputs) and bool(r.get("pack"))
        if app not in games or (ok and not games[app]["inputs"]):
            games[app] = {"name": r.get("name") or app, "inputs": inputs if ok else [], "options": dict(r.get("options") or {}),
                          "took": r.get("took"), "pack": r.get("pack") or "", "game": r.get("game") or "", "version": r.get("version") or "",
                          "dlc": int(r.get("dlc") or 0)}
    return {"paths": paths, "sizes": sizes, "games": games, "labels": {app: core.profile_builds(repo, app) for app in games}}


def look(folders: list[str], skip: list[str], cache: dict, seen: dict, now: float, read_titles, records: list[dict], repo: Path) -> dict:
    """One read of the watched folders. cache: watched.json's files; seen: {path: (size, since)} of files not counted yet;
    read_titles(paths) -> {path: titles}. Returns the new cache, seen, each folder's folders, how many files wait, and the library's
    facts with "known": the files the library built from already (same game and size, or the same file)."""
    found, dirs = {}, {}
    for folder in folders:
        files, dirs[folder] = walk(folder, skip)
        found.update(files)
    out, fresh = {}, {}
    for path, (size, mtime) in found.items():
        old = cache.get(path)
        if old and old.get("size") == size and old.get("mtime") == mtime:
            out[path] = old
            continue
        before, since = seen.get(path, (None, now))
        fresh[path] = (size, since if before == size else now)
    settled = [p for p, (_size, since) in fresh.items() if now - since >= STILL]
    titles = read_titles(settled) if settled else {}
    for p in settled:
        if p in titles:
            # shortcut: a file the probe could not read is not probed again until it changes, also after other prod.keys are chosen
            out[p] = {"size": fresh[p][0], "mtime": found[p][1], **describe(titles[p]), "dismissed": False}
    facts = library_facts(records, repo)
    facts["known"] = [p for p, f in out.items() if key(p) in facts["paths"] or f["size"] in facts["sizes"].get(f["app"], ())]
    for f in out.values():
        if f["app"] and f["app"] not in facts["labels"]:
            facts["labels"][f["app"]] = core.profile_builds(repo, f["app"])
    return {"files": out, "seen": {p: v for p, v in fresh.items() if p not in out}, "dirs": dirs,
            "waiting": sum(1 for p in fresh if p not in out), "facts": facts}


# ---- What is offered ----


def _number(label: str, labels: dict[int, str]) -> int | None:
    """The update number of a version as the library writes it ("1.2.0" from the profile, or "v131072")."""
    found = next((n for n, v in labels.items() if v == label), None)
    return found if found is not None else int(label[1:]) if label[:1] == "v" and label[1:].isdigit() else None


def _names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def groups(files: dict, facts: dict, devices: list[dict], hidden=frozenset()) -> list[dict]:
    """The new files by game, each with what building it takes: {app, name, new (not in the library), paths, inputs, number (the
    newest update among them or None), label, dlc, devices (serials that need it), record (the build Bring it up to date makes, for a
    game in the library)}. Files the library knows, files that cannot be read and the hidden ones are left out; so is an update or
    DLC of a game with nothing to build it with."""
    by: dict[str, list[str]] = {}
    for p in sorted(files):
        f = files[p]
        if f.get("app") and p not in facts.get("known", ()) and p not in hidden:
            by.setdefault(f["app"], []).append(p)
    out = []
    for app, paths in by.items():
        mine = [files[p] for p in paths]
        game = facts["games"].get(app)
        base = any(f["kind"] == "base" for f in mine)
        inputs = [*(game["inputs"] if game else []), *(p for p in paths if p not in (game or {}).get("inputs", []))]
        if not base and not (game and game["inputs"]):
            continue
        labels = facts["labels"].get(app, {})
        have = _number(game["version"], labels) if game else None
        updates = [f["version"] for f in mine if f["kind"] == "update" and (have is None or f["version"] > have)]  # an older one is no news
        number = max(updates) if updates else None
        dlc = sum(1 for f in mine if f["kind"] == "dlc")
        if number is None and not dlc and not base:
            continue
        label = labels.get(number, f"v{number}") if number is not None else ""
        name = game["name"] if game else next((f["name"] for f in mine if f["name"]), app)
        g = {"app": app, "name": name, "new": game is None, "paths": paths, "inputs": inputs, "number": number, "label": label, "dlc": dlc,
             "devices": [], "record": None}
        if game and game["inputs"]:
            g["record"] = {"id": f"watched-{app}", "watched": True, "app": app, "name": name, "kind": "files", "inputs": inputs,
                           "version": label or game["version"], "dlc": game["dlc"] + dlc, "pack": game["pack"], "game": game["game"],
                           "options": {**game["options"], "update": ""}, "took": game["took"]}
            for d in devices:
                if app not in d["games"]:
                    continue
                v = d["games"][app]
                if (number is not None and (v is None or v < number)) or (number is None and dlc):
                    g["devices"].append(d["serial"])
        out.append(g)
    return out


def offer(found: list[dict], devices: list[dict]) -> dict:
    """The one notice for the groups found: {} for none, else {title, detail, copy (devices to copy to), count}."""
    if not found:
        return {}
    names = {d["serial"]: d["name"] for d in devices}
    copy = list(dict.fromkeys(s for g in found for s in g["devices"]))
    count = sum(len(g["paths"]) for g in found)
    if len(found) > 1:
        title = f"New files for {len(found)} games: {_names([g['name'] for g in found])}"
    elif found[0]["new"]:
        title = f"New game found: {found[0]['name']}"
    else:
        g = found[0]
        parts = [f"Update {g['label']}"] if g["label"] else []
        parts += ["DLC" if g["dlc"] == 1 else f"{g['dlc']} DLC"] if g["dlc"] else []
        title = f"{' and '.join(parts) or 'New files'} for {g['name']}"
    if copy:
        title += " · on " + _names([f"the {names.get(s, s)}" for s in copy])
    paths = [p for g in found for p in g["paths"]]
    detail = Path(paths[0]).name if count == 1 else f"{count} files, in {_names(list(dict.fromkeys(Path(p).parent.name or p for p in paths)))}"
    return {"title": title, "detail": detail, "copy": bool(copy), "count": count}


# ---- In the window ----


class Watched(QObject):
    """Settings › Library › Watched folders and the notice on the Build page and the Devices tab."""

    changed = Signal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.b = backend
        data = load(watched_file())
        self._folders: list[str] = data["folders"]
        self._files: dict[str, dict] = data["files"]
        self._seen: dict[str, tuple[int, float]] = {}  # files not counted yet: still growing, or not probed yet
        self._facts: dict = {"known": [], "games": {}, "labels": {}}
        self._dirs: dict[str, list[str]] = {}  # each folder's folders, from the last read
        self._following: set[str] = set()
        self._many: set[str] = set()  # folders read every 10 minutes
        self._taken: set[str] = set()  # files Build or Build and copy took this time
        self._groups: list[dict] = []
        self._notice: dict = {}
        self._reading = self._again = self._go = False
        self.probe = probe  # tests put a stand-in here
        self.clock = time.monotonic
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._soon)
        self._calm = QTimer(self, singleShot=True, interval=CALM, timeout=self.read)
        self._later = QTimer(self, singleShot=True, interval=int(STILL * 1000) + 1000, timeout=self.read)  # files still growing
        self._poll = QTimer(self, interval=EVERY, timeout=self.read)
        backend.library.packsChanged.connect(self._soon)  # a build that landed: its files are known now
        backend.hub.cardsChanged.connect(self._show)
        backend.stateChanged.connect(self._built_once_read)
        backend.prefsChanged.connect(self._soon)  # prod.keys chosen: files that wait for the probe; another folder to save to
        if self._folders:
            self.read()

    # -- what QML reads --

    notice = Property("QVariantMap", lambda self: self._notice, notify=changed)

    @Property("QVariantList", notify=changed)
    def folders(self) -> list:
        out = []
        for f in self._folders:
            n = sum(1 for p in [*self._files, *self._seen] if inside(p, [f]))
            words = (f"More than {MOST:,} folders, so it is read every 10 minutes" if f in self._many
                     else "No game files in it" if not n else "1 game file" if n == 1 else f"{n} game files")
            out.append({"path": f, "words": words})
        return out

    # -- the builder's knowledge, for the inventory and the plan --

    def records(self) -> list[dict]:
        """A build of each library game with its newest update or new DLC in the watched folders, dismissed ones too: the PC has
        them. Bring it up to date plans with these."""
        return [dict(g["record"]) for g in groups(self._files, self._facts, []) if g["record"]]

    def versions(self) -> dict[str, int]:
        """{title ID: the newest update in the watched folders} of the games the library can build it for."""
        return {g["app"]: g["number"] for g in groups(self._files, self._facts, []) if g["record"] and g["number"] is not None}

    # -- reading --

    def own(self) -> list[str]:
        """The builder's own folders: where it saves imports, work and packs, and its data folder."""
        return [p for p in (self.b._prefs.get("output", ""), str(core.data_dir())) if p]

    def _soon(self, *_args) -> None:
        if self._folders:
            self._calm.start()

    @Slot()
    def read(self) -> None:
        if self._reading:
            self._again = True
            return
        self._reading, self._again = True, False
        folders, skip, cache, seen = list(self._folders), self.own(), dict(self._files), dict(self._seen)
        records, repo, keys, read_titles = [dict(r) for r in self.b._library._records], self.b.repo_dir, self.b.keysFile, self.probe
        self.b._work(lambda: look(folders, skip, cache, seen, self.clock(), lambda paths: read_titles(paths, keys), records, repo), self._read)

    def _read(self, got) -> None:
        self._reading = False
        if isinstance(got, Exception):
            self.b._log.add(f"[ERROR] The watched folders could not be read: {got}")
        else:
            files = {p: f for p, f in got["files"].items() if inside(p, self._folders)}  # a folder removed meanwhile
            for p, f in files.items():
                was = self._files.get(p)
                if was and was.get("dismissed") and (was.get("size"), was.get("mtime")) == (f["size"], f["mtime"]):
                    files[p] = {**f, "dismissed": True}  # Not now, while it read
            self._files, self._facts = files, got["facts"]
            self._seen = {p: v for p, v in got["seen"].items() if inside(p, self._folders)}
            self._dirs = {f: d for f, d in got["dirs"].items() if f in self._folders}
            self._save()
            self._follow()
            if got["waiting"]:
                self._later.start()
            self._show()
        if self._again:
            self.read()

    def _follow(self) -> None:
        """Windows' change reports for every folder of a watched folder with up to MOST folders; the others every 10 minutes."""
        self._many = {f for f, d in self._dirs.items() if len(d) - 1 > MOST}
        want = {d for f, ds in self._dirs.items() if f not in self._many for d in ds}
        if self._following - want:
            self._watcher.removePaths(sorted(self._following - want))
        if want - self._following:
            self._watcher.addPaths(sorted(want - self._following))
        self._following = want
        if self._many and not self._poll.isActive():
            self._poll.start()
        elif not self._many:
            self._poll.stop()

    def _save(self) -> None:
        try:
            write_json(watched_file(), {"folders": self._folders, "files": self._files})
        except OSError as exc:
            self.b._log.add(f"[ERROR] The watched folders could not be saved: {exc}")

    def _devices(self) -> list[dict]:
        """Every device the PC knows with its games' versions, as it was found last."""
        hub, out = self.b._hub, []
        for serial, record in hub.records.items():
            findings = hub.extra.get(serial, {}).get("findings") or record.get("inventory") or {}
            out.append({"serial": serial, "name": record.get("name") or serial,
                        "games": {(g.get("title_id") or "").upper(): g.get("version") for g in findings.get("games", [])}})
        return out

    def _show(self, *_args) -> None:
        devices = self._devices()
        hidden = self._taken | {p for p, f in self._files.items() if f.get("dismissed")}
        self._groups = groups(self._files, self._facts, devices, hidden)
        notice = offer(self._groups, devices)
        self._notice = notice
        self.changed.emit()

    # -- Settings --

    @Slot("QVariant")
    def addFolder(self, url) -> None:
        path = os.path.normpath(QUrl(url).toLocalFile()) if QUrl(url).isLocalFile() else ""
        if path and os.path.isdir(path) and key(path) not in map(key, self._folders):
            self._folders = [*self._folders, path]
            self._save()
            self.changed.emit()
            self.read()

    @Slot()
    def watchDownloads(self) -> None:
        self.addFolder(QUrl.fromLocalFile(downloads()))

    @Slot(str)
    def removeFolder(self, path: str) -> None:
        if path not in self._folders:
            return
        self._folders = [f for f in self._folders if f != path]
        gone = lambda p: not inside(p, self._folders) and inside(p, [path])  # noqa: E731 (a folder inside another stays watched)
        self._files = {p: f for p, f in self._files.items() if not gone(p)}
        self._seen = {p: v for p, v in self._seen.items() if not gone(p)}
        self._dirs.pop(path, None)
        self._save()
        self._follow()
        self._show()

    # -- the notice --

    @Slot()
    def dismiss(self) -> None:
        """Not now: these files are not offered again."""
        for g in self._groups:
            for p in g["paths"]:
                self._files[p] = {**self._files[p], "dismissed": True}
        self._save()
        self._show()

    def _busy(self) -> bool:
        if self.b._busy:  # an export or a check of the files: the Build page takes nothing meanwhile
            self.b.toast.emit("Wait until the export or the check is done")
        return bool(self.b._busy)

    @Slot()
    def buildAndCopy(self) -> None:
        """The plan of Bring it up to date for the devices that need the files; a new game among them is built, not copied."""
        if self._busy():
            return
        bring: dict[str, list[str]] = {}
        for g in self._groups:
            for serial in g["devices"]:
                bring.setdefault(serial, []).append(g["app"])
        rest = [g for g in self._groups if not g["devices"]]
        self._take()
        if bring:
            self.b._queue._make_plan(list(bring), offered=bring)
        if rest:
            self._build(rest)

    @Slot()
    def build(self) -> None:
        if self._busy():
            return
        found = self._groups
        self._take()
        self._build(found)

    def _take(self) -> None:
        self._taken |= {p for g in self._groups for p in g["paths"]}
        self._show()

    def _build(self, found: list[dict]) -> None:
        """Each game on the Build page or, while a build runs, on the list: it builds once it is read."""
        b = self.b
        if not found:
            return
        idle = b._state not in ("building", "reading") and not b._queue.running
        if idle:
            b.clearGame()
        self._go = idle
        b.addFiles([QUrl.fromLocalFile(p) for g in found for p in g["inputs"]])

    def _built_once_read(self) -> None:
        b = self.b
        if not self._go or b._state == "reading":
            return
        self._go = False
        g = b._game
        if b._state == "ready" and (g.get("support") == "ready" or g.get("support") == "version" and b._options["anyVersion"]) and not g.get("tight"):
            b.build()  # otherwise the Build page says why it cannot be built
        elif b._state == "empty" and not b._problem and b._queue.waiting:  # several games: they went on the list
            b._queue.start()

    def close(self) -> None:
        """Lets go of the folders (Windows keeps a watched folder open)."""
        if self._following:
            self._watcher.removePaths(sorted(self._following))
        self._following = set()
