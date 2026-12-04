# Developed by @davdxpx
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gui"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import adb
import fake_adb
from fake_adb import THOR, FakeAdb

SERIAL = "7f4b4626"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class AdbClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "sdcard").mkdir()

    def test_host_requests_and_devices(self) -> None:
        with FakeAdb(self.tmp, devices=THOR + "R5CT\tunauthorized transport_id:2\n"):
            self.assertTrue(adb.running())
            found = adb.devices()
        self.assertEqual([(d["serial"], d["name"], d["ready"]) for d in found], [(SERIAL, "AYN Thor", True), ("R5CT", "R5CT", False)])

    def test_no_server(self) -> None:
        with mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": str(free_port())}):
            self.assertFalse(adb.running())
            with self.assertRaises(adb.AdbError):
                adb.devices()
            self.assertFalse(adb.start_server(None))

    def test_a_running_server_is_never_started_again(self) -> None:
        with FakeAdb(self.tmp), mock.patch("subprocess.run") as run:
            self.assertTrue(adb.start_server(Path(sys.executable)))
        run.assert_not_called()

    def test_the_bundled_server_starts_only_when_none_answers(self) -> None:
        port = free_port()
        with mock.patch.dict(os.environ, {"ANDROID_ADB_SERVER_PORT": str(port)}), mock.patch("subprocess.run") as run, \
                mock.patch.object(adb, "running", side_effect=[False, True]):
            self.assertTrue(adb.start_server(Path(sys.executable)))
        self.assertEqual(run.call_args[0][0][1:], ["-P", str(port), "start-server"])

    def test_shell_gives_output_and_exit_code(self) -> None:
        def answer(serial, command):
            return ("13\n", "", 0) if command == "getprop ro.build.version.release" else ("", "sh: nope: not found\n", 127)

        with FakeAdb(self.tmp, shell=answer) as fake:
            self.assertEqual(adb.shell(SERIAL, "getprop ro.build.version.release"), adb.Result("13\n", "", 0))
            self.assertEqual(adb.shell(SERIAL, "nope"), adb.Result("", "sh: nope: not found\n", 127))
            with self.assertRaisesRegex(adb.AdbError, "not found"):
                adb.shell("unknown", "true")
        self.assertIn("shell:getprop ro.build.version.release", fake.requests)

    def test_track_sees_changes(self) -> None:
        seen, done = [], threading.Event()

        def changed(found):
            seen.append([d["serial"] for d in found])
            if len(seen) == 2:
                done.set()

        with FakeAdb(self.tmp, devices="") as fake:
            t = threading.Thread(target=adb.track, args=(changed, done.is_set), daemon=True)
            t.start()
            for _ in range(50):
                if seen:
                    break
                time.sleep(0.05)
            fake.set_devices(THOR)
            self.assertTrue(done.wait(5))
            t.join(5)
        self.assertEqual(seen, [[], [SERIAL]])

    def test_files_go_both_ways_with_their_time(self) -> None:
        for features, words in (("", ("SEND", "RECV")), ("shell_v2,sendrecv_v2", ("SND2", "RCV2")), (fake_adb.FEATURES, ("SND2", "RCV2"))):
            with self.subTest(features=features):
                self.tmp = Path(tempfile.mkdtemp())
                fake = self.files_both_ways(features)
                self.assertTrue(any(r.startswith(f"sync:{words[0]} ") for r in fake.requests))
                self.assertTrue(any(r.startswith(f"sync:{words[1]} ") for r in fake.requests))
                self.assertEqual(fake.compressed > 0, "zstd" in features)

    def test_many_files_through_one_connection(self) -> None:
        pc = self.tmp / "pc"
        pc.mkdir()
        for i in range(5):
            (pc / f"{i}.bin").write_bytes(os.urandom(70_000 + i))
        with FakeAdb(self.tmp / "device") as fake:
            fake.path("/sdcard/x").mkdir(parents=True)
            with adb.Sync(SERIAL) as s:
                for i in range(5):
                    s.push(pc / f"{i}.bin", f"/sdcard/x/{i}.bin")
                self.assertEqual(sorted(e[0] for e in s.listdir("/sdcard/x")), [f"{i}.bin" for i in range(5)])
                s.pull("/sdcard/x/3.bin", pc / "back.bin")
        self.assertEqual((pc / "back.bin").read_bytes(), (pc / "3.bin").read_bytes())
        for i in range(5):
            self.assertEqual(fake.path(f"/sdcard/x/{i}.bin").read_bytes(), (pc / f"{i}.bin").read_bytes())
        self.assertEqual(sum(r == "sync:" for r in fake.requests), 1)

    def files_both_ways(self, features: str) -> FakeAdb:
        local = self.tmp / "pc" / "pack.tsv"
        local.parent.mkdir()
        local.write_bytes(b"format\t1\n" * 20000)  # more than one 64 KiB block
        os.utime(local, (1_700_000_000, 1_700_000_000))
        steps = []
        with FakeAdb(self.tmp / "device") as fake:
            fake.features = features
            fake.path("/sdcard/Peanut Roms").mkdir(parents=True)
            adb.push(SERIAL, local, "/sdcard/Peanut Roms/pack.tsv", progress=steps.append)
            self.assertEqual(fake.path("/sdcard/Peanut Roms/pack.tsv").read_bytes(), local.read_bytes())
            mode, size, mtime = adb.stat(SERIAL, "/sdcard/Peanut Roms/pack.tsv")
            self.assertEqual((size, mtime), (local.stat().st_size, 1_700_000_000))
            self.assertIsNone(adb.stat(SERIAL, "/sdcard/nothing"))
            self.assertEqual([e[0] for e in adb.listdir(SERIAL, "/sdcard/Peanut Roms")], ["pack.tsv"])
            back = self.tmp / "pc" / "back.tsv"
            adb.pull(SERIAL, "/sdcard/Peanut Roms/pack.tsv", back)
            self.assertEqual(back.read_bytes(), local.read_bytes())
            with self.assertRaisesRegex(adb.AdbError, "does not exist"):
                adb.pull(SERIAL, "/sdcard/nothing", self.tmp / "pc" / "nothing")
            with self.assertRaisesRegex(adb.AdbError, "no such folder"):
                adb.push(SERIAL, local, "/sdcard/missing/pack.tsv")
        self.assertEqual(steps[-1], local.stat().st_size)
        self.assertGreater(len(steps), 1)
        self.assertFalse((self.tmp / "pc" / "nothing").exists())
        self.assertFalse((self.tmp / "pc" / "nothing.part").exists())
        return fake


if __name__ == "__main__":
    unittest.main()
