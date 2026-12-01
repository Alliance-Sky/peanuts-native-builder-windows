#!/usr/bin/env python3
"""macOS-styled Windows desktop builder for Peanuts Native."""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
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
CONFIG_PATH = Path.home() / ".peanuts_builder_win.json"

IMPORT_EXTS = {".nsp", ".xci", ".nsz", ".xcz"}
RE_TAG = re.compile(r"\s*\[[^\]]*\]")
RE_TITLE_ID = re.compile(r"\[([0-9A-Fa-f]{16})\]")
RE_SPLIT = re.compile(r"^progress:\s*(\d+)/(\d+)")
RE_BUILD = re.compile(r"^progress\s+(\d+)\s+(\d+)\s*(.*)")
RE_MOD = re.compile(r"^\s+(\S+):\s+(rewriting|done|unchanged|kept)")
RE_PACK_OUT = re.compile(r"^pack:\s+(.+?)\s*$")
RE_GAME_OUT = re.compile(r"^game:\s+(.+?)(?:\s+\(dry run:.*\))?\s*$")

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
    "btn_bg": ("#FFFFFF", "#3A3A3C"),
    "btn_hover": ("#E5E5EA", "#48484A"),
    "btn_border": ("#D1D1D6", "#545458"),
    "seg_bg": ("#E5E5EA", "#2C2C2E"),
    "seg_sel": ("#FFFFFF", "#48484A"),
    "seg_sel_hover": ("#FFFFFF", "#545458"),
    "switch_off": ("#D1D1D6", "#3A3A3C"),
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
    env_imp = os.environ.get("NX_IMPORTER", "").strip()
    if env_imp and Path(env_imp).is_file():
        return Path(env_imp)
    root = base or app_root()
    for cand in (root / "tools" / "nximport_cli.exe", root / "tools" / "nximport_cli"):
        if cand.is_file():
            return cand
    return None


def default_keys_path() -> str:
    raw = os.environ.get("NX_KEYS") or str(Path.home() / ".switch" / "prod.keys")
    p = Path(raw).expanduser()
    return str(p) if p.is_file() else ""


def load_saved_prefs() -> dict:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(data: dict) -> None:
    try:
        CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def clean_game_folder_name(game_path: str | Path) -> str:
    stem = Path(game_path).stem
    cleaned = RE_TAG.sub("", stem).strip()
    return cleaned or stem


def export_for_phone(game_path: str | Path, pack_path: str | Path, dest_root: str | Path) -> Path:
    """Copy only the .nup (or dump), optional .png icon, and <titleID>-work/android-pack into dest_root/<Game Name>/."""
    gp = Path(game_path) if game_path else Path("")
    pp = Path(pack_path)
    if not pp.is_dir():
        raise FileNotFoundError(f"Pack folder not found: {pp}")
    if gp.is_file():
        folder_name = clean_game_folder_name(gp)
    elif gp.is_dir():
        folder_name = gp.name
    else:
        folder_name = pp.parent.name.replace("-work", "")
    target = Path(dest_root) / folder_name
    target.mkdir(parents=True, exist_ok=True)
    if gp.is_file():
        shutil.copy2(gp, target / gp.name)
        icon = gp.with_suffix(".png")
        if icon.is_file():
            shutil.copy2(icon, target / icon.name)
    elif gp.is_dir() and (gp / "base" / "exefs").is_dir():
        for sub in (Path("base/exefs"), Path("dlc")):
            sdir = gp / sub
            if sdir.is_dir():
                shutil.copytree(sdir, target / sub, dirs_exist_ok=True)
        ups_dir = gp / "updates"
        if ups_dir.is_dir():
            ups = sorted((p for p in ups_dir.iterdir() if p.is_dir() and p.name.isdigit()), key=lambda p: int(p.name))
            if ups:
                shutil.copytree(ups[-1], target / "updates" / ups[-1].name, dirs_exist_ok=True)
    elif gp.is_dir() and (gp / "exefs").is_dir():
        shutil.copytree(gp / "exefs", target / "exefs", dirs_exist_ok=True)
    pack_rel = Path(pp.parent.name) / pp.name if pp.parent.name.endswith("-work") else Path(pp.name)
    pack_dest = target / pack_rel
    if pack_dest.exists():
        shutil.rmtree(pack_dest)
    pack_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(pp, pack_dest)
    return target


def collect_import_files(inputs: list[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for raw in inputs:
        p = Path(raw)
        if p.is_file() and p.suffix.lower() in IMPORT_EXTS:
            rp = str(p)
            if rp not in seen:
                seen.add(rp)
                found.append(rp)
        elif p.is_dir() and not (p / "base" / "exefs").is_dir():
            for child in sorted(p.iterdir()):
                if child.is_file() and not child.name.startswith(".") and child.suffix.lower() in IMPORT_EXTS:
                    rp = str(child)
                    if rp not in seen:
                        seen.add(rp)
                        found.append(rp)
    return found


def build_check_command(importer: Path, keys: str, files: list[str]) -> list[str]:
    if not files:
        raise ValueError("No importable .nsp/.xci/.nsz/.xcz files to check.")
    cmd = [str(importer)]
    if keys.strip():
        cmd += ["--keys", keys.strip()]
    cmd += ["check", *[str(f) for f in files]]
    return cmd


def parse_progress_line(line: str) -> dict | None:
    m = RE_SPLIT.match(line)
    if m:
        return {"kind": "determinate", "done": int(m[1]), "total": int(m[2]), "label": "Splitting shaders"}
    m = RE_BUILD.match(line)
    if m:
        stage = m[3].strip()
        label = "Building shaders" + (f" ({stage})" if stage else "")
        return {"kind": "determinate", "done": int(m[1]), "total": int(m[2]), "label": label}
    m = RE_MOD.match(line)
    if m:
        return {"kind": "stage", "label": f"Rewriting code: {m[1]} ({m[2]})"}
    if line.startswith("shaders: splitting"):
        return {"kind": "stage", "label": "Splitting shaders from game files"}
    if line.startswith("shaders: building"):
        return {"kind": "stage", "label": "Building Vulkan shader library"}
    if "nximport_cli" in line and line.startswith("+ "):
        return {"kind": "stage", "label": "Importing game into .nup"}
    if "push-pack.py" in line and line.startswith("+ "):
        return {"kind": "stage", "label": "Pushing game and pack to phone (ADB)"}
    m = RE_PACK_OUT.match(line)
    if m:
        return {"kind": "pack_out", "path": m[1]}
    m = RE_GAME_OUT.match(line)
    if m:
        return {"kind": "game_out", "path": m[1]}
    return None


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
    update: str = "",
    jobs: str = "",
    no_shaders: bool = False,
    any_version: bool = False,
    force_nup: bool = False,
    dry_run: bool = False,
    push_adb: bool = False,
    dest: str = "",
    serial: str = "",
) -> list[str]:
    if not inputs:
        raise ValueError("Select at least one game file, .nup, or folder.")
    script = repo_dir / "peanuts" / "scripts" / "peanuts_build.py"
    cmd = [python_exe, "-u", str(script), *inputs]
    if keys_path.strip():
        cmd += ["--keys", keys_path.strip()]
    if update.strip():
        cmd += ["--update", update.strip()]
    out_clean = output_dir.strip()
    single_in = Path(inputs[0]) if len(inputs) == 1 else None
    is_direct_pack = bool(
        single_in is not None
        and (
            single_in.suffix.lower() == ".nup"
            or (single_in.is_dir() and ((single_in / "base" / "exefs").is_dir() or (single_in / "exefs").is_dir()))
        )
    )
    if out_clean and not is_direct_pack:
        cmd += ["--nup", out_clean]
    if importer_exe and importer_exe.is_file():
        cmd += ["--importer", str(importer_exe)]
    if any_version:
        cmd.append("--any-version")
    if force_nup:
        cmd.append("--force-nup")
    if dry_run:
        cmd.append("--dry-run")
    if push_adb:
        cmd.append("--push")
        if dest.strip():
            cmd += ["--dest", dest.strip()]
        if serial.strip():
            cmd += ["--serial", serial.strip()]

    extra: list[str] = []
    if out_clean and is_direct_pack and single_in is not None:
        m_tid = RE_TITLE_ID.search(single_in.name)
        work_name = f"{m_tid.group(1).upper()}-work" if m_tid else f"{single_in.stem}-work"
        extra += ["--out", str(Path(out_clean) / work_name / "android-pack")]
    if jobs.strip().isdigit() and int(jobs.strip()) > 0:
        extra += ["-J", str(int(jobs.strip()))]
    if no_shaders:
        extra.append("--no-shaders")
    if extra:
        cmd += ["--", *extra]
    return cmd


def tool_env(repo_dir: Path, base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(base_env or os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    py_dir = Path(sys.executable).resolve().parent
    dotnet_dir = next((p for p in (py_dir / "dotnet", py_dir / "Library" / "dotnet") if p.is_dir()), None)
    extra_bins = [py_dir, py_dir / "Library" / "bin", py_dir / "Scripts"]
    if dotnet_dir is not None:
        extra_bins.append(dotnet_dir)
    existing = env.get("PATH", "").split(os.pathsep)
    add = [str(p) for p in extra_bins if p.is_dir()]
    env["PATH"] = os.pathsep.join(add + [p for p in existing if p and p not in add])
    if dotnet_dir is not None:
        env["DOTNET_ROOT"] = str(dotnet_dir)
        env["DOTNET_MULTILEVEL_LOOKUP"] = "0"
    tools_dir = app_root() / "tools"
    if tools_dir.is_dir():
        env["PATH"] = str(tools_dir) + os.pathsep + env["PATH"]
    env["PEANUTS_REPO"] = str(repo_dir)
    meta = repo_dir / ".builder_upstream.json"
    if meta.is_file() and "DM_PACKER_COMMIT" not in env:
        try:
            sha = json.loads(meta.read_text(encoding="utf-8-sig")).get("sha", "")
            if sha and sha != "latest":
                env["DM_PACKER_COMMIT"] = sha
        except Exception:
            pass
    return env


def _replace_dir(src: Path, dst: Path, preserve_subdirs: tuple[str, ...] = ()) -> None:
    """Replace dst with src cleanly so deleted upstream files don't linger, while preserving specified subdirs."""
    preserved: list[tuple[str, Path]] = []
    if dst.is_dir():
        with tempfile.TemporaryDirectory(prefix="peanuts_keep_", dir=str(dst.parent)) as keep_tmp:
            keep_root = Path(keep_tmp)
            for name in preserve_subdirs:
                sub = dst / name
                if sub.exists():
                    saved = keep_root / name
                    shutil.move(str(sub), str(saved))
                    preserved.append((name, saved))
            shutil.rmtree(dst)
            shutil.copytree(src, dst)
            for name, saved in preserved:
                target = dst / name
                if target.exists():
                    shutil.rmtree(target) if target.is_dir() else target.unlink()
                shutil.move(str(saved), str(target))
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst)


def sync_upstream_profiles(repo_dir: Path, log_fn) -> tuple[bool, str]:
    """Download latest upstream tarball and update profiles/scripts if shader lock matches."""
    req = urllib.request.Request(
        UPSTREAM_COMMIT_API,
        headers={"User-Agent": "PeanutsNativeBuilder/1.0"},
    )
    short_sha = ""
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            short_sha = data.get("sha", "")[:8]
    except Exception:
        pass

    log_fn(f"Downloading {UPSTREAM_REPO} ({UPSTREAM_BRANCH} @ {short_sha or 'latest'})...")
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
                f"{top_prefix}/dm/gfx/nvn/",
                f"{top_prefix}/dm/gfx/tools/",
                f"{top_prefix}/dm/ios/tools/ios_metal.py",
                f"{top_prefix}/dm/peanuts/profile/",
                f"{top_prefix}/dm/peanuts/reuse/",
                f"{top_prefix}/dm/third_party/ryujinx/src/Ryujinx.Graphics.Shader/",
                f"{top_prefix}/dm/tools/",
                f"{top_prefix}/peanuts/scripts/",
                f"{top_prefix}/peanuts/VERSION",
                f"{top_prefix}/peanuts/games.tsv",
                f"{top_prefix}/peanuts/games.json",
                f"{top_prefix}/peanuts/release-titles.txt",
                f"{top_prefix}/scripts/",
            )
            skip_bins = (
                f"{top_prefix}/dm/gfx/tools/dmsh_xlate_bin/",
                f"{top_prefix}/dm/gfx/tools/spirv_cross_bin/",
            )
            filtered = [
                m for m in members
                if any(m.name == p.rstrip("/") or m.name.startswith(p) for p in needed)
                and not any(m.name == s.rstrip("/") or m.name.startswith(s) for s in skip_bins)
                and ".." not in Path(m.name).parts
            ]
            try:
                tf.extractall(tmp_path, members=filtered, filter="data")
            except TypeError:
                tf.extractall(tmp_path, members=filtered)

        extracted = tmp_path / top_prefix
        ok, msg = check_lock_compatible(
            repo_dir / "dm" / "gfx" / "tools" / "dmsh_chain.lock",
            extracted / "dm" / "gfx" / "tools" / "dmsh_chain.lock",
        )
        if not ok:
            return False, msg

        for rel in (
            "dm/games",
            "dm/gfx/nvn",
            "dm/peanuts/profile",
            "dm/peanuts/reuse",
            "dm/third_party/ryujinx/src/Ryujinx.Graphics.Shader",
            "dm/tools",
            "peanuts/scripts",
            "scripts",
        ):
            src = extracted / rel
            dst = repo_dir / rel
            if src.is_dir():
                _replace_dir(src, dst)

        gfx_tools_src = extracted / "dm" / "gfx" / "tools"
        if gfx_tools_src.is_dir():
            _replace_dir(gfx_tools_src, repo_dir / "dm" / "gfx" / "tools", preserve_subdirs=("dmsh_xlate_bin", "spirv_cross_bin"))

        for rel in (
            "dm/ios/tools/ios_metal.py",
            "peanuts/VERSION",
            "peanuts/games.tsv",
            "peanuts/games.json",
            "peanuts/release-titles.txt",
        ):
            src = extracted / rel
            dst = repo_dir / rel
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

        meta = repo_dir / ".builder_upstream.json"
        if not short_sha and meta.is_file():
            try:
                prev = json.loads(meta.read_text(encoding="utf-8-sig")).get("sha", "")
                if prev and prev != "latest":
                    short_sha = prev
            except Exception:
                pass
        meta_obj = {"repo": UPSTREAM_REPO, "branch": UPSTREAM_BRANCH}
        if short_sha:
            meta_obj["sha"] = short_sha
        meta.write_text(json.dumps(meta_obj, indent=2), encoding="utf-8")
        count = sum(1 for _ in (repo_dir / "dm" / "games").glob("*/game.tsv"))
        return True, f"Updated to {short_sha or 'latest'} ({count} game profiles available)."


class PeanutsBuilderApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.prefs = load_saved_prefs()
        saved_theme = self.prefs.get("theme", "System")
        if saved_theme not in ("System", "Light", "Dark"):
            saved_theme = "System"
        ctk.set_appearance_mode(saved_theme)
        ctk.set_default_color_theme("blue")

        self.repo_dir = upstream_root()
        self.proc: subprocess.Popen | None = None
        self.log_q: queue.Queue[str] = queue.Queue()
        self.selected_inputs: list[str] = []
        self.last_pack_out: str = ""
        self.last_game_out: str = ""

        self.title(APP_TITLE)
        self.geometry("920x780")
        self.minsize(820, 680)
        self.configure(fg_color=COLORS["window_bg"])

        self.font_title = ctk.CTkFont(family="Segoe UI Variable Display", size=22, weight="bold")
        self.font_sub = ctk.CTkFont(family="Segoe UI Variable Text", size=12)
        self.font_section = ctk.CTkFont(family="Segoe UI Variable Text", size=13, weight="bold")
        self.font_body = ctk.CTkFont(family="Segoe UI Variable Text", size=12)
        self.font_mono = ctk.CTkFont(family="Cascadia Mono", size=11)

        self._build_ui(saved_theme)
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

    def _sec_btn(self, parent, text: str, width: int, command, height: int = 34, state: str = "normal") -> ctk.CTkButton:
        return ctk.CTkButton(
            parent,
            text=text,
            width=width,
            height=height,
            corner_radius=8,
            fg_color=COLORS["btn_bg"],
            hover_color=COLORS["btn_hover"],
            border_color=COLORS["btn_border"],
            border_width=1,
            text_color=COLORS["text_primary"],
            text_color_disabled=COLORS["text_secondary"],
            font=self.font_body,
            state=state,
            command=command,
        )

    def _entry(self, parent, placeholder: str, width: int = 0) -> ctk.CTkEntry:
        kw = dict(
            placeholder_text=placeholder,
            placeholder_text_color=COLORS["text_secondary"],
            text_color=COLORS["text_primary"],
            height=34,
            corner_radius=8,
            fg_color=COLORS["input_bg"],
            border_color=COLORS["card_border"],
            border_width=1,
            font=self.font_body,
        )
        if width > 0:
            kw["width"] = width
        return ctk.CTkEntry(parent, **kw)

    def _switch(self, parent, text: str, var: ctk.BooleanVar) -> ctk.CTkSwitch:
        return ctk.CTkSwitch(
            parent,
            text=text,
            variable=var,
            font=self.font_body,
            text_color=COLORS["text_primary"],
            fg_color=COLORS["switch_off"],
            progress_color=COLORS["success"],
            button_color=("#FFFFFF", "#FFFFFF"),
            button_hover_color=("#F2F2F7", "#E5E5EA"),
        )

    def _build_ui(self, saved_theme: str) -> None:
        # Header bar
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(18, 8))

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

        self.tools_btn = self._sec_btn(controls_col, "Check Tools", 104, self._check_tools, height=30)
        self.tools_btn.pack(side="left", padx=(0, 8))

        self.update_btn = self._sec_btn(controls_col, "Update Profiles", 122, self._start_profile_update, height=30)
        self.update_btn.pack(side="left", padx=(0, 10))

        self.theme_seg = ctk.CTkSegmentedButton(
            controls_col,
            values=["System", "Light", "Dark"],
            command=self._set_theme,
            height=30,
            corner_radius=8,
            font=self.font_body,
            fg_color=COLORS["seg_bg"],
            selected_color=COLORS["seg_sel"],
            selected_hover_color=COLORS["seg_sel_hover"],
            unselected_color=COLORS["seg_bg"],
            unselected_hover_color=COLORS["btn_hover"],
            text_color=COLORS["text_primary"],
        )
        self.theme_seg.set(saved_theme)
        self.theme_seg.pack(side="left")

        # Main inputs card
        in_card = self._card(self)
        in_card.pack(fill="x", padx=24, pady=6)

        ctk.CTkLabel(
            in_card,
            text="Game Files & Keys",
            font=self.font_section,
            text_color=COLORS["text_primary"],
        ).pack(anchor="w", padx=18, pady=(12, 8))

        # Game files row
        row1 = ctk.CTkFrame(in_card, fg_color="transparent")
        row1.pack(fill="x", padx=18, pady=(0, 8))
        self.input_entry = self._entry(row1, "Select .nsp, .xci, .nsz, .xcz, .nup, or a dump folder...")
        self.input_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.input_entry.bind("<KeyRelease>", lambda _e: self._reset_outputs())
        self._sec_btn(row1, "Files...", 82, self._pick_files).pack(side="left", padx=(0, 6))
        self._sec_btn(row1, "Folder...", 82, self._pick_folder).pack(side="left")

        # prod.keys row
        row2 = ctk.CTkFrame(in_card, fg_color="transparent")
        row2.pack(fill="x", padx=18, pady=(0, 8))
        self.keys_entry = self._entry(row2, "prod.keys (optional if already in ~/.switch/prod.keys)")
        self.keys_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        init_keys = self.prefs.get("keys") or default_keys_path()
        if init_keys and Path(init_keys).is_file():
            self.keys_entry.insert(0, init_keys)
        self._sec_btn(row2, "prod.keys...", 170, self._pick_keys).pack(side="left")

        # Output folder row
        row3 = ctk.CTkFrame(in_card, fg_color="transparent")
        row3.pack(fill="x", padx=18, pady=(0, 12))
        self.out_entry = self._entry(row3, "Output folder (optional — defaults beside the game file)")
        self.out_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        if self.prefs.get("output"):
            self.out_entry.insert(0, self.prefs["output"])
        self._sec_btn(row3, "Output...", 170, self._pick_output).pack(side="left")

        # Options & Actions card
        opt_card = self._card(self)
        opt_card.pack(fill="x", padx=24, pady=6)

        # Row A: Switches
        sw_row = ctk.CTkFrame(opt_card, fg_color="transparent")
        sw_row.pack(fill="x", padx=18, pady=(12, 8))

        self.any_ver_var = ctk.BooleanVar(value=False)
        self.force_nup_var = ctk.BooleanVar(value=False)
        self.no_shaders_var = ctk.BooleanVar(value=False)
        self.dry_run_var = ctk.BooleanVar(value=False)
        self.push_adb_var = ctk.BooleanVar(value=False)

        self._switch(sw_row, "Any update version", self.any_ver_var).pack(side="left", padx=(0, 14))
        self._switch(sw_row, "Rebuild .nup", self.force_nup_var).pack(side="left", padx=(0, 14))
        self._switch(sw_row, "Skip shaders", self.no_shaders_var).pack(side="left", padx=(0, 14))
        self._switch(sw_row, "Dry run", self.dry_run_var).pack(side="left", padx=(0, 14))
        self._switch(sw_row, "Push via ADB", self.push_adb_var).pack(side="left")

        # Row B: Extra fields + Action buttons
        act_row = ctk.CTkFrame(opt_card, fg_color="transparent")
        act_row.pack(fill="x", padx=18, pady=(0, 12))

        self.update_entry = self._entry(act_row, "Update ver (auto)", width=130)
        self.update_entry.pack(side="left", padx=(0, 8))

        job_choices = ["Jobs: Auto (8)", "Jobs: 2", "Jobs: 4", "Jobs: 6", "Jobs: 8", "Jobs: 12", "Jobs: 16"]
        self.jobs_menu = ctk.CTkOptionMenu(
            act_row,
            values=job_choices,
            width=132,
            height=34,
            corner_radius=8,
            fg_color=COLORS["btn_bg"],
            button_color=COLORS["btn_hover"],
            button_hover_color=COLORS["btn_border"],
            dropdown_fg_color=COLORS["card_bg"],
            dropdown_hover_color=COLORS["btn_hover"],
            dropdown_text_color=COLORS["text_primary"],
            text_color=COLORS["text_primary"],
            font=self.font_body,
            command=lambda _v: self._save_current_prefs(),
        )
        saved_jobs = str(self.prefs.get("jobs", "")).strip()
        init_job = f"Jobs: {saved_jobs}" if f"Jobs: {saved_jobs}" in job_choices else job_choices[0]
        self.jobs_menu.set(init_job)
        self.jobs_menu.pack(side="left", padx=(0, 8))

        self.serial_entry = self._entry(act_row, "ADB serial (auto)", width=130)
        self.serial_entry.pack(side="left", padx=(0, 8))

        self.stop_btn = ctk.CTkButton(
            act_row,
            text="Stop",
            width=72,
            height=34,
            corner_radius=9,
            fg_color=COLORS["input_bg"],
            hover_color=COLORS["danger_hover"],
            border_color=COLORS["card_border"],
            border_width=1,
            text_color=COLORS["text_secondary"],
            text_color_disabled=COLORS["text_secondary"],
            font=self.font_body,
            state="disabled",
            command=self._stop_build,
        )
        self.stop_btn.pack(side="right", padx=(6, 0))

        self.build_btn = ctk.CTkButton(
            act_row,
            text="Build Pack",
            width=118,
            height=34,
            corner_radius=9,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color="#FFFFFF",
            font=self.font_section,
            command=self._start_build,
        )
        self.build_btn.pack(side="right", padx=(6, 0))

        self.precheck_btn = self._sec_btn(act_row, "Pre-check", 96, self._start_precheck)
        self.precheck_btn.pack(side="right")

        # Console & Export card
        log_card = self._card(self)
        log_card.pack(fill="both", expand=True, padx=24, pady=(6, 18))

        log_hdr = ctk.CTkFrame(log_card, fg_color="transparent")
        log_hdr.pack(fill="x", padx=18, pady=(12, 6))
        ctk.CTkLabel(
            log_hdr,
            text="Build Output",
            font=self.font_section,
            text_color=COLORS["text_primary"],
        ).pack(side="left")

        self.open_out_btn = self._sec_btn(log_hdr, "Open Output", 104, self._open_output, height=28, state="disabled")
        self.open_out_btn.pack(side="right", padx=(8, 0))

        self.export_btn = self._sec_btn(log_hdr, "Export for Phone...", 136, self._export_for_phone, height=28, state="disabled")
        self.export_btn.pack(side="right", padx=(8, 0))

        self.status_lbl = ctk.CTkLabel(
            log_hdr,
            text="Ready",
            font=self.font_sub,
            text_color=COLORS["text_secondary"],
        )
        self.status_lbl.pack(side="right", padx=(0, 8))

        self.progress = ctk.CTkProgressBar(
            log_card,
            height=6,
            corner_radius=3,
            fg_color=COLORS["input_bg"],
            progress_color=COLORS["accent"],
        )
        self.progress.pack(fill="x", padx=18, pady=(0, 8))
        self.progress.set(0)

        self.console = ctk.CTkTextbox(
            log_card,
            fg_color=COLORS["console_bg"],
            text_color=COLORS["text_primary"],
            font=self.font_mono,
            corner_radius=10,
            wrap="word",
        )
        self.console.pack(fill="both", expand=True, padx=18, pady=(0, 14))
        self.console.configure(state="disabled")

    def _selected_jobs(self) -> str:
        val = self.jobs_menu.get()
        if val.startswith("Jobs: ") and val[6:].isdigit():
            return val[6:]
        return ""

    def _save_current_prefs(self) -> None:
        self.prefs["theme"] = self.theme_seg.get()
        self.prefs["keys"] = self.keys_entry.get().strip()
        self.prefs["output"] = self.out_entry.get().strip()
        self.prefs["jobs"] = self._selected_jobs()
        save_prefs(self.prefs)

    def _set_theme(self, mode: str) -> None:
        ctk.set_appearance_mode(mode)
        self._save_current_prefs()

    def _refresh_profile_badge(self) -> None:
        games_dir = self.repo_dir / "dm" / "games"
        count = sum(1 for _ in games_dir.glob("*/game.tsv")) if games_dir.is_dir() else 0
        sha_info = ""
        meta = self.repo_dir / ".builder_upstream.json"
        if meta.is_file():
            try:
                sha = json.loads(meta.read_text(encoding="utf-8-sig")).get("sha", "")
                if sha:
                    sha_info = f" · upstream {sha}"
            except Exception:
                pass
        self.subtitle_lbl.configure(text=f"{count} game profiles loaded{sha_info}")

    def _reset_outputs(self) -> None:
        self.last_pack_out = ""
        self.last_game_out = ""
        self.export_btn.configure(state="disabled")
        self.open_out_btn.configure(state="disabled")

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
            parent=self,
            title="Select Switch game files",
            filetypes=[("Switch files", "*.nsp *.xci *.nsz *.xcz *.nup"), ("All files", "*.*")],
        )
        if files:
            self.selected_inputs = [os.path.normpath(f) for f in files]
            self.input_entry.delete(0, "end")
            self.input_entry.insert(0, "; ".join(self.selected_inputs))
            self._reset_outputs()

    def _pick_folder(self) -> None:
        folder = filedialog.askdirectory(parent=self, title="Select game folder or dump folder")
        if folder:
            folder = os.path.normpath(folder)
            self.selected_inputs = [folder]
            self.input_entry.delete(0, "end")
            self.input_entry.insert(0, folder)
            self._reset_outputs()

    def _pick_keys(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Select prod.keys",
            filetypes=[("Switch keys", "*.keys"), ("All files", "*.*")],
        )
        if path:
            self.keys_entry.delete(0, "end")
            self.keys_entry.insert(0, os.path.normpath(path))
            self._save_current_prefs()

    def _pick_output(self) -> None:
        folder = filedialog.askdirectory(parent=self, title="Select output folder")
        if folder:
            self.out_entry.delete(0, "end")
            self.out_entry.insert(0, os.path.normpath(folder))
            self._save_current_prefs()

    def _current_inputs(self) -> list[str]:
        raw = self.input_entry.get().strip()
        if not raw:
            return []
        if self.selected_inputs and "; ".join(self.selected_inputs) == raw:
            return list(self.selected_inputs)
        single = raw.strip('"')
        if Path(single).exists():
            return [single]
        return [q for q in (part.strip().strip('"') for part in raw.split(";")) if q]

    def _set_busy(self, busy: bool, status: str) -> None:
        st = "disabled" if busy else "normal"
        self.build_btn.configure(state=st)
        self.precheck_btn.configure(state=st)
        self.update_btn.configure(state=st)
        self.tools_btn.configure(state=st)
        can_stop = bool(busy and self.proc)
        self.stop_btn.configure(
            state="normal" if can_stop else "disabled",
            fg_color=COLORS["danger"] if can_stop else COLORS["input_bg"],
            border_width=0 if can_stop else 1,
            text_color="#FFFFFF" if can_stop else COLORS["text_secondary"],
        )
        has_pack = bool(self.last_pack_out and Path(self.last_pack_out).is_dir())
        self.export_btn.configure(state="normal" if (not busy and has_pack) else "disabled")
        self.open_out_btn.configure(state="normal" if (not busy and has_pack) else "disabled")
        self.status_lbl.configure(text=status)

    def _check_tools(self) -> None:
        self._set_busy(True, "Checking tools...")

        def worker() -> None:
            try:
                env = tool_env(self.repo_dir)
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                self._log("=== Tool Check ===")
                imp = importer_path()
                self._log(f"{'ok ' if imp else '[RED] '}nximport_cli: {imp or 'missing'}")
                adb = shutil.which("adb", path=env.get("PATH"))
                self._log(f"{'ok ' if adb else 'opt'} adb: {adb or 'not found (only needed for Push via ADB)'}")
                script = self.repo_dir / "scripts" / "bananative_env.py"
                if script.is_file():
                    r = subprocess.run(
                        [sys.executable, str(script)],
                        cwd=str(self.repo_dir),
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        creationflags=flags,
                    )
                    for line in (r.stdout + r.stderr).splitlines():
                        if line.strip():
                            self._log(line)
                    self.after(0, lambda: self._set_busy(False, "Tools OK" if r.returncode == 0 else "Tool issue found"))
                else:
                    self._log("[RED] scripts/bananative_env.py not found")
                    self.after(0, lambda: self._set_busy(False, "Tool check failed"))
            except Exception as exc:
                self._log(f"[ERROR] Tool check failed: {exc}")
                self.after(0, lambda: self._set_busy(False, "Tool check failed"))

        threading.Thread(target=worker, daemon=True).start()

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

    def _start_precheck(self) -> None:
        inputs = self._current_inputs()
        if not inputs:
            messagebox.showinfo(APP_TITLE, "Select game files (.nsp/.xci/.nsz/.xcz) or a folder first.")
            return
        imp = importer_path()
        if not imp:
            messagebox.showerror(APP_TITLE, "Bundled nximport_cli.exe was not found in tools/.")
            return
        files = collect_import_files(inputs)
        if not files:
            messagebox.showinfo(APP_TITLE, "Pre-check applies to .nsp, .xci, .nsz, or .xcz files.")
            return
        keys = self.keys_entry.get().strip() or default_keys_path()
        if not keys:
            messagebox.showinfo(APP_TITLE, "Select prod.keys to pre-check encrypted game files.")
            return
        cmd = build_check_command(imp, keys, files)
        self._run_subprocess(cmd, "Pre-checking game files...", is_build=False)

    def _start_build(self) -> None:
        inputs = self._current_inputs()
        if not inputs:
            messagebox.showinfo(APP_TITLE, "Choose a game file (.nsp/.xci/.nsz/.xcz/.nup) or dump folder first.")
            return
        self._save_current_prefs()
        self._reset_outputs()
        out_dir = self.out_entry.get().strip()
        if out_dir:
            try:
                Path(out_dir).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                messagebox.showerror(APP_TITLE, f"Could not create output folder:\n{exc}")
                return
        cmd = build_command(
            python_exe=sys.executable,
            repo_dir=self.repo_dir,
            inputs=inputs,
            keys_path=self.keys_entry.get(),
            output_dir=self.out_entry.get(),
            importer_exe=importer_path(),
            update=self.update_entry.get(),
            jobs=self._selected_jobs(),
            no_shaders=self.no_shaders_var.get(),
            any_version=self.any_ver_var.get(),
            force_nup=self.force_nup_var.get(),
            dry_run=self.dry_run_var.get(),
            push_adb=self.push_adb_var.get(),
            serial=self.serial_entry.get(),
        )
        self._run_subprocess(cmd, "Building...", is_build=True)

    def _run_subprocess(self, cmd: list[str], initial_status: str, is_build: bool) -> None:
        self._log("$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        self.progress.set(0)
        self._set_busy(True, initial_status)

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
                self.after(
                    0,
                    lambda: self.stop_btn.configure(
                        state="normal",
                        fg_color=COLORS["danger"],
                        border_width=0,
                        text_color="#FFFFFF",
                    ),
                )
                assert self.proc.stdout is not None
                for raw_line in self.proc.stdout:
                    line = raw_line.rstrip("\r\n")
                    self._log(line)
                    if is_build:
                        hint = parse_progress_line(line)
                        if hint:
                            self._apply_progress_hint(hint)
                rc = self.proc.wait()
                self.proc = None
                if rc == 0:
                    self._log("Finished successfully.")
                    self.after(0, lambda: self.progress.set(1.0))
                    self.after(0, lambda: self._set_busy(False, "Done"))
                else:
                    self._log(f"Exited with code {rc}.")
                    self.after(0, lambda: self._set_busy(False, f"Failed (code {rc})"))
            except Exception as exc:
                self.proc = None
                self._log(f"[ERROR] {exc}")
                self.after(0, lambda: self._set_busy(False, "Error"))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_progress_hint(self, hint: dict) -> None:
        kind = hint["kind"]
        if kind == "determinate" and hint["total"] > 0:
            frac = min(1.0, max(0.0, hint["done"] / hint["total"]))
            lbl = f"{hint['label']} ({hint['done']}/{hint['total']})"
            self.after(0, lambda f=frac, l=lbl: (self.progress.set(f), self.status_lbl.configure(text=l)))
        elif kind == "stage":
            lbl = hint["label"]
            self.after(0, lambda l=lbl: self.status_lbl.configure(text=l))
        elif kind == "pack_out":
            self.last_pack_out = hint["path"]
        elif kind == "game_out":
            self.last_game_out = hint["path"]

    def _export_for_phone(self) -> None:
        if not self.last_pack_out or not Path(self.last_pack_out).is_dir():
            messagebox.showinfo(APP_TITLE, "Build a pack first before exporting for phone.")
            return
        dest = filedialog.askdirectory(parent=self, title="Select destination folder (e.g. USB drive or Peanut Roms)")
        if not dest:
            return
        self._set_busy(True, "Exporting for phone...")

        def worker() -> None:
            try:
                out_dir = export_for_phone(self.last_game_out, self.last_pack_out, dest)
                self._log(f"Exported phone-ready folder: {out_dir}")
                self.after(0, lambda: messagebox.showinfo(APP_TITLE, f"Exported to:\n{out_dir}"))
                self.after(0, lambda: self._set_busy(False, "Exported for phone"))
            except Exception as exc:
                self._log(f"[ERROR] Export failed: {exc}")
                self.after(0, lambda msg=str(exc): messagebox.showerror(APP_TITLE, f"Export failed:\n{msg}"))
                self.after(0, lambda: self._set_busy(False, "Export failed"))

        threading.Thread(target=worker, daemon=True).start()

    def _open_output(self) -> None:
        if not self.last_pack_out:
            return
        target = Path(self.last_pack_out).parent
        if target.is_dir() and hasattr(os, "startfile"):
            os.startfile(str(target))

    def _stop_build(self) -> None:
        proc = self.proc
        if not proc:
            return
        self._log("Stopping...")
        self.stop_btn.configure(state="disabled")

        def stopper() -> None:
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                else:
                    proc.terminate()
                    proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        threading.Thread(target=stopper, daemon=True).start()


def main() -> None:
    app = PeanutsBuilderApp()
    app.mainloop()


if __name__ == "__main__":
    main()
