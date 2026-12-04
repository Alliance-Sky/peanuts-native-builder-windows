# Developed by @davdxpx
"""A stand-in adb server for tests: it speaks the server's protocol on a free port of 127.0.0.1, with no device and no adb.

    with FakeAdb(tmp, shell=handler) as fake:      # sets ANDROID_ADB_SERVER_PORT for gui/adb.py while it runs
        adb.devices()                              # the devices of fake.devices_text
        adb.push("serial", local, "/sdcard/x")     # lands in tmp/sdcard/x: the folder stands for every device's storage

- host:version, host:devices-l and host:track-devices-l (fake.set_devices() sends the new list to every tracker);
- host:transport:<serial>, then shell,v2,raw:<command>: the answer is shell(serial, command) -> (stdout, stderr, exit code);
- host-serial:<serial>:features and host:host-features (fake.features; set it to "" for a server without sendrecv_v2);
- sync: STAT, LIST, SEND and SND2 (with the file's time; zstd when asked), RECV and RCV2, QUIT on the folder;
- files(fake) is a shell handler for the commands gui/transfers.py runs on the folder (cp -a, sha256sum, rm, mv, df, mkdir -p,
  dumpsys battery); fake.free and fake.battery set what df and dumpsys answer.
fake.requests lists every request in order (host requests, shell commands as "shell:<command>", sync as "sync:<WORD> <path>").
"""
from __future__ import annotations

import hashlib
import os
import shlex
import shutil
import socket
import stat as st
import struct
import threading
from pathlib import Path
from typing import Callable

from compression import zstd

FEATURES = "shell_v2,cmd,stat_v2,ls_v2,sendrecv_v2,sendrecv_v2_brotli,sendrecv_v2_lz4,sendrecv_v2_zstd"

THOR = "7f4b4626\tdevice product:kalama model:AYN_Thor device:kalama transport_id:1\n"


class FakeAdb:
    def __init__(self, root: Path, devices: str = THOR, shell: Callable[[str, str], tuple[str, str, int]] | None = None) -> None:
        self.root = Path(root)
        self.devices_text = devices
        self.shell = shell or (lambda serial, command: ("", "", 0))
        self.requests: list[str] = []
        self.features = FEATURES
        self.compressed = 0  # files sent or fetched with zstd
        self.free = 64 * 1024 ** 3  # bytes df gives as available
        self.battery = (100, 2)  # level, status (2 charging, 3 discharging)
        self._trackers: list[socket.socket] = []
        self._lock = threading.Lock()
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(16)
        self.port = self._server.getsockname()[1]
        self._old_port = None
        self._open = True

    # -- life ---------------------------------------------------------------------------------------------------------

    def __enter__(self) -> "FakeAdb":
        self._old_port = os.environ.get("ANDROID_ADB_SERVER_PORT")
        os.environ["ANDROID_ADB_SERVER_PORT"] = str(self.port)
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        self._open = False
        self._server.close()
        with self._lock:
            for t in self._trackers:
                t.close()
        if self._old_port is None:
            os.environ.pop("ANDROID_ADB_SERVER_PORT", None)
        else:
            os.environ["ANDROID_ADB_SERVER_PORT"] = self._old_port

    def set_devices(self, text: str) -> None:
        self.devices_text = text
        with self._lock:
            for t in list(self._trackers):
                try:
                    self._block(t, text)
                except OSError:
                    self._trackers.remove(t)

    def path(self, device_path: str) -> Path:
        return self.root / device_path.lstrip("/")

    def serials(self) -> list[str]:
        return [line.split()[0] for line in self.devices_text.splitlines() if line.strip()]

    # -- protocol -----------------------------------------------------------------------------------------------------

    def _accept(self) -> None:
        while self._open:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    @staticmethod
    def _exact(conn: socket.socket, n: int) -> bytes:
        data = b""
        while len(data) < n:
            got = conn.recv(n - len(data))
            if not got:
                raise ConnectionError
            data += got
        return data

    @staticmethod
    def _block(conn: socket.socket, text: str) -> None:
        body = text.encode("utf-8")
        conn.sendall(b"%04x" % len(body) + body)

    def _fail(self, conn: socket.socket, why: str) -> None:
        conn.sendall(b"FAIL")
        self._block(conn, why)

    def _serve(self, conn: socket.socket) -> None:
        keep = False
        try:
            serial = None
            while True:
                request = self._exact(conn, int(self._exact(conn, 4), 16)).decode("utf-8")
                self.requests.append(request if not request.startswith("shell") else "shell:" + request.split(":", 1)[1])
                if request == "host:version":
                    conn.sendall(b"OKAY")
                    self._block(conn, "%04x" % 41)
                    return
                if request == "host:devices-l":
                    conn.sendall(b"OKAY")
                    self._block(conn, self.devices_text)
                    return
                if request == "host:track-devices-l":
                    conn.sendall(b"OKAY")
                    self._block(conn, self.devices_text)
                    with self._lock:
                        self._trackers.append(conn)
                    keep = True
                    return
                if request == "host:host-features" or (request.startswith("host-serial:") and request.endswith(":features")):
                    conn.sendall(b"OKAY")
                    self._block(conn, self.features)
                    return
                if request.startswith("host:transport:"):
                    serial = request.split(":", 2)[2]
                    if serial not in self.serials():
                        self._fail(conn, f"device '{serial}' not found")
                        return
                    conn.sendall(b"OKAY")
                    continue
                if serial and request.startswith("shell,v2,raw:"):
                    conn.sendall(b"OKAY")
                    out, err, code = self.shell(serial, request.split(":", 1)[1])
                    for kind, text in ((1, out), (2, err)):
                        if text:
                            body = text.encode("utf-8")
                            conn.sendall(bytes([kind]) + struct.pack("<I", len(body)) + body)
                    conn.sendall(bytes([3]) + struct.pack("<I", 1) + bytes([code & 0xFF]))
                    return
                if serial and request == "sync:":
                    conn.sendall(b"OKAY")
                    self._sync(conn)
                    return
                self._fail(conn, f"unknown request {request}")
                return
        except (ConnectionError, OSError):
            pass
        finally:
            if not keep:
                conn.close()

    def _sync(self, conn: socket.socket) -> None:
        while True:
            word = self._exact(conn, 4)
            n = struct.unpack("<I", self._exact(conn, 4))[0]
            if word == b"QUIT":
                return
            arg = self._exact(conn, n).decode("utf-8")
            self.requests.append(f"sync:{word.decode()} {arg}")
            if word == b"STAT":
                p = self.path(arg)
                if p.exists():
                    s = p.stat()
                    mode = (st.S_IFDIR | 0o771) if p.is_dir() else (st.S_IFREG | 0o660)
                    conn.sendall(b"STAT" + struct.pack("<III", mode, s.st_size if p.is_file() else 4096, int(s.st_mtime)))
                else:
                    conn.sendall(b"STAT" + struct.pack("<III", 0, 0, 0))
            elif word == b"LIST":
                p = self.path(arg)
                if p.is_dir():
                    for child in sorted(p.iterdir()):
                        s = child.stat()
                        mode = (st.S_IFDIR | 0o771) if child.is_dir() else (st.S_IFREG | 0o660)
                        name = child.name.encode("utf-8")
                        conn.sendall(b"DENT" + struct.pack("<IIII", mode, s.st_size if child.is_file() else 4096, int(s.st_mtime), len(name)) + name)
                conn.sendall(b"DONE" + struct.pack("<IIII", 0, 0, 0, 0))
            elif word in (b"SEND", b"SND2"):
                if word == b"SND2":
                    path, (_two, _mode, flags) = arg, struct.unpack("<III", self._exact(conn, 12))
                else:
                    path, flags = arg.rpartition(",")[0], 0
                data = bytearray()
                while True:
                    w = self._exact(conn, 4)
                    m = struct.unpack("<I", self._exact(conn, 4))[0]
                    if w == b"DATA":
                        data += self._exact(conn, m)
                    elif w == b"DONE":
                        target = self.path(path)
                        if not target.parent.is_dir():
                            why = f"{path}: no such folder".encode()
                            conn.sendall(b"FAIL" + struct.pack("<I", len(why)) + why)
                            break
                        self.compressed += bool(flags & 4)
                        target.write_bytes(zstd.decompress(bytes(data)) if flags & 4 and data else bytes(data))
                        os.utime(target, (m, m))
                        conn.sendall(b"OKAY" + struct.pack("<I", 0))
                        break
            elif word in (b"RECV", b"RCV2"):
                flags = struct.unpack("<II", self._exact(conn, 8))[1] if word == b"RCV2" else 0
                p = self.path(arg)
                if not p.is_file():
                    why = f"remote object '{arg}' does not exist".encode()
                    conn.sendall(b"FAIL" + struct.pack("<I", len(why)) + why)
                    continue
                data = p.read_bytes()
                if flags & 4:
                    self.compressed += 1
                    data = zstd.compress(data)
                for i in range(0, len(data), 64 * 1024):
                    chunk = data[i:i + 64 * 1024]
                    conn.sendall(b"DATA" + struct.pack("<I", len(chunk)) + chunk)
                conn.sendall(b"DONE" + struct.pack("<I", 0))


def files(fake: FakeAdb, other: Callable[[str, str], tuple[str, str, int]] | None = None) -> Callable[[str, str], tuple[str, str, int]]:
    """A shell handler for the file commands gui/transfers.py runs, on fake's folder; other commands go to other. Commands
    joined with && run one after another while each succeeds."""

    def one(serial: str, words: list[str]) -> tuple[str, str, int]:
        cmd, args = words[0], words[1:]
        if cmd == "mkdir" and args[:1] == ["-p"]:
            for a in args[1:]:
                fake.path(a).mkdir(parents=True, exist_ok=True)
            return "", "", 0
        if cmd == "cp" and args[:1] == ["-a"]:
            src, dst = fake.path(args[1]), fake.path(args[2])
            if src.is_dir():
                shutil.copytree(src, dst, copy_function=shutil.copy2)
            else:
                shutil.copy2(src, dst)
            return "", "", 0
        if cmd == "rm":
            for a in [a for a in args if not a.startswith("-")]:
                t = fake.path(a)
                shutil.rmtree(t) if t.is_dir() else t.unlink(missing_ok=True)
            return "", "", 0
        if cmd == "mv":
            a = [a for a in args if not a.startswith("-")]
            os.replace(fake.path(a[0]), fake.path(a[1]))
            return "", "", 0
        if cmd == "sha256sum":
            out, code = "", 0
            for a in args:
                t = fake.path(a)
                if t.is_file():
                    out += f"{hashlib.sha256(t.read_bytes()).hexdigest()}  {a}\n"
                else:
                    code = 1
            return out, "" if code == 0 else "sha256sum: No such file or directory\n", code
        if cmd == "df":
            k = fake.free // 1024
            return f"Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse {k * 2} {k} {k} 50% /storage/emulated\n", "", 0
        if words[:2] == ["dumpsys", "battery"]:
            level, status = fake.battery
            return f"Current Battery Service state:\n  USB powered: true\n  status: {status}\n  level: {level}\n", "", 0
        return other(serial, shlex.join(words)) if other else ("", f"{cmd}: not known\n", 127)

    def handle(serial: str, command: str) -> tuple[str, str, int]:
        result = ("", "", 0)
        for part in command.split(" && "):
            result = one(serial, shlex.split(part))
            if result[2] != 0:
                break
        return result

    return handle
