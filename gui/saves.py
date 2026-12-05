# Developed by @davdxpx
"""Saves (docs/plan/saves.md): every device's saves backed up on the PC, any backup put back on a device, through gui/adb.py only.

The store, in core.data_dir()/saves/:
    objects/<sha256>                        each file once, by its content
    <TITLE ID>/<serial>/<time>.json         one backup of a game on a device: {"files": {path: {sha256, size, time}}, ...}
    seen.json                               {serial: {title_id: {"id": the backup the PC last saw on the device or gave it,
                                                                 "no": a save from another device the user did not want there}}}
A path is relative to the app's saves/ folder: <TITLE ID>/..., <TITLE ID>_device/... (the device save), <TITLE ID>_user_<uid>/...
(the app's other users). These are the save's parts; each is backed up and put back whole.

Without Qt, on a thread (setup.md uses these names):
    backups(title_id) -> [dict]                          the backups of a game from every device, newest save first
    has_save(transport, package, title_id) -> bool        the device has a save of the game in the app's folder
    put(transport, package, title_id, backup) -> dict     the device's save is backed up, then the backup is written to <part>.tmp,
                                                          checked and swapped in
    last_played(serial) -> {title_id: time}               when each game's save last changed on the device, from its backups
    backup(transport, package, title_ids=None) -> [dict]  the saves that changed since the last backup
    offer(serial, title_id, was, now) -> dict | None      the "Continue on another device" question for a game, if one is due
Nothing here deletes anything on a device but a save part it replaces, after backing it up, and its own <part>.tmp.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shlex
import stat as st
import threading
import time
from pathlib import Path

import adb
import control
import peanuts_gui_win as core
import tasks
import transfers

DAYS_ALL, DAYS_DAILY = 7, 30  # every backup of the last 7 days, then one a day up to 30 days, then one a month
DIR_MODE, FILE_MODE = 0o2770, 0o660  # as the app makes its own folders and files: the app reaches them through the group
RE_PART = re.compile(r"^([0-9A-Fa-f]{16})(_[\w-]+)?$")  # a save part: no . in the name, unlike the app's .lock, .old, .pend1, .restore ...
_lock = threading.RLock()  # one change of the store at a time: a backup never meets a clean-up of unused files


class SaveError(adb.AdbError):
    """A backup or a restore that did not happen; the text is for the screen."""


class AppBuilding(SaveError):
    """The app builds a game on the device: nothing is backed up or put back until it is done."""


class Unreadable(SaveError):
    """adb may not read a file of the save: the app wrote it with its own group, in a folder without the setgid bit (seen on an AYN
    Thor). The PC cannot change that without writing on the device: the save is not backed up, and nothing is put in its place."""


# ---- The store ----


def store() -> Path:
    return core.data_dir() / "saves"


def objects() -> Path:
    return store() / "objects"


def _serial_dir(serial: str) -> str:
    return re.sub(r"[^\w.-]", "_", serial)


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("files"), dict) else None
    except (OSError, ValueError):
        return None


def records(title_id: str, serial: str = "") -> list[dict]:
    """The backups of a game (of one device, or of all), each with its "id" (<serial>/<time>), newest made first. A file that cannot be
    read is left out."""
    top = store() / title_id.upper()
    found = []
    for path in top.glob(f"{_serial_dir(serial) if serial else '*'}/*.json"):
        rec = _read(path)
        if rec:
            found.append({**rec, "id": f"{path.parent.name}/{path.stem}"})
    return sorted(found, key=lambda r: (r.get("made", 0), r["id"]), reverse=True)


def _load(title_id: str, ident: str) -> dict:
    if not re.fullmatch(r"[\w.-]+/[\w-]+", ident or "") or ".." in ident:
        raise SaveError("That backup is not known")
    rec = _read(store() / title_id.upper() / f"{ident}.json")
    if not rec:
        raise SaveError("That backup is no longer on the PC")
    return {**rec, "id": ident}


def _seen_all() -> dict:
    try:
        data = json.loads((store() / "seen.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def seen(serial: str) -> dict[str, dict]:
    """{title_id: {"id", "no"}}: the backup the PC last saw on the device or gave it, and the other device's save the user turned down."""
    return {t: e for t, e in (_seen_all().get(serial) or {}).items() if isinstance(e, dict)}


def see(serial: str, title_id: str, ident: str | None = None, no: str | None = None) -> None:
    """Notes the backup the device holds now (ident) or the save the user did not want on it (no)."""
    with _lock:
        data = _seen_all()
        entry = data.setdefault(serial, {}).setdefault(title_id.upper(), {})
        if ident is not None:
            entry["id"] = ident
        if no is not None:
            entry["no"] = no
        _write(store() / "seen.json", data)


def keep(times: list[float], now: float) -> set[float]:
    """The backup times the rule keeps: all of the last 7 days, then the newest of each day up to 30 days, then the newest of each month."""
    kept, days, months = set(), set(), set()
    for t in sorted(times, reverse=True):
        age, day = now - t, datetime.date.fromtimestamp(t)
        if age < DAYS_ALL * 86400:
            kept.add(t)
        elif age < DAYS_DAILY * 86400:
            if day not in days:
                days.add(day)
                kept.add(t)
        elif (day.year, day.month) not in months:
            months.add((day.year, day.month))
            kept.add(t)
    return kept


def prune(title_id: str, serial: str, now: float | None = None) -> None:
    """The keep rule for one game on one device, then the files no backup names any more. Only on the PC."""
    with _lock:
        recs = records(title_id, serial)
        kept = keep([r["made"] for r in recs], now or time.time())
        # the save a device holds now stays, whatever its age: "Continue on another device" compares with it
        held = {e.get("id") for d in _seen_all().values() if isinstance(d, dict) for t, e in d.items() if t == title_id.upper() and isinstance(e, dict)}
        for r in recs:
            if r["made"] not in kept and r["id"] not in held:
                (store() / title_id.upper() / f"{r['id']}.json").unlink(missing_ok=True)
        used = {f["sha256"] for path in store().glob("*/*/*.json") for f in (_read(path) or {}).get("files", {}).values()}
        for obj in objects().glob("*"):
            if re.fullmatch(r"[0-9a-f]{64}", obj.name) and obj.name not in used:
                obj.unlink(missing_ok=True)


def space() -> dict:
    """{"size" (bytes), "backups", "games"} of the store."""
    size = sum(p.stat().st_size for p in store().rglob("*") if p.is_file()) if store().is_dir() else 0
    recs = list(store().glob("*/*/*.json"))
    return {"size": size, "backups": len(recs), "games": len({p.parent.parent.name for p in recs})}


def backups(title_id: str) -> list[dict]:
    """The backups of a game from every device, newest save first: {"id", "title_id", "serial", "device" (its name on this PC),
    "made", "changed" (when the save last changed), "size", "count" (files), "why" ("" or "before": made before a save was put on it)}."""
    import devices  # its records give the devices' names

    names = {d["serial"]: d.get("name") or d["serial"] for d in devices.load(devices.devices_file())}
    out = []
    for r in records(title_id):
        files = r["files"].values()
        out.append({"id": r["id"], "title_id": title_id.upper(), "serial": r.get("serial", ""), "device": names.get(r.get("serial", ""), r.get("serial", "")),
                    "made": r.get("made", 0), "changed": r.get("changed", 0), "size": sum(f["size"] for f in files), "count": len(files), "why": r.get("why", "")})
    return sorted(out, key=lambda b: (b["changed"], b["made"]), reverse=True)


def last_played(serial: str) -> dict[str, float]:
    """{title_id: when its save last changed} on the device, from its backups."""
    out: dict[str, float] = {}
    for path in store().glob(f"*/{_serial_dir(serial)}/*.json"):
        rec = _read(path)
        if rec and RE_PART.match(path.parent.parent.name):
            tid = path.parent.parent.name.upper()
            out[tid] = max(out.get(tid, 0), rec.get("changed", 0))
    return out


# ---- The device ----


def saves_dir(package: str) -> str:
    return control.app_dir(package) + "/saves"


def serial_of(transport: str) -> str:
    """The device's own serial (ro.serialno): a device over Wi-Fi has its address as adb's name."""
    return adb.shell(transport, "getprop ro.serialno").out.strip() or transport


def app_builds(status: dict) -> bool:
    """status.json says the app builds or prepares a game."""
    return bool((status.get("build") or {}).get("running") or (status.get("job") or {}).get("state") == "running"
                or any(isinstance(r, dict) and r.get("state") == "building" for r in status.get("library") or []))


def picked(status: dict) -> set[str]:
    """The games whose save is in a folder picked in the app, as the app reports it (a library row's "picked"). Without the report the
    PC knows only the app's own saves/ folder: it never looks for a save anywhere else."""
    return {str(r.get("title_id", "")).upper() for r in status.get("library") or [] if isinstance(r, dict) and r.get("picked") is True}


def _ready(transport: str, package: str, fresh: bool = False) -> dict:
    """status.json, when no game runs and the app does not build. fresh: the app writes it anew first (a command, sent only when no game runs)."""
    if tasks.game_busy(transport, package):
        raise control.GameRunning("A game is running on the device. The PC waits until it is closed.")
    if fresh:
        try:
            control.send(transport, package, "status", timeout=15)
        except control.GameRunning:
            raise
        except adb.AdbError:  # no answer: the file as it is
            pass
    status = control.read_status(transport, package) or {}
    if app_builds(status):
        raise AppBuilding("The app is building a game on the device. The PC waits until it is done.")
    return status


def _parts(sync: adb.Sync, package: str) -> dict[str, list[str]]:
    """{title_id: the names of its save parts} in the app's saves/ folder."""
    found: dict[str, list[str]] = {}
    for name, mode, _size, _mtime in sync.listdir(saves_dir(package)):
        m = RE_PART.match(name)
        if m and st.S_ISDIR(mode):
            found.setdefault(m[1].upper(), []).append(name)
    return found


def _files(sync: adb.Sync, package: str, names: list[str]) -> dict[str, tuple[int, int]]:
    root = saves_dir(package)
    return {f"{n}/{rel}": v for n in sorted(names) for rel, v in (transfers._tree(sync, f"{root}/{n}") or {}).items()}


def has_save(transport: str, package: str, title_id: str) -> bool:
    with adb.Sync(transport) as sync:
        return bool(_files(sync, package, _parts(sync, package).get(title_id.upper(), [])))


def backup(transport: str, package: str, title_ids: list[str] | None = None, why: str = "", left: dict | None = None,
           looked: dict | None = None) -> list[dict]:
    """See the module's text. Raises control.GameRunning while a game runs and AppBuilding while the app builds, before anything is read.
    A game whose save is in a folder picked in the app is left out, and so is one adb may not read: left (when given) gets {title_id: why}.
    looked (when given) gets {title_id: the id of the backup that holds the device's save now}; seen.json notes it too.
    Returns the new backups (a save as it was at the last backup makes none)."""
    left = {} if left is None else left
    with _lock:
        status = _ready(transport, package)
        serial, skip, root = serial_of(transport), picked(status), saves_dir(package)
        wanted = {t.upper() for t in title_ids} if title_ids is not None else None
        made = []
        with adb.Sync(transport) as sync:
            for tid, names in sorted(_parts(sync, package).items()):
                if (wanted is not None and tid not in wanted) or tid in skip:
                    continue
                files = _files(sync, package, names)
                if files:
                    try:
                        rec, ident = _backup_one(transport, sync, root, serial, package, tid, files, why)
                    except Unreadable as e:  # the other games are still backed up
                        left[tid] = str(e)
                        continue
                    see(serial, tid, ident)
                    if looked is not None:
                        looked[tid] = ident
                    if rec:
                        made.append(rec)
        return made


def _backup_one(transport: str, sync: adb.Sync, root: str, serial: str, package: str, tid: str, files: dict, why: str) -> tuple[dict | None, str]:
    """(the new backup or None, the id of the backup that holds the save now)."""
    recs = records(tid, serial)
    # size and time first: a save as one of the device's backups holds it (also one put back on it) makes no new backup, and a file
    # as a backup knew it keeps its hash; only the others are hashed on the device
    held = next((r for r in recs if {p: (f["size"], f["time"]) for p, f in r["files"].items()} == files), None)
    if held:
        return None, held["id"]
    known: dict = {}
    for r in reversed(recs):  # the newest backup's word wins
        known.update(r["files"])
    shas = {p: known[p]["sha256"] for p, v in files.items() if p in known and (known[p]["size"], known[p]["time"]) == v}
    ask = [p for p in files if p not in shas]
    theirs = transfers._sha_on_device(transport, [f"{root}/{p}" for p in ask])
    missing = [p for p in ask if f"{root}/{p}" not in theirs]
    if missing:
        said = adb.shell(transport, shlex.join(["sha256sum", f"{root}/{missing[0]}"])).err
        if "Permission denied" in said:
            raise Unreadable(f"adb may not read {missing[0]} on the device (Permission denied)")
        raise SaveError(f"{missing[0]} could not be read on the device")
    objects().mkdir(parents=True, exist_ok=True)
    for p in ask:
        sha = theirs[f"{root}/{p}"]
        obj = objects() / sha
        if not obj.is_file():
            new = obj.with_name(sha + ".new")
            sync.pull(f"{root}/{p}", new)
            if transfers.sha256(new) != sha:
                new.unlink(missing_ok=True)
                raise SaveError(f"{p} changed while it was read. It is backed up next time")
            os.utime(new, (files[p][1], files[p][1]))  # put back on a device, it keeps the time it had
            os.replace(new, obj)
        shas[p] = sha
    entry = {p: {"sha256": shas[p], "size": files[p][0], "time": files[p][1]} for p in sorted(files)}
    if control.game_running(transport, package):  # a game started meanwhile: what was read may be half a save
        raise control.GameRunning("A game started on the device. The PC backs up its save after it is closed.")
    same = next((r for r in recs if {p: f["sha256"] for p, f in r["files"].items()} == shas), None)
    if same:  # touched, not changed: no new backup, the files' new times are noted in the backup that holds it
        _write(store() / tid / f"{same['id']}.json", {**{k: v for k, v in same.items() if k != "id"}, "files": entry})
        return None, same["id"]
    now = time.time()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    folder = store() / tid / _serial_dir(serial)
    n, name = 1, stamp
    while (folder / f"{name}.json").exists():
        n += 1
        name = f"{stamp}-{n}"
    rec = {"title_id": tid, "serial": serial, "package": package, "made": now, "changed": max(f["time"] for f in entry.values()), "why": why, "files": entry}
    _write(folder / f"{name}.json", rec)
    see(serial, tid, f"{folder.name}/{name}")  # before the keep rule, which spares the save a device holds
    prune(tid, serial, now)
    return {**rec, "id": f"{folder.name}/{name}"}, f"{folder.name}/{name}"


def put(transport: str, package: str, title_id: str, backup_: dict | str) -> dict:
    """See the module's text. backup_ is one of backups(title_id) (or its "id"). Returns {"title_id", "from" (its id), "before" (the id of
    the backup of the device's save made first, "" when that save was backed up already or there was none), "parts"}."""
    tid = title_id.upper()
    with _lock:
        rec = _load(tid, backup_["id"] if isinstance(backup_, dict) else backup_)
        status = _ready(transport, package, fresh=True)
        if tid in picked(status):
            raise SaveError("This game's save is in a folder picked in the app. The PC does not write there")
        root = saves_dir(package)
        parts = sorted({p.split("/", 1)[0] for p in rec["files"]})
        for p, f in rec["files"].items():
            m = RE_PART.match(p.split("/", 1)[0])
            if not m or m[1].upper() != tid or "/" not in p:
                raise SaveError(f"The backup holds {p}, which is not a save of this game")
            part, rel = p.split("/", 1)
            transfers.device_path(f"{root}/{part}.tmp/{rel}", depth=9)
            obj = objects() / f["sha256"]
            if not obj.is_file() or transfers.sha256(obj) != f["sha256"]:
                raise SaveError("This backup is damaged on the PC. Pick another one")
        with adb.Sync(transport) as sync:
            had_root = bool(sync.stat(root))
            names = [n for n, *_ in sync.listdir(root)] if had_root else []
        # the app's own unfinished change to this save (its journal beside it): the game's next start finishes it, over what the PC would put
        stuck = [n for n in names if n.upper().startswith(tid) and "." in n and not n.endswith((".lock", ".tmp"))]
        if stuck:
            raise SaveError("The app did not finish its last change to this save. Start the game once on the device, then try again")

        left: dict = {}
        before = backup(transport, package, [tid], why="before", left=left)  # the device's save first: if that fails, nothing is put
        if tid in left:
            raise SaveError(f"The device's save could not be backed up first, so nothing was put on it. {left[tid]}")

        tmps = [f"{root}/{part}.tmp" for part in parts]
        dirs = set(tmps)  # every folder the copy makes, each given the app's mode
        for p in rec["files"]:
            part, *sub = p.split("/")[:-1]
            dirs |= {"/".join([f"{root}/{part}.tmp", *sub[:i]]) for i in range(1, len(sub) + 1)}
        dirs = sorted(dirs)
        transfers._sh(transport, ["rm", "-rf", *tmps], ["mkdir", "-p", *dirs], ["chmod", oct(DIR_MODE)[2:], *([root] if not had_root else []), *dirs])
        at = {p: "{}/{}.tmp/{}".format(root, *p.split("/", 1)) for p in sorted(rec["files"])}  # where each file is written
        with adb.Sync(transport) as sync:
            for p, remote in at.items():
                sync.push(objects() / rec["files"][p]["sha256"], remote, mode=FILE_MODE)
            there = {f"{part}/{rel}": v for part in parts for rel, v in (transfers._tree(sync, f"{root}/{part}.tmp") or {}).items()}
        remotes = list(at.values())
        for i in range(0, len(remotes), 40):  # adbd leaves a pushed file 644 on shared storage: the app could not write it in place
            transfers._sh(transport, ["chmod", oct(FILE_MODE)[2:], *remotes[i:i + 40]])
        wrong = sorted(set(there) ^ set(rec["files"])) + [p for p, f in rec["files"].items() if p in there and there[p][0] != f["size"]]
        sums = transfers._sha_on_device(transport, remotes)
        wrong += [p for p, f in rec["files"].items() if sums.get(at[p]) != f["sha256"]]
        if wrong:
            raise SaveError(f"The copy on the device is not right ({', '.join(sorted(set(wrong))[:3])}). Nothing was replaced")
        if tasks.game_busy(transport, package):
            raise control.GameRunning("A game started on the device. Nothing was replaced.")
        swaps = [(["rm", "-rf", f"{root}/{part}"], ["mv", f"{root}/{part}.tmp", f"{root}/{part}"]) if part in names
                 else (["mv", f"{root}/{part}.tmp", f"{root}/{part}"],) for part in parts]
        for commands in swaps:
            transfers._sh(transport, *commands)
        see(serial_of(transport), tid, rec["id"])  # the device holds the given save now
        return {"title_id": tid, "from": rec["id"], "before": before[0]["id"] if before else "", "parts": parts}


def _content(rec: dict) -> dict:
    return {p: f["sha256"] for p, f in rec["files"].items()}


def offer(serial: str, title_id: str, was: dict | None, now: str) -> dict | None:
    """"Continue on another device" for a game whose save on the device is held by backup now, the PC having known was (its seen()
    entry from before this look). Another device moved on: its save (the backup the PC last saw there or gave it) differs from the one
    the PC knew here and changed after it. Returns None, or {"title_id", "serial", "kind", "theirs" (a backups() row), "mine" (a
    backups() row, for "both")}: kind "one" when the device's save is still the one the PC knew, "both" when it changed too.
    Nothing is offered without a save the PC knew here, nor for a save the user turned down there."""
    tid = title_id.upper()
    if not was or not was.get("id"):
        return None
    rows = {b["id"]: b for b in backups(tid)}
    recs = {r["id"]: r for r in records(tid)}
    known, mine = recs.get(was["id"]), recs.get(now)
    if not known or not mine:
        return None
    theirs = [recs[e["id"]] for s, d in _seen_all().items() if s != serial and isinstance(d, dict)
              for t, e in d.items() if t == tid and isinstance(e, dict) and e.get("id") in recs]
    theirs = [r for r in theirs if _content(r) != _content(known) and _content(r) != _content(mine) and r.get("changed", 0) > known.get("changed", 0)]
    if not theirs:
        return None
    newest = max(theirs, key=lambda r: (r.get("changed", 0), r.get("made", 0)))
    if newest["id"] == was.get("no"):
        return None
    moved = _content(mine) != _content(known)
    return {"title_id": tid, "serial": serial, "kind": "both" if moved else "one", "theirs": rows[newest["id"]], "mine": rows[now] if moved else None}


# ---- Words ----


def when(t: float, now: float | None = None) -> str:
    """"Today 14:02", "Yesterday 21:10", "3 Dec 14:02", "3 Dec 2025 14:02"."""
    day, today = datetime.date.fromtimestamp(t), datetime.date.fromtimestamp(now or time.time())
    hm = time.strftime("%H:%M", time.localtime(t))
    if day == today:
        return f"Today {hm}"
    if (today - day).days == 1:
        return f"Yesterday {hm}"
    return f"{day.day} {day.strftime('%b')}{'' if day.year == today.year else f' {day.year}'} {hm}"


def size_words(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def question(device: str, game: str, current: float | None, chosen: dict, now: float | None = None) -> str:
    """The restore question. current: when the device's save last changed (None: it has none)."""
    low = lambda t: (lambda w: w[0].lower() + w[1:])(when(t, now))  # noqa: E731
    source = f"the {chosen['device']}'s"
    if current is None:
        return f"Put {source} save of {game} from {low(chosen['changed'])} on the {device}?"
    return (f"Replace the {device}'s save of {game} (changed {low(current)}) with {source} from {low(chosen['changed'])}? "
            f"The {device}'s save stays in the backups.")


def continue_words(device: str, game: str, o: dict, now: float | None = None) -> dict:
    """The words of an offer(): {"title", "detail", "rows" ([{id, title, value}], for "both")}."""
    low = lambda t: (lambda w: w[0].lower() + w[1:])(when(t, now))  # noqa: E731
    theirs, mine = o["theirs"], o.get("mine")
    if o["kind"] == "one":
        return {"title": f"Continue {game} where you left it on the {theirs['device']} ({low(theirs['changed'])})?",
                "detail": f"The {device}'s save is backed up first and stays in the backups.", "rows": []}
    return {"title": f"Which save of {game} goes on the {device}?",
            "detail": "It was played on both since the PC last saw it. The other one stays a backup.",
            "rows": [{"id": theirs["id"], "title": f"The {theirs['device']}'s", "value": f"Changed {low(theirs['changed'])}"},
                     {"id": mine["id"], "title": f"The {device}'s own", "value": f"Changed {low(mine['changed'])} · Stays as it is"}]}


try:
    from PySide6.QtCore import Property, QObject, Signal, Slot
except ImportError:  # the functions above need no Qt
    QObject = object


class Saves(QObject):
    """backend.saves: backups when the hub says a device settled (it was read and no game runs), a game's Saves list, the restore and
    Settings › Saves. The device work runs on the backend's threads."""

    changed = Signal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.b, self.hub = backend, backend.hub
        self.working: set[str] = set()  # devices with a backup or a restore running
        self.waiting: set[str] = set()  # devices whose backup waits for the app's build to end (tried again at each read of the device)
        self.picked: dict[str, set[str]] = {}  # serial -> games whose save is in a folder picked in the app
        self.unreadable: dict[str, dict[str, str]] = {}  # serial -> {title_id: why}: saves adb may not read
        self._summary: dict = {}
        self._busy = ""
        self.offers: list[dict] = []  # "Continue on another device" questions waiting, the first one shown
        self.hub.settled.connect(self.settled)
        self.hub.found.connect(self._found)
        self.count()

    summary = Property("QVariantMap", lambda self: self._summary, notify=changed)
    busy = Property(str, lambda self: self._busy, notify=changed)  # "put" while a save is put on a device
    offer = Property("QVariantMap", lambda self: self.offers[0] if self.offers else {}, notify=changed)  # the question shown now

    @Slot(str, str, str)
    def settled(self, serial: str, transport: str, package: str) -> None:
        if self.b.prefs.get("backupSaves", "on") == "on":
            self._backup(serial, transport, package)

    def _found(self, serial: str) -> None:
        transport, record = self.hub._transport(serial), self.hub.records.get(serial)
        if serial in self.waiting and transport and record and record.get("app"):
            self._backup(serial, transport, record["app"])

    def _backup(self, serial: str, transport: str, package: str) -> None:
        if serial in self.working:
            return
        self.working.add(serial)
        carry_on = self.b.prefs.get("continueSaves", "on") == "on"

        def work():
            left, looked = {}, {}
            dev = serial_of(transport) if carry_on else ""
            was = seen(dev) if dev else {}
            made = backup(transport, package, left=left, looked=looked)
            offers = [o for tid, ident in sorted(looked.items()) if (o := offer(dev, tid, was.get(tid), ident))] if dev else []
            return made, picked(control.read_status(transport, package) or {}), left, offers

        def then(got) -> None:
            self.working.discard(serial)
            if isinstance(got, (control.GameRunning, AppBuilding)):
                self.waiting.add(serial)
            elif isinstance(got, Exception):
                self.waiting.discard(serial)
                self.b.log.add(f"[ERROR] Save backup of {self.hub.records.get(serial, {}).get('name', serial)}: {got}")
            else:
                self.waiting.discard(serial)
                self.picked[serial], self.unreadable[serial] = got[1], got[2]
                self._ask(serial, got[3])
            self.count()

        self.b._work(work, then)

    def _ask(self, serial: str, offers: list[dict]) -> None:
        """Queues the "Continue on another device" questions of a device that settled. Nothing is put until the user says yes."""
        record = self.hub.records.get(serial, {})
        names = {g.get("title_id"): g.get("name") for g in (record.get("inventory") or {}).get("games", []) if isinstance(g, dict)}
        for o in offers:
            if any(q["serial"] == serial and q["title_id"] == o["title_id"] for q in self.offers):
                continue
            words = continue_words(record.get("name", "device"), names.get(o["title_id"]) or o["title_id"], o)
            self.offers.append({**words, "serial": serial, "device": o["serial"], "title_id": o["title_id"], "kind": o["kind"],
                                "theirs": o["theirs"]["id"], "name": record.get("name", "device")})

    @Slot(str)
    def carryOn(self, ident: str) -> None:
        """The answer to the question shown: ident is the save to put on the device; "" (Not now) or the device's own save puts nothing,
        and the other device's save is not offered there again until it changes."""
        if not self.offers:
            return
        q = self.offers.pop(0)
        if ident == q["theirs"]:
            self.put(q["serial"], q["title_id"], ident)
        else:
            self.b._work(lambda: see(q["device"], q["title_id"], no=q["theirs"]), lambda _got: None)
        self.changed.emit()

    @Slot()
    def count(self) -> None:
        def then(got) -> None:
            if not isinstance(got, Exception):
                n, games = got["backups"], got["games"]
                words = "No backups yet" if not n else (f"{size_words(got['size'])} · {n} backup{'s' if n != 1 else ''} of "
                                                        f"{games} game{'s' if games != 1 else ''}")
                self._summary = {**got, "words": words}
            self.changed.emit()

        self.b._work(space, then)

    @Slot(str, str, result="QVariantMap")
    def forGame(self, serial: str, title_id: str) -> dict:
        """The Saves list of a game on a device: {"rows": [{id, title, value, why}], "picked": the save is in a folder picked in the app,
        "unreadable": why adb may not read the device's save ("" when it can)}.
        shortcut: reads the game's backup records on the window's thread (a few small files); move it to a thread if a game gets hundreds."""
        rows = [{"id": b["id"], "title": f"{when(b['changed'])}, {b['device']}",
                 "value": f"{size_words(b['size'])} · {b['count']} file{'s' if b['count'] != 1 else ''}" + (" · Kept before a save was put on it" if b["why"] == "before" else "")}
                for b in backups(title_id)]
        return {"rows": rows, "picked": title_id.upper() in self.picked.get(serial, set()),
                "unreadable": self.unreadable.get(serial, {}).get(title_id.upper(), "")}

    @Slot(str, str, str, str, result=str)
    def ask(self, serial: str, title_id: str, game: str, ident: str) -> str:
        """The restore question for one of forGame's rows."""
        chosen = next((b for b in backups(title_id) if b["id"] == ident), None)
        if not chosen:
            return ""
        inv = self.b.watch.last.get(serial) or {}
        save = next((g.get("save") for g in inv.get("games", []) if g["title_id"] == title_id.upper()), None)
        device = self.hub.records.get(serial, {}).get("name", "device")
        return question(device, game, save["time"] if save else None, chosen)

    @Slot(str, str, str)
    def put(self, serial: str, title_id: str, ident: str) -> None:
        """Put this save on the device, after its question."""
        transport, record = self.hub._transport(serial), self.hub.records.get(serial)
        if not transport or not record or self._busy or serial in self.working:
            return
        name = record.get("name", "device")
        self._busy = "put"
        self.working.add(serial)
        self.changed.emit()

        def then(got) -> None:
            self._busy = ""
            self.working.discard(serial)
            if isinstance(got, control.GameRunning):
                self.b.toast.emit("A game is running on the device. Close it first")
            elif isinstance(got, AppBuilding):
                self.b.toast.emit("The app is building a game. Try again once it is done")
            elif isinstance(got, Exception):
                self.b.toast.emit(f"The save was not put on the {name}. {str(got).rstrip('.')}")
            else:
                self.b.toast.emit(f"The save is on the {name}")
                self.b.watch.lookAgain(serial)  # its game's save time, and a backup of the save it has now
            self.count()

        self.b._work(lambda: put(transport, record["app"], title_id, ident), then)
