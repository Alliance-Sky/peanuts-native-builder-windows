# Developed by @davdxpx
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gui"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inventory
from fake_adb import FakeAdb, FolderShell

SERIAL, PKG = "7f4b4626", "dev.nxnative.android.test.peanuts"
APP = f"/storage/emulated/0/Android/data/{PKG}/files"
ROMS = "/storage/emulated/0/Games/Switch/Peanut Roms"
SD = "/storage/1234-ABCD"
PACKER, CHAIN, PEANUTS = "3d544a7b1c2d", "0a1b2c3d", "0.1.11"
A, B, C, D, E, F = (f"0100000000{n}0000" for n in ("A0", "B0", "C0", "D0", "E0", "F0"))


class InventoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "storage" / "emulated" / "0").mkdir(parents=True)
        (self.tmp / "storage" / "self").mkdir()
        rows = []
        for tid, state, version in ((A, "ready", 720896), (B, "build", 0), (C, "ready", 65536), (D, "ready", 0), (E, "build", 0), (F, "building", 0)):
            nup = f"{ROMS}/Game {tid[10:12]} [{tid}][v{version}].nup"
            self.file(nup, "n" * 4096)
            pack = f"{ROMS}/{tid}-work/android-pack"
            packer = "0ld0ld0ld0ld" if tid == D else PACKER
            self.pack(pack, tid, version, packer, "Peanuts Native Builder 1.1.0" if tid == A else "app 0.1.11")
            rows.append({"title_id": tid, "name": f"Game {tid[10:12]}", "state": state, "game": nup.replace("/storage/emulated/0", "/sdcard"), "pack": pack})
        self.status = {"schema": 1, "app": {"package": PKG, "version": PEANUTS, "keys": True, "firmware": False,
                                            "folders": {"game": {"path": "/sdcard/Games/Switch/Peanut Roms", "free": 1 << 30}}},
                       "library": rows, "game": {"running": False}}
        # what the app does not list
        self.pack(f"{APP}/packs/{A}", A, 720896, PACKER, "app 0.1.11")  # a second pack of A
        self.file(f"{ROMS}/Game A0 [{A}].nsp", "x" * 2048)  # next to a ready game: Move to the PC
        self.file(f"{ROMS}/Game B0 [{B}].xci", "x")  # the same folder, but B's, and B needs a build
        self.file(f"{ROMS}/Copy [{A}].nup.tmp", "t" * 100)  # a stopped copy
        self.file(f"{APP}/packs/tmp-1.tmp", "t")
        self.file(f"{APP}/ctl/pc.json.tmp", "{}")  # the PC link's write, mid-rename: not a leftover
        self.file("/storage/emulated/0/Download/movie.mp4.tmp", "t")  # not a place the PC copies to
        self.pack(f"{ROMS}/0100000000990000-work/android-pack", "0100000000990000", 0, PACKER, "")  # its game is gone
        # the app's own work beside its games is no leftover: a -work with no pack, and the build folder's untagged .nup
        self.file(f"{ROMS}/0100000000980000-work/peanuts/job.json", "{}")
        self.file(f"{ROMS}/builds/0100000000970000/Some Game.nup", "n")
        self.pack(f"{ROMS}/builds/0100000000970000/0100000000970000-work/android-pack", "0100000000970000", 0, PACKER, "")
        self.file("/storage/emulated/0/Android/obb/hidden [0100000000770000].nsp", "x")  # Android/ is skipped
        self.file("/storage/emulated/0/.trash/old.nsp", "x")  # hidden folders too
        self.file(f"{SD}/Switch/Other [0100000000880000].nsp", "x")  # an SD card is searched
        self.file(f"{APP}/saves/{A}/0/save.bin", "s" * 3000)

    def file(self, device: str, text: str) -> None:
        p = self.tmp / device.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def pack(self, device: str, tid: str, version: int, packer: str, made_by: str) -> None:
        rows = [("format", "3"), ("title_id", tid), ("version", str(version)), ("build", "main=abc"), ("shaders", f"shaders/v-{CHAIN}/dmsh_vk.lib"),
                ("packer", packer), *([("made_by", made_by)] if made_by else [])]
        self.file(device + "/pack.tsv", "".join(f"{k}\t{v}\n" for k, v in rows))
        self.file(device + "/main.patched.bin", "p" * 5000)

    def read(self, **kw) -> tuple[dict, FakeAdb]:
        shell = FolderShell(self.tmp, status=self.status, **kw)
        with FakeAdb(self.tmp, shell=shell) as fake:
            return inventory.read(SERIAL, PKG), fake

    def states(self, inv: dict, pc: dict | None = None, phone_only: tuple = (E,), peanuts: str = PEANUTS) -> dict:
        return {g["title_id"]: inventory.state(g, inv, peanuts, PACKER, CHAIN, pc or {C: 131072}, "Its shaders are made while it runs." if g["title_id"] in phone_only else "")["state"]
                for g in inv["games"]}

    def leftovers(self, inv: dict) -> set:
        return {(x["kind"], x["path"].rsplit("/", 2)[-2] + "/" + x["path"].rsplit("/", 1)[-1]) for x in inv["leftovers"]}

    # -- the states --

    def test_each_state(self) -> None:
        inv, fake = self.read()
        self.assertEqual(inv["stale"], "")
        self.assertEqual(len([r for r in fake.requests if r.startswith(f"shell:am start -n {PKG}/dev.peanuts.ctl.Command -e cmd status")]), 1)
        self.assertEqual(self.states(inv), {A: "ready", B: "build", C: "update_pc", D: "newer", E: "device_only", F: "building"})
        g = next(g for g in inv["games"] if g["title_id"] == A)
        self.assertEqual(inventory.state(g, inv, PEANUTS, PACKER, CHAIN, {}, copying=True)["state"], "copying")
        self.assertEqual(set(self.states(inv, peanuts="0.1.12").values()), {"update_app"})
        self.assertTrue(inventory.made_on_pc(g))
        self.assertFalse(inventory.made_on_pc(next(g for g in inv["games"] if g["title_id"] == C)))
        self.assertIn("firmware", inventory.state(next(g for g in inv["games"] if g["title_id"] == E), inv, PEANUTS, PACKER, CHAIN, {}, "Phone only.")["why"])

    def test_the_apps_build_wins(self) -> None:
        inv, _ = self.read()
        b = next(g for g in inv["games"] if g["title_id"] == B)
        self.assertEqual(b["pack_info"]["packer"], PACKER)  # a pack the PC would call current
        self.assertEqual(inventory.state(b, inv, PEANUTS, PACKER, CHAIN, {B: 999999})["state"], "build")

    def test_a_newer_shader_library(self) -> None:
        inv, _ = self.read()
        a = next(g for g in inv["games"] if g["title_id"] == A)
        self.assertEqual(inventory.state(a, inv, PEANUTS, PACKER, "ffff0000", {})["state"], "newer")

    def test_an_app_that_never_ran_a_game(self) -> None:
        self.status["game"] = None  # a fresh install writes null until its first game
        inv, _ = self.read()
        self.assertFalse(inv["running"])
        self.assertTrue(inv["games"])

    def test_what_is_read(self) -> None:
        inv, _ = self.read()
        a = next(g for g in inv["games"] if g["title_id"] == A)
        self.assertEqual(a["version"], 720896)
        self.assertEqual(a["game"], f"{ROMS}/Game A0 [{A}][v720896].nup")  # /sdcard spelled as the storage it links to
        self.assertEqual(a["sizes"], {"game": 4096, "pack": 6144})
        self.assertEqual(a["save"]["size"], 3000)
        self.assertGreater(a["save"]["time"], time.time() - 600)
        self.assertEqual([s["path"] for s in inv["space"]], ["/storage/emulated/0", SD])
        self.assertEqual(inv["space"][0]["free"], 20 << 30)
        self.assertEqual(inv["battery"], {"level": 80, "charging": True})
        self.assertEqual(inv["app"]["version"], PEANUTS)

    # -- leftovers --

    def test_each_kind_of_leftover(self) -> None:
        inv, _ = self.read()
        self.assertEqual(self.leftovers(inv), {
            ("tmp", f"Peanut Roms/Copy [{A}].nup.tmp"), ("tmp", "packs/tmp-1.tmp"),
            ("orphan", "0100000000990000-work/android-pack"),
            ("second", f"packs/{A}"),
            ("game", f"Peanut Roms/Game A0 [{A}].nsp"),
        })
        self.assertEqual({x["action"] for x in inv["leftovers"] if x["kind"] == "game"}, {"move"})
        self.assertEqual({x["action"] for x in inv["leftovers"] if x["kind"] != "game"}, {"clean"})
        self.assertTrue(all(x["size"] for x in inv["leftovers"]))
        self.assertTrue(all(x["stat"]["mtime"] > 0 for x in inv["leftovers"]))  # read with the inventory, for Clean up

    def test_game_files_next_to_a_game_that_is_not_ready_stay(self) -> None:
        inv, _ = self.read()
        self.assertFalse([x for x in inv["leftovers"] if B in x["path"] and x["kind"] == "game"])
        self.status["library"][0]["state"] = "build"
        inv, _ = self.read()
        self.assertFalse([x for x in inv["leftovers"] if x["kind"] == "game"])

    def test_no_pack_is_judged_without_the_apps_list(self) -> None:
        self.status = None
        with FakeAdb(self.tmp, shell=FolderShell(self.tmp)):  # an app that never answers
            inv = inventory.read(SERIAL, PKG, timeout=6.0)  # half waits for the answer; the read itself needs the rest on a busy PC
        self.assertEqual(inv["stale"], "")
        self.assertIn("no answer", inv["note"])
        self.assertEqual({x["kind"] for x in inv["leftovers"]}, {"tmp"})  # only the app folder's .tmp: the game folder is not known either

    def test_the_search_skips_android_and_hidden_folders(self) -> None:
        command = inventory.search_command(["/storage/emulated/0", SD], APP)
        self.assertIn("-path /storage/emulated/0/Android", command)
        self.assertNotIn("/sdcard", command)
        shell = FolderShell(self.tmp)
        found = shell(SERIAL, command)[0]
        self.assertIn(f"{SD}/Switch/Other [0100000000880000].nsp", found)
        self.assertIn(f"{APP}/packs/{A}/pack.tsv", found)  # the app's own folder is searched on its own
        self.assertNotIn("obb", found)
        self.assertNotIn(".trash", found)

    # -- running games and failures --

    def test_nothing_is_sent_while_a_game_runs(self) -> None:
        inv, fake = self.read(game=True)
        self.assertFalse([r for r in fake.requests if r.startswith("shell:am")])
        self.assertTrue(inv["running"])
        self.assertEqual(inv["note"], "A game is running and the app has not written its status yet")
        self.assertEqual(inv["games"], [])

    def test_a_status_left_while_a_game_runs_is_read_as_it_is(self) -> None:
        self.read()  # the app wrote its file once
        inv, fake = self.read(game=True)
        self.assertFalse([r for r in fake.requests if r.startswith("shell:am")])
        self.assertEqual(len(inv["games"]), 6)
        self.assertEqual(inv["note"], "")

    def test_a_timeout_keeps_the_last_inventory(self) -> None:
        last, _ = self.read()
        shell = FolderShell(self.tmp, status=self.status)

        def slow(serial: str, command: str):
            if command.startswith("find"):
                time.sleep(2.5)
            return shell(serial, command)

        with FakeAdb(self.tmp, shell=slow):
            inv = inventory.read(SERIAL, PKG, last=last, timeout=2.0)
        self.assertEqual(inv["stale"], "Could not read everything")
        self.assertEqual(inv["games"], last["games"])
        self.assertEqual(inv["read"], last["read"])

    def test_a_game_gone_from_the_device_is_forgotten(self) -> None:
        import os
        import transfers
        from unittest import mock

        with mock.patch.dict(os.environ, {"PEANUTS_BUILDER_DATA": str(self.tmp / "data")}):
            transfers._write_records(SERIAL, {"games": {A: {"files": {}}, "0100000000990000": {"files": {}}}})
            inv, _ = self.read()
            self.assertEqual(inventory.forget_gone(SERIAL, {**inv, "stale": inventory.STALE}), [])  # a failed read forgets nothing
            self.assertEqual(inventory.forget_gone(SERIAL, {**inv, "app": {}}), [])  # nor one without the app's status
            self.assertEqual(inventory.forget_gone(SERIAL, inv), ["0100000000990000"])
            self.assertEqual(list(transfers.read_records(SERIAL)["games"]), [A])

    def test_a_pc_update_from_the_library(self) -> None:
        repo = self.tmp / "repo"
        (repo / "dm" / "games" / C).mkdir(parents=True)
        (repo / "dm" / "games" / C / "game.tsv").write_text("build\tv131072\t1.2.0\tmain=x\n", encoding="utf-8")
        pack = self.tmp / "pc-pack"
        pack.mkdir()
        records = [{"app": C, "version": "1.2.0", "pack": str(pack)}, {"app": D, "version": "v5", "pack": str(self.tmp / "gone")}]
        self.assertEqual(inventory.pc_versions(records, repo), {C: 131072})


class DescribeTest(unittest.TestCase):
    def inv(self, **kw) -> dict:
        game = lambda tid, state, made="": {"title_id": tid, "name": tid, "app_state": state, "game": f"{ROMS}/{tid}.nup", "pack": f"{ROMS}/{tid}-work/android-pack",
                                            "pack_info": {"packer": PACKER, "made_by": made}, "version": 1, "sizes": {"game": 1 << 30, "pack": 0}}
        return {"package": PKG, "stale": "", "note": "", "app": {"version": PEANUTS, "folders": {"game": {"path": ROMS}}},
                "games": [game(A, "ready", "Peanuts Native Builder 1.1.0"), game(B, "build"), game(C, "ready", "app 0.1.11"), game(D, "build")],
                "leftovers": [{"path": f"{ROMS}/x.tmp", "kind": "tmp", "action": "clean", "size": 300 << 20, "stat": {"size": 1, "mtime": 5}},
                              {"path": f"{APP}/packs/{A}", "kind": "second", "action": "clean", "size": 200 << 20, "stat": {"size": 1, "mtime": 5}},
                              {"path": f"/storage/emulated/0/Builds/{A}/pack", "kind": "second", "action": "clean", "size": 900 << 20, "stat": {"size": 1, "mtime": 5}},
                              {"path": f"{ROMS}/{A}.nsp", "kind": "game", "action": "move", "size": 6 << 30, "stat": {"size": 1, "mtime": 5}},
                              {"path": f"{ROMS}/y.tmp", "kind": "tmp", "action": "clean", "size": 1 << 20, "stat": None}], **kw}

    def test_the_lines_and_the_rows(self) -> None:
        f = inventory.describe(self.inv(), PEANUTS, PACKER, "", {C: 2}, {})
        self.assertEqual(f["lines"], ["1 game needs an update", "2 games need a build", "500 MB of leftovers", "6.0 GB of game files can move to the PC"])
        self.assertEqual([g["line"] for g in f["games"][:3]], ["Ready · Built on the PC", "Needs a build · The pack does not start this game", "Update on the PC · Built on the device"])
        self.assertEqual(f["games"][0]["size"], "1.0 GB")
        self.assertEqual(f["cleanSize"], "500 MB")

    def test_clean_up_offers_only_the_folders_the_pc_looks_after(self) -> None:
        f = inventory.describe(self.inv(), PEANUTS, PACKER, "", {}, {})
        self.assertEqual([(x["kind"], x["clean"], x["action"]) for x in f["leftovers"]],
                         [("tmp", True, "clean"), ("second", True, "clean"), ("second", False, ""), ("game", False, "move"),
                          ("tmp", False, "")])  # its stat is unknown: Clean up could not tell whether it changed

    def test_nothing_to_do_and_a_stale_read(self) -> None:
        inv = self.inv(leftovers=[])
        inv["games"] = inv["games"][:1]
        self.assertEqual(inventory.describe(inv, PEANUTS, PACKER, "", {}, {})["lines"], [])
        self.assertEqual(inventory.describe({**inv, "stale": inventory.STALE}, PEANUTS, PACKER, "", {}, {})["lines"], ["Could not read everything"])
        self.assertEqual(inventory.describe(inv, "0.1.12", PACKER, "", {}, {})["lines"], ["Update Peanuts Native on the device first"])


class MadeByTest(unittest.TestCase):
    def test_the_builder_names_itself(self) -> None:
        import peanuts_gui_win as core
        cmd = core.build_command("python", Path("repo"), ["game.nsp"], made_by="Peanuts Native Builder 1.1.0")
        self.assertEqual(cmd[cmd.index("--"):], ["--", "--made-by", "Peanuts Native Builder 1.1.0"])


if __name__ == "__main__":
    unittest.main()
