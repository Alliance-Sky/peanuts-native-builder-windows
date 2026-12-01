import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

if "tkinter" not in sys.modules:
    sys.modules["tkinter"] = mock.MagicMock()
if "customtkinter" not in sys.modules:
    ctk_stub = mock.MagicMock()
    ctk_stub.CTk = object
    sys.modules["customtkinter"] = ctk_stub

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gui"))
import peanuts_gui_win as gui


class BuilderGuiTests(unittest.TestCase):
    def test_build_command_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            imp = root / "nximport_cli.exe"
            imp.write_bytes(b"MZ")
            cmd = gui.build_command(
                python_exe="python.exe",
                repo_dir=root,
                inputs=["game.nsp", "update.nsp"],
                keys_path="prod.keys",
                output_dir="out_dir",
                importer_exe=imp,
                update="131072",
                jobs="4",
                no_shaders=True,
                any_version=True,
                force_nup=True,
                dry_run=True,
                push_adb=True,
                serial="ABC123",
            )
            self.assertEqual(cmd[0], "python.exe")
            self.assertIn("--keys", cmd)
            self.assertIn("--update", cmd)
            self.assertIn("--nup", cmd)
            self.assertIn("--importer", cmd)
            self.assertIn("--any-version", cmd)
            self.assertIn("--force-nup", cmd)
            self.assertIn("--dry-run", cmd)
            self.assertIn("--push", cmd)
            self.assertIn("--serial", cmd)
            self.assertIn("--", cmd)
            self.assertIn("-J", cmd)
            self.assertIn("--no-shaders", cmd)

    def test_export_for_phone_nup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nup = root / "Persona 4 Golden [010062B01525C000][v131072].nup"
            nup.write_bytes(b"NUP")
            icon = nup.with_suffix(".png")
            icon.write_bytes(b"PNG")
            pack = root / "010062B01525C000-work" / "android-pack"
            pack.mkdir(parents=True)
            (pack / "manifest.json").write_text("{}")
            dest = root / "phone_export"

            out = gui.export_for_phone(nup, pack, dest)
            self.assertEqual(out.name, "Persona 4 Golden")
            self.assertTrue((out / nup.name).is_file())
            self.assertTrue((out / icon.name).is_file())
            self.assertTrue((out / "010062B01525C000-work" / "android-pack" / "manifest.json").is_file())

    def test_parse_progress_line(self):
        self.assertEqual(
            gui.parse_progress_line("progress: 12/40"),
            {"kind": "determinate", "done": 12, "total": 40, "label": "Splitting shaders"},
        )
        self.assertEqual(
            gui.parse_progress_line("pack: C:\\games\\0100-work\\android-pack"),
            {"kind": "pack_out", "path": "C:\\games\\0100-work\\android-pack"},
        )

    def test_lock_compatibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.lock"
            b = Path(tmp) / "b.lock"
            a.write_text("xlate_source\tabc123\n")
            b.write_text("xlate_source\tabc123\n")
            ok, _ = gui.check_lock_compatible(a, b)
            self.assertTrue(ok)

            b.write_text("xlate_source\tdef456\n")
            ok, msg = gui.check_lock_compatible(a, b)
            self.assertFalse(ok)
            self.assertIn("dmsh_chain.lock", msg)



    def test_build_command_direct_nup_uses_out_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nup = root / "Persona 4 Golden [010062B01525C000][v131072].nup"
            nup.write_bytes(b"NUP")
            cmd = gui.build_command(
                python_exe="python.exe",
                repo_dir=root,
                inputs=[str(nup)],
                output_dir=str(root / "out_dir"),
                jobs="6",
            )
            self.assertNotIn("--nup", cmd)
            self.assertIn("--", cmd)
            self.assertIn("--out", cmd)
            out_idx = cmd.index("--out")
            self.assertEqual(
                Path(cmd[out_idx + 1]),
                root / "out_dir" / "010062B01525C000-work" / "android-pack",
            )
            self.assertIn("-J", cmd)

    def test_tool_env_isolates_dotnet_and_unbuffers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            fake_py_dir = root / "env"
            dotnet_dir = fake_py_dir / "dotnet"
            dotnet_dir.mkdir(parents=True)
            fake_py = fake_py_dir / "python.exe"
            fake_py.write_bytes(b"")
            repo = root / "upstream"
            repo.mkdir()
            (repo / ".builder_upstream.json").write_bytes(
                b'\xef\xbb\xbf{"repo": "igawa6/peanuts-native", "branch": "dev", "sha": "abc12345"}'
            )
            with mock.patch.object(gui.sys, "executable", str(fake_py)):
                env = gui.tool_env(repo, base_env={"PATH": "C:\\Windows"})
            self.assertEqual(env["PYTHONUNBUFFERED"], "1")
            self.assertEqual(env["DOTNET_ROOT"], str(dotnet_dir))
            self.assertEqual(env["DOTNET_MULTILEVEL_LOOKUP"], "0")
            self.assertIn(str(dotnet_dir), env["PATH"].split(gui.os.pathsep))
            self.assertEqual(env["DM_PACKER_COMMIT"], "abc12345")

    def test_tool_env_ignores_latest_placeholder_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".builder_upstream.json").write_text('{"sha": "latest"}', encoding="utf-8")
            env = gui.tool_env(root, base_env={"PATH": ""})
            self.assertNotIn("DM_PACKER_COMMIT", env)

    def test_export_for_phone_flat_dump(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dump = root / "MyGame"
            (dump / "exefs").mkdir(parents=True)
            (dump / "exefs" / "main").write_bytes(b"NSO0")
            pack = root / "0100000000010000-work" / "android-pack"
            pack.mkdir(parents=True)
            (pack / "pack.tsv").write_text("title_id\t0100000000010000\n", encoding="utf-8")
            dest = root / "phone_export"

            out = gui.export_for_phone(dump, pack, dest)
            self.assertTrue((out / "exefs" / "main").is_file())
            self.assertTrue((out / "0100000000010000-work" / "android-pack" / "pack.tsv").is_file())

    def test_replace_dir_cleans_stale_and_preserves_bins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            dst = root / "dst"
            src.mkdir()
            (src / "vk_android_build.py").write_text("# new", encoding="utf-8")
            (dst / "dmsh_xlate_bin").mkdir(parents=True)
            (dst / "dmsh_xlate_bin" / "dmsh_xlate.dll").write_bytes(b"DLL")
            (dst / "stale_removed.py").write_text("# stale", encoding="utf-8")

            gui._replace_dir(src, dst, preserve_subdirs=("dmsh_xlate_bin", "spirv_cross_bin"))
            self.assertEqual((dst / "vk_android_build.py").read_text(encoding="utf-8"), "# new")
            self.assertFalse((dst / "stale_removed.py").exists())
            self.assertTrue((dst / "dmsh_xlate_bin" / "dmsh_xlate.dll").is_file())


if __name__ == "__main__":
    unittest.main()
