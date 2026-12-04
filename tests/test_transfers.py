# Developed by @davdxpx
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gui"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import control
import transfers
from fake_adb import FakeAdb, files
from test_control import FakeApp

SERIAL, TEST, TID = "7f4b4626", "dev.nxnative.android.test.peanuts", "0100F2C0115B6000"
ROOT = "/sdcard/Peanut Roms"
BESIDE = f"{ROOT}/{TID}-work/android-pack"


def later(path: Path, data: bytes) -> None:
    """A file a later build wrote: new bytes and a later time."""
    t = path.stat().st_mtime + 60
    path.write_bytes(data)
    os.utime(path, (t, t))


class TransfersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {"PEANUTS_BUILDER_DATA": str(self.tmp / "data")})
        env.start()
        self.addCleanup(env.stop)
        self.pc = self.tmp / "pc"
        self.pack = self.pc / f"{TID}-work" / "android-pack"
        (self.pack / "shaders").mkdir(parents=True)
        (self.pack / "pack.tsv").write_text(f"format\t1\ntitle_id\t{TID}\n", encoding="utf-8")
        for i in range(4):
            (self.pack / "shaders" / f"{i}.bin").write_bytes(os.urandom(100_000 + i))
        self.nup = self.pc / f"Game [{TID}].nup"
        self.nup.write_bytes(os.urandom(300_000))
        self.nup.with_suffix(".png").write_bytes(b"\x89PNG icon")
        self.device = self.tmp / "device"
        self.app = FakeApp(self.device)
        self.fake = FakeAdb(self.device, shell=None)
        self.fake.shell = files(self.fake, self.app)
        self.fake.__enter__()
        self.addCleanup(self.fake.__exit__)
        self.fake.path(ROOT).mkdir(parents=True)
        self.status({})

    def status(self, extra: dict) -> None:
        """What the app knows: it writes it into status.json at every command; the file is there already too."""
        self.app.knows = {"app": {"package": TEST, "folders": {"game": {"path": ROOT, "free": 1}}}, **extra}
        self.app.status.parent.mkdir(parents=True, exist_ok=True)
        self.app.status.write_text(json.dumps({"schema": 1, **self.app.knows}), encoding="utf-8")

    def sent(self) -> list[str]:
        return [r.split(" ", 1)[1] for r in self.fake.requests if r.startswith("sync:SND2 ") or r.startswith("sync:SEND ")]

    def same(self, local: Path, device: str) -> None:
        self.assertEqual(self.fake.path(device).read_bytes(), local.read_bytes(), device)

    def test_a_first_copy(self) -> None:
        steps = []
        got = transfers.copy_game(SERIAL, TEST, self.pack, self.nup, progress=steps.append, name="the Thor")
        for f in self.pack.rglob("*"):
            if f.is_file():
                self.same(f, f"{BESIDE}/{f.relative_to(self.pack).as_posix()}")
        self.same(self.nup, f"{ROOT}/{self.nup.name}")
        self.same(self.nup.with_suffix(".png"), f"{ROOT}/Game [{TID}].png")
        self.assertFalse(list(self.device.rglob("*.tmp")))
        self.assertEqual(got["files"], 7)
        self.assertTrue(got["scanned"])
        self.assertEqual(steps[-1]["done"], steps[-1]["total"])
        self.assertTrue(all(s.endswith(".tmp") or ".tmp/" in s for s in self.sent()))  # never straight into what the app reads
        record = json.loads(transfers.records_file(SERIAL).read_text(encoding="utf-8"))["games"][TID]["files"]
        self.assertEqual(len(record), 7)
        self.assertEqual(record[f"{BESIDE}/pack.tsv"]["sha256"], transfers.sha256(self.pack / "pack.tsv"))

    def test_only_a_big_enough_copy_sets_the_speed(self) -> None:
        transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.assertNotIn("speed", transfers.read_records(SERIAL))  # a few KB say nothing about the cable
        (self.pack / "pack.tsv").write_text("changed", encoding="utf-8")
        with mock.patch.object(transfers, "SPEED_FROM", 1):
            transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.assertGreater(transfers.read_records(SERIAL)["speed"], 0)

    def test_scan_is_sent_after_the_copies(self) -> None:
        transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        order = [r for r in self.fake.requests if r.startswith("sync:SND2 ") or r.startswith("shell:am start")]
        self.assertIn("-e cmd status", order[0])  # where the app keeps things, asked before anything is sent
        self.assertIn("-e cmd scan", order[-1])
        self.assertEqual(sum(r.startswith("shell:am start") for r in order), 2)

    def test_a_second_copy_sends_only_what_changed(self) -> None:
        transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        later((self.pack / "shaders" / "1.bin"), os.urandom(100_001))  # same size, new bytes
        (self.pack / "shaders" / "2.bin").unlink()
        (self.pack / "shaders" / "new.bin").write_bytes(b"new")
        self.fake.requests.clear()
        got = transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.assertEqual(sorted(self.sent()), [f"{BESIDE}.tmp/shaders/1.bin", f"{BESIDE}.tmp/shaders/new.bin"])
        self.assertEqual(got["files"], 2)
        self.assertIn(f"shell:rm -rf '{BESIDE}.tmp' && cp -a '{BESIDE}' '{BESIDE}.tmp'", self.fake.requests)
        self.same(self.pack / "shaders" / "1.bin", f"{BESIDE}/shaders/1.bin")
        self.assertFalse(self.fake.path(f"{BESIDE}/shaders/2.bin").exists())
        self.fake.requests.clear()
        self.assertEqual(transfers.copy_game(SERIAL, TEST, self.pack, self.nup)["files"], 0)  # nothing changed: nothing sent
        self.assertFalse([r for r in self.fake.requests if r.startswith("shell:sha256sum")])  # judged by the record alone

    def test_files_already_there_are_checked_by_their_hash(self) -> None:
        transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        transfers.records_file(SERIAL).unlink()
        self.fake.requests.clear()
        self.assertEqual(transfers.copy_game(SERIAL, TEST, self.pack, self.nup)["files"], 0)
        self.assertTrue([r for r in self.fake.requests if r.startswith("shell:sha256sum")])

    def test_a_stopped_copy_carries_on(self) -> None:
        transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        for i in range(4):
            later(self.pack / "shaders" / f"{i}.bin", os.urandom(100_000 + i))
        old = self.fake.path(f"{BESIDE}/shaders/0.bin").read_bytes()
        before = len(self.sent())

        def stop() -> bool:
            return len(self.sent()) - before >= 2  # a cable pulled after the second file
        with self.assertRaises(transfers.Stopped):
            transfers.copy_game(SERIAL, TEST, self.pack, self.nup, stop=stop)
        self.assertEqual(self.fake.path(f"{BESIDE}/shaders/0.bin").read_bytes(), old)  # the app still sees the whole old pack
        self.assertTrue(self.fake.path(f"{BESIDE}.tmp").is_dir())
        self.fake.requests.clear()
        got = transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.assertLess(got["files"], 4)  # what was sent before the stop is not sent again
        for i in range(4):
            self.same(self.pack / "shaders" / f"{i}.bin", f"{BESIDE}/shaders/{i}.bin")
        self.assertFalse(self.fake.path(f"{BESIDE}.tmp").exists())

    def test_the_apps_own_pack_is_replaced(self) -> None:
        own = control.app_dir(TEST) + f"/packs/{TID}"
        self.status({"library": [{"title_id": TID, "game": f"{ROOT}/Old name [{TID}].nup", "pack": own}]})
        transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.same(self.pack / "pack.tsv", f"{own}/pack.tsv")
        self.same(self.nup, f"{ROOT}/Old name [{TID}].nup")  # the game stays where the app has it
        self.assertFalse(self.fake.path(BESIDE).exists())

    def test_the_app_is_asked_where_its_pack_is(self) -> None:
        self.app.status.unlink()  # an app that only played has written no status.json
        build = f"/sdcard/Games/builds/{TID}/pack"
        self.app.knows = {"app": {"package": TEST, "folders": {"game": {"path": ROOT}}}, "library": [{"title_id": TID, "pack": build}]}
        self.fake.path(build).mkdir(parents=True)
        (self.fake.path(build) / "old.bin").write_bytes(b"old")
        got = transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.same(self.pack / "pack.tsv", f"{build}/pack.tsv")
        self.assertFalse(self.fake.path(f"{build}/old.bin").exists())
        self.assertFalse(self.fake.path(BESIDE).exists())
        self.assertEqual((got["asked"], got["note"]), (True, ""))

    def test_without_an_answer_the_pack_goes_beside_the_game_and_says_so(self) -> None:
        self.app.status.unlink()
        self.app.has_control = False
        got = transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.same(self.pack / "pack.tsv", f"{BESIDE}/pack.tsv")
        self.assertEqual(got["asked"], False)
        self.assertIn("beside the game", got["note"])

    def test_with_another_apps_game_in_front_the_file_as_it_is(self) -> None:
        own = control.app_dir(TEST) + f"/packs/{TID}"
        self.status({"library": [{"title_id": TID, "pack": own}]})
        self.app.front = "dev.nxnative.android.peanuts/dev.nxnative.android.GameActivity"
        got = transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.same(self.pack / "pack.tsv", f"{own}/pack.tsv")
        self.assertEqual((got["asked"], got["scanned"]), (False, False))
        self.assertFalse([r for r in self.fake.requests if r.startswith("shell:am start")])  # no command to any app

    def test_not_enough_space(self) -> None:
        self.fake.free = 500_000
        with self.assertRaisesRegex(transfers.NoRoom, r"^Needs \d+ MB more on the Thor$"):
            transfers.copy_game(SERIAL, TEST, self.pack, self.nup, name="the Thor")
        self.assertEqual(self.sent(), [])

    def test_a_refused_device_path(self) -> None:
        self.status({"library": [{"title_id": TID, "pack": "/sdcard/../data/x"}]})
        with self.assertRaisesRegex(transfers.TransferError, "refused"):
            transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.assertEqual(self.sent(), [])
        for bad in ("sdcard/a/b", "/sdcard/a", "/sdcard//b/c", "/sdcard/a/./c", "/sdcard/a/b\n"):
            with self.assertRaises(transfers.TransferError):
                transfers.device_path(bad)
        self.assertEqual(transfers.device_path("/sdcard/Peanut Roms/x"), "/sdcard/Peanut Roms/x")

    def test_nothing_while_a_game_runs(self) -> None:
        self.app.game = True
        with self.assertRaises(control.GameRunning):
            transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        self.assertEqual(self.sent(), [])

    def test_a_low_battery_asks_first(self) -> None:
        self.fake.battery = (12, 3)
        with mock.patch.object(transfers, "BIG", 1000):
            with self.assertRaisesRegex(transfers.LowBattery, "12 %"):
                transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
            self.assertEqual(self.sent(), [])
            transfers.copy_game(SERIAL, TEST, self.pack, self.nup, battery_ok=True)
        self.same(self.nup, f"{ROOT}/{self.nup.name}")

    def test_removing_only_what_was_confirmed(self) -> None:
        transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        from adb import stat
        nup, png = f"{ROOT}/{self.nup.name}", f"{ROOT}/Game [{TID}].png"
        confirmed = [{"path": p, "size": stat(SERIAL, p)[1], "mtime": stat(SERIAL, p)[2]} for p in (nup, png)]
        self.fake.path(png).write_bytes(b"changed since")
        self.assertEqual(transfers.remove(SERIAL, TEST, confirmed), [nup])
        self.assertFalse(self.fake.path(nup).exists())
        self.assertTrue(self.fake.path(png).exists())  # changed after it was confirmed: left alone
        saves = control.app_dir(TEST) + "/saves/" + TID
        self.fake.path(saves).mkdir(parents=True)
        for path in (saves, control.app_dir(TEST) + "/saves", "/sdcard/DCIM/Camera"):
            with self.assertRaises(transfers.TransferError):
                transfers.remove(SERIAL, TEST, [{"path": path, "size": 0, "mtime": 0}])
        self.assertTrue(self.fake.path(saves).is_dir())

    def test_a_move_whose_check_fails_keeps_the_file(self) -> None:
        for name in ("good.nsp", "bad.xci"):
            self.fake.path(f"{ROOT}/{name}").write_bytes(os.urandom(200_000))
        files_shell = self.fake.shell

        def lie(serial, command):
            out, err, code = files_shell(serial, command)
            lines = ["0" * 64 + line[64:] if line.endswith("bad.xci") else line for line in out.splitlines()]
            return "\n".join(lines) + "\n", err, code

        self.fake.shell = lie
        moved_to = self.pc / "Moved from devices"
        got = transfers.move_to_pc(SERIAL, [f"{ROOT}/good.nsp", f"{ROOT}/bad.xci"], moved_to)
        self.assertEqual([(Path(o["pc"]).name, o["ok"]) for o in got], [("good.nsp", True), ("bad.xci", False)])
        self.assertEqual((moved_to / "good.nsp").read_bytes(), self.fake.path(f"{ROOT}/good.nsp").read_bytes())
        self.assertFalse((moved_to / "bad.xci").exists())
        self.assertTrue(self.fake.path(f"{ROOT}/bad.xci").exists())
        self.assertTrue(self.fake.path(f"{ROOT}/good.nsp").exists())  # removing is the caller's question
        self.assertEqual(transfers.removal_question(got, "the Thor"), "Remove 1 MB of game files from the Thor? The PC has a checked copy.")

    def test_a_move_without_room_on_the_pc_does_not_start(self) -> None:
        self.fake.path(f"{ROOT}/big.nsp").write_bytes(b"x" * 1000)
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=10)):
            with self.assertRaisesRegex(transfers.NoRoom, "more on the PC"):
                transfers.move_to_pc(SERIAL, [f"{ROOT}/big.nsp"], self.pc / "moved")
        self.assertFalse([r for r in self.fake.requests if r.startswith("sync:RCV2") or r.startswith("sync:RECV")])

    def test_a_broken_record_is_set_aside(self) -> None:
        path = transfers.records_file(SERIAL)
        path.parent.mkdir(parents=True)
        path.write_text("{", encoding="utf-8")
        self.assertEqual(transfers.read_records(SERIAL), {"games": {}})
        self.assertTrue(path.with_name("copies.json.broken").is_file())
        transfers.copy_game(SERIAL, TEST, self.pack, self.nup)
        transfers.forget(SERIAL, TID)
        self.assertEqual(transfers.read_records(SERIAL)["games"], {})


if __name__ == "__main__":
    unittest.main()
