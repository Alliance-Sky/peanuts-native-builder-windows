# Developed by @davdxpx
"""The adb server's own protocol on 127.0.0.1, without the adb program.

The adb program stops a server of another version when it starts, so a user with Android Studio or scrcpy open would lose
their devices. This module only talks to the server that runs (port ANDROID_ADB_SERVER_PORT, default 5037), and
start_server() starts the bundled one only when none answers; nothing here ever stops a server.

Protocol as adb's own docs describe it (SERVICES.TXT, SYNC.TXT): a host request is its length as four hex digits and the
request; the server answers OKAY or FAIL with a hex-length message. shell,v2 frames are one byte of kind (1 stdout, 2 stderr,
3 exit code) and a little-endian length. sync messages are four letters and a little-endian length or value.
"""
from __future__ import annotations

import os
import select
import socket
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import peanuts_gui_win as core

CHUNK = 64 * 1024  # sync DATA may carry at most 64 KiB
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class AdbError(Exception):
    """No server, a FAIL from the server or the device, a broken connection or a timeout; the text says which."""


@dataclass
class Result:
    out: str
    err: str
    code: int | None  # None: the shell ended without an exit code


def port() -> int:
    return int(os.environ.get("ANDROID_ADB_SERVER_PORT") or 5037)


def _connect(timeout: float) -> socket.socket:
    try:
        return socket.create_connection(("127.0.0.1", port()), timeout=timeout)
    except OSError as e:
        raise AdbError(f"No adb server answers on port {port()} ({e}).") from e


def _exact(s: socket.socket, n: int) -> bytes:
    data = bytearray()
    while len(data) < n:
        try:
            got = s.recv(n - len(data))
        except socket.timeout as e:
            raise AdbError("adb took too long to answer.") from e
        except OSError as e:
            raise AdbError(f"The connection to adb broke ({e}).") from e
        if not got:
            raise AdbError("adb closed the connection.")
        data += got
    return bytes(data)


def _hex_block(s: socket.socket) -> str:
    return _exact(s, int(_exact(s, 4), 16)).decode("utf-8", "replace")


def _request(s: socket.socket, request: str) -> None:
    """Sends one request and takes the server's OKAY; a FAIL becomes AdbError with the server's words."""
    body = request.encode("utf-8")
    try:
        s.sendall(b"%04x" % len(body) + body)
    except OSError as e:
        raise AdbError(f"The connection to adb broke ({e}).") from e
    status = _exact(s, 4)
    if status == b"FAIL":
        raise AdbError(_hex_block(s))
    if status != b"OKAY":
        raise AdbError(f"adb answered {status!r} to {request.split(':', 2)[1] if ':' in request else request}.")


def host(request: str, timeout: float = 10.0) -> str:
    """A host request that answers with one block of text (host:version, host:devices-l, ...)."""
    with _connect(timeout) as s:
        _request(s, request)
        return _hex_block(s)


def running(timeout: float = 2.0) -> bool:
    try:
        host("host:version", timeout)
        return True
    except AdbError:
        return False


def start_server(adb_exe: Path | None, wait: float = 10.0) -> bool:
    """True when a server answers. Starts the bundled adb's server only when none does; never stops or restarts one."""
    if running():
        return True
    if not adb_exe or not Path(adb_exe).is_file():
        return False
    try:
        subprocess.run([str(adb_exe), "-P", str(port()), "start-server"], capture_output=True, timeout=wait + 20, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if running():
            return True
        time.sleep(0.2)
    return False


def devices(timeout: float = 10.0) -> list[dict]:
    """The devices the server sees: serial, name (the model), ready (False: not allowed yet, or offline)."""
    return core.parse_adb_devices(host("host:devices-l", timeout))


def track(on_change: Callable[[list[dict]], None], stop: Callable[[], bool] = lambda: False) -> None:
    """Calls on_change with the whole device list at once and after every change, until stop() is true. Runs until then:
    call it on a thread. Raises AdbError when the server goes away (the caller waits and tries again)."""
    with _connect(10.0) as s:
        _request(s, "host:track-devices-l")
        while not stop():
            ready, _, _ = select.select([s], [], [], 0.5)
            if ready:
                on_change(core.parse_adb_devices(_hex_block(s)))


def shell(serial: str, command: str, timeout: float = 30.0) -> Result:
    """One shell command on the device (shell,v2: stdout, stderr and the exit code apart). AdbError after timeout seconds."""
    deadline = time.monotonic() + timeout
    with _connect(timeout) as s:
        _request(s, f"host:transport:{serial}")
        _request(s, "shell,v2,raw:" + command)
        out, err, code = bytearray(), bytearray(), None
        while True:
            s.settimeout(max(0.1, deadline - time.monotonic()))
            try:
                head = s.recv(5, socket.MSG_PEEK)
            except socket.timeout as e:
                raise AdbError(f"The device took longer than {timeout:.0f} s: {command[:80]}") from e
            if not head:
                break
            head = _exact(s, 5)
            kind, n = head[0], struct.unpack("<I", head[1:])[0]
            body = _exact(s, n)
            if kind == 1:
                out += body
            elif kind == 2:
                err += body
            elif kind == 3:
                code = body[0] if body else None
                break
    return Result(out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), code)


# -- sync: files ------------------------------------------------------------------------------------------------------


def _sync(serial: str, timeout: float) -> socket.socket:
    s = _connect(timeout)
    try:
        _request(s, f"host:transport:{serial}")
        _request(s, "sync:")
    except AdbError:
        s.close()
        raise
    return s


def _say(s: socket.socket, word: bytes, payload: bytes = b"", value: int | None = None) -> None:
    s.sendall(word + struct.pack("<I", len(payload) if value is None else value) + payload)


def _fail(s: socket.socket, length: int) -> AdbError:
    return AdbError(_exact(s, length).decode("utf-8", "replace"))


def _quit(s: socket.socket) -> None:
    try:
        _say(s, b"QUIT", value=0)
    except OSError:
        pass
    s.close()


def stat(serial: str, path: str, timeout: float = 10.0) -> tuple[int, int, int] | None:
    """(mode, size, mtime) of a device path, None when it is not there."""
    s = _sync(serial, timeout)
    try:
        _say(s, b"STAT", path.encode("utf-8"))
        answer = _exact(s, 16)
        if answer[:4] != b"STAT":
            raise AdbError(f"adb answered {answer[:4]!r} to STAT.")
        mode, size, mtime = struct.unpack("<III", answer[4:])
        return None if mode == 0 else (mode, size, mtime)
    finally:
        _quit(s)


def listdir(serial: str, path: str, timeout: float = 30.0) -> list[tuple[str, int, int, int]]:
    """(name, mode, size, mtime) of each entry in a device folder, without . and .."""
    s = _sync(serial, timeout)
    found = []
    try:
        _say(s, b"LIST", path.encode("utf-8"))
        while True:
            head = _exact(s, 20)
            word = head[:4]
            if word == b"DONE":
                return found
            if word == b"FAIL":
                raise _fail(s, struct.unpack("<I", head[4:8])[0])
            if word != b"DENT":
                raise AdbError(f"adb answered {word!r} to LIST.")
            mode, size, mtime, n = struct.unpack("<IIII", head[4:])
            name = _exact(s, n).decode("utf-8", "replace")
            if name not in (".", ".."):
                found.append((name, mode, size, mtime))
    finally:
        _quit(s)


def push(serial: str, local: Path, remote: str, mode: int = 0o644, progress: Callable[[int], None] | None = None, timeout: float = 60.0) -> None:
    """A PC file to a device path, with the file's own time. progress gets the bytes sent so far. A failed copy leaves the
    device file as adb leaves it (whole or not there); callers copy to a .tmp name and swap."""
    local = Path(local)
    s = _sync(serial, timeout)
    try:
        _say(s, b"SEND", f"{remote},{mode}".encode("utf-8"))
        sent = 0
        with local.open("rb") as f:
            while chunk := f.read(CHUNK):
                _say(s, b"DATA", chunk)
                sent += len(chunk)
                if progress:
                    progress(sent)
        _say(s, b"DONE", value=int(local.stat().st_mtime))
        answer = _exact(s, 8)
        if answer[:4] == b"FAIL":
            raise _fail(s, struct.unpack("<I", answer[4:])[0])
        if answer[:4] != b"OKAY":
            raise AdbError(f"adb answered {answer[:4]!r} to SEND.")
    except OSError as e:
        raise AdbError(f"The copy to the device broke ({e}).") from e
    finally:
        _quit(s)


def pull(serial: str, remote: str, local: Path, progress: Callable[[int], None] | None = None, timeout: float = 60.0) -> None:
    """A device file to the PC. It is written to <local>.part and takes the name only when it is whole."""
    local = Path(local)
    part = local.with_name(local.name + ".part")
    s = _sync(serial, timeout)
    try:
        _say(s, b"RECV", remote.encode("utf-8"))
        got = 0
        with part.open("wb") as f:
            while True:
                head = _exact(s, 8)
                word, n = head[:4], struct.unpack("<I", head[4:])[0]
                if word == b"DONE":
                    break
                if word == b"FAIL":
                    raise _fail(s, n)
                if word != b"DATA":
                    raise AdbError(f"adb answered {word!r} to RECV.")
                f.write(_exact(s, n))
                got += n
                if progress:
                    progress(got)
        os.replace(part, local)
    finally:
        part.unlink(missing_ok=True)
        _quit(s)
