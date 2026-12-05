# Developed by @davdxpx
"""What is on a device (docs/plan/inventory.md): the app's own view of its games, the packs, the leftovers that waste space, free
space, saves and the battery. Only reads; nothing on the device changes. No Qt here: read() runs on a thread.

A read is a handful of shell commands, each one batched over every game: the app's status.json (after a status command, never
while a game runs), one find over the storage, one grep of every pack.tsv, one du of everything measured, one df, the save files'
stat and dumpsys battery. A read that fails or takes too long gives back the last inventory, marked "Could not read everything".
"""
from __future__ import annotations

import re
import shlex
import time
from pathlib import Path, PurePosixPath

import adb
import control
import peanuts_gui_win as core

INTERNAL = "/storage/emulated/0"  # not /sdcard: that is a link, and find does not follow it
DEPTH = 8  # games sat 6 folders deep on an AYN Thor used for play
GAME_FILES = (".nsp", ".xci", ".nsz", ".xcz")
PACK_ROWS = ("version", "build", "shaders", "packer", "made_by", "title_id")
RE_TID = re.compile(r"^[0-9A-Fa-f]{16}$")
RE_TID_TAG = re.compile(r"\[([0-9A-Fa-f]{16})\]")
RE_VERSION_TAG = re.compile(r"\[v(\d+)\]")
STALE = "Could not read everything"


def _q(paths) -> str:
    return " ".join(shlex.quote(p) for p in paths)


def _norm(path: str) -> str:
    """One spelling of a device path: /sdcard and /storage/self/primary are the internal storage's links."""
    path = re.sub(r"/+", "/", path).rstrip("/") or "/"
    for link in ("/sdcard", "/storage/self/primary"):
        if path == link or path.startswith(link + "/"):
            return INTERNAL + path[len(link):]
    return path


def _tid_of_pack(path: str) -> str:
    """The game a pack folder belongs to, by its place: <TID>-work/android-pack, packs/<TID> or <build folder>/<TID>/pack."""
    p = PurePosixPath(path)
    for part in (p.parent.name.removesuffix("-work"), p.name, p.parent.name):
        if RE_TID.match(part):
            return part.upper()
    return ""


class _Clock:
    def __init__(self, seconds: float) -> None:
        self.end = time.monotonic() + seconds

    def left(self) -> float:
        left = self.end - time.monotonic()
        if left <= 0:
            raise adb.AdbError("The device took too long to answer.")
        return left

    def sh(self, serial: str, command: str) -> adb.Result:
        return adb.shell(serial, command, timeout=self.left())


def sd_cards(serial: str) -> list[str]:
    """/storage/<id> of each SD card or USB stick (everything in /storage but emulated and self)."""
    return [f"/storage/{name}" for name, mode, _s, _t in adb.listdir(serial, "/storage") if name not in ("emulated", "self") and mode & 0o040000]


def search_command(roots: list[str], app_dir: str) -> str:
    """One find over the storage roots and the app's folder: *.tmp, *-work folders, game files, .nup files and pack.tsv. Android/ at
    each storage root and hidden folders are skipped; the app's folder is searched on its own, as it sits inside Android/."""
    prune = " -o ".join([f"-path {shlex.quote(r + '/Android')}" for r in roots] + ["-name '.*'"])
    names = " -o ".join(["-name '*.tmp'", "-name '*-work'", "-iname '*.nup'", "-name pack.tsv", *[f"-iname '*{e}'" for e in GAME_FILES]])
    return f"find {_q([*roots, app_dir])} -maxdepth {DEPTH} \\( {prune} \\) -prune -o \\( {names} \\) -print 2>/dev/null"


def parse_pack_tsv(text: str) -> dict:
    info: dict = {"builds": []}
    for line in text.splitlines():
        key, _, value = line.partition("\t")
        if key == "build":
            info["builds"].append(value)
        elif key in PACK_ROWS and key not in info:
            info[key] = value
    return info


def parse_du(text: str) -> dict[str, int]:
    """{path: bytes} from du -sk."""
    sizes = {}
    for line in text.splitlines():
        kb, _, path = line.partition("\t")
        if kb.strip().isdigit() and path:
            sizes[_norm(path)] = int(kb) * 1024
    return sizes


def parse_df(text: str, paths: list[str]) -> list[dict]:
    """[{path, size, free}] from df -k of the paths, in their order (one line each after the header)."""
    rows = [line.split() for line in text.splitlines()[1:] if len(line.split()) >= 6]
    return [{"path": p, "size": int(r[1]) * 1024, "free": int(r[3]) * 1024} for p, r in zip(paths, rows) if r[1].isdigit() and r[3].isdigit()]


def parse_stat(text: str) -> dict[str, dict]:
    """{path: {size, mtime}} from stat -c '%s %Y %n'."""
    found = {}
    for line in text.splitlines():
        parts = line.split(" ", 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            found[_norm(parts[2])] = {"size": int(parts[0]), "mtime": int(parts[1])}
    return found


def parse_battery(text: str) -> dict:
    values = dict(line.strip().split(": ", 1) for line in text.splitlines() if ": " in line)
    level = int(values["level"]) if values.get("level", "").isdigit() else None
    charging = values.get("status") == "2" or any(values.get(f"{k} powered") == "true" for k in ("AC", "USB", "Wireless"))
    return {"level": level, "charging": charging}


def read(serial: str, package: str, last: dict | None = None, timeout: float = 30.0) -> dict:
    """The device's inventory for one app. On a failure or after timeout seconds: last (or an empty inventory), marked stale."""
    try:
        return _read(serial, package, _Clock(timeout))
    except adb.AdbError as e:
        return {**(last or {"serial": serial, "package": package, "games": [], "leftovers": []}), "stale": STALE, "why": str(e)}


def _read(serial: str, package: str, clock: _Clock) -> dict:
    app_dir = control.app_dir(package)
    inv: dict = {"serial": serial, "package": package, "read": time.time(), "stale": "", "note": ""}

    # the app's own view; while a game runs nothing is sent and the file is read as it is
    running, unanswered = control.game_running(serial, package), ""
    if not running:
        try:
            control.send(serial, package, "status", timeout=min(15.0, clock.left() / 2))  # the rest of the read keeps its time
        except control.GameRunning:  # also a game of another Peanuts Native app in front
            running = True
        except adb.AdbError as e:  # no control interface, or no answer: the file is read as it is
            unanswered = str(e)
    status = control.read_status(serial, package)
    inv["running"] = running or bool(((status or {}).get("game") or {}).get("running"))  # "game" is null until the app ran one
    if status is None:
        inv["note"] = "A game is running and the app has not written its status yet" if running else unanswered or "The app wrote no status"
        status = {}
    app = status.get("app") or {}
    inv["app"] = {k: app.get(k) for k in ("version", "commit", "keys", "firmware", "folders")}
    rows = [r for r in status.get("library") or [] if isinstance(r, dict) and r.get("title_id")]

    # the search, and every pack.tsv it finds or the app names
    roots = [INTERNAL, *sd_cards(serial)]
    found = [_norm(p) for p in clock.sh(serial, search_command(roots, app_dir)).out.splitlines() if p.strip()]
    packs = sorted({_norm(str(PurePosixPath(p).parent)) for p in found if p.endswith("/pack.tsv")} | {_norm(r["pack"]) for r in rows if r.get("pack")})
    tsv: dict[str, dict] = {}
    if packs:
        text = clock.sh(serial, f"grep -H '' {_q(p + '/pack.tsv' for p in packs)} 2>/dev/null").out
        lines: dict[str, list[str]] = {p: [] for p in packs}
        for line in text.splitlines():
            for p in packs:
                if line.startswith(p + "/pack.tsv:"):
                    lines[p].append(line[len(p) + 10:])
                    break
        tsv = {p: parse_pack_tsv("\n".join(v)) for p, v in lines.items() if v}

    # games, as the app lists them
    games = []
    for r in rows:
        pack = _norm(r["pack"]) if r.get("pack") else ""
        info = tsv.get(pack, {})
        m = RE_VERSION_TAG.search(r.get("game") or "")
        version = info.get("version") or (m[1] if m else "")
        games.append({
            "title_id": r["title_id"].upper(), "name": r.get("name") or r["title_id"], "app_state": r.get("state") or "",
            "game": _norm(r["game"]) if r.get("game") else "", "pack": pack, "pack_info": info,
            "version": int(version) if str(version).isdigit() else None,
        })
    inv["games"] = games
    inv["leftovers"] = leftovers(found, games, tsv, app, app_dir)

    # sizes, space, saves, battery
    measure = sorted({g[k] for g in games for k in ("game", "pack") if g[k]} | {x["path"] for x in inv["leftovers"]})
    sizes = parse_du(clock.sh(serial, f"du -sk {_q(measure)} 2>/dev/null").out) if measure else {}
    for g in games:
        g["sizes"] = {k: sizes.get(g[k]) for k in ("game", "pack")}
    for x in inv["leftovers"]:
        x["size"] = sizes.get(x["path"])
    # each leftover as it is now: Clean up removes it only while it is still exactly so (transfers.remove)
    stats = parse_stat(clock.sh(serial, f"stat -c '%s %Y %n' {_q(x['path'] for x in inv['leftovers'])} 2>/dev/null").out) if inv["leftovers"] else {}
    for x in inv["leftovers"]:
        x["stat"] = stats.get(x["path"])
    inv["space"] = parse_df(clock.sh(serial, f"df -k {_q(roots)}").out, roots)
    saves: dict[str, dict] = {}
    for line in clock.sh(serial, f"find {shlex.quote(app_dir + '/saves')} -type f -exec stat -c '%Y %s %n' {{}} + 2>/dev/null").out.splitlines():
        parts = line.split(" ", 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            tid = parts[2][len(app_dir) + 7:].split("/", 1)[0].upper()
            s = saves.setdefault(tid, {"size": 0, "time": 0})
            s["size"] += int(parts[1])
            s["time"] = max(s["time"], int(parts[0]))
    for g in games:
        g["save"] = saves.get(g["title_id"])
    inv["battery"] = parse_battery(clock.sh(serial, "dumpsys battery").out)
    return inv


def leftovers(found: list[str], games: list[dict], tsv: dict[str, dict], app: dict, app_dir: str) -> list[dict]:
    """What wastes space: [{path, kind, title_id, action}]. kind tmp, orphan or second goes with Clean up; kind game (game files next
    to a game the app says is ready) goes with Move to the PC, never with Clean up."""
    out: list[dict] = []
    game_dir = _norm(((app.get("folders") or {}).get("game") or {}).get("path") or "")
    managed = [d for d in (game_dir, app_dir) if d]
    for p in found:
        # ctl/ is the control interface's (the PC link writes pc.json.tmp there and renames it): not a copy that stopped
        if p.endswith(".tmp") and any(p.startswith(d + "/") for d in managed) and not p.startswith(app_dir + "/ctl/"):
            out.append({"path": p, "kind": "tmp", "title_id": "", "action": "clean"})

    # a pack (<TID>-work/android-pack) whose game is gone. Only the pack goes: the -work folder also holds the app's own build work.
    # Any game beside the -work folder keeps it: one tagged with the title, an untagged one (it may be that game), a folder named
    # after the title (the app's build folder: <build>/<TID>/<name>.nup) or a game the app lists there. Without the app's list, no
    # pack is judged at all.
    if not games:
        return out
    beside = {(str(PurePosixPath(g["game"]).parent), g["title_id"]) for g in games if g["game"]} | {(g["game"], g["title_id"]) for g in games if g["game"]}
    untagged: set[str] = set()
    for p in found:
        if p.lower().endswith((".nup", *GAME_FILES)):
            folder, tags = str(PurePosixPath(p).parent), RE_TID_TAG.findall(PurePosixPath(p).name)
            beside |= {(folder, t.upper()) for t in tags}
            if not tags:
                untagged.add(folder)
    for p in tsv:
        work = PurePosixPath(p).parent
        tid = work.name[:-5].upper() if work.name.endswith("-work") and RE_TID.match(work.name[:-5]) else ""
        folder = str(work.parent)
        if PurePosixPath(p).name == "android-pack" and tid and (folder, tid) not in beside and folder not in untagged and work.parent.name.upper() != tid:
            out.append({"path": p, "kind": "orphan", "title_id": tid, "action": "clean"})
    orphaned = {x["path"] for x in out if x["kind"] == "orphan"}

    # a second pack of a game whose pack the app names
    used = {g["title_id"]: g["pack"] for g in games if g["pack"]}
    for p in tsv:
        tid = (tsv[p].get("title_id") or _tid_of_pack(p)).upper()
        if tid in used and p != used[tid] and p not in orphaned:
            out.append({"path": p, "kind": "second", "title_id": tid, "action": "clean"})

    # game files next to a ready game: moved to the PC, not deleted
    ready: dict[str, set[str]] = {}
    for g in games:
        if g["game"] and g["app_state"] == "ready":
            ready.setdefault(str(PurePosixPath(g["game"]).parent), set()).add(g["title_id"])
    folders: dict[str, set[str]] = {}  # every game the app lists in a folder: an untagged file belongs to the folder's only game
    for g in games:
        if g["game"]:
            folders.setdefault(str(PurePosixPath(g["game"]).parent), set()).add(g["title_id"])
    for p in found:
        folder, name = str(PurePosixPath(p).parent), PurePosixPath(p).name
        tags = {t.upper() for t in RE_TID_TAG.findall(name)} or (folders.get(folder, set()) if len(folders.get(folder, ())) == 1 else set())
        owner = tags & ready.get(folder, set())
        if name.lower().endswith(GAME_FILES) and owner:
            out.append({"path": p, "kind": "game", "title_id": owner.pop(), "action": "move"})
    return out


# ---- The state of each game ----

STATES = {  # key: (what the row says, what the user can do)
    "copying": ("Copying", "Stop"),
    "update_app": ("Update the app first", "Update Peanuts Native on the device"),
    "build": ("Needs a build", "Build and copy"),
    "building": ("Building on the device", ""),
    "update_pc": ("Update on the PC", "Build and copy the update"),
    "newer": ("A newer build is possible", "Build and copy"),
    "ready": ("Ready", ""),
    "device_only": ("Only the device can build it", "Copy the game"),
}


def chain(repo_dir: Path) -> str:
    """DMSH_VK_CHAIN of the bundled Peanuts Native: the shader library folder (shaders/v-<chain>) a pack built now gets."""
    try:
        m = re.search(r'#define DMSH_VK_CHAIN "([0-9a-f]+)"', (repo_dir / "dm" / "gfx" / "nvn" / "dmsh_chain_vk.h").read_text(encoding="utf-8"))
    except OSError:
        return ""
    return m[1] if m else ""


def pc_versions(records: list[dict], repo_dir: Path) -> dict[str, int]:
    """{title ID: the newest update number the PC has a pack of}, from the library's records."""
    newest: dict[str, int] = {}
    for r in records:
        app, label = (r.get("app") or "").upper(), r.get("version") or ""
        numbers = {v: n for n, v in core.profile_builds(repo_dir, app).items()}
        n = numbers.get(label) or (int(label[1:]) if label[:1] == "v" and label[1:].isdigit() else None)
        if app and n is not None and Path(r.get("pack") or "").is_dir():
            newest[app] = max(newest.get(app, 0), n)
    return newest


def state(game: dict, inv: dict, peanuts: str, packer: str, shader_chain: str, pc: dict[str, int], phone_only: str = "", copying: bool = False) -> dict:
    """The first state of the spec's table that fits: {state, label, action, why}. The app's build always wins over what the PC thinks."""
    app = inv.get("app") or {}

    def say(key: str, why: str = "") -> dict:
        label, action = STATES[key]
        return {"state": key, "label": label, "action": action, "why": why}

    if copying:
        return say("copying")
    if peanuts and app.get("version") and app["version"] != peanuts:
        return say("update_app", f"The device has Peanuts Native {app['version']}, the PC builds for {peanuts}")
    if phone_only and game["app_state"] != "ready":
        need = "" if app.get("keys") and app.get("firmware") else " Add prod.keys and the firmware in the app first."
        return say("device_only", phone_only + need)
    if game["app_state"] == "building":
        return say("building")
    if game["app_state"] != "ready":
        return say("build", "No pack yet" if not game["pack"] else "The pack does not start this game")
    if not phone_only and game["version"] is not None and pc.get(game["title_id"], -1) > game["version"]:
        return say("update_pc")
    info = game["pack_info"]
    lib = re.search(r"v-([0-9a-f]+)", info.get("shaders") or "")
    if not phone_only and info and ((packer and info.get("packer") and not packer.startswith(info["packer"]) and not info["packer"].startswith(packer))
                                    or (shader_chain and lib and lib[1] != shader_chain)):
        return say("newer", "The game runs as it is")
    return say("ready")


def made_on_pc(game: dict) -> bool:
    return (game.get("pack_info") or {}).get("made_by", "").startswith("Peanuts Native Builder")


# ---- What the window shows ----

KIND_WORDS = {"tmp": "Left by a copy that stopped", "orphan": "A pack whose game is gone", "second": "A second pack the app does not use",
              "game": "Game files the device no longer needs"}


def size_words(n: int | None) -> str:
    return "" if n is None else f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 else f"{max(1, round(n / 1024 ** 2))} MB"


def describe(inv: dict, peanuts: str, packer: str, shader_chain: str, pc: dict[str, int], phone_only: dict[str, str]) -> dict:
    """The hub's findings for a device: {"lines" (the panel's and card's lines, [] when there is nothing to do), "games",
    "leftovers", "cleanSize", "stale", "note"}. Clean up offers only leftovers in the folders the PC looks after."""
    app = inv.get("app") or {}
    game_dir = _norm(((app.get("folders") or {}).get("game") or {}).get("path") or "")
    managed = [d for d in (game_dir, control.app_dir(inv.get("package", ""))) if d]
    games = []
    for g in inv.get("games", []):
        s = state(g, inv, peanuts, packer, shader_chain, pc, phone_only.get(g["title_id"], ""))
        made = "Built on the PC" if made_on_pc(g) else "Built on the device" if (g["pack_info"].get("made_by") or "").startswith("app ") else ""
        size = sum(v for v in (g.get("sizes") or {}).values() if v)
        games.append({"title_id": g["title_id"], "name": g["name"], "version": g.get("version"), "state": s["state"], "label": s["label"], "action": s["action"],
                      "why": s["why"], "made": made, "size": size_words(size) if size else "",
                      "line": " · ".join(w for w in (s["label"], s["why"] or made) if w)})
    leftovers = []
    for x in inv.get("leftovers", []):
        known = x.get("stat")  # without it, Clean up could not tell whether it changed after the question
        clean = x["action"] == "clean" and bool(known) and any(x["path"].startswith(d + "/") for d in managed)
        parts = PurePosixPath(x["path"]).parts
        name = "/".join(parts[-2:]) if x["kind"] in ("orphan", "second") else parts[-1]  # a pack folder says little without its parent
        leftovers.append({"path": x["path"], "name": name, "kind": x["kind"], "words": KIND_WORDS[x["kind"]],
                          "size": x.get("size") or 0, "sizeWords": size_words(x.get("size") or 0), "clean": clean,
                          "stat": known or {}, "when": time.strftime("%d %b %Y, %H:%M", time.localtime(known["mtime"])).lstrip("0") if known else "",
                          "action": "clean" if clean else x["action"] if x["action"] == "move" else ""})
    count = lambda key: sum(1 for g in games if g["state"] == key)
    clean_size = sum(x["size"] for x in leftovers if x["clean"])
    move_size = sum(x["size"] for x in leftovers if x["action"] == "move")
    lines = [line for line in (
        STALE if inv.get("stale") else "",
        "Update Peanuts Native on the device first" if count("update_app") else "",
        _count(count("update_pc"), "1 game needs an update", "{} games need an update"),
        _count(count("build"), "1 game needs a build", "{} games need a build"),
        _count(count("newer"), "1 game can get a newer build", "{} games can get a newer build"),
        f"{size_words(clean_size)} of leftovers" if clean_size else "",
        f"{size_words(move_size)} of game files can move to the PC" if move_size else "",
    ) if line]
    return {"lines": lines, "games": games, "leftovers": leftovers, "cleanSize": size_words(clean_size) if clean_size else "",
            "stale": inv.get("stale", ""), "note": inv.get("note", "")}


def _count(n: int, one: str, many: str) -> str:
    """"" for none."""
    return "" if n <= 0 else one if n == 1 else many.format(n)


def forget_gone(serial: str, inv: dict) -> list[str]:
    """Drops the copy records (transfers) of games the app no longer lists. Only after a read in which the app's status was read:
    a failed read or a missing status.json says nothing about what is gone. serial: the device's own (ro.serialno)."""
    import transfers

    if inv.get("stale") or not (inv.get("app") or {}).get("version"):
        return []
    listed = {g["title_id"] for g in inv.get("games", [])}
    gone = [tid for tid in transfers.read_records(serial)["games"] if tid.upper() not in listed]
    for tid in gone:
        transfers.forget(serial, tid)
    return gone


try:
    from PySide6.QtCore import QObject, QTimer, Slot
except ImportError:  # read() and describe() need no Qt
    QObject = object


class Watch(QObject):
    """Reads a device when the hub says it is ready, after Look again, and every 2 minutes its status.json alone (no command), and
    hands the hub what it found. The reads run on the backend's threads."""

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.b, self.hub = backend, backend.hub
        self.last: dict[str, dict] = {}  # serial -> the last inventory, kept while the window is open
        self.reading: set[str] = set()
        self._phone_only: dict[str, str] = {}
        self.hub.reads_inventory = True
        self.hub.deviceReady.connect(self.look)
        self._timer = QTimer(self)
        self._timer.setInterval(120_000)
        self._timer.timeout.connect(self._status_only)
        self._timer.start()

    def _context(self) -> tuple:
        repo, watched = self.b.repo_dir, getattr(self.b, "_watched", None)
        return (self.b.version, core.profile_sha(repo), chain(repo), [dict(r) for r in self.b.library._records],
                watched.versions() if watched else {})

    def _findings(self, inv: dict, ctx: tuple) -> dict:
        """On a thread: describe() with what the PC knows now."""
        peanuts, packer, shader_chain, records, downloaded = ctx
        repo = self.b.repo_dir
        for g in inv.get("games", []):
            if g["title_id"] not in self._phone_only:
                self._phone_only[g["title_id"]] = core.phone_only_reason(repo, g["title_id"])
        pc = pc_versions(records, repo)
        for tid, n in downloaded.items():  # the newest update in the watched folders counts too (watch-folders.md)
            pc[tid] = max(pc.get(tid, 0), n)
        return describe(inv, peanuts, packer, shader_chain, pc, self._phone_only)

    @Slot(str, str, str)
    def look(self, serial: str, transport: str, package: str) -> None:
        if serial in self.reading:
            return
        self.reading.add(serial)
        ctx, last = self._context(), self.last.get(serial)

        def work():
            inv = read(transport, package, last)
            forget_gone(serial, inv)
            return inv, self._findings(inv, ctx)

        def then(got) -> None:
            self.reading.discard(serial)
            if isinstance(got, Exception):
                got = ({**(last or {}), "stale": STALE}, {"lines": [STALE], "games": [], "leftovers": [], "stale": STALE})
            self.last[serial] = got[0]
            self.hub.setFindings(serial, got[1])
            if not got[0].get("running") and not got[0].get("stale"):
                self.hub.settled.emit(serial, transport, package)

        self.b._work(work, then)

    @Slot(str)
    def lookAgain(self, serial: str) -> None:
        transport, record = self.hub._transport(serial), self.hub.records.get(serial)
        if transport and record and record.get("app"):
            self.look(serial, transport, record["app"])

    def _status_only(self) -> None:
        """Every 2 minutes, for each connected device read before: the app's states from status.json, nothing sent."""
        for serial, inv in list(self.last.items()):
            transport = self.hub._transport(serial)
            if not transport or serial in self.reading or not inv.get("games"):
                continue
            ctx = self._context()

            def work(inv=inv, transport=transport):
                status = control.read_status(transport, inv["package"]) or {}
                states = {(r.get("title_id") or "").upper(): r.get("state") for r in status.get("library") or [] if isinstance(r, dict)}
                fresh = {**inv, "games": [{**g, "app_state": states.get(g["title_id"], g["app_state"])} for g in inv["games"]],
                         "running": bool((status.get("game") or {}).get("running")) if status else inv.get("running", False)}  # no file: as it was
                return fresh, self._findings(fresh, ctx)

            def then(got, serial=serial, transport=transport, was=inv) -> None:
                if not isinstance(got, Exception) and serial not in self.reading:
                    self.last[serial] = got[0]
                    self.hub.setFindings(serial, got[1])
                    if was.get("running") and not got[0]["running"]:  # the game was closed
                        self.hub.settled.emit(serial, transport, got[0]["package"])

            self.b._work(work, then)

    @Slot(str, "QVariantList")
    def cleanUp(self, serial: str, shown: list) -> None:
        """Clean up, after its question: the leftovers the question showed, with the size and time they had when the inventory read
        them. transfers.remove takes each only while it is still exactly so: nothing is stat'ed again here."""
        transport, record = self.hub._transport(serial), self.hub.records.get(serial)
        items = [{"path": x["path"], "size": x["stat"]["size"], "mtime": x["stat"]["mtime"]}
                 for x in shown if x.get("clean") and (x.get("stat") or {}).get("mtime") is not None]
        paths = [x["path"] for x in items]
        if not transport or not record or not items or self.hub.busy:
            return
        self.hub._set_busy("clean")
        package = record["app"]

        def work():
            import transfers
            return transfers.remove(transport, package, items)

        def then(got) -> None:
            self.hub._set_busy("")
            if isinstance(got, control.GameRunning):
                self.b.toast.emit("A game is running on the device. Close it first")
            elif isinstance(got, Exception):
                self.b.toast.emit(f"Nothing was removed. {got}")
            else:
                self.b.toast.emit("Cleaned up" if len(got) == len(paths) else f"{len(got)} of {len(paths)} removed. The rest changed since it was read")
            self.lookAgain(serial)

        self.b._work(work, then)
