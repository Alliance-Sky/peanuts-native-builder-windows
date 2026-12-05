# Developed by @davdxpx
"""Tasks (docs/specs/tasks.md) without Qt: the plan of Bring it up to date, its top line, which device task may start, and the
work each device task does on a thread.

    plan(devices, records) -> {"lines", "notes"}
        devices: [{serial, name, picture, package, free, speed, connected, games, leftovers, keep?}] (games and leftovers as the
        inventory's findings give them; keep: bytes the ticked games must leave free, in the order the games come); records: the library's [{id, app, name, version, number, state, inputsOk, size, took,
        pack, game, inputs, kind, options}]. One line per game to bring, one for the leftovers to clean and one for the game
        files to move, each with "ticked".
    summary(lines) -> str
        "Build 2 games (about 25 min) · Copy 5 games (8.3 GB, about 6 min) · 3.1 GB free afterwards" for the ticked lines.
    next_steps(rows, connected, now) -> (start, waits, ends)
        Which waiting device tasks start now, what the others wait for, and which end because their build did not finish.
    run(entry, transport, progress, stop, folder) -> dict
        One device task: copy, clean, move, scan or saves (Bring my saves, setup.md).
"""
from __future__ import annotations

from pathlib import Path

import adb
import control
import transfers

DEVICE_KINDS = ("copy", "clean", "move", "scan", "saves")
KIND_WORDS = {"copy": "Copy to the {}", "clean": "Clean up on the {}", "move": "Move to the PC from the {}", "scan": "Tell the app on the {}",
              "saves": "Bring my saves to the {}"}
BRING = ("build", "update_pc", "newer")  # the inventory's states a plan brings; newer starts unticked
SETTLED = ("ready", "copied", "done", "stopped", "failed", "skipped")
RECHECK = 10.0  # seconds between two looks at a device whose game runs
DEVICES_AT_ONCE = 2


def gb(n: float) -> str:
    return f"{n / 1024 ** 3:.1f} GB"


def minutes(seconds: float) -> str:
    m = max(1, round(seconds / 60))
    return f"about {m} min" if m < 90 else f"about {m // 60} h {m % 60} min"


def size_of(record: dict) -> int:
    """What a copy of this pack and its game sends at most: the pack folder and the .nup with its icon."""
    total = 0
    pack = Path(record.get("pack") or "")
    if pack.is_dir():
        total += sum(p.stat().st_size for p in pack.rglob("*") if p.is_file())
    if record.get("game"):  # Path("").with_suffix() raises
        game = Path(record["game"])
        total += sum(p.stat().st_size for p in (game, game.with_suffix(".png")) if p.is_file())
    return total


def _best(records: list[dict], app: str, version: int | None) -> dict | None:
    """The library's pack for a game: the newest of that game at least as new as the device's, a ready one before an old one."""
    mine = [r for r in records if (r.get("app") or "").upper() == app and (version is None or r.get("number") is None or r["number"] >= version)]
    mine.sort(key=lambda r: (r.get("number") or 0, r.get("state") == "ready"), reverse=True)
    return mine[0] if mine else None


def plan(devices: list[dict], records: list[dict]) -> dict:
    lines, notes = [], []
    for d in devices:
        room = (d.get("free") or 0) - (d.get("keep") or 0)
        if any(g.get("state") == "update_app" for g in d.get("games", [])):
            notes.append(f"Update Peanuts Native on the {d['name']} first. Until then the PC builds nothing for it.")
        for g in d.get("games", []):
            if g.get("state") not in BRING:
                continue
            tid = g["title_id"].upper()
            r = _best(records, tid, g.get("version"))
            line = {"key": f"{d['serial']}/{tid}", "kind": "game", "serial": d["serial"], "device": d["name"], "picture": d.get("picture", "phone"),
                    "package": d.get("package", ""), "title_id": tid, "name": g.get("name") or tid, "state": g["state"],
                    "ticked": g["state"] != "newer", "can": True, "why": "", "build": False, "record": "", "size": 0, "took": None}
            if r is None:
                line.update(ticked=False, can=False, why="The PC has no files of this game. Build it once on the Build page")
            else:
                build = r.get("state") != "ready"
                line.update(record=r["id"], build=build, size=r.get("copySize") or 0, took=r.get("took"), version=r.get("version") or "")
                if build and not r.get("inputsOk"):
                    line.update(ticked=False, can=False, why="The files it was built from are gone")
                elif g["state"] == "newer":
                    line["why"] = "A newer build is possible. The game runs as it is"
            if line["ticked"]:
                needs = line["size"] * transfers.ROOM
                if needs > room:
                    line.update(ticked=False, why=f"Needs {gb(needs - room)} more")
                else:
                    room -= needs
            lines.append(line)
        cleans = [x for x in d.get("leftovers", []) if x.get("clean") and x.get("stat")]
        if cleans:
            lines.append({"key": f"{d['serial']}/clean", "kind": "clean", "serial": d["serial"], "device": d["name"], "picture": d.get("picture", "phone"),
                          "package": d.get("package", ""), "name": "Leftovers", "ticked": False, "can": True, "why": "",
                          "size": sum(x.get("size") or 0 for x in cleans),
                          "files": [{"path": x["path"], "size": x["stat"]["size"], "mtime": x["stat"]["mtime"], "words": x.get("sizeWords", "")} for x in cleans]})
        moves = [x for x in d.get("leftovers", []) if x.get("action") == "move" and x.get("stat")]
        if moves:
            lines.append({"key": f"{d['serial']}/move", "kind": "move", "serial": d["serial"], "device": d["name"], "picture": d.get("picture", "phone"),
                          "package": d.get("package", ""), "name": "Game files the device no longer needs", "ticked": False, "can": True, "why": "",
                          "size": sum(x.get("size") or 0 for x in moves),
                          "files": [{"path": x["path"], "size": x["stat"]["size"], "mtime": x["stat"]["mtime"], "words": x.get("sizeWords", "")} for x in moves]})
    for line in lines:
        size = transfers.size_words(line["size"]) if line["size"] else ""
        n = len(line.get("files", []))
        doing = {"game": "Build and copy" if line.get("build") else "Copy", "clean": f"Remove {n} file{'s' if n != 1 else ''}",
                 "move": f"Move {n} file{'s' if n != 1 else ''} to the PC, checked, then remove {'them' if n != 1 else 'it'} from the device"}[line["kind"]]
        line["words"] = " · ".join(w for w in (line["why"], doing if line["can"] else "", size if line["can"] else "") if w)
    return {"lines": lines, "notes": notes, "devices": {d["serial"]: {k: d.get(k) for k in ("name", "free", "speed")} for d in devices}}


def summary(p: dict) -> str:
    """The plan sheet's top line for what is ticked."""
    on = [line for line in p["lines"] if line["ticked"] and line["can"]]
    games = [line for line in on if line["kind"] == "game"]
    builds = {line["record"]: line["took"] for line in games if line["build"]}
    parts = []
    if builds:
        took = list(builds.values())
        n = len(builds)
        parts.append(f"Build {n} game{'s' if n != 1 else ''}" + (f" ({minutes(sum(took))})" if all(isinstance(t, (int, float)) for t in took) else ""))
    if games:
        size = sum(line["size"] for line in games)
        speeds = [p["devices"].get(line["serial"], {}).get("speed") for line in games]
        time_words = f", {minutes(sum(line['size'] / s for line, s in zip(games, speeds)))}" if all(speeds) else ""
        parts.append(f"Copy {len(games)} game{'s' if len(games) != 1 else ''} ({gb(size)}{time_words})")
    n = sum(line["kind"] == "saves" for line in on)
    if n:
        parts.append(f"Bring {n} save{'s' if n != 1 else ''}")
    for kind, verb in (("clean", "Clean up"), ("move", "Move to the PC")):
        size = sum(line["size"] for line in on if line["kind"] == kind)
        if any(line["kind"] == kind for line in on):
            parts.append(f"{verb} {transfers.size_words(size)}")
    if not parts:
        return "Nothing ticked"
    after = []
    for serial in dict.fromkeys(line["serial"] for line in on):
        d = p["devices"].get(serial, {})
        if not d.get("free"):
            continue
        used = sum(line["size"] for line in on if line["serial"] == serial and line["kind"] == "game")
        freed = sum(line["size"] for line in on if line["serial"] == serial and line["kind"] in ("clean", "move"))
        after.append((d["name"], max(0, d["free"] - used + freed)))
    if len(after) == 1:
        parts.append(f"{gb(after[0][1])} free afterwards")
    elif after:
        parts.append("Free afterwards: " + ", ".join(f"{gb(n)} on the {name}" for name, n in after))
    return " · ".join(parts)


def entries(p: dict, new_id) -> list[dict]:
    """The list's entries for the ticked lines, in the order they run: each build once, then each device's work and its Tell the app.
    Build entries carry "record" (the library's id): the caller fills in what the build needs."""
    out, builds = [], {}
    on = [line for line in p["lines"] if line["ticked"] and line["can"]]
    for line in on:
        if line["kind"] == "game" and line["build"] and line["record"] not in builds:
            builds[line["record"]] = new_id()
            out.append({"id": builds[line["record"]], "kind": "build", "record": line["record"], "name": line["name"], "version": line.get("version", "")})
    for serial in dict.fromkeys(line["serial"] for line in on):
        mine = [line for line in on if line["serial"] == serial]
        device = {"serial": serial, "device": mine[0]["device"], "devicePicture": mine[0]["picture"], "package": mine[0]["package"]}
        copies = []
        for line in mine:
            e = {**device, "id": new_id(), "kind": line["kind"], "name": line["name"], "size": line["size"], "version": line.get("version", "")}
            if line["kind"] == "game":
                e.update(kind="copy", title_id=line["title_id"], record=line["record"], after=[builds[line["record"]]] if line["build"] else [])
                copies.append(e["id"])
            elif line["kind"] == "saves":
                e.update(title_id=line["title_id"], backup=line["backup"])
            else:
                e["items"] = [{k: f[k] for k in ("path", "size", "mtime")} for f in line["files"]]
            out.append(e)
        if copies:
            out.append({**device, "id": new_id(), "kind": "scan", "name": "Peanuts Native", "after": copies})
    for e in out:
        if e["kind"] != "build":
            e["doing"] = doing(e)
    return out


def next_steps(rows: list[dict], connected: set[str], now: float) -> tuple[list[str], dict[str, str], dict[str, tuple[str, str]]]:
    """The run rules: one task per device at a time, at most two devices at once, a copy after its build, Tell the app after its
    copies, nothing for a device that is away and nothing within RECHECK s of finding its game running. ends: (state, words) for a
    task that ends, or the changes a copy takes from its finished build (built())."""
    by_id = {r["id"]: r for r in rows}
    busy = {r["serial"] for r in rows if r.get("kind") in DEVICE_KINDS and r["state"] == "running"}
    start, waits, ends = [], {}, {}
    for r in rows:
        if r.get("kind") not in DEVICE_KINDS or r["state"] != "waiting":
            continue
        deps = [by_id.get(i) for i in r.get("after") or []]
        if r["kind"] == "copy" and deps:  # a build that ended already handed its pack over (built()); this one still runs, or is gone
            dep = deps[0]
            if dep is None:
                ends[r["id"]] = ("skipped", "Not copied: its build was taken off the list")
                continue
            if dep["state"] not in SETTLED:
                waits[r["id"]] = "Waits for its build"
                continue
            got = built(dep)
            ends[r["id"]] = got
            if isinstance(got, tuple):
                continue
            # not handed over yet (after_build does that): it takes the pack now and may start in this pass
        if r["kind"] == "scan":
            if any(d is not None and d["state"] not in SETTLED and not isinstance(ends.get(d["id"]), tuple) for d in deps):
                waits[r["id"]] = "After the copies"
                continue
            if not r.get("new"):  # set when one of its copies landed; kept in queue.json when the copies' rows are gone
                ends[r["id"]] = ("skipped", "Nothing new to tell the app")
                continue
        if r["serial"] not in connected:
            waits[r["id"]] = f"Waits for the {r.get('device') or 'device'}"
        elif (r.get("retry") or 0) > now:
            waits[r["id"]] = "Waits until the game is closed"
        elif r["serial"] in busy or len(busy) >= DEVICES_AT_ONCE:
            waits[r["id"]] = "Waiting"
        else:
            start.append(r["id"])
            busy.add(r["serial"])
    return start, waits, ends


def built(build: dict) -> tuple[str, str] | dict:
    """What a build that ended means for a copy waiting for it: {"pack", "nup", "after": []} to carry on its own, or (state, words)
    to end it."""
    pack = (build.get("result") or {}).get("pack")
    if build["state"] in ("ready", "copied") and pack:
        return {"pack": pack, "nup": build["result"].get("game", ""), "after": []}
    return ("skipped", "Not copied: the build was stopped" if build["state"] == "stopped" else "Not copied: the build failed")


# ---- The work, on a thread ----


def game_busy(transport: str, package: str) -> bool:
    """A game runs on the device: its game process, a game in front, or status.json's game.running. A status.json that says
    running while neither of the others does may be old: the app is asked for a fresh one, which is safe then."""
    if control.game_running(transport, package) or control.game_in_front(transport):
        return True
    if not ((control.read_status(transport, package) or {}).get("game") or {}).get("running"):
        return False
    try:
        control.send(transport, package, "status", timeout=10)
    except control.GameRunning:
        return True
    except adb.AdbError:
        pass
    return bool(((control.read_status(transport, package) or {}).get("game") or {}).get("running"))


def run(e: dict, transport: str, progress=None, stop=None, folder: Path | None = None) -> dict:
    """One device task. Returns {"state", "note", "speed"?}; raises control.GameRunning while a game runs (the task waits and
    tries again), transfers.TransferError and adb.AdbError for the caller to put in words."""
    pkg, name = e["package"], f"the {e.get('device') or 'device'}"
    if e["kind"] != "scan" and game_busy(transport, pkg):
        raise control.GameRunning("A game is running on the device")
    if e["kind"] == "copy":
        got = transfers.copy_game(transport, pkg, Path(e["pack"]), Path(e["nup"]) if e.get("nup") and Path(e["nup"]).exists() else None,
                                  progress=progress, stop=stop, scan=False, name=name)
        sent = got["sent"]
        return {"state": "copied", "note": (f"Copied {transfers.size_words(sent)}" if sent else "Already there") + (f". {got['note']}" if got.get("note") else "")}
    if e["kind"] == "clean":
        gone = transfers.remove(transport, pkg, e["items"])
        left = len(e["items"]) - len(gone)
        return {"state": "done", "note": f"Removed {len(gone)}" + (f". {left} changed since it was read and stayed" if left else "")}
    if e["kind"] == "move":
        confirmed = {x["path"]: x for x in e["items"]}
        moved = transfers.move_to_pc(transport, list(confirmed), folder, progress=progress, stop=stop, name=name)
        # only what is still exactly as the plan sheet showed it, and only once the PC's copy checked out
        items = [confirmed[o["device"]] for o in moved if o["ok"] and o["mtime"] == confirmed[o["device"]]["mtime"] and o["size"] == confirmed[o["device"]]["size"]]
        gone = transfers.remove(transport, pkg, items)
        return {"state": "done", "note": f"Moved {len(gone)} to {folder}" + ("" if len(gone) == len(moved) else f". {len(moved) - len(gone)} stayed on the device")}
    if e["kind"] == "saves":  # never over a save: one the device has, even one made since the plan, stays as it is
        import saves

        if saves.has_save(transport, pkg, e["title_id"]):
            return {"state": "skipped", "note": "The device has a save of its own. It stays as it is"}
        saves.put(transport, pkg, e["title_id"], e["backup"])
        return {"state": "done", "note": "The save is on the device"}
    if e["kind"] == "scan":
        last = control.send(transport, pkg, "scan")
        return {"state": "done" if last.get("ok") else "failed", "note": "The app looked for new games" if last.get("ok") else last.get("message") or "The app did not scan"}
    raise ValueError(e["kind"])


def ended(exc: Exception, e: dict) -> tuple[str, str]:
    """(state, the row's words) for a device task that did not finish."""
    what = {"copy": "Not copied", "clean": "Nothing removed", "move": "Not moved", "scan": "Not told", "saves": "Save not put"}[e["kind"]]
    if isinstance(exc, transfers.Stopped):
        return "stopped", "Stopped. Nothing is left half done"
    if isinstance(exc, transfers.LowBattery):
        return "failed", f"{what}: the battery is low and it is not charging"
    if isinstance(exc, (transfers.TransferError, adb.AdbError)):
        return "failed", f"{what}: {str(exc).rstrip('.')}"
    return "failed", f"{what}: {exc}"


def doing(e: dict) -> str:
    """"Copy to the Thor" for a device task."""
    return KIND_WORDS[e["kind"]].format(e.get("device") or "device")
