# Developed by @davdxpx
"""The Peanuts Native app's control interface over adb (peanuts/docs/CONTROL.md upstream): its status.json and its commands.

Commands go as `am start -n <package>/dev.peanuts.ctl.Command -e cmd ... -e id <token>`; the answer is status.json's
last_result with that id and pending false. No command is sent while a game runs on the device: even an activity that
draws nothing could pause it, and so could a command to another app while a game is in front. send() checks both right
before every command, not once per visit.
"""
from __future__ import annotations

import json
import secrets
import shlex
import time

import adb

COMMAND = "dev.peanuts.ctl.Command"
RELEASE = "dev.nxnative.android.peanuts"  # the release app; test builds use other dev.nxnative.android.* names


class GameRunning(adb.AdbError):
    """A game runs on the device: the command was not sent."""


class NoControl(adb.AdbError):
    """The app has no control interface (older than Peanuts Native 0.1.10, or not installed)."""


def app_dir(package: str) -> str:
    """The app's own folder on shared storage, as adb's shell reaches it."""
    return f"/storage/emulated/0/Android/data/{package}/files"


def packages(serial: str) -> list[str]:
    """The Peanuts Native apps on the device (dev.nxnative.android and its variants), release app first."""
    r = adb.shell(serial, "pm list packages dev.nxnative.android")
    found = sorted({line.split(":", 1)[1].strip() for line in r.out.splitlines() if line.startswith("package:dev.nxnative.android")})
    return sorted(found, key=lambda p: p != RELEASE)


def game_running(serial: str, package: str) -> bool:
    """True when the app's game process runs. Works before the app ever wrote a status.json."""
    r = adb.shell(serial, f"pidof {shlex.quote(package + ':game')}")
    return r.code == 0 and bool(r.out.strip())


def game_in_front(serial: str) -> bool:
    """True when a game of any Peanuts Native app is the activity in front. Starting any activity then, even another app's
    that draws nothing, pauses that game for a moment, so no command goes to any app."""
    r = adb.shell(serial, "dumpsys activity activities | grep -m1 topResumedActivity")
    return "dev.nxnative.android" in r.out and "GameActivity" in r.out


def read_status(serial: str, package: str) -> dict | None:
    """The app's ctl/status.json, None when there is none yet (it is written after the first command of an app process) or it
    cannot be read. Reading sends nothing to the app."""
    r = adb.shell(serial, f"cat {shlex.quote(app_dir(package) + '/ctl/status.json')}")
    if r.code != 0 or not r.out.strip():
        return None
    try:
        data = json.loads(r.out)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _closed(serial: str, package: str) -> bool:
    """True when status.json is there but adb may not read it: a ctl folder made by adb shell, without the setgid bit, gives the app's
    files the app's own group in place of ext_data_rw."""
    r = adb.shell(serial, f"cat {shlex.quote(app_dir(package) + '/ctl/status.json')}")
    return "Permission denied" in r.err


def send(serial: str, package: str, cmd: str, timeout: float = 30.0, **args) -> dict:
    """Sends one command and returns its last_result (ok, error, message, data). Raises GameRunning without sending when a game
    runs, NoControl when the app has no control interface, adb.AdbError when no answer comes within timeout seconds."""
    if game_running(serial, package) or game_in_front(serial):
        raise GameRunning("A game is running on the device. The PC waits until it is closed.")
    token = "pnbw-" + secrets.token_hex(4)
    words = ["am", "start", "-n", f"{package}/{COMMAND}", "-e", "cmd", cmd]
    for key, value in args.items():
        words += ["-e", key, str(value).lower() if isinstance(value, bool) else str(value)]
    words += ["-e", "id", token]
    r = adb.shell(serial, shlex.join(words))
    said = (r.out + r.err).strip()
    if r.code != 0 or "Error" in said:
        if "does not exist" in said or "Unable to resolve" in said:
            raise NoControl("This Peanuts Native has no control interface. Update it to 0.1.10 or later.")
        raise adb.AdbError(said or f"am start ended with {r.code}")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        status = read_status(serial, package)
        if status is None and _closed(serial, package):
            ctl = app_dir(package) + "/ctl"
            raise adb.AdbError(f"The app answers, but adb may not read {ctl}/status.json (Permission denied): that folder was not made by the app. "
                               f"Run adb shell chmod 2770 '{ctl}' once, then look again.")
        last = (status or {}).get("last_result") or {}
        if last.get("id") == token and not last.get("pending"):
            return last
        time.sleep(0.5)
    raise adb.AdbError(f"The app gave no answer to {cmd} in {timeout:.0f} s.")
