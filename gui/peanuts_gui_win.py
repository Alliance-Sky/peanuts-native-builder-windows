#!/usr/bin/env python3
"""macOS-styled Windows desktop builder for Peanuts Native."""
from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

APP_TITLE = "Peanuts Native Builder"
UPSTREAM_REPO = "igawa6/peanuts-native"
UPSTREAM_BRANCH = "dev"
UPSTREAM_TARBALL = f"https://codeload.github.com/{UPSTREAM_REPO}/tar.gz/refs/heads/{UPSTREAM_BRANCH}"
UPSTREAM_COMMIT_API = f"https://api.github.com/repos/{UPSTREAM_REPO}/commits/{UPSTREAM_BRANCH}"
RELEASES_URL = "https://github.com/Alliance-Sky/peanuts-native-builder-windows/releases"

# macOS Sonoma / Sequoia inspired palette: (Light, Dark)
COLORS = {
    "window_bg": ("#F5F5F7", "#1C1C1E"),
    "card_bg": ("#FFFFFF", "#2C2C2E"),
    "card_border": ("#E5E5EA", "#3A3A3C"),
    "input_bg": ("#F2F2F7", "#3A3A3C"),
    "text_primary": ("#1D1D1F", "#F5F5F7"),
    "text_secondary": ("#6E6E73", "#AEAEB2"),
    "accent": ("#007AFF", "#0A84FF"),
    "accent_hover": ("#0062CC", "#409CFF"),
    "danger": ("#FF3B30", "#FF453A"),
    "danger_hover": ("#D70015", "#FF6961"),
    "success": ("#34C759", "#30D158"),
    "console_bg": ("#F2F2F7", "#141416"),
}


def app_root() -> Path:
    return Path(__file__).resolve().parents[1]


def upstream_root(base: Path | None = None) -> Path:
    root = base or app_root()
    bundled = root / "upstream"
    if bundled.is_dir():
        return bundled
    return root


def importer_path(base: Path | None = None) -> Path | None:
    root = base or app_root()
    cand = root / "tools" / "nximport_cli.exe"
    return cand if cand.is_file() else None


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_lock_compatible(current_lock: Path, new_lock: Path) -> tuple[bool, str]:
    if not current_lock.is_file():
        return True, "No local dmsh_chain.lock found; allowing update."
    if not new_lock.is_file():
        return False, "Downloaded archive is missing dm/gfx/tools/dmsh_chain.lock."
    if sha256_file(current_lock) == sha256_file(new_lock):
        return True, "Shader chain lock matches."
    return (
        False,
        "Upstream updated the shader translator chain (dmsh_chain.lock). "
        "Please download the latest Peanuts Native Builder release so the bundled translator matches.",
    )


def build_command(
    python_exe: str,
    repo_dir: Path,
    inputs: list[str],
    keys_path: str = "",
    output_dir: str = "",
    importer_exe: Path | None = None,
    any_version: bool = False,
    force_nup: bool = False,
    push_adb: bool = False,
) -> list[str]:
    script = repo_dir / "peanuts" / "scripts" / "peanuts_build.py"
    cmd = [python_exe, str(script), *inputs]
    if keys_path.strip():
        cmd += ["--keys", keys_path.strip()]
    if output_dir.strip():
        cmd += ["--nup", output_dir.strip()]
    if importer_exe and importer_exe.is_file():
        cmd += ["--importer", str(importer_exe)]
    if any_version:
        cmd.append("--any-version")
    if force_nup:
        cmd.append("--force-nup")
    if push_adb:
        cmd.append("--push")
    return cmd


def tool_env(repo_dir: Path, base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(base_env or os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    py_dir = Path(sys.executable).resolve().parent
    extra_bins = [py_dir, py_dir / "Library" / "bin", py_dir / "Scripts"]
    existing = env.get("PATH", "").split(os.pathsep)
    add = [str(p) for p in extra_bins if p.is_dir()]
    env["PATH"] = os.pathsep.join(add + [p for p in existing if p and p not in add])
    dotnet_dir = py_dir / "dotnet"
    if dotnet_dir.is_dir():
        env["DOTNET_ROOT"] = str(dotnet_dir)
    tools_dir = app_root() / "tools"
    if tools_dir.is_dir():
        env["PATH"] = str(tools_dir) + os.pathsep + env["PATH"]
    env["PEANUTS_REPO"] = str(repo_dir)
    return env


def sync_upstream_profiles(repo_dir: Path, log_fn) -> tuple[bool, str]:
    """Download latest upstream tarball and update profiles/scripts if shader lock matches."""
    req = urllib.request.Request(
        UPSTREAM_COMMIT_API,
        headers={"User-Agent": "PeanutsNativeBuilder/1.0"},
    )
    short_sha = "latest"
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            short_sha = data.get("sha", "")[:8] or "latest"
    except Exception:
        pass

    log_fn(f"Downloading {UPSTREAM_REPO} ({UPSTREAM_BRANCH} @ {short_sha})...")
    with tempfile.TemporaryDirectory(prefix="peanuts_upd_") as tmp:
        tmp_path = Path(tmp)
        tar_path = tmp_path / "upstream.tar.gz"
        dl_req = urllib.request.Request(
            UPSTREAM_TARBALL,
            headers={"User-Agent": "PeanutsNativeBuilder/1.0"},
        )
        with urllib.request.urlopen(dl_req, timeout=90) as resp, tar_path.open("wb") as out:
            shutil.copyfileobj(resp, out)

        with tarfile.open(tar_path, "r:gz") as tf:
            members = tf.getmembers()
            top_prefix = members[0].name.split("/")[0]
            needed = (
                f"{top_prefix}/dm/games/",
                f"{top_prefix}/dm/gfx/tools/dmsh_chain.lock",
                f"{top_prefix}/peanuts/scripts/",
                f"{top_prefix}/scripts/",
            )
            filtered = [
                m for m in members
                if any(m.name == p.rstrip("/") or m.name.startswith(p) for p in needed)
                and ".." not in Path(m.name).parts
            ]
            tf.extractall(tmp_path, members=filtered)

        extracted = tmp_path / top_prefix
        ok, msg = check_lock_compatible(
            repo_dir / "dm" / "gfx" / "tools" / "dmsh_chain.lock",
            extracted / "dm" / "gfx" / "tools" / "dmsh_chain.lock",
        )
        if not ok:
            return False, msg

        for rel in ("dm/games", "peanuts/scripts", "scripts"):
            src = extracted / rel
            dst = repo_dir / rel
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)

        meta = repo_dir / ".builder_upstream.json"
        meta.write_text(json.dumps({"repo": UPSTREAM_REPO, "branch": UPSTREAM_BRANCH, "sha": short_sha}, indent=2))
        count = sum(1 for p in (repo_dir / "dm" / "games").glob("*/game.tsv"))
        return True, f"Updated to {short_sha} ({count} game profiles available)."


class PeanutsBuilderApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self.repo_dir = upstream_root()
        self.proc: subprocess.Popen | None = None
        self.log_q: queue.Queue[str] = queue.Queue()
        self.selected_inputs: list[str] = []

        self.title(APP_TITLE)
        self.geometry("880x700")
        self.minsize(780, 620)
        self.configure(fg_color=COLORS["window_bg"])

        self.font_title = ctk.CTkFont(family="Segoe UI Variable Display", size=22, weight="bold")
        self.font_sub = ctk.CTkFont(family="Segoe UI Variable Text", size=12)
        self.font_section = ctk.CTkFont(family="Segoe UI Variable Text", size=13, weight="bold")
        self.font_body = ctk.CTkFont(family="Segoe UI Variable Text", size=12)
        self.font_mono = ctk.CTkFont(family="Cascadia Mono", size=11)

        self._build_ui()
        self._refresh_profile_badge()
        self.after(80, self._drain_logs)

    def _card(self, parent) -> ctk.CTkFrame:
        return ctk.CTkFrame(
            parent,
            fg_color=COLORS["card_bg"],
            border_color=COLORS["card_border"],
            border_width=1,
            corner_radius=14,
        )

    def _build_ui(self) -> None:
        # Header bar
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(20, 10))

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            title_col,
            text=APP_TITLE,
            font=self.font_title,
            text_color=COLORS["text_primary"],
            anchor="w",
        ).pack(anchor="w")
        self.subtitle_lbl = ctk.CTkLabel(
            title_col,
            text="Pack Switch dumps for Android — ready to copy to your phone",
            font=self.font_sub,
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self.subtitle_lbl.pack(anchor="w", pady=(2, 0))

        controls_col = ctk.CTkFrame(header, fg_color="transparent")
        controls_col.pack(side="right", anchor="ne")

        self.update_btn = ctk.CTkButton(
            controls_col,
            text="Update Profiles",
            width=128,
            height=30,
            corner_radius=8,
            fg_color=COLORS["input_bg"],
            hover_color=COLORS["card_border"],
            text_color=COLORS["text_primary"],
            font=self.font_body,
            command=self._start_profile_update,
        )
        self.update_btn.pack(side="left", padx=(0, 8))

        self.theme_seg = ctk.CTkSegmentedButton(
            controls_col,
            values=["System", "Light", "Dark"],
            command=self._set_theme,
            height=30,
            corner_radius=8,
            font=self.font_body,
        )
        self.theme_seg.set("System")
        self.theme_seg.pack(side="left")

        # Main inputs card
        in_card = self._card(self)
        in_card.pack(fill="x", padx=24, pady=8)

        ctk.CTkLabel(
            in_card,
            text="Game Files & Keys",
            font=self.font_section,
            text_color=COLORS["text_primary"],
        ).pack(anchor="w", padx=18, pady=(14, 8))

        # Game files row
        row1 = ctk.CTkFrame(in_card, fg_color="transparent")
        row1.pack(fill="x", padx=18, pady=(0, 10))
        self.input_var = ctk.StringVar(value="")
        ctk.CTkEntry(
            row1,
            textvariable=self.input_var,
            placeholder_text="Select .nsp, .xci, .nsz, .xcz, .nup, or a dump folder...",
            height=34,
            corner_radius=8,
            fg_color=COLORS["input_bg"],
            border_width=0,
            font=self.font_body,
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            row1, text="Files...", width=82, height=34, corner_radius=8, command=self._pick_files
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            row1,
            text="Folder...",
            width=82,
            height=34,
            corner_radius=8,
            fg_color=COLORS["input_bg"],
            hover_color=COLORS["card_border"],
            text_color=COLORS["text_primary"],
            command=self._pick_folder,
        ).pack(side="left")

        # prod.keys row
        row2 = ctk.CTkFrame(in_card, fg_color="transparent")
        row2.pack(fill="x", padx=18, pady=(0, 10))
        default_keys = Path.home() / ".switch" / "prod.keys"
        self.keys_var = ctk.StringVar(value=str(default_keys) if default_keys.is_file() else "")
        ctk.CTkEntry(
            row2,
            textvariable=self.keys_var,
            placeholder_text="prod.keys (optional if already in ~/.switch/prod.keys)",
            height=34,
            corner_radius=8,
            fg_color=COLORS["input_bg"],
            border_width=0,
            font=self.font_body,
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            row2,
            text="prod.keys...",
            width=110,
            height=34,
            corner_radius=8,
            fg_color=COLORS["input_bg"],
            hover_color=COLORS["card_border"],
            text_color=COLORS["text_primary"],
            command=self._pick_keys,
        ).pack(side="left")

        # Output folder row
        row3 = ctk.CTkFrame(in_card, fg_color="transparent")
        row3.pack(fill="x", padx=18, pady=(0, 14))
        self.out_var = ctk.StringVar(value="")
        ctk.CTkEntry(
            row3,
            textvariable=self.out_var,
            placeholder_text="Output folder (optional — defaults beside the game file)",
            height=34,
            corner_radius=8,
            fg_color=COLORS["input_bg"],
            border_width=0,
            font=self.font_body,
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            row3,
            text="Output...",
            width=110,
            height=34,
            corner_radius=8,
            fg_color=COLORS["input_bg"],
            hover_color=COLORS["card_border"],
            text_color=COLORS["text_primary"],
            command=self._pick_output,
        ).pack(side="left")

        # Options & Action bar
        opt_card = self._card(self)
        opt_card.pack(fill="x", padx=24, pady=6)

        opt_row = ctk.CTkFrame(opt_card, fg_color="transparent")
        opt_row.pack(fill="x", padx=18, pady=12)

        self.any_ver_var = ctk.BooleanVar(value=False)
        self.force_nup_var = ctk.BooleanVar(value=False)
        self.push_adb_var = ctk.BooleanVar(value=False)

        ctk.CTkSwitch(opt_row, text="Any update version", variable=self.any_ver_var, font=self.font_body).pack(
            side="left", padx=(0, 16)
        )
        ctk.CTkSwitch(opt_row, text="Rebuild .nup", variable=self.force_nup_var, font=self.font_body).pack(
            side="left", padx=(0, 16)
        )
        ctk.CTkSwitch(opt_row, text="Push via ADB", variable=self.push_adb_var, font=self.font_body).pack(
            side="left"
        )

        self.stop_btn = ctk.CTkButton(
            opt_row,
            text="Stop",
            width=80,
            height=34,
            corner_radius=9,
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_hover"],
            state="disabled",
            command=self._stop_build,
        )
        self.stop_btn.pack(side="right", padx=(8, 0))

        self.build_btn = ctk.CTkButton(
            opt_row,
            text="Build Pack",
            width=126,
            height=34,
            corner_radius=9,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            font=self.font_section,
            command=self._start_build,
        )
        self.build_btn.pack(side="right")

        # Console card
        log_card = self._card(self)
        log_card.pack(fill="both", expand=True, padx=24, pady=(8, 20))

        log_hdr = ctk.CTkFrame(log_card, fg_color="transparent")
        log_hdr.pack(fill="x", padx=18, pady=(12, 6))
        ctk.CTkLabel(
            log_hdr,
            text="Build Output",
            font=self.font_section,
            text_color=COLORS["text_primary"],
        ).pack(side="left")
        self.status_lbl = ctk.CTkLabel(
            log_hdr,
            text="Ready",
            font=self.font_sub,
            text_color=COLORS["text_secondary"],
        )
        self.status_lbl.pack(side="right")

        self.console = ctk.CTkTextbox(
            log_card,
            fg_color=COLORS["console_bg"],
            text_color=COLORS["text_primary"],
            font=self.font_mono,
            corner_radius=10,
            wrap="word",
        )
        self.console.pack(fill="both", expand=True, padx=18, pady=(0, 16))
        self.console.configure(state="disabled")

    def _set_theme(self, mode: str) -> None:
        ctk.set_appearance_mode(mode)

    def _refresh_profile_badge(self) -> None:
        games_dir = self.repo_dir / "dm" / "games"
        count = sum(1 for _ in games_dir.glob("*/game.tsv")) if games_dir.is_dir() else 0
        sha_info = ""
        meta = self.repo_dir / ".builder_upstream.json"
        if meta.is_file():
            try:
                sha = json.loads(meta.read_text()).get("sha", "")
                if sha:
                    sha_info = f" · upstream {sha}"
            except Exception:
                pass
        self.subtitle_lbl.configure(
            text=f"{count} game profiles loaded{sha_info}"
        )

    def _log(self, text: str) -> None:
        self.log_q.put(text)

    def _drain_logs(self) -> None:
        flushed = []
        while True:
            try:
                flushed.append(self.log_q.get_nowait())
            except queue.Empty:
                break
        if flushed:
            self.console.configure(state="normal")
            self.console.insert("end", "\n".join(flushed) + "\n")
            self.console.see("end")
            self.console.configure(state="disabled")
        self.after(80, self._drain_logs)

    def _pick_files(self) -> None:
        files = filedialog.askopenfilenames(
            title="Select Switch game files",
            filetypes=[
                ("Switch files", "*.nsp *.xci *.nsz *.xcz *.nup"),
                ("All files", "*.*"),
            ],
        )
        if files:
            self.selected_inputs = list(files)
            self.input_var.set("; ".join(files))

    def _pick_folder(self) -> None:
        folder = filedialog.askdirectory(title="Select game folder or dump folder")
        if folder:
            self.selected_inputs = [folder]
            self.input_var.set(folder)

    def _pick_keys(self) -> None:
        path = filedialog.askopenfilename(
            title="Select prod.keys",
            filetypes=[("Switch keys", "*.keys"), ("All files", "*.*")],
        )
        if path:
            self.keys_var.set(path)

    def _pick_output(self) -> None:
        folder = filedialog.askdirectory(title="Select output folder")
        if folder:
            self.out_var.set(folder)

    def _set_busy(self, busy: bool, status: str) -> None:
        self.build_btn.configure(state="disabled" if busy else "normal")
        self.update_btn.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy and self.proc else "disabled")
        self.status_lbl.configure(text=status)

    def _start_profile_update(self) -> None:
        self._set_busy(True, "Updating profiles...")

        def worker() -> None:
            try:
                ok, msg = sync_upstream_profiles(self.repo_dir, self._log)
                self._log(msg)
                self.after(0, self._refresh_profile_badge)
                if not ok:
                    self.after(0, lambda: messagebox.showwarning(APP_TITLE, f"{msg}\n\nReleases: {RELEASES_URL}"))
                self.after(0, lambda: self._set_busy(False, "Profiles updated" if ok else "Update needs new release"))
            except Exception as exc:
                self._log(f"[ERROR] Profile update failed: {exc}")
                self.after(0, lambda: self._set_busy(False, "Profile update failed"))

        threading.Thread(target=worker, daemon=True).start()

    def _start_build(self) -> None:
        raw = self.input_var.get().strip()
        if not raw:
            messagebox.showinfo(APP_TITLE, "Choose a game file (.nsp/.xci/.nsz/.xcz/.nup) or dump folder first.")
            return
        inputs = self.selected_inputs if self.selected_inputs and "; ".join(self.selected_inputs) == raw else [raw]
        cmd = build_command(
            python_exe=sys.executable,
            repo_dir=self.repo_dir,
            inputs=inputs,
            keys_path=self.keys_var.get(),
            output_dir=self.out_var.get(),
            importer_exe=importer_path(),
            any_version=self.any_ver_var.get(),
            force_nup=self.force_nup_var.get(),
            push_adb=self.push_adb_var.get(),
        )
        self._log("$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        self._set_busy(True, "Building...")

        def worker() -> None:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            try:
                self.proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.repo_dir),
                    env=tool_env(self.repo_dir),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=flags,
                )
                self.after(0, lambda: self.stop_btn.configure(state="normal"))
                assert self.proc.stdout is not None
                for line in self.proc.stdout:
                    self._log(line.rstrip("\r\n"))
                rc = self.proc.wait()
                self.proc = None
                if rc == 0:
                    self._log("Build finished successfully.")
                    self.after(0, lambda: self._set_busy(False, "Done"))
                else:
                    self._log(f"Build exited with code {rc}.")
                    self.after(0, lambda: self._set_busy(False, f"Failed (code {rc})"))
            except Exception as exc:
                self.proc = None
                self._log(f"[ERROR] {exc}")
                self.after(0, lambda: self._set_busy(False, "Error"))

        threading.Thread(target=worker, daemon=True).start()

    def _stop_build(self) -> None:
        if not self.proc:
            return
        self._log("Stopping build...")
        try:
            if os.name == "nt":
                self.proc.send_signal(signal.CTRL_BREAK_EVENT)
                self.proc.wait(timeout=3)
            else:
                self.proc.terminate()
        except Exception:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                    capture_output=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                self.proc.kill()


def main() -> None:
    app = PeanutsBuilderApp()
    app.mainloop()


if __name__ == "__main__":
    main()
