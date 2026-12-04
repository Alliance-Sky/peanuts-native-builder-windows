# Developed by @davdxpx
"""Tools › Storage: what the builder's own files take on disk, and deleting them.

Only paths the builder made are listed, by their known names under known places (docs/specs/storage.md):
  imports    <name> [<title ID>][v<n>].nup, and its .png icon, in the save folder or beside the game files of a library record (peanuts_build.py nup_path)
  work       in <title ID>-work: android-shaders/pkg, work, ue_shaders (the shader split and the library build's temporary files)
             and android-nro, android-nro.key, nro_collect.log (pack_android.py collected_nros)
  packs      <title ID>-work/android-pack: shown, never deleted here (the library removes packs)
  caches     <title ID>-work/android-shaders/lib (the game's shader library) and the builder's peanuts/.build/pc-translator
  leftovers  a stopped import's <nup>.tmp and .<nup>.tmp.unpack (core.drop_unfinished_import), an icon's <png>.tmp,
             peanuts_cover_* and peanuts_upd_* in the temporary folder, peanuts_keep_* beside the builder's dm/gfx/tools
  logs       logs/ in core.data_dir() (the queue's build logs)
  saves      saves/ in core.data_dir() (the save backups, docs/plan/saves.md): shown, never deleted here
Links and junctions are never followed, game files and keys are never touched, and a delete checks every path again against a fresh count.
"""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import peanuts_gui_win as core

RE_WORK = re.compile(r"^[0-9A-Fa-f]{16}-work$")
NEVER = (*core.IMPORT_EXTS, ".keys")  # the user's game files and keys: never listed, never deleted
WORK_FILES = ("android-nro", "android-nro.key", "android-nro.key.tmp", "android-nro.partial", "nro_collect.log")
SHADER_WORK = ("pkg", "work", "ue_shaders")
TEMP_PREFIXES = ("peanuts_cover_", "peanuts_upd_")
WORDS = {
    "imports": "Imported game file", "work": "Work files", "packs": "Pack", "caches": "Shader library",
    "translator": "Shader translator", "leftovers": "Leftover", "logs": "Build logs", "saves": "Save backups",
}


def is_link(p: Path) -> bool:
    try:
        return p.is_symlink() or p.is_junction()
    except OSError:
        return True


def is_dir(p: Path) -> bool:
    return not is_link(p) and p.is_dir()


def is_file(p: Path) -> bool:
    return not is_link(p) and p.is_file()


def never(name: str) -> bool:
    return name.lower().endswith(NEVER)


def walk(p: Path):
    """Every file under p and then every folder under it, deepest first, without following a link or a junction; p itself last."""
    if is_file(p):
        yield p
        return
    if not is_dir(p):
        return
    try:
        entries = list(os.scandir(p))
    except OSError:
        entries = []
    for e in entries:
        child = Path(e.path)
        if is_link(child):
            continue
        yield from walk(child)
    yield p


def size_of(p: Path) -> int:
    total = 0
    for f in walk(p):
        if is_file(f):
            try:
                total += f.stat(follow_symlinks=False).st_size
            except OSError:
                pass
    return total


def read_library(data: Path) -> list[dict]:
    """The library's records (library.json, docs/specs/library.md): read only; a list of records, or an object holding one."""
    try:
        raw = json.loads((data / "library.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    lists = [raw] if isinstance(raw, list) else [v for v in raw.values() if isinstance(v, list)] if isinstance(raw, dict) else []
    return [r for found in lists for r in found if isinstance(r, dict)]


def is_work_folder(p: Path) -> bool:
    """A <title ID>-work folder a build made: never one holding a dump (exefs, base)."""
    if not RE_WORK.match(p.name) or not is_dir(p):
        return False
    if (p / "exefs").exists() or (p / "base").exists():
        return False
    return any((p / n).exists() for n in ("android-pack", "android-shaders", *WORK_FILES))


def builder_nup(p: Path) -> bool:
    return p.suffix.lower() == ".nup" and bool(core.RE_TITLE_ID.search(p.name)) and is_file(p)


def scan(output: str, data: Path, builder: Path, temp: Path, keep: tuple[str, ...] = (), names: dict | None = None) -> dict:
    """On a thread: every builder-made path with its size. Each line: kind, path, size, app, deletable; per game: name, picture."""
    names = dict(names or {})
    records = read_library(data)
    lines: list[dict] = []
    seen: set[str] = set()

    def add(kind: str, p: Path, app: str = "", deletable: bool = True) -> None:
        key = os.path.normcase(str(p))
        # a line is at most three folders under its known place: none of them may be a link or a junction
        if key in seen or any(is_link(q) for q in (p, *list(p.parents)[:3])) or not p.exists():
            return
        seen.add(key)
        lines.append({"kind": kind, "path": str(p), "size": size_of(p), "app": app, "deletable": deletable})

    imports: set[Path] = set()  # folders a .nup is imported into
    if output and is_dir(Path(output)):
        imports.add(Path(output))
    nups: list[Path] = []
    works: list[Path] = []
    for r in records:
        app = str(r.get("app", "")).upper()
        if r.get("name") and app:
            names.setdefault(app, str(r["name"]))
        game = Path(str(r.get("game") or ""))
        if r.get("kind") == "files" and builder_nup(game) and not is_link(game.parent):  # a .nup the user dropped is theirs, only an import is the builder's
            imports.add(game.parent)
            nups.append(game)
        pack = Path(str(r.get("pack") or ""))
        if pack.name == "android-pack" and is_work_folder(pack.parent) and not is_link(pack.parent.parent):
            works.append(pack.parent)
    for folder in sorted(imports):
        if is_link(folder):
            continue
        try:
            children = sorted(folder.iterdir())
        except OSError:
            continue
        for child in children:
            name = child.name
            if never(name) or is_link(child):
                continue
            if builder_nup(child):
                nups.append(child)
            elif is_work_folder(child):
                works.append(child)
            elif core.RE_TITLE_ID.search(name) and is_file(child) and name.lower().endswith((".nup.tmp", ".png.tmp")):
                add("leftovers", child, core.RE_TITLE_ID.search(name)[1].upper())
            elif name.startswith(".") and name.lower().endswith(".nup.tmp.unpack") and is_dir(child):
                add("leftovers", child, (core.RE_TITLE_ID.search(name) or ["", ""])[1].upper())
    pictures: dict[str, str] = {}
    for nup in nups:
        app = core.RE_TITLE_ID.search(nup.name)[1].upper()
        names.setdefault(app, core.clean_game_folder_name(nup))
        add("imports", nup, app)
        icon = nup.with_suffix(".png")
        if is_file(icon):
            add("imports", icon, app)
            pictures.setdefault(app, str(icon))
    for work in works:
        app = work.name[:16].upper()
        add("packs", work / "android-pack", app, deletable=False)
        add("caches", work / "android-shaders" / "lib", app)
        for n in SHADER_WORK:
            add("work", work / "android-shaders" / n, app)
        for n in WORK_FILES:
            add("work", work / n, app)
    add("translator", builder / "peanuts" / ".build" / "pc-translator")
    for folder, prefixes in ((temp, TEMP_PREFIXES), (builder / "dm" / "gfx", ("peanuts_keep_",))):
        try:
            found = sorted(p for p in folder.iterdir() if p.name.startswith(prefixes))
        except OSError:
            found = []
        for p in found:
            if is_dir(p) and os.path.normcase(str(p)) not in {os.path.normcase(k) for k in keep}:
                add("leftovers", p)
    if is_dir(data / "logs"):
        add("logs", data / "logs")
    if is_dir(data / "saves"):
        add("saves", data / "saves", deletable=False)
    for app in {line["app"] for line in lines if line["app"]}:
        cover = data / "covers" / f"{app}.png"
        if is_file(cover):
            pictures[app] = str(cover)
    for line in lines:
        line["name"] = names.get(line["app"], line["app"]) if line["app"] else ""
    return {"lines": lines, "pictures": pictures}


def freeable(lines: list[dict], caches: bool) -> list[dict]:
    """What Free deletes: everything that goes without losing a pack or an import (caches only when asked)."""
    kinds = {"work", "leftovers", "logs"} | ({"caches", "translator"} if caches else set())
    return [line for line in lines if line["deletable"] and line["kind"] in kinds]


def delete(paths: list[str], allowed: list[dict], should_stop, progress) -> dict:
    """On a thread: deletes for good the paths that are deletable lines of a fresh count (allowed), file by file.
    should_stop() is asked between files; progress(done bytes, all bytes, name) says how far. A file that cannot go (in use) is skipped."""
    ok = {os.path.normcase(line["path"]): line for line in allowed if line["deletable"]}
    lines = [ok[os.path.normcase(p)] for p in dict.fromkeys(paths) if os.path.normcase(p) in ok]
    total = sum(line["size"] for line in lines) or 1
    done, skipped, stopped = 0, [], False
    for line in lines:
        root = Path(line["path"])
        keep_root = line["kind"] == "logs"  # the queue writes into it
        for p in walk(root):
            if should_stop():
                stopped = True
                break
            if is_dir(p):
                if p != root or not keep_root:
                    try:
                        p.rmdir()
                    except OSError:
                        pass  # something in it was skipped
                continue
            if never(p.name) or not is_file(p):
                continue
            try:
                size = p.stat().st_size
                try:
                    p.unlink()
                except PermissionError:
                    os.chmod(p, stat.S_IWRITE)  # a read-only file; one still open fails again
                    p.unlink()
                done += size
            except OSError:
                skipped.append(str(p))
            progress(done, total, p.name)
        if stopped:
            break
    return {"freed": done, "skipped": skipped, "stopped": stopped}


def gigabytes(n: int) -> str:
    if n >= 1073741824:
        return f"{n / 1073741824:.1f} GB"
    if n >= 1048576:
        return f"{n / 1048576:.0f} MB"
    return f"{n / 1024:.0f} KB" if n else "0 KB"


class Storage(QObject):
    """What Tools › Storage shows (backend.storage). Counting and deleting run on the backend's threads."""

    changed = Signal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.backend = backend
        self._state = ""  # "", counting, done, deleting
        self._lines: list[dict] = []
        self._summary: dict = {}
        self._progress: dict = {}
        self._result: dict = {}
        self._stop = False
        for signal in (backend.stateChanged, backend.busyChanged):
            signal.connect(self.changed)

    state = Property(str, lambda self: self._state, notify=changed)
    summary = Property("QVariantMap", lambda self: self._summary, notify=changed)
    progress = Property("QVariantMap", lambda self: self._progress, notify=changed)
    result = Property("QVariantMap", lambda self: self._result, notify=changed)

    def building(self) -> bool:
        b = self.backend
        # the queue's running covers the moment between two of its builds
        return bool(b._job) or b.state == "building" or b.busy != "" or b._queue.running

    blocked = Property(bool, building, notify=changed)

    def _places(self) -> dict:
        b = self.backend
        return {
            "output": b.prefs.get("output", ""), "data": core.data_dir(), "builder": b.repo_dir, "temp": Path(tempfile.gettempdir()),
            "keep": (b._cover_dir.name,), "names": {g["app"]: g["name"] for g in b.profiles.get("games", [])},
        }

    @Slot()
    def count(self) -> None:
        if self._state in ("counting", "deleting"):
            return
        self._state = "counting"
        self.changed.emit()
        places = self._places()

        def then(got) -> None:
            self._state = "done"
            if isinstance(got, Exception):
                got = {"lines": [], "pictures": {}}
            self._lines = got["lines"]
            self.backend.covers.files = got["pictures"]
            self._summary = self._summarise(got)
            self.changed.emit()

        self.backend._work(lambda: scan(**places), then)

    def _summarise(self, got: dict) -> dict:
        lines: list[dict] = []
        rows: dict[tuple, dict] = {}  # one row for a game's work files (the folder they are in), and for a .nup with its icon
        for line in got["lines"]:
            row = {**line, "paths": [line["path"]], "label": WORDS[line["kind"]]}
            key = (line["app"],) if line["kind"] == "work" else (os.path.splitext(line["path"])[0].lower(),) if line["kind"] == "imports" else None
            if key in rows:
                rows[key]["paths"].append(line["path"])
                rows[key]["size"] += line["size"]
                continue
            if line["kind"] == "work":
                row["path"] = str(Path(line["path"]).parent).removesuffix(os.sep + "android-shaders")
            if key:
                rows[key] = row
            lines.append(row)
        for line in lines:
            line["sizeText"] = gigabytes(line["size"])
        games: dict[str, dict] = {}
        for line in lines:
            if line["app"] and line["kind"] in ("imports", "work", "packs"):
                g = games.setdefault(line["app"], {
                    "app": line["app"], "name": line["name"], "lines": [], "size": 0,
                    "picture": f"image://cover/{line['app']}" if line["app"] in got["pictures"] else "",
                })
                g["lines"].append(line)
                g["size"] += line["size"]
        for g in games.values():
            g["sizeText"] = gigabytes(g["size"])
        groups = []
        for kind, title in (("caches", "Caches"), ("leftovers", "Leftovers"), ("logs", "Logs"), ("saves", "Saves")):
            found = [line for line in lines if line["kind"] == kind or kind == "caches" and line["kind"] == "translator"]
            if found:
                groups.append({"title": title, "lines": found})
        free, cache_free = freeable(got["lines"], False), freeable(got["lines"], True)
        return {
            "total": gigabytes(sum(line["size"] for line in lines)), "empty": not lines,
            "games": sorted(games.values(), key=lambda g: -g["size"]), "groups": groups,
            "free": sum(line["size"] for line in free), "freeText": gigabytes(sum(line["size"] for line in free)),
            "freeCachesText": gigabytes(sum(line["size"] for line in cache_free)),
            "caches": sum(line["size"] for line in got["lines"] if line["kind"] in ("caches", "translator")),
        }

    @Slot(bool, result="QVariantMap")
    def plan(self, caches: bool) -> dict:
        """What Free would delete: its paths, size and how many places."""
        lines = freeable(self._lines, caches)
        size = sum(line["size"] for line in lines)
        return {"paths": [line["path"] for line in lines], "size": size, "sizeText": gigabytes(size), "count": len(lines)}

    @Slot("QVariantList")
    def remove(self, paths) -> None:
        if self._state == "deleting" or self.building() or not paths:
            return
        self._state, self._stop, self._result = "deleting", False, {}
        self._progress = {"fraction": 0.0, "name": ""}
        self.changed.emit()
        places, wanted, busy = self._places(), [str(p) for p in paths], self.building

        def report(done: int, total: int, name: str) -> None:
            self.backend._call.emit(lambda: self._set_progress(done / total, name))

        def work() -> dict:
            fresh = scan(**places)["lines"]  # every path is checked again against the disk as it is now
            return delete(wanted, fresh, lambda: self._stop or busy(), report)

        def then(got) -> None:
            self._state = "done"
            if isinstance(got, Exception):
                got = {"freed": 0, "skipped": [], "stopped": False, "error": str(got)}
            self._result = {**got, "freedText": gigabytes(got["freed"]), "skippedNames": [Path(p).name for p in got["skipped"]]}
            self.changed.emit()
            self._state = ""
            self.count()

        self.backend._work(work, then)

    def _set_progress(self, fraction: float, name: str) -> None:
        if self._state == "deleting":
            self._progress = {"fraction": fraction, "name": name}
            self.changed.emit()

    @Slot()
    def stop(self) -> None:
        self._stop = True

