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

import codecs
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


class InstallFailed(AdbError):
    """The package manager refused the APK; the text is its answer (Failure [INSTALL_FAILED_...])."""


def install(serial: str, apk: Path, timeout: float = 300.0) -> str:
    """Installs an APK, or updates the app in place keeping its data, as adb install does: the package manager reads the file from this
    connection (exec:cmd package install -r -S <size>). Returns its answer ("Success"); raises InstallFailed with its words otherwise.
    Nothing here uninstalls or downgrades: an app signed with another key stays as it is (INSTALL_FAILED_UPDATE_INCOMPATIBLE)."""
    apk = Path(apk)
    answer = bytearray()
    with _connect(timeout) as s:
        _request(s, f"host:transport:{serial}")
        _request(s, f"exec:cmd package install -r -S {apk.stat().st_size}")
        try:
            with apk.open("rb") as f:
                while chunk := f.read(BATCH):
                    s.sendall(chunk)
            while got := s.recv(4096):  # the answer, until the device closes the connection
                answer += got
        except socket.timeout as e:
            raise AdbError("The device took too long to install the app.") from e
        except OSError as e:
            raise AdbError(f"The connection to adb broke ({e}).") from e
    text = answer.decode("utf-8", "replace").strip()
    if (text.splitlines() or [""])[-1].strip() != "Success":
        raise InstallFailed(text or "The device gave no answer to the install.")
    return text


def stream(serial: str, command: str, on_out: Callable[[str], None], stop: Callable[[], bool], timeout: float = 10.0) -> int | None:
    """A shell command that goes on (logcat): on_out gets its stdout as it comes, until it ends or stop() is true. Closing the
    connection ends the command on the device. Returns its exit code, None when it was stopped. Call it on a thread."""
    text = codecs.getincrementaldecoder("utf-8")("replace")  # a character may be cut between two frames
    with _connect(timeout) as s:
        _request(s, f"host:transport:{serial}")
        _request(s, "shell,v2,raw:" + command)
        while not stop():
            if not select.select([s], [], [], 0.25)[0]:
                continue
            try:
                if not s.recv(5, socket.MSG_PEEK):
                    return None  # closed without an exit code
            except OSError as e:
                raise AdbError(f"The connection to adb broke ({e}).") from e
            head = _exact(s, 5)
            kind, body = head[0], _exact(s, struct.unpack("<I", head[1:])[0])
            if kind == 1:
                on_out(text.decode(body))
            elif kind == 3:
                return body[0] if body else None
    return None


# -- sync: files ------------------------------------------------------------------------------------------------------
# sendrecv_v2 (SYNC.TXT, file_sync_protocol.h): SND2 + path, then SND2 + mode + flags; RCV2 + path, then RCV2 + flags. The DATA
# blocks then carry one compressed stream (flag 4: zstd), still at most 64 KiB each. Used only when the server and the device
# both list the feature; otherwise SEND "path,mode" and RECV as before.

ZSTD = 4
BATCH = 1024 * 1024  # DATA blocks go out in one write of about this size: far fewer system calls than one per block
_features: dict[tuple[int, str], set[str]] = {}

try:
    from compression import zstd as _zstd  # Python 3.14
except ImportError:  # pragma: no cover - the bundled Python is 3.14
    _zstd = None


def features(serial: str, timeout: float = 10.0) -> set[str]:
    """What the server and the device both offer (sendrecv_v2, sendrecv_v2_zstd, shell_v2, ...), asked once per device."""
    key = (port(), serial)
    if key not in _features:
        both = set(host(f"host-serial:{serial}:features", timeout).split(","))
        try:
            both &= set(host("host:host-features", timeout).split(","))
        except AdbError:
            both = set()  # a server too old to say what it offers: the first protocol only
        _features[key] = both
    return _features[key]


def _sync(serial: str, timeout: float) -> socket.socket:
    s = _connect(timeout)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 * BATCH)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * BATCH)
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


class Sync:
    """One sync: connection for many files in a row (no new connection per file). `with adb.Sync(serial) as s: s.push(...)`.
    compress=False sends and fetches without zstd even where the device offers it."""

    def __init__(self, serial: str, timeout: float = 60.0, compress: bool = True) -> None:
        offered = features(serial)
        self.v2 = "sendrecv_v2" in offered
        self.zstd = self.v2 and compress and _zstd is not None and "sendrecv_v2_zstd" in offered
        self.s = _sync(serial, timeout)

    def __enter__(self) -> "Sync":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        try:
            _say(self.s, b"QUIT", value=0)
        except OSError:
            pass
        self.s.close()

    def stat(self, path: str) -> tuple[int, int, int] | None:
        """(mode, size, mtime) of a device path, None when it is not there."""
        _say(self.s, b"STAT", path.encode("utf-8"))
        answer = _exact(self.s, 16)
        if answer[:4] != b"STAT":
            raise AdbError(f"adb answered {answer[:4]!r} to STAT.")
        mode, size, mtime = struct.unpack("<III", answer[4:])
        return None if mode == 0 else (mode, size, mtime)

    def listdir(self, path: str) -> list[tuple[str, int, int, int]]:
        """(name, mode, size, mtime) of each entry in a device folder, without . and .."""
        found = []
        _say(self.s, b"LIST", path.encode("utf-8"))
        while True:
            head = _exact(self.s, 20)
            word = head[:4]
            if word == b"DONE":
                return found
            if word == b"FAIL":
                raise _fail(self.s, struct.unpack("<I", head[4:8])[0])
            if word != b"DENT":
                raise AdbError(f"adb answered {word!r} to LIST.")
            mode, size, mtime, n = struct.unpack("<IIII", head[4:])
            name = _exact(self.s, n).decode("utf-8", "replace")
            if name not in (".", ".."):
                found.append((name, mode, size, mtime))

    def push(self, local: Path, remote: str, mode: int = 0o644, progress: Callable[[int], None] | None = None) -> None:
        """A PC file to a device path, with the file's own time. progress gets the bytes of the file read so far; it may raise
        to stop the copy. A stopped or failed copy leaves the device file as adb leaves it: callers copy to a .tmp name and swap."""
        local = Path(local)
        s = self.s
        try:
            if self.v2:
                _say(s, b"SND2", remote.encode("utf-8"))
                s.sendall(b"SND2" + struct.pack("<II", mode, ZSTD if self.zstd else 0))
            else:
                _say(s, b"SEND", f"{remote},{mode}".encode("utf-8"))
            packer = _zstd.ZstdCompressor(level=1) if self.zstd else None
            out, read = bytearray(), 0

            def put(data: bytes) -> None:
                for i in range(0, len(data), CHUNK):
                    part = data[i:i + CHUNK]
                    out.extend(b"DATA" + struct.pack("<I", len(part)) + part)
                if len(out) >= BATCH:
                    s.sendall(out)
                    out.clear()

            with local.open("rb") as f:
                while chunk := f.read(CHUNK):
                    put(packer.compress(chunk) if packer else chunk)
                    read += len(chunk)
                    if progress:
                        progress(read)
            if packer:
                put(packer.flush())
            s.sendall(bytes(out) + b"DONE" + struct.pack("<I", int(local.stat().st_mtime)))
            answer = _exact(s, 8)
            if answer[:4] == b"FAIL":
                raise _fail(s, struct.unpack("<I", answer[4:])[0])
            if answer[:4] != b"OKAY":
                raise AdbError(f"adb answered {answer[:4]!r} to SEND.")
        except OSError as e:
            raise AdbError(f"The copy to the device broke ({e}).") from e

    def pull(self, remote: str, local: Path, progress: Callable[[int], None] | None = None) -> None:
        """A device file to the PC. It is written to <local>.part and takes the name only when it is whole. progress gets the
        bytes written so far; it may raise to stop."""
        local = Path(local)
        part = local.with_name(local.name + ".part")
        s = self.s
        try:
            if self.v2:
                _say(s, b"RCV2", remote.encode("utf-8"))
                s.sendall(b"RCV2" + struct.pack("<I", ZSTD if self.zstd else 0))
            else:
                _say(s, b"RECV", remote.encode("utf-8"))
            unpacker = _zstd.ZstdDecompressor() if self.zstd else None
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
                    data = _exact(s, n)
                    if unpacker:
                        data = unpacker.decompress(data)
                    f.write(data)
                    got += len(data)
                    if progress:
                        progress(got)
            os.replace(part, local)
        finally:
            part.unlink(missing_ok=True)


def stat(serial: str, path: str, timeout: float = 10.0) -> tuple[int, int, int] | None:
    """(mode, size, mtime) of a device path, None when it is not there."""
    with Sync(serial, timeout) as s:
        return s.stat(path)


def listdir(serial: str, path: str, timeout: float = 30.0) -> list[tuple[str, int, int, int]]:
    """(name, mode, size, mtime) of each entry in a device folder, without . and .."""
    with Sync(serial, timeout) as s:
        return s.listdir(path)


def push(serial: str, local: Path, remote: str, mode: int = 0o644, progress: Callable[[int], None] | None = None, timeout: float = 60.0) -> None:
    """One file; see Sync.push. Many files go faster through one Sync."""
    with Sync(serial, timeout) as s:
        s.push(local, remote, mode, progress)


def pull(serial: str, remote: str, local: Path, progress: Callable[[int], None] | None = None, timeout: float = 60.0) -> None:
    """One file; see Sync.pull."""
    with Sync(serial, timeout) as s:
        s.pull(remote, local, progress)
