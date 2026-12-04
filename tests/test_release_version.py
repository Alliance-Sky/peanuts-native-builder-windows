# Developed by @davdxpx
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("release_version", Path(__file__).resolve().parents[1] / ".github" / "scripts" / "release_version.py")
release_version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_version)
next_version = release_version.next_version

OLD = ["v0.1.9-1", "v0.1.10-1", "v0.1.11-1"]


class ReleaseVersionTests(unittest.TestCase):
    def test_no_release_yet(self):
        self.assertEqual(next_version("1.0.0\n", []), "1.0.0")
        self.assertEqual(next_version("1.0.0", OLD), "1.0.0")  # the old upstream-named tags do not count

    def test_version_already_released(self):
        self.assertEqual(next_version("1.0.0", OLD + ["v1.0.0"]), "1.0.1")

    def test_higher_version_committed(self):
        self.assertEqual(next_version("1.1.0", ["v1.0.0", "v1.0.1", "v1.0.2"]), "1.1.0")

    def test_two_patch_releases_in_a_row(self):
        tags = ["v1.0.0"]
        tags.append("v" + next_version("1.0.0", tags))
        tags.append("v" + next_version("1.0.0", tags))
        self.assertEqual(tags, ["v1.0.0", "v1.0.1", "v1.0.2"])

    def test_other_minor_lines_do_not_count(self):
        self.assertEqual(next_version("1.0.0", ["v1.0.0", "v1.1.4", "v2.0.0"]), "1.0.1")

    def test_broken_version_stops(self):
        with self.assertRaises(ValueError):
            next_version("1.0", [])


if __name__ == "__main__":
    unittest.main()
