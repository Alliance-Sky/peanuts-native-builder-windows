import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Stub customtkinter if running headless without Tk/customtkinter installed
import sys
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
                any_version=True,
                force_nup=True,
                push_adb=True,
            )
            self.assertEqual(cmd[0], "python.exe")
            self.assertTrue(cmd[1].endswith("peanuts_build.py"))
            self.assertIn("--keys", cmd)
            self.assertIn("--nup", cmd)
            self.assertIn("--importer", cmd)
            self.assertIn("--any-version", cmd)
            self.assertIn("--force-nup", cmd)
            self.assertIn("--push", cmd)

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
