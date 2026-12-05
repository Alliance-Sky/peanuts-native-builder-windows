# Developed by @davdxpx
"""Self-update: notices a new builder release, downloads it, checks it and installs it (docs/specs/self-update.md)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

import peanuts_gui_win as core

LATEST = "https://github.com/davdxpx/peanuts-native-builder/releases/latest/download/release.json"
DOWNLOAD = "https://github.com/davdxpx/peanuts-native-builder/releases/download/v{version}/{name}"
SETUP, PORTABLE = "PeanutsBuilder-Setup.exe", "PeanutsBuilder-Windows-Portable.zip"


def file_names(version: str) -> tuple[str, str]:
    """The setup's and the portable zip's names from 1.3.0 on; releases up to 1.2.x carry SETUP and PORTABLE."""
    return f"PeanutsBuilder-Setup-{version}.exe", f"PeanutsBuilder-Windows-Portable-{version}.zip"
SWAP = Path(__file__).resolve().parent / "update_swap.ps1"
TIMEOUT = 10
DAY = 24 * 3600
RE_VERSION = re.compile(r"^(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})$")
RE_SHA = re.compile(r"^[0-9a-f]{64}$")
RE_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

OFFLINE = "Could not reach GitHub. Check the internet connection, then try again."
UNREADABLE = "The newest release could not be read. Try again later."
MISMATCH = "The download did not match the release, so it was thrown away. Nothing was changed. Try again."


class UpdateError(Exception):
    """What went wrong, in words for the window."""


class Cancelled(Exception):
    pass


def version_key(text: str) -> tuple[int, int, int] | None:
    m = RE_VERSION.match(text or "")
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def newer(candidate: str, current: str) -> bool:
    """A higher builder version; nothing counts as newer than a version that cannot be read (a copy run from source)."""
    a, b = version_key(candidate), version_key(current)
    return a is not None and b is not None and a > b


def parse_release(raw: bytes) -> dict | None:
    """release.json from the network, every field checked; None when anything does not pass."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    builder, peanuts, upstream = data.get("builder"), data.get("peanuts"), data.get("upstream")
    if not (isinstance(builder, str) and version_key(builder) and isinstance(peanuts, str) and version_key(peanuts)):
        return None
    files = data.get("files")
    if not (isinstance(files, dict) and set(files) in ({*file_names(builder)}, {SETUP, PORTABLE})):
        return None
    if not all(isinstance(v, str) and RE_SHA.match(v) for v in files.values()):
        return None
    if not (isinstance(upstream, str) and RE_COMMIT.match(upstream)):
        return None
    return {"builder": builder, "peanuts": peanuts, "upstream": upstream, "files": dict(files)}


def fetch_release(url: str = LATEST) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
            raw = r.read(65536)
    except urllib.error.HTTPError as exc:
        raise UpdateError("No release was found to update from." if exc.code == 404 else UNREADABLE) from exc
    except (OSError, ValueError) as exc:  # URLError and timeouts are OSErrors
        raise UpdateError(OFFLINE) from exc
    release = parse_release(raw)
    if not release:
        raise UpdateError(UNREADABLE)
    return release


def copy_kind(root: Path) -> str:
    """installed (Inno Setup's uninstaller is beside the program) or portable."""
    return "installed" if (root / "unins000.exe").is_file() and (root / "PeanutsBuilder.exe").is_file() else "portable"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(url: str, dest: Path, sha: str, progress=lambda done, total: None, cancelled=lambda: False) -> Path:
    """Downloads url to dest, resuming dest.part when the server allows it; a file that fails its check is deleted."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.is_file() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as r:
            if have and r.status != 206:
                have = 0  # the server sends it whole
            total = have + int(r.headers.get("Content-Length") or 0)
            done = have
            with part.open("ab" if have else "wb") as f:
                while block := r.read(1 << 20):
                    if cancelled():
                        raise Cancelled()
                    f.write(block)
                    done += len(block)
                    progress(done, total)
    except urllib.error.HTTPError as exc:
        if exc.code != 416:  # 416: the part is already whole
            raise UpdateError(OFFLINE) from exc
    except OSError as exc:
        raise UpdateError(OFFLINE) from exc
    if sha256(part) != sha:
        part.unlink(missing_ok=True)
        raise UpdateError(MISMATCH)
    os.replace(part, dest)
    return dest


def unpack(archive: Path, root: Path) -> Path:
    """Unpacks the portable zip beside the program folder, as <folder>.new."""
    new = root.with_name(root.name + ".new")
    shutil.rmtree(new, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive) as z:
            z.extractall(new)
    except (OSError, zipfile.BadZipFile) as exc:
        shutil.rmtree(new, ignore_errors=True)
        raise UpdateError("The new builder could not be unpacked. Nothing was changed. Check the free space, then try again.") from exc
    if not (new / "PeanutsBuilder.exe").is_file():
        shutil.rmtree(new, ignore_errors=True)
        raise UpdateError(UNREADABLE)
    return new


def swap_command(root: Path, new: Path, pid: int, script: Path) -> list[str]:
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", str(script), "-Wait", str(pid), "-Root", str(root), "-New", str(new)]


def start_swap(root: Path, new: Path, folder: Path) -> None:
    """Starts the helper that swaps the folders once this builder has closed; it runs from folder, outside the program."""
    script = folder / SWAP.name
    shutil.copyfile(SWAP, script)
    subprocess.Popen(swap_command(root, new, os.getpid(), script), creationflags=DETACHED, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def start_installer(setup: Path) -> None:
    subprocess.Popen([str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], close_fds=True)


def tidy(root: Path, folder: Path, current: str) -> None:
    """After an update: the old portable folder and the downloads of versions not newer than this one go."""
    old = root.with_name(root.name + ".old")
    if (old / "PeanutsBuilder.exe").is_file():
        shutil.rmtree(old, ignore_errors=True)
    for f in folder.glob("*-PeanutsBuilder-*"):
        if not newer(f.name.split("-", 1)[0], current):
            f.unlink(missing_ok=True)


# ---- The window's side ----


class Updates(QObject):
    """What Settings › Updates and the notice on the Build page show. state: "", checking, ready, waiting, downloading, unpacking, starting, failed, latest."""

    changed = Signal()
    leave = Signal()  # the update runs: the window closes

    def __init__(self, backend, root: Path | None = None) -> None:
        super().__init__(backend)
        self.backend = backend
        self.root = root or core.app_root()
        self.folder = core.data_dir() / "update"
        self.current = core.builder_version(self.root)
        self._state = ""
        self._release: dict = {}
        self._message = ""
        self._done = self._total = 0
        self._cancel = False
        self._saved = self._load()
        backend.stateChanged.connect(self._builds_changed)
        backend._queue.changed.connect(self._builds_changed)  # the list ends after its last build's state

    # -- what QML reads --

    state = Property(str, lambda self: self._state, notify=changed)
    release = Property("QVariantMap", lambda self: self._release, notify=changed)
    message = Property(str, lambda self: self._message, notify=changed)
    onStart = Property(bool, lambda self: self._saved["onStart"], notify=changed)
    shown = Property(bool, lambda self: self._state not in ("", "checking", "latest") and self._release.get("builder", "") != self._saved["skipped"], notify=changed)
    building = Property(bool, lambda self: self._busy(), notify=changed)
    progress = Property("QVariantMap", lambda self: {
        "fraction": self._done / self._total if self._total else 0.0,
        "words": f"{self._done / 1048576:.0f} MB of {self._total / 1048576:.0f} MB" if self._total else "",
    }, notify=changed)

    @Property(str, notify=changed)
    def last(self) -> str:
        try:
            when = datetime.fromisoformat(self._saved["last"])
        except ValueError:
            return "Not looked yet"
        day = "today" if when.date() == datetime.now().date() else when.strftime("%d %b %Y")
        return f"Last looked {day} at {when:%H:%M}"

    # -- its file: update/state.json --

    def _load(self) -> dict:
        saved = {"onStart": True, "last": "", "skipped": ""}
        path = self.folder / "state.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            saved.update({k: data[k] for k in saved if type(data.get(k)) is type(saved[k])})
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, TypeError):
            try:
                os.replace(path, path.with_name("state.json.broken"))
            except OSError:
                pass
        return saved

    def _save(self, **changes) -> None:
        self._saved.update(changes)
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / "state.json.tmp"
            tmp.write_text(json.dumps(self._saved, indent=2), encoding="utf-8")
            os.replace(tmp, self.folder / "state.json")
        except OSError:
            pass
        self.changed.emit()

    def _set(self, state: str, message: str = "") -> None:
        self._state, self._message = state, message
        self.changed.emit()

    def _busy(self) -> bool:
        return self.backend.state == "building" or self.backend._queue.running  # between two games of the list too

    def _builds_changed(self) -> None:
        self.changed.emit()
        if self._state == "waiting" and not self._busy():
            self._go()

    # -- what QML starts --

    def startup(self) -> None:
        """At the start of the real window: tidy up after an update, then look at most once a day."""
        self.backend._work(lambda: tidy(self.root, self.folder, self.current), lambda _got: None)
        try:
            due = time.time() - datetime.fromisoformat(self._saved["last"]).timestamp() >= DAY
        except ValueError:
            due = True
        if self._saved["onStart"] and due:
            self._check(quiet=True)

    @Slot()
    def check(self) -> None:
        self._save(skipped="")  # looking by hand shows a release put away before
        self._check(quiet=False)

    def _check(self, quiet: bool) -> None:
        if self._state in ("checking", "downloading", "unpacking", "starting"):
            return
        self._set("checking")

        def then(got) -> None:
            self._save(last=datetime.now().isoformat(timespec="seconds"))
            if isinstance(got, dict) and newer(got["builder"], self.current):
                self._release = got
                self._set("ready")
            elif isinstance(got, dict):
                self._set("latest", "This is the newest version.")
            else:
                self._set("", "" if quiet else str(got) if isinstance(got, UpdateError) else UNREADABLE)

        self.backend._work(fetch_release, then)

    @Slot(bool)
    def setOnStart(self, on: bool) -> None:
        self._save(onStart=bool(on))

    @Slot()
    def dismiss(self) -> None:
        self._save(skipped=self._release.get("builder", ""))

    @Slot()
    def whatsNew(self) -> None:
        QDesktopServices.openUrl(QUrl(f"{core.RELEASES_URL}/tag/v{self._release.get('builder', '')}"))

    @Slot()
    def update(self) -> None:
        if self._state not in ("ready", "failed") or not self._release:
            return
        if self._busy():
            self._set("waiting")  # no update while a build runs; it starts when the builds are done
            return
        self._go()

    @Slot()
    def cancel(self) -> None:
        if self._state == "waiting":
            self._set("ready")
        self._cancel = True

    def _go(self) -> None:
        version, kind = self._release["builder"], copy_kind(self.root)
        name = file_names(version)[kind == "portable"]
        if name not in self._release["files"]:  # a release up to 1.2.x
            name = SETUP if kind == "installed" else PORTABLE
        dest = self.folder / f"{version}-{name}"
        self._cancel = False
        self._done = self._total = 0
        self._set("downloading")

        def progress(done: int, total: int) -> None:
            self.backend._call.emit(lambda: (setattr(self, "_done", done), setattr(self, "_total", total), self.changed.emit()))

        def work() -> Path:
            got = download(DOWNLOAD.format(version=version, name=name), dest, self._release["files"][name], progress, lambda: self._cancel)
            if kind == "portable":
                self.backend._call.emit(lambda: self._set("unpacking"))
                try:
                    return unpack(got, self.root)
                finally:
                    got.unlink(missing_ok=True)
            return got

        def then(got) -> None:
            if isinstance(got, Cancelled):
                self._set("ready")
                return
            if not isinstance(got, Path):
                self._set("failed", str(got) if isinstance(got, UpdateError) else "The update could not be prepared. Nothing was changed.")
                return
            self._set("starting")
            try:
                if kind == "installed":
                    start_installer(got)
                else:
                    start_swap(self.root, got, self.folder)
            except OSError:
                if kind == "portable":
                    shutil.rmtree(got, ignore_errors=True)
                self._set("failed", "The new builder could not be started. Nothing was changed. Try again.")
                return
            self.leave.emit()

        self.backend._work(work, then)
