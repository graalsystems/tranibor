# SPDX-License-Identifier: Apache-2.0
"""`tranibor-outpost health`: what a container's health check reads, since the daemon listens on nothing.

`run` touches `heartbeat` in its state directory each time the door answers it, a pending instance's
refusal included; `health` reads that file's time and dials nothing (ADR 0280).
"""

from __future__ import annotations

import asyncio
import io
import os
import time
from pathlib import Path

import httpx
from tranibor_outpost.cli import app
from tranibor_outpost.settings import Settings
from typer.testing import CliRunner

from ._bench import bench


async def _until(condition: object, timeout_s: float = 5.0) -> None:
    async with asyncio.timeout(timeout_s):
        while not callable(condition) or not condition():
            await asyncio.sleep(0.01)


def test_the_heartbeat_lives_in_the_state_directory() -> None:
    assert Settings(state_dir=Path("/var/lib/example")).heartbeat_file == Path("/var/lib/example/heartbeat")


async def test_the_daemon_touches_the_heartbeat_when_the_door_answers(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await bench(tmp_path, daemon_log)
    heartbeat = b.state / "heartbeat"
    # A former run's file: it says nothing of this one, and is gone before the first poll.
    heartbeat.write_text("")
    os.utime(heartbeat, (1.0, 1.0))
    await b.start(heartbeat=heartbeat)
    await b.door.polled()
    await _until(lambda: heartbeat.exists() and heartbeat.stat().st_mtime > time.time() - 30)
    assert oct(heartbeat.stat().st_mode & 0o777) == oct(0o600)
    await b.stop()


async def test_a_pending_instance_is_healthy_since_the_door_answers_it(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await bench(tmp_path, daemon_log, approved=False)

    async def nap(_seconds: float) -> None:
        await asyncio.sleep(0.01)

    heartbeat = b.state / "heartbeat"
    await b.start(heartbeat=heartbeat, sleep=nap)
    await b.door.polled(2)
    await _until(heartbeat.exists)
    assert b.logged("outpost.pending")
    await b.stop()


async def test_an_unreachable_door_leaves_no_heartbeat(tmp_path: Path, daemon_log: io.StringIO) -> None:
    b = await bench(tmp_path, daemon_log)
    heartbeat = b.state / "heartbeat"
    heartbeat.write_text("")

    def nowhere(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async def nap(_seconds: float) -> None:
        await asyncio.sleep(0.01)

    await b.start(heartbeat=heartbeat, sleep=nap, transport=httpx.MockTransport(nowhere))
    await _until(lambda: len(b.logged("door.unreachable")) >= 3)
    assert not heartbeat.exists(), "a door that never answered is not a healthy daemon"
    await b.stop()


async def test_a_heartbeat_that_cannot_be_written_stops_nothing(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await bench(tmp_path, daemon_log)
    call = b.door.submit("tracker", "search_issues", {"query": "x"})
    await b.start(heartbeat=tmp_path / "no-such-directory" / "heartbeat")
    assert (await b.door.answered(call.id)).outcome == "result"
    assert len(b.logged("outpost.heartbeat_unwritten")) == 1
    await b.stop()


def _health(state: Path, *more: str) -> tuple[int, str]:
    result = CliRunner().invoke(app, ["--state-dir", str(state), "health", *more])
    return result.exit_code, result.output


def test_health_is_ok_when_the_door_answered_lately(tmp_path: Path) -> None:
    (tmp_path / "heartbeat").write_text("")
    code, output = _health(tmp_path)
    assert code == 0, output
    assert output.startswith("ok: the door answered ")


def test_health_fails_before_the_first_answer(tmp_path: Path) -> None:
    code, output = _health(tmp_path)
    assert code == 1
    assert "has not answered this daemon since it started" in output


def test_health_fails_when_the_last_answer_is_too_old(tmp_path: Path) -> None:
    heartbeat = tmp_path / "heartbeat"
    heartbeat.write_text("")
    old = time.time() - 300
    os.utime(heartbeat, (old, old))
    code, output = _health(tmp_path)
    assert code == 1
    assert "more than 120 s" in output
    assert _health(tmp_path, "--max-age", "600")[0] == 0
