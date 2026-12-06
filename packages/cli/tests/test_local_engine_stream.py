"""`engine.stream` ends a child that outlives its timeout with SIGTERM first (S89-43): the child of a
`docker compose run` can then stop and remove its container, which a SIGKILL never lets it do."""

from __future__ import annotations

import sys
from pathlib import Path

from tranibor_cli.local.engine import stream

CHILD = """
import signal, sys, time
marker = sys.argv[1]
def stopped(*_):
    open(marker, "w").write("terminated")
    sys.exit(0)
signal.signal(signal.SIGTERM, stopped)
print("started", flush=True)
time.sleep(60)
"""


def test_a_child_past_its_timeout_is_terminated_not_killed(tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    lines: list[str] = []
    code = stream([sys.executable, "-c", CHILD, str(marker)], timeout=1.5, on_line=lines.append)
    assert lines == ["started"]
    assert marker.read_text() == "terminated", "the child got SIGTERM and could clean up"
    assert code in (0, 124)
