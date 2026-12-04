import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def test_the_builder_has_its_own_version_and_data_folder(self):
        self.assertRegex(gui.builder_version(), r"^\d+\.\d+\.\d+$")  # VERSION at the repo root
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(gui.builder_version(Path(tmp)), "")
            (Path(tmp) / "VERSION").write_text("1.2.3\n", encoding="utf-8")
            self.assertEqual(gui.builder_version(Path(tmp)), "1.2.3")
            with mock.patch.dict("os.environ", {"PEANUTS_BUILDER_DATA": tmp}):
                self.assertEqual(gui.data_dir(), Path(tmp))
            with mock.patch.dict("os.environ", {"PEANUTS_BUILDER_DATA": "", "LOCALAPPDATA": tmp}):
                self.assertEqual(gui.data_dir(), Path(tmp) / "PeanutsNativeBuilder" / "data")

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
            {"kind": "progress", "step": "find", "done": 12, "total": 40},
        )
        self.assertEqual(
            gui.parse_progress_line("progress 500 1000 code"),
            {"kind": "progress", "step": "code", "done": 500, "total": 1000},
        )
        self.assertEqual(
            gui.parse_progress_line("progress 2310 5480 check"),
            {"kind": "progress", "step": "make", "done": 2310, "total": 5480},
        )
        self.assertEqual(
            gui.parse_progress_line("  [  31.2s] 0123456789abcdef.nca            4096 / 11220 MiB"),
            {"kind": "progress", "step": "import", "done": 4096, "total": 11220},
        )
        self.assertEqual(gui.parse_progress_line("[RED] no keys file at x"), {"kind": "problem", "text": "no keys file at x"})
        self.assertIsNone(gui.parse_progress_line("probing the inputs"))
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

    def test_overall_progress_only_goes_up(self):
        steps = gui.build_steps(needs_import=True, no_shaders=False, push=True)
        self.assertEqual(steps, [key for key, _label, _share in gui.STEPS])
        seen = [gui.overall_fraction(steps, step, f) for step in steps for f in (0, 0.5, 1)]
        self.assertEqual(seen, sorted(seen))
        self.assertEqual((seen[0], seen[-1]), (0.0, 1.0))
        self.assertEqual(gui.build_steps(needs_import=False, no_shaders=True, push=False), ["code", "finish"])
        self.assertEqual(gui.overall_fraction(["code"], "import", 1), 0.0)

    def test_problems_in_words(self):
        title, advice = gui.explain_problem(
            ["profile 01 has no build for update v9 (the profile supports: v1 (1.0), v2 (1.1)); pass --any-version to pack it anyway"]
        )
        self.assertEqual(title, "This update is not supported yet")
        self.assertIn("Supported: v1 (1.0), v2 (1.1).", advice)
        self.assertEqual(gui.explain_problem(["no keys file at x"])[0], "prod.keys is missing")
        self.assertEqual(gui.explain_problem([])[0], "The build did not finish")
        missing = "FileNotFoundError: [Errno 2] No such file or directory: 'C:\\B\\upstream\\dm\\gfx\\../ios/tools/ios_metal.py'"
        self.assertEqual(gui.explain_problem([missing, "[RED] pack_android.py failed (exit code 1)"])[0], "A part of the builder is missing")

    PROBE = """C:\\g\\Game [0100000000010000][v0].nsp  (1 title, 0.02s)
  title 0100000000010000  app 0100000000010000  kind base  version 0  name "Sample: Game"  publisher "Maker"
  size 0100000000010000  1000  unpack 0  check 0
C:\\g\\Game (2 titles).nsp  (2 titles, 0.01s)
  title 0100000000010800  app 0100000000010000  kind update  version 393216  name "Sample: Game"  publisher "Maker"
  title 0100000000011001  app 0100000000010000  kind dlc  version 0  name ""  publisher ""
  size 0100000000010800  200  unpack 30  check 0
  size 0100000000011001  4  unpack 0  check 0
"""

    def test_a_game_from_its_files(self):
        titles = gui.parse_probe(self.PROBE)
        self.assertEqual([t["kind"] for t in titles], ["base", "update", "dlc"])
        self.assertEqual(titles[2]["file"], "C:\\g\\Game (2 titles).nsp")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertEqual(gui.describe_game(repo, titles)["support"], "profile")
            game = repo / "dm" / "games" / "0100000000010000"
            game.mkdir(parents=True)
            (game / "game.tsv").write_text("name\tSAMPLE\nbuild\tv393216\t1.4.1\tmain=00\nbuild\tv65536\t?\tmain=01\n")
            got = gui.describe_game(repo, titles)
            self.assertEqual((got["name"], got["version"], got["dlc"], got["support"]), ("Sample: Game", "1.4.1", 1, "ready"))
            self.assertEqual((got["size"], got["unpack"]), (1204, 30))
            self.assertEqual(gui.support(repo, "0100000000010000", 1)["support"], "version")
            self.assertEqual(gui.list_games(repo), [{"app": "0100000000010000", "name": "SAMPLE", "versions": "1.4.1, v65536"}])
            rules = repo / "peanuts" / "scripts" / "peanuts_build.py"
            rules.parent.mkdir(parents=True)
            rules.write_text("import sys\nPC_DECODE = {}\ndef check_device_steps(app): sys.exit('not here')\n")
            self.assertEqual(gui.support(repo, "0100000000010000", 393216)["support"], "phone")
        self.assertEqual(gui.describe_game(Path("."), titles[1:])["problem"], "base")
        other = [{**titles[0], "app": "0100000000020000"}]
        self.assertEqual(gui.describe_game(Path("."), titles + other)["problem"], "several")

    def test_a_stopped_import_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            nup = Path(tmp) / "Game [0100000000010000][v0].nup"
            (Path(tmp) / f"{nup.name}.tmp").write_bytes(b"half")
            unpack = Path(tmp) / f".{nup.name}.tmp.unpack"
            unpack.mkdir()
            (unpack / "base.nca").write_bytes(b"x")
            keep = Path(tmp) / "Game.nsp"
            keep.write_bytes(b"game")
            gui.drop_unfinished_import(nup)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["Game.nsp"])

    def test_an_own_oodle_worker_builds_on_the_pc(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "peanuts" / "scripts" / "peanuts_build.py"
            script.parent.mkdir(parents=True)
            script.write_text("PC_DECODE = {'0100A00000000000': 1}\ndef check_device_steps(app): pass\n", encoding="utf-8")
            with mock.patch.object(gui.sys, "platform", "win32"), mock.patch.dict(gui.os.environ, {"DM_OODLE_OOZ": ""}):
                self.assertTrue(gui.phone_only_reason(Path(tmp), "0100A00000000000"))
            with mock.patch.object(gui.sys, "platform", "win32"), mock.patch.dict(gui.os.environ, {"DM_OODLE_OOZ": "C:/ooz.exe"}):
                self.assertEqual(gui.phone_only_reason(Path(tmp), "0100A00000000000"), "")

    def test_tool_check_and_devices(self):
        rows = gui.parse_tool_check("ok Python 3.14: 3.14.10 (C:\\x)\n[RED] spirv-val: not found\nok lz4\n[RED] Tk (the window): missing\n")
        self.assertEqual([(r["name"], r["ok"]) for r in rows], [("Python 3.14", True), ("spirv-val", False), ("lz4", True)])
        text = "* daemon started successfully\nList of devices attached\nabc  device product:p model:AYN_Thor device:d\nxyz  unauthorized\n"
        self.assertEqual(
            gui.parse_adb_devices(text),
            [{"serial": "abc", "name": "AYN Thor", "ready": True, "state": "device"}, {"serial": "xyz", "name": "xyz", "ready": False, "state": "unauthorized"}],
        )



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
