# Developed by @davdxpx
"""Copies to and from devices (docs/plan/transfers.md), through gui/adb.py only and without Qt: call these on a thread.

    copy_game(serial, package, pack, game=None, *, progress=None, stop=None, battery_ok=False, scan=True, name="the device") -> dict
        The pack, and the game (.nup with its icon, or a dump's base/exefs, newest updates/<V> and dlc) to the places the app
        reads, which it asks the app for first (status). Returns {"title_id", "sent" (bytes), "files" (sent), "took" (s),
        "speed" (bytes/s), "places", "scanned", "asked" (the app answered status), "note" (words for the screen, "" or why
        the pack went beside the game)}.
    remove(serial, package, items, *, status=None) -> list[str]
        Removes confirmed items ({"path", "size", "mtime"} as stat gave them when the user confirmed), each by its exact path
        and only while it is still exactly as it was. Returns the paths removed.
    move_to_pc(serial, paths, folder, *, progress=None, stop=None, name="the device") -> list[dict]
        Pulls game files into folder and checks each one's SHA-256 on both sides. Removes nothing on the device: the caller
        asks removal_question(...) and then calls remove() with the files whose "ok" is true.
    forget(serial, title_id)
        Drops a game's copy record (the inventory calls it when the game is gone from the device).

progress gets {"step", "done", "total", "speed", "left", "file"}: bytes so far and in all, bytes/s, seconds left (None while
unknown). stop() true raises Stopped at the next block. Errors are TransferError with words for the screen; GameRunning from
control when a game runs on the device.
"""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import stat as st
import time
from pathlib import Path
from typing import Callable

import adb
import control
import peanuts_gui_win as core

DEVICE_ROOT = "/sdcard/Peanut Roms"  # the app's game folder when it names none, as push-pack.py
GAME_FILES = (".nsp", ".xci", ".nsz", ".xcz")
ROOM = 1.05  # the space a copy needs: what it writes plus 5 %
BIG = 1024 ** 3  # a copy above this asks first on a low battery
LOW = 20
SPEED_FROM = 64 * 1024 ** 2  # a copy sending less measures adb's start and the checks more than the cable: it keeps the speed it had


class TransferError(Exception):
    """A copy, move or removal that did not happen; the text is for the screen."""


class Stopped(TransferError):
    pass


class NoRoom(TransferError):
    def __init__(self, needed: int, where: str) -> None:
        super().__init__(f"Needs {size_words(needed)} more on {where}")
        self.needed = needed


class LowBattery(TransferError):
    """Copies over 1 GB to a device below 20 % that is not charging ask first: call again with battery_ok=True."""


def size_words(n: int) -> str:
    return f"{n / 1073741824:.1f} GB" if n >= 107374182 else f"{max(1, round(n / 1048576))} MB"


def device_path(p: str, depth: int = 3) -> str:
    """p when the PC may write or remove it: absolute, at least depth names deep, no empty, . or .. part, no control character
    (push-pack.py's rules)."""
    parts = p.split("/")
    if not p.startswith("/") or len(parts) < depth + 1 or any(x in ("", ".", "..") for x in parts[1:]) or any(ord(c) < 32 or ord(c) == 127 for c in p):
        raise TransferError(f"The device path {p!r} is refused: it must be absolute, at least {depth} names deep, with no empty, . or .. part")
    return p


def title_of(pack: Path) -> str:
    """The pack's title ID: its pack.tsv's title_id row, else the <TITLE ID>-work folder it is in."""
    try:
        for line in (pack / "pack.tsv").read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, val = line.partition("\t")
            if key == "title_id" and re.fullmatch(r"[0-9A-Fa-f]{16}", val.strip()):
                return val.strip().upper()
    except OSError as e:
        raise TransferError(f"{pack} has no pack.tsv") from e
    m = re.fullmatch(r"([0-9A-Fa-f]{16})-work", pack.resolve().parent.name)
    if m:
        return m.group(1).upper()
    raise TransferError(f"{pack}: the game's title ID is not known")


# -- records: devices/<serial>/copies.json ----------------------------------------------------------------------------


def records_file(serial: str) -> Path:
    return core.data_dir() / "devices" / re.sub(r"[^\w.-]", "_", serial) / "copies.json"


def read_records(serial: str) -> dict:
    """{"games": {title_id: {"files": {device path: {size, time, sha256}}, "copied"}}, "speed"}; a broken file is set aside."""
    path = records_file(serial)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("games"), dict):
            return data
        raise ValueError("not a copy record")
    except FileNotFoundError:
        return {"games": {}}
    except (OSError, ValueError):
        try:
            os.replace(path, path.with_name(path.name + ".broken"))
        except OSError:
            pass
        return {"games": {}}


def _write_records(serial: str, data: dict) -> None:
    path = records_file(serial)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def forget(serial: str, title_id: str) -> None:
    data = read_records(serial)
    if data["games"].pop(title_id.upper(), None) is not None:
        _write_records(serial, data)


# -- the device -------------------------------------------------------------------------------------------------------


def _sh(serial: str, *commands: list[str], timeout: float = 120.0) -> adb.Result:
    """Commands joined with &&, each word quoted. AdbError when the last one run fails."""
    line = " && ".join(shlex.join(c) for c in commands)
    r = adb.shell(serial, line, timeout)
    if r.code != 0:
        raise adb.AdbError((r.err or r.out).strip() or f"{commands[0][0]} ended with {r.code}")
    return r


def _sha_on_device(serial: str, paths: list[str]) -> dict[str, str]:
    """SHA-256 of device files, 40 to a shell call; a file that cannot be read is left out."""
    found = {}
    for i in range(0, len(paths), 40):
        r = adb.shell(serial, shlex.join(["sha256sum", *paths[i:i + 40]]), timeout=600)
        for line in r.out.splitlines():
            digest, _, path = line.partition("  ")
            if len(digest) == 64:
                found[path] = digest
    return found


def _free(serial: str, path: str) -> tuple[int, str]:
    """(bytes free, the volume) for a device folder that exists."""
    lines = _sh(serial, ["df", "-k", path]).out.strip().splitlines()
    f = lines[-1].split()
    return int(f[3]) * 1024, f[-1]


def _battery(serial: str) -> tuple[int, bool]:
    """(level, charging or full)."""
    r = adb.shell(serial, "dumpsys battery")
    level = re.search(r"^\s*level:\s*(\d+)", r.out, re.M)
    status = re.search(r"^\s*status:\s*(\d+)", r.out, re.M)
    return (int(level[1]) if level else 100), (status is None or status[1] in ("2", "5"))


def _tree(sync: adb.Sync, top: str) -> dict[str, tuple[int, int]] | None:
    """{relative path: (size, mtime)} of every file under a device folder; None when it is not there."""
    if not sync.stat(top):
        return None
    found, todo = {}, [""]
    while todo:
        rel = todo.pop()
        for name, mode, size, mtime in sync.listdir(f"{top}/{rel}" if rel else top):
            sub = f"{rel}/{name}" if rel else name
            if st.S_ISDIR(mode):
                todo.append(sub)
            elif st.S_ISREG(mode):
                found[sub] = (size, mtime)
    return found


# -- the PC -----------------------------------------------------------------------------------------------------------


def sha256(path: Path, stop: Callable[[], bool] | None = None) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while block := f.read(1 << 20):
            if stop and stop():
                raise Stopped("Stopped")
            h.update(block)
    return h.hexdigest()


def _local_tree(folder: Path) -> dict[str, Path]:
    """{relative path: file} of a PC folder, without macOS's ._ files."""
    return {p.relative_to(folder).as_posix(): p for p in sorted(folder.rglob("*")) if p.is_file() and not p.name.startswith("._")}


class _Meter:
    """Bytes sent against the whole, the speed over the last seconds and the time left."""

    def __init__(self, total: int, progress, stop) -> None:
        self.total, self.done, self.progress, self.stop = total, 0, progress, stop or (lambda: False)
        self.start = time.monotonic()
        self.marks = [(self.start, 0)]
        self.base, self.file = 0, ""

    def at(self, file: str, base: int) -> None:
        self.file, self.base = file, base

    def __call__(self, got: int) -> None:
        if self.stop():
            raise Stopped("Stopped")
        self.done = self.base + got
        now = time.monotonic()
        self.marks = [m for m in self.marks if now - m[0] < 5] + [(now, self.done)]
        t0, d0 = self.marks[0]
        speed = (self.done - d0) / (now - t0) if now - t0 > 0.2 else 0.0
        if self.progress:
            self.progress({"step": "copy", "done": self.done, "total": self.total, "speed": speed,
                           "left": (self.total - self.done) / speed if speed else None, "file": self.file})


# -- copying ----------------------------------------------------------------------------------------------------------


def places(status: dict | None, title_id: str, game: Path | None) -> list[tuple[Path, str, bool]]:
    """(PC folder or file, device path, is a folder) of what goes to the device, in the order it goes."""
    status = status or {}
    folder = ((status.get("app") or {}).get("folders") or {}).get("game")
    root = (folder.get("path") if isinstance(folder, dict) else folder) or DEVICE_ROOT
    root = root.rstrip("/")
    row = next((r for r in status.get("library") or [] if str(r.get("title_id", "")).upper() == title_id), {})
    out = []
    if game and game.suffix.lower() == ".nup":
        there = row.get("game") if str(row.get("game") or "").lower().endswith(".nup") else None
        remote = there or f"{root}/{game.name}"
        out += [(game, remote, False)]
        icon = game.with_suffix(".png")
        if icon.is_file() and icon.stat().st_size:
            out += [(icon, remote[:-4] + ".png", False)]
        beside = posixpath.dirname(remote)
    elif game:
        if not (game / "base" / "exefs").is_dir():
            raise TransferError(f"{game} has no base/exefs: give the game folder the dump made")
        there = f"{root}/{game.name}"
        out += [(game / "base" / "exefs", f"{there}/base/exefs", True)]
        updates = sorted((d for d in (game / "updates").glob("*") if d.is_dir() and d.name.isdigit()), key=lambda d: int(d.name))
        if updates:
            out += [(updates[-1], f"{there}/updates/{updates[-1].name}", True)]
        if (game / "dlc").is_dir():
            out += [(game / "dlc", f"{there}/dlc", True)]
        beside = root
    else:
        beside = root
    # the app starts its own pack before one beside the game: replace the folder its row names
    target = row.get("pack") or f"{beside}/{title_id}-work/android-pack"
    return [(None, target, True)] + out  # the pack's PC folder is filled in by copy_game


def _plan(serial: str, sync: adb.Sync, local: Path, remote: str, folder: bool, known: dict, stop) -> dict:
    """What one folder or file needs: the base it starts from, the files to send, the files to drop."""
    device_path(remote)
    tmp = remote + ".tmp"
    mine = _local_tree(local) if folder else {"": local}
    if folder:
        on_tmp = _tree(sync, tmp)
        base, there = (tmp, on_tmp) if on_tmp is not None else (remote, _tree(sync, remote))
    else:
        s_tmp, s_old = sync.stat(tmp), sync.stat(remote)
        base, there = (tmp, {"": s_tmp[1:]}) if s_tmp and s_tmp[1] == local.stat().st_size else (remote, {"": s_old[1:]} if s_old else None)
    there = there or {}
    at = lambda rel: f"{base}/{rel}" if rel else base  # noqa: E731
    final = lambda rel: f"{remote}/{rel}" if rel else remote  # noqa: E731
    same, send, ask, shas = [], [], [], {}
    for rel, p in mine.items():
        size, mtime = p.stat().st_size, int(p.stat().st_mtime)
        d, r = there.get(rel), known.get(final(rel))
        if not d or d[0] != size:
            send.append(rel)
        elif r and (r["size"], r["time"]) == d:  # the device file is the one the PC copied
            if r["time"] == mtime or sha256(p, stop) == r["sha256"]:
                same.append(rel)
                shas[rel] = r["sha256"]
            else:
                send.append(rel)
        else:
            ask.append(rel)
    if ask:
        theirs = _sha_on_device(serial, [at(rel) for rel in ask])
        for rel in ask:
            shas[rel] = sha256(mine[rel], stop)
            (same if theirs.get(at(rel)) == shas[rel] else send).append(rel)
    times = {rel: there[rel][1] for rel in same}
    return {"local": local, "remote": remote, "folder": folder, "tmp": tmp, "base": base, "mine": mine, "send": sorted(send),
            "drop": sorted(set(there) - set(mine)) if folder else [], "shas": shas, "times": times,
            "bytes": sum(mine[rel].stat().st_size for rel in send),
            "whole": sum(p.stat().st_size for p in mine.values())}


def copy_game(serial: str, package: str, pack: Path, game: Path | None = None, *, progress: Callable[[dict], None] | None = None,
              stop: Callable[[], bool] | None = None, battery_ok: bool = False, scan: bool = True, name: str = "the device",
              compress: bool = True) -> dict:
    """See the module's text. Nothing the app reads is ever half written: each folder is filled as <name>.tmp and swapped in
    one shell call; a .tmp a stopped copy left is picked up again."""
    pack, game = Path(pack), Path(game) if game else None
    stop = stop or (lambda: False)
    if not (pack / "pack.tsv").is_file():
        raise TransferError(f"{pack} has no pack.tsv")
    if control.game_running(serial, package):
        raise control.GameRunning("A game is running on the device. The PC waits until it is closed.")
    title = title_of(pack)
    status, asked = _status(serial, package)
    goes = places(status, title, game)
    goes[0] = (pack, goes[0][1], True)
    for _local, remote, _folder in goes:
        device_path(remote)
    records = read_records(serial)
    known = records["games"].get(title, {}).get("files", {})
    started = time.monotonic()
    if progress:
        progress({"step": "check", "done": 0, "total": 0, "speed": 0.0, "left": None, "file": ""})

    with adb.Sync(serial, compress=compress) as sync:
        plans = [_plan(serial, sync, local, remote, folder, known, stop) for local, remote, folder in goes]

    # the space, on each volume: a new folder needs its whole size (the old one stays until the swap), a .tmp only what is sent
    _sh(serial, ["mkdir", "-p", *sorted({posixpath.dirname(p["remote"]) for p in plans})])
    need: dict[str, list] = {}
    for p in plans:
        free, volume = _free(serial, posixpath.dirname(p["remote"]))
        writes = p["bytes"] if p["base"] == p["tmp"] or not p["folder"] else p["whole"]
        need.setdefault(volume, [free, 0])[1] += writes
    for free, writes in need.values():
        if writes and writes * ROOM > free:
            raise NoRoom(int(writes * ROOM - free), name)
    total = sum(p["bytes"] for p in plans)
    if total > BIG and not battery_ok:
        level, charging = _battery(serial)
        if level < LOW and not charging:
            raise LowBattery(f"The battery of {name} is at {level} % and it is not charging. Copy {size_words(total)} anyway?")

    meter = _Meter(total, progress, stop)
    sent_files = 0
    games = records["games"].setdefault(title, {"files": {}})
    with adb.Sync(serial, compress=compress) as sync:
        for p in plans:
            if stop():
                raise Stopped("Stopped")
            if not p["send"] and not p["drop"] and p["base"] == p["remote"]:
                _remember(games, p)
                continue
            tmp = p["tmp"]
            if p["folder"]:
                if p["base"] == p["remote"]:
                    _sh(serial, ["rm", "-rf", tmp], ["cp", "-a", p["remote"], tmp]) if sync.stat(p["remote"]) else _sh(serial, ["mkdir", "-p", tmp])
                if p["drop"]:  # shortcut: a folder emptied this way stays, empty; nothing reads it
                    for i in range(0, len(p["drop"]), 40):
                        _sh(serial, ["rm", "-f", *[f"{tmp}/{rel}" for rel in p["drop"][i:i + 40]]])
                dirs = sorted({posixpath.dirname(f"{tmp}/{rel}") for rel in p["send"]} - {tmp})
                if dirs:
                    _sh(serial, ["mkdir", "-p", *dirs])
            at = lambda rel: f"{tmp}/{rel}" if rel else tmp  # noqa: E731
            for rel in p["send"]:
                local = p["mine"][rel]
                meter.at(rel or local.name, meter.done)
                sync.push(local, at(rel), progress=meter)
                p["shas"][rel] = sha256(local, stop)
                p["times"][rel] = int(local.stat().st_mtime)
                sent_files += 1
            _check(serial, sync, p, at)
            if stop():
                raise Stopped("Stopped")
            if p["folder"]:
                _sh(serial, ["rm", "-rf", p["remote"]], ["mv", tmp, p["remote"]])
            else:
                _sh(serial, ["mv", "-f", tmp, p["remote"]])
            _remember(games, p)
            _write_records(serial, records)

    took = time.monotonic() - started
    games["copied"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    if total >= SPEED_FROM and took > 0:
        records["speed"] = int(total / took)
    _write_records(serial, records)
    scanned = False
    if scan:
        try:
            scanned = bool(control.send(serial, package, "scan").get("ok"))
        except adb.AdbError:  # the copy is done; the app finds it at its next scan
            scanned = False
    return {"title_id": title, "sent": total, "files": sent_files, "took": took, "speed": total / took if took else 0.0,
            "places": [p["remote"] for p in plans], "scanned": scanned, "asked": asked,
            "note": "" if status else "The app did not say where it keeps its packs, so the pack went beside the game"}


def _status(serial: str, package: str) -> tuple[dict | None, bool]:
    """(the app's status, whether it is fresh). The app writes status.json only after a command of its process, so a file
    may be missing or old: ask for it with status first. While a game is in front, or for an app without the control
    interface, the file as it is (None when there is none)."""
    try:
        control.send(serial, package, "status")
        return control.read_status(serial, package), True
    except adb.AdbError:  # GameRunning, NoControl, no answer
        return control.read_status(serial, package), False


def _check(serial: str, sync: adb.Sync, p: dict, at) -> None:
    """Every file's size, and the SHA-256 of the files that were sent, on the device before the swap."""
    if p["folder"]:
        there = _tree(sync, p["tmp"]) or {}
    else:
        s = sync.stat(p["tmp"] if p["send"] or p["base"] == p["tmp"] else p["remote"])
        there = {"": s[1:]} if s else {}
    wrong = [rel for rel, local in p["mine"].items() if there.get(rel, (-1, 0))[0] != local.stat().st_size]
    if p["folder"]:
        wrong += [rel for rel in there if rel not in p["mine"]]
    sums = _sha_on_device(serial, [at(rel) for rel in p["send"]])
    wrong += [rel for rel in p["send"] if sums.get(at(rel)) != p["shas"][rel]]
    if wrong:
        raise TransferError(f"The copy on the device is not right ({', '.join(sorted(set(wrong))[:3]) or p['remote']}). Copy it again")


def _remember(games: dict, p: dict) -> None:
    files = games.setdefault("files", {})
    for key in [k for k in files if k == p["remote"] or k.startswith(p["remote"] + "/")]:
        del files[key]
    for rel, local in p["mine"].items():
        files[f"{p['remote']}/{rel}" if rel else p["remote"]] = {"size": local.stat().st_size, "time": p["times"][rel], "sha256": p["shas"][rel]}


# -- removing ---------------------------------------------------------------------------------------------------------


def managed(package: str, status: dict | None) -> list[str]:
    """The folders the PC may remove in: the app's game folder and the app's own folder."""
    folder = (((status or {}).get("app") or {}).get("folders") or {}).get("game")
    root = (folder.get("path") if isinstance(folder, dict) else folder) or DEVICE_ROOT
    return [root.rstrip("/"), control.app_dir(package)]


def remove(serial: str, package: str, items: list[dict], *, status: dict | None = None) -> list[str]:
    """See the module's text. Never a save, never the app's folder as a whole, never outside the managed folders."""
    if control.game_running(serial, package):
        raise control.GameRunning("A game is running on the device. The PC waits until it is closed.")
    inside = managed(package, status if status is not None else control.read_status(serial, package))
    saves = control.app_dir(package) + "/saves"
    gone = []
    for item in items:
        path = device_path(item["path"])
        if not any(path.startswith(top + "/") for top in inside) or path == saves or path.startswith(saves + "/"):
            raise TransferError(f"{path} is outside the folders the PC looks after: it is not removed")
        now = adb.stat(serial, path)
        if not now:
            continue
        mode, size, mtime = now
        if mtime != item.get("mtime") or (st.S_ISREG(mode) and size != item.get("size")):
            continue  # changed since it was confirmed: left as it is
        _sh(serial, ["rm", "-rf" if st.S_ISDIR(mode) else "-f", path])
        gone.append(path)
    return gone


# -- moving to the PC -------------------------------------------------------------------------------------------------


def move_to_pc(serial: str, paths: list[str], folder: Path, *, progress: Callable[[dict], None] | None = None,
               stop: Callable[[], bool] | None = None, name: str = "the device") -> list[dict]:
    """See the module's text. Each result: {"device", "pc", "size", "mtime", "sha256", "ok"}; a file whose check fails is
    deleted on the PC (the copy, never the original) and stays on the device."""
    folder = Path(folder)
    stop = stop or (lambda: False)
    with adb.Sync(serial) as sync:
        found = []
        for path in paths:
            s = sync.stat(path)
            if not s or not st.S_ISREG(s[0]):
                raise TransferError(f"{path} is not on {name}")
            found.append((path, s[1], s[2]))
        total = sum(size for _p, size, _m in found)
        folder.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(folder).free
        if total * ROOM > free:
            raise NoRoom(int(total * ROOM - free), "the PC")
        meter = _Meter(total, progress, stop)
        out = []
        for path, size, mtime in found:
            target = folder / posixpath.basename(path)
            if target.exists():
                raise TransferError(f"{target} is already on the PC")
            meter.at(target.name, meter.done)
            sync.pull(path, target, progress=meter)
            os.utime(target, (mtime, mtime))
            out.append({"device": path, "pc": str(target), "size": size, "mtime": mtime, "sha256": sha256(target, stop)})
    theirs = _sha_on_device(serial, [o["device"] for o in out])
    for o in out:
        o["ok"] = theirs.get(o["device"]) == o["sha256"] and Path(o["pc"]).stat().st_size == o["size"]
        if not o["ok"]:
            Path(o["pc"]).unlink(missing_ok=True)
    return out


def removal_question(moved: list[dict], name: str) -> str:
    """The question after a move, for the files that were checked."""
    ok = sum(o["size"] for o in moved if o["ok"])
    return f"Remove {size_words(ok)} of game files from {name}? The PC has a checked copy."


# -- the 1.0 Copy to the phone ----------------------------------------------------------------------------------------


def speed_words(p: dict) -> str:
    """'31 MB/s · 2 min left' for a progress dict; '' before there is a speed."""
    if p.get("step") != "copy" or not p.get("speed"):
        return ""
    left = p.get("left")
    rest = "" if left is None else f" · {int(left // 60) + 1} min left" if left >= 60 else f" · {max(1, int(left))} s left"
    return f"{p['speed'] / 1048576:.0f} MB/s{rest}"


def to_phone(serial: str, pack: Path, game: Path | None, adb_exe: Path | None = None, **kw) -> dict:
    """Copy to the phone (Build page and Library): the phone picked, or the only one connected, for its Peanuts Native (the
    release app first; without one, the places push-pack.py uses). kw as copy_game."""
    if not adb.start_server(adb_exe):
        raise TransferError("No phone connection. Check the cable and that USB debugging is allowed")
    ready = {d["serial"]: d["name"] for d in adb.devices() if d["ready"]}
    if serial not in ready:
        if len(ready) != 1:
            raise TransferError("Several phones are connected: pick one" if ready else "No phone found. Check the cable and that USB debugging is allowed")
        serial = next(iter(ready))
    apps = control.packages(serial)
    return copy_game(serial, apps[0] if apps else control.RELEASE, pack, game, name=f"the {ready[serial]}", **kw)
