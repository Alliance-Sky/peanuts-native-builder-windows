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


if __name__ == "__main__":
    unittest.main()
