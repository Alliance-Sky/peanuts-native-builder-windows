# Developed by @davdxpx
"""The library: every pack the builder made, whether it is still up to date, and what can be done with it (docs/specs/library.md)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from PySide6.QtCore import Property, QObject, QSize, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QImage

import peanuts_gui_win as core
import transfers
from builder_app import Covers  # builder_app loads this module only once it is loaded itself


# ---- Records, without a window ----


def library_file() -> Path:
    return core.data_dir() / "library.json"


def covers_dir() -> Path:
    return core.data_dir() / "covers"


def load(path: Path) -> tuple[list[dict], bool]:
    """(the records, whether the file was there). A file that cannot be read is set aside as <name>.broken and the library starts empty."""
    if not path.is_file():
        return [], False
    try:
        packs = json.loads(path.read_text(encoding="utf-8"))["packs"]
        if not isinstance(packs, list) or not all(isinstance(p, dict) and p.get("id") and p.get("pack") for p in packs):
            raise ValueError("not a list of packs")
        return packs, True
    except (OSError, ValueError, KeyError, TypeError):
        try:
            os.replace(path, path.with_name(path.name + ".broken"))
        except OSError:
            pass
        return [], True


def save(path: Path, packs: list[dict]) -> None:
    """Written whole to a file beside it, then put in its place, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"packs": packs}, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def profile_hash(repo_dir: Path, app: str) -> str:
    """One hash of every file of the game's profile (dm/games/<app>/); "" without a profile."""
    folder = repo_dir / "dm" / "games" / app
    if not app or not folder.is_dir():
        return ""
    h = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(f.relative_to(folder).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def same_folder(a: str, b: str) -> bool:
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def record_from(built: dict, repo_dir: Path) -> dict:
    """A record from Backend.packBuilt, with what the library needs to judge it later."""
    return {
        **{k: built.get(k) for k in ("app", "name", "version", "kind", "inputs", "pack", "game", "options", "took", "finished", "builder", "peanuts")},
        "dlc": int(built.get("dlc") or 0),
        "id": uuid.uuid4().hex,
        "profile": profile_hash(repo_dir, built.get("app", "")),
        "size": None,
        "stamp": None,
    }


def add(packs: list[dict], record: dict) -> list[dict]:
    """The same game (app, version and DLC) into the same pack folder replaces its record; a different folder is a second one. Newest first."""
    def same(p: dict) -> bool:
        return (p.get("app"), p.get("version"), p.get("dlc", 0)) == (record["app"], record["version"], record["dlc"]) and same_folder(p["pack"], record["pack"])

    return [record, *(p for p in packs if not same(p))]


def judge(record: dict, repo_dir: Path, peanuts: str) -> tuple[str, str]:
    """(state, why): ready, old (out of date) or missing."""
    if not Path(record["pack"]).is_dir():
        return "missing", "The pack folder is gone. It was moved or deleted outside the builder."
    if record.get("profile") is not None and record.get("app") and profile_hash(repo_dir, record["app"]) != record["profile"]:
        return "old", "New profile since you built it"
    if record.get("peanuts") and peanuts and record["peanuts"] != peanuts:
        return "old", f"Built for Peanuts Native {record['peanuts']}"
    return "ready", ""


def folder_size(folder: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def measure(record: dict) -> dict:
    """The record with its size on disk; kept until the pack changes.
    shortcut: the folder's own time only moves when a file right in it changes, a deeper change keeps the old size until the next build"""
    try:
        stamp = os.stat(record["pack"]).st_mtime
    except OSError:
        return record
    if record.get("stamp") == stamp and record.get("size") is not None:
        return record
    return {**record, "size": folder_size(Path(record["pack"])), "stamp": stamp}


def gone_inputs(record: dict) -> list[str]:
    return [p for p in record.get("inputs") or [] if not Path(p).exists()]


def delete_pack(record: dict) -> None:
    """Deletes the pack folder only; never a game file or a folder the pack was built from."""
    pack = Path(record["pack"])
    own = [record.get("game") or "", *(record.get("inputs") or [])]
    for p in own:
        if p and (same_folder(p, str(pack)) or Path(os.path.abspath(p)).is_relative_to(os.path.abspath(pack))):
            raise ValueError("The pack folder holds the game files it was built from, it is not deleted")
    if not (pack / "pack.tsv").is_file() and pack.name != "android-pack":
        raise ValueError(f"{pack} does not look like a pack, it is not deleted")
    shutil.rmtree(pack)


def find_old_packs(output: str, repo_dir: Path) -> list[dict]:
    """Packs built before the library: <titleID>-work/android-pack folders in the save folder that can be named."""
    if not output or not Path(output).is_dir():
        return []
    names = {g["app"]: g["name"] for g in core.list_games(repo_dir)}
    found = []
    for pack in sorted(Path(output).glob("*-work/android-pack")):
        app = pack.parent.name[: -len("-work")].upper()
        nups = sorted(Path(output).glob(f"*[[]{app}[]]*.nup"))
        name = names.get(app) or (core.clean_game_folder_name(nups[0]) if nups else "")
        if not re.fullmatch(r"[0-9A-F]{16}", app) or not name or not pack.is_dir():
            continue
        tags = core.RE_TAG.findall(nups[0].stem) if nups else []
        number = next((t.strip()[2:-1] for t in tags if t.strip()[1:2] == "v" and t.strip()[2:-1].isdigit()), "")
        found.append({
            "id": uuid.uuid4().hex, "app": app, "name": name, "kind": "nup" if nups else "",
            "version": core.profile_builds(repo_dir, app).get(int(number), f"v{number}") if number else "",
            "dlc": 0, "inputs": [str(nups[0])] if nups else [], "pack": str(pack), "game": str(nups[0]) if nups else "",
            "options": {}, "took": None, "finished": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(pack.stat().st_mtime)),
            "builder": "", "peanuts": "", "profile": None, "size": None, "stamp": None, "before": True,
        })
    return found


def save_cover(app: str, candidates: list[Path]) -> None:
    """The game's picture into covers/<app>.png (the Build page's covers live in a temporary folder that goes away)."""
    for c in candidates:
        if app and c.is_file() and not QImage(str(c)).isNull():
            covers_dir().mkdir(parents=True, exist_ok=True)
            shutil.copyfile(c, covers_dir() / f"{app}.png")
            return


def when(finished: str) -> str:
    try:
        t = time.strptime(finished, "%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError):
        return ""
    return time.strftime("%d %b %Y, %H:%M", t).lstrip("0")


def took_words(seconds) -> str:
    if not isinstance(seconds, (int, float)):
        return ""
    s = int(seconds)
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


# ---- In the window ----


class Library(QObject):
    """What the Library tab shows and starts. Its work runs on the backend's threads and comes back on the window's."""

    packsChanged = Signal()
    busyChanged = Signal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.backend = backend
        self._busy = ""  # "": nothing runs; copy, export, remove
        self._copying: dict = {}  # the copy to the phone: done, total, words
        self._cover_number = 0
        self._records, existed = load(library_file())
        if not existed:  # the first start: the packs built before the library, once
            self._records = find_old_packs(backend._prefs["output"], backend.repo_dir)
            self._save()
        self._states: dict[str, tuple[str, str]] = {}
        self._profiles_state = ""
        self._moves = Moves(self)
        backend.packBuilt.connect(self.add)
        backend.profilesChanged.connect(self._profiles_changed)

    busy = Property(str, lambda self: self._busy, notify=busyChanged)
    moves = Property(QObject, lambda self: self._moves, constant=True)
    copyingChanged = Signal()
    copying = Property("QVariantMap", lambda self: self._copying, notify=copyingChanged)

    @Property("QVariantList", notify=packsChanged)
    def packs(self) -> list:
        out = []
        for r in self._records:
            state, why = self._states.get(r["id"], ("missing", "") if not Path(r["pack"]).is_dir() else ("ready", ""))
            cover = covers_dir() / f"{r['app']}.png" if r.get("app") else None
            out.append({
                "id": r["id"], "app": r.get("app", ""), "name": r.get("name") or r.get("app", ""), "version": r.get("version") or "",
                "dlc": r.get("dlc", 0), "finished": r.get("finished") or "", "when": when(r.get("finished")),
                "took": took_words(r.get("took")), "state": state, "why": why, "pack": r["pack"], "game": r.get("game") or "",
                "builder": r.get("builder") or "", "peanuts": r.get("peanuts") or "", "before": bool(r.get("before")),
                "size": size_words(r["size"]) if r.get("size") is not None else "",
                "cover": f"image://shelf/{r['app']}/{self._cover_number}" if cover and cover.is_file() else "",
            })
        return out

    def _save(self) -> None:
        try:
            save(library_file(), self._records)
        except OSError as exc:
            self.backend.log.add(f"[ERROR] The library could not be saved: {exc}")

    def _record(self, ident: str) -> dict | None:
        return next((r for r in self._records if r["id"] == ident), None)

    def _set_busy(self, value: str) -> None:
        self._busy = value
        self.busyChanged.emit()

    # -- records --

    @Slot("QVariantMap")
    def add(self, built: dict) -> None:
        record = record_from(dict(built), self.backend.repo_dir)
        app = record["app"]
        save_cover(app, [Path(self.backend._cover_dir.name) / f"{app}.png", Path(record["game"] or "").with_suffix(".png")])
        self._cover_number += 1
        self._records = add(self._records, record)
        self._states[record["id"]] = ("ready", "")
        self._save()
        self.packsChanged.emit()

    @Slot()
    def refresh(self) -> None:
        """When the tab opens and after Update profiles: out of date, missing, and sizes, worked out on a thread."""
        records, repo, peanuts = [dict(r) for r in self._records], self.backend.repo_dir, self.backend.version

        def work():
            measured = [measure(r) for r in records]
            return measured, {r["id"]: judge(r, repo, peanuts) for r in measured}

        def then(got) -> None:
            if isinstance(got, Exception):
                return
            measured, states = got
            sizes = {r["id"]: (r.get("size"), r.get("stamp")) for r in measured}
            changed = False
            for r in self._records:  # records added or removed meanwhile stay as they are
                if r["id"] in sizes and (r.get("size"), r.get("stamp")) != sizes[r["id"]]:
                    r["size"], r["stamp"] = sizes[r["id"]]
                    changed = True
            self._states.update(states)
            if changed:
                self._save()
            self.packsChanged.emit()

        self.backend._work(work, then)

    def _profiles_changed(self) -> None:
        state = self.backend.profiles.get("state", "")
        if state == "done" and self._profiles_state != "done":
            self.refresh()
        self._profiles_state = state

    # -- actions --

    @Slot(str)
    def copyToPhone(self, ident: str) -> None:
        record = self._record(ident)
        if not record or self._busy or self.backend._job:
            return
        b = self.backend
        self._set_busy("copy")
        b.log.add(f"Copying to the phone: {record['pack']}")

        def shown(p: dict) -> None:
            words = transfers.speed_words(p) or ("Checking what is on the phone" if p["step"] == "check" else "")
            b._call.emit(lambda: self._set_copying({"done": p["done"], "total": p["total"], "words": words}))

        def work():
            adb_exe = shutil.which("adb", path=core.tool_env(b.repo_dir).get("PATH"))
            game = record.get("game") or ""
            return transfers.to_phone(b.options.get("serial", ""), Path(record["pack"]), Path(game) if game and Path(game).exists() else None,
                                      Path(adb_exe) if adb_exe else None, progress=shown)

        def then(got) -> None:
            self._set_busy("")
            self._set_copying({})
            if isinstance(got, Exception):
                b.log.add(f"[ERROR] {got}")
                b.toast.emit(f"The pack was not copied. {got}" if isinstance(got, transfers.TransferError)
                             else "The pack was not copied. Check the cable and that USB debugging is allowed")
            else:
                b.log.add(f"Copied {got['files']} changed files ({transfers.size_words(got['sent'])}) in {got['took']:.0f} s.")
                b.toast.emit("Copied to the phone" + (f". {got['note']}" if got.get("note") else ""))

        b._work(work, then)

    def _set_copying(self, value: dict) -> None:
        self._copying = value
        self.copyingChanged.emit()

    @Slot(str, "QVariant")
    def exportTo(self, ident: str, url) -> None:
        record = self._record(ident)
        targets = [os.path.normpath(QUrl(url).toLocalFile())] if QUrl(url).isLocalFile() else []
        if not record or not targets or self._busy:
            return
        self._set_busy("export")

        def then(got) -> None:
            self._set_busy("")
            if isinstance(got, Exception):
                self.backend.log.add(f"[ERROR] Export failed: {got}")
                self.backend.toast.emit("The export did not finish")
            else:
                self.backend.toast.emit(f"Exported to {got}")

        self.backend._work(lambda: core.export_for_phone(record.get("game") or "", record["pack"], targets[0]), then)

    @Slot(str)
    def showFolder(self, ident: str) -> None:
        record = self._record(ident)
        folder = Path(record["pack"]) if record else None
        while folder and not folder.is_dir() and folder.parent != folder:
            folder = folder.parent  # a pack that is gone: the nearest folder that is still there
        if folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    @Slot(str, result="QVariantList")
    def buildAgain(self, ident: str) -> list:
        """Puts the files it was built from on the Build page; the files that are gone instead, when some are."""
        record = self._record(ident)
        if not record:
            return []
        gone = gone_inputs(record)
        if not gone:
            self.backend.addFiles([QUrl.fromLocalFile(p) for p in record.get("inputs") or []])
        return gone

    @Slot(str, bool)
    def remove(self, ident: str, delete: bool) -> None:
        record = self._record(ident)
        if not record or self._busy:
            return

        def then(got) -> None:
            self._set_busy("")
            if isinstance(got, Exception):
                self.backend.toast.emit(f"The pack was not deleted. {got}")
                return
            self._records = [r for r in self._records if r["id"] != ident]
            self._save()
            self.packsChanged.emit()
            self.backend.toast.emit("Pack deleted" if delete else "Removed from the library")

        if not delete:
            then(None)
            return
        self._set_busy("remove")
        self.backend._work(lambda: delete_pack(record), then)


class Moves(QObject):
    """Move to the PC (docs/plan/transfers.md): pull game files, check them on both sides, and only then ask whether they
    go from the device. The device's games call start(); the window shows question and calls answer()."""

    changed = Signal()

    def __init__(self, library: Library) -> None:
        super().__init__(library)
        self.backend = library.backend
        self._state: dict = {}  # busy, question, detail, serial, package, name, moved

    state = Property("QVariantMap", lambda self: {k: v for k, v in self._state.items() if k != "moved"}, notify=changed)

    def folder(self) -> Path:
        """Where moved games go: Moved from devices, beside the library's packs."""
        return Path(self.backend._prefs["output"] or core.data_dir()) / "Moved from devices"

    def _set(self, **values) -> None:
        self._state = {**self._state, **values}
        self.changed.emit()

    @Slot(str, str, str, "QVariantList")
    def start(self, serial: str, package: str, name: str, paths: list) -> None:
        if self._state.get("busy"):
            return
        self._state = {"busy": "move", "serial": serial, "package": package, "name": name}
        self.changed.emit()

        def shown(p: dict) -> None:
            self.backend._call.emit(lambda: self._set(words=transfers.speed_words(p)))

        def then(got) -> None:
            if isinstance(got, Exception):
                self._state = {}
                self.changed.emit()
                self.backend.toast.emit(f"Nothing was moved. {got}")
                return
            failed = [Path(o["device"]).name for o in got if not o["ok"]]
            if not any(o["ok"] for o in got):
                self._state = {}
                self.changed.emit()
                self.backend.toast.emit("The copies on the PC did not check out. The files stay on the device")
                return
            self._set(busy="", words="", moved=got, question=transfers.removal_question(got, name),
                      detail=(f"{', '.join(failed)} did not check out and stays on {name}. " if failed else "")
                      + f"The PC's copy is in {self.folder()}.")

        self.backend._work(lambda: transfers.move_to_pc(serial, [str(p) for p in paths], self.folder(), progress=shown, name=name), then)

    @Slot(bool)
    def answer(self, remove: bool) -> None:
        moved, st = self._state.get("moved") or [], self._state
        self._state = {}
        self.changed.emit()
        if not remove:
            return
        items = [{"path": o["device"], "size": o["size"], "mtime": o["mtime"]} for o in moved if o["ok"]]

        def then(got) -> None:
            if isinstance(got, Exception):
                self.backend.toast.emit(f"Nothing was removed. {got}")
            else:
                self.backend.toast.emit(f"Removed {len(got)} game files from {st['name']}")

        self.backend._work(lambda: transfers.remove(st["serial"], st["package"], items), then)


def size_words(n: int) -> str:
    return f"{n / 1073741824:.1f} GB" if n >= 107374182 else f"{max(1, round(n / 1048576))} MB"


class Shelf(Covers):
    """image://shelf/<app>/<number>/<radius>: a cover the library kept, with the Build page's round corners."""

    def requestImage(self, ident: str, size: QSize, requested: QSize) -> QImage:
        app, _, rest = ident.partition("/")
        self.picture = QImage(str(covers_dir() / f"{app}.png"))
        return super().requestImage(rest, size, requested)
