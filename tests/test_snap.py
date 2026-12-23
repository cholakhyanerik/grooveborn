"""The screenshot tool (.claude/skills/run-app/snap.py) writes its pictures and leaves nothing else behind."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SNAP = Path(__file__).parents[1] / ".claude" / "skills" / "run-app" / "snap.py"


def test_snap_leaves_only_its_pictures(tmp_path):
    temp, out = tmp_path / "temp", tmp_path / "out"
    temp.mkdir()
    env = os.environ | {"TMP": str(temp), "TEMP": str(temp), "TMPDIR": str(temp)}
    subprocess.run(
        [sys.executable, str(SNAP), "--out", str(out), "--lang", "en"], env=env, check=True, timeout=120,
    )
    assert [p.name for p in out.iterdir()] == ["grooveborn-en-tab0.png"]
    # The settings that closing the window saves were written after the folder was removed, and brought it back.
    assert not list(temp.glob("grooveborn-*"))
