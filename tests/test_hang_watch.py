"""A test that hangs is named, and its process ends (`tranibor_testkit.hang_watch`).

The nightly's `core-without-plugins` job stopped at 95 % and ran into its 120-minute timeout (run
47540038602): `-q` prints a dot per test that ended, so nothing named the one that did not. These checks run
pytest in a subprocess on a test that never ends, and expect its name, its stack and an early exit; without
the plugin the subprocess runs into this file's own timeout instead.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from tranibor_testkit import hang_watch

HANGING = """
import asyncio
import time


def test_ends() -> None:
    pass


def test_sleeps_for_ever() -> None:
    time.sleep(600)


async def test_waits_for_an_event_nobody_sets() -> None:
    await asyncio.Event().wait()
"""


def _pytest(tmp_path: Path, *args: str, limit: str = "2") -> tuple[subprocess.CompletedProcess[str], float]:
    (tmp_path / "test_hangs.py").write_text(HANGING, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "TRANIBOR_TEST_"))}
    env[hang_watch.ENV] = limit
    began = time.monotonic()
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "tranibor_testkit.hang_watch",
            "-p",
            "no:cacheprovider",
            "-o",
            "asyncio_mode=auto",
            "-q",
            *args,
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    return result, time.monotonic() - began


def test_a_hanging_test_is_named_with_its_stack_and_its_process_exits(tmp_path: Path) -> None:
    result, took = _pytest(tmp_path, "test_hangs.py::test_sleeps_for_ever")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "+++ test_hangs.py::test_sleeps_for_ever is still running after 2s" in result.stderr
    assert "in test_sleeps_for_ever" in result.stderr, "the stack shows where it waits"
    assert took < 60


def test_under_xdist_the_worker_is_named_and_the_run_goes_on(tmp_path: Path) -> None:
    """The async test's stack is the event loop's, not the test's: the id printed first is what names it."""
    result, took = _pytest(tmp_path, "-n", "2", "test_hangs.py", "-rf")
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    for test in ("test_sleeps_for_ever", "test_waits_for_an_event_nobody_sets"):
        assert f"+++ test_hangs.py::{test} is still running after 2s" in output, output
        assert f"crashed while running 'test_hangs.py::{test}'" in output, output
    assert "1 passed" in output and "2 failed" in output, output
    assert took < 75


def test_a_test_within_the_limit_is_left_alone(tmp_path: Path) -> None:
    result, _ = _pytest(tmp_path, "test_hangs.py::test_ends", limit="30")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "+++" not in result.stderr


@pytest.mark.parametrize(
    ("value", "limit"), [("", 0.0), ("0", 0.0), ("nope", 0.0), ("-5", 0.0), ("900", 900.0)]
)
def test_the_limit_is_read_from_the_environment(
    value: str, limit: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(hang_watch.ENV, value)
    assert hang_watch.limit_s() == limit
