# Developed by @davdxpx
"""The version of the next builder release (docs/specs/versioning.md).

Usage: release_version.py VERSION_FILE < tags (one existing release tag per line)
"""
from __future__ import annotations

import re
import sys

RE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def next_version(committed: str, tags: list[str]) -> str:
    """committed if v<committed> is not released yet, else the highest released v<MAJOR>.<MINOR>.x with PATCH one higher."""
    m = RE_TAG.match("v" + committed.strip())
    if not m:
        raise ValueError(f"VERSION is not MAJOR.MINOR.PATCH: {committed!r}")
    major, minor, _ = map(int, m.groups())
    released = [tuple(map(int, t.groups())) for t in (RE_TAG.match(tag.strip()) for tag in tags) if t]
    if tuple(map(int, m.groups())) not in released:
        return committed.strip()
    patch = max(p for (a, b, p) in released if (a, b) == (major, minor))
    return f"{major}.{minor}.{patch + 1}"


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        print(next_version(f.read(), sys.stdin.read().split()))
