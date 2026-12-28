# SPDX-License-Identifier: Apache-2.0
"""S89-51: the native host starts a run's runner as a process of the daemon's user, with the agent as its
child (ADR 0262 §10, ADR 0222).

A real process: a small script stands in for `tranibor-runner`, writes what it was given to a file and exits
with a code. What is proved is the host's: what the runner is handed (arguments and environment), that the
exit code survives a daemon that forgot the process, that a stop kills the whole session, and that nothing is
left on disk once a run is read.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest
import structlog.testing
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_contracts.outpost import OutpostRun
from tranibor_outpost import runhost_native
from tranibor_outpost.runhost_native import NativeRunHost, NativeUnavailableError
from tranibor_outpost.secrets import VendorSecrets, child_environment

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the native mode is POSIX-only")

TOKEN = "sk-ant-oat01-" + "Kc3" * 30
RUN_TOKEN = "eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJydW4tbmF0aXZlLTEifQ." + "S" * 86

FAKE_RUNNER = """#!/bin/sh
# What a runner would be handed, written where the test reads it; then it lives or ends as asked.
out="$(dirname "$0")/seen-$TRANIBOR_RUN_ID.json"
printf '{"argv": "%s", "isolation": "%s", "accept": "%s", "confinement": "%s",' "$*" \
  "$TRANIBOR_RUNNER_AGENT_ISOLATION" "$TRANIBOR_AGENT_ISOLATION" "$TRANIBOR_RUNNER_CONFINEMENT" > "$out"
printf '"tmpdir": "%s", "cwd": "%s", "token": "%s"}' "$TMPDIR" "$(pwd)" "$CLAUDE_CODE_OAUTH_TOKEN" >> "$out"
if [ -n "$FAKE_RUNNER_SLEEP" ] || [ -e "$(dirname "$0")/sleep-$TRANIBOR_RUN_ID" ]; then
  sleep 60 &
  echo $! > "$(dirname "$0")/child-$TRANIBOR_RUN_ID"
  wait
fi
exit "$(cat "$(dirname "$0")/code-$TRANIBOR_RUN_ID" 2>/dev/null || echo 0)"
"""


def _offer(run_id: str = "run-native-1", **changed: object) -> OutpostRun:
    return OutpostRun.model_validate(
        {
            "id": run_id,
            "kind": "stage_run",
            "run_id": run_id,
            "api_url": "https://run.example.net",
            "run_token": RUN_TOKEN,
            "env": {"TRANIBOR_ENV": "personal"},
            "credential": "subscription",
            "provider": "anthropic",
            "isolation": "process",
            "lease_s": 60,
            "max_minutes": 30,
            **changed,
        }
    )


def _host(tmp_path: Path) -> tuple[NativeRunHost, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    runner = bin_dir / "tranibor-runner"
    runner.write_text(FAKE_RUNNER)
    runner.chmod(runner.stat().st_mode | stat.S_IEXEC)
    return NativeRunHost(directory=tmp_path / "native", command=[str(runner)]), bin_dir


def _environment(tmp_path: Path, run: OutpostRun) -> dict[str, str]:
    secrets = VendorSecrets(tmp_path / "state", None)
    secrets.store(SubscriptionProvider.ANTHROPIC, TOKEN)
    return child_environment(run, outpost="instance-1", secrets=secrets)


async def _until(host: NativeRunHost, run_id: str, *, ended: bool = True) -> object:
    for _ in range(100):
        state = await host.state(run_id)
        if (state.exit_code is not None) == ended and (state.running != ended):
            return state
        await asyncio.sleep(0.05)
    raise AssertionError("the host never reached the state")


async def test_the_runner_is_started_as_a_process_with_the_agent_its_child(tmp_path: Path) -> None:
    host, bin_dir = _host(tmp_path)
    run = _offer()
    (bin_dir / "code-run-native-1").write_text("3")
    await host.start(run, _environment(tmp_path, run))
    state = await _until(host, run.id)
    assert state.exit_code == 3  # type: ignore[attr-defined]
    seen = json.loads((bin_dir / "seen-run-native-1.json").read_text())
    assert seen["argv"].startswith("run --run-id run-native-1 --api-url https://run.example.net --workspace ")
    # The agent is the runner's child, and the opt-out of ADR 0222 is named for a runner that accepted it.
    assert (seen["isolation"], seen["accept"]) == ("process", "none-accepted")
    assert seen["confinement"] == "best_effort"
    home = tmp_path / "native" / "run-native-1"
    assert seen["tmpdir"] == str(home / "tmp") and seen["cwd"] == str(home / "workspace")
    # The runner holds its tokens in its own environment, the vendor CLI's included.
    assert seen["token"] == TOKEN


async def test_nothing_of_a_run_is_left_once_its_exit_is_read_and_no_token_was_ever_a_file(
    tmp_path: Path,
) -> None:
    host, _ = _host(tmp_path)
    run = _offer()
    await host.start(run, _environment(tmp_path, run))
    # While it lives or has ended unread, no file of the host holds a token.
    for _ in range(20):
        for path in (tmp_path / "native").rglob("*"):
            if path.is_file():
                try:
                    held = path.read_bytes()
                except FileNotFoundError:  # renamed or removed since it was listed: `exit.tmp` is
                    continue
                assert TOKEN.encode() not in held
                assert RUN_TOKEN.encode() not in held
        await asyncio.sleep(0.02)
    await _until(host, run.id)
    assert not (tmp_path / "native" / run.id).exists()
    assert (await host.state(run.id)).gone  # asked again, the host has nothing of it


async def test_a_run_is_started_once(tmp_path: Path) -> None:
    host, bin_dir = _host(tmp_path)
    run = _offer()
    (bin_dir / f"sleep-{run.id}").write_text("")
    await host.start(run, _environment(tmp_path, run))
    first = (
        (tmp_path / "native" / run.id / "pid").read_text()
        if (tmp_path / "native" / run.id / "pid").exists()
        else ""
    )
    await host.start(run, _environment(tmp_path, run))
    second = (tmp_path / "native" / run.id / "pid").read_text()
    assert first in ("", second)
    assert (await host.state(run.id)).running
    assert await host.stop(run.id) == 137


def _dead(pid: int) -> bool:
    """Gone, or a zombie nobody reaped yet (a killed orphan waits for init)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True


async def test_a_stop_kills_the_runner_and_its_agent_and_reports_137(tmp_path: Path) -> None:
    host, bin_dir = _host(tmp_path)
    run = _offer()
    (bin_dir / f"sleep-{run.id}").write_text("")
    await host.start(run, _environment(tmp_path, run))
    child_file = bin_dir / f"child-{run.id}"
    for _ in range(100):  # the runner has started its child, the agent's stand-in
        if child_file.exists() and child_file.read_text().strip():
            break
        await asyncio.sleep(0.05)
    child = int(child_file.read_text())
    pid = int((tmp_path / "native" / run.id / "pid").read_text().split()[0])
    # A session of its own: the supervisor leads it, and the child is in it, not in the daemon's.
    assert os.getsid(pid) == pid
    assert os.getsid(child) == pid != os.getsid(0)
    assert not _dead(child)
    assert await host.stop(run.id) == 137
    # The signal reaches the two in no set order, and a process takes a moment to end: each is given the time.
    deadline = time.monotonic() + 5
    while not (_dead(child) and _dead(pid)) and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    assert _dead(child), "the agent's stand-in survived the stop"
    assert _dead(pid), "the runner survived the stop"
    assert not (tmp_path / "native" / run.id).exists()


async def test_a_run_s_directories_are_private_to_the_user(tmp_path: Path) -> None:
    host, bin_dir = _host(tmp_path)
    run = _offer()
    (bin_dir / f"sleep-{run.id}").write_text("")
    await host.start(run, _environment(tmp_path, run))
    home = tmp_path / "native" / run.id
    for path in (tmp_path / "native", home, home / "tmp", home / "workspace"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o700, path
    await host.stop(run.id)


async def test_a_native_start_logs_that_the_agent_is_not_isolated(tmp_path: Path) -> None:
    host, _ = _host(tmp_path)
    run = _offer()
    with structlog.testing.capture_logs() as logs:
        await host.start(run, _environment(tmp_path, run))
    accepted = [entry for entry in logs if entry["event"] == "agent_isolation.none_accepted"]
    assert len(accepted) == 1
    assert accepted[0]["run_id"] == run.id and accepted[0]["egress"] == "not observed"
    await _until(host, run.id)


async def test_a_run_that_ended_is_read_by_a_host_that_never_saw_it_start(tmp_path: Path) -> None:
    host, _ = _host(tmp_path)
    run = _offer()
    await host.start(run, _environment(tmp_path, run))
    await asyncio.sleep(0.5)
    again = NativeRunHost(directory=tmp_path / "native", command=host._command)  # a restarted daemon
    state = await _until(again, run.id)
    assert state.exit_code == 0  # type: ignore[attr-defined]


async def test_an_offer_of_a_container_is_not_the_native_mode_s(tmp_path: Path) -> None:
    host, _ = _host(tmp_path)
    run = _offer(isolation="container")
    with pytest.raises(ValueError, match="docker mode"):
        await host.start(run, _environment(tmp_path, run))
    assert not (tmp_path / "native").exists() or not any((tmp_path / "native").iterdir())


@pytest.mark.parametrize("run_id", ["../escape", "a/b", "", "x y"])
async def test_a_run_id_is_never_a_path(tmp_path: Path, run_id: str) -> None:
    host, _ = _host(tmp_path)
    with pytest.raises(ValueError, match="plain name"):
        await host.state(run_id)


def test_there_is_no_native_host_without_a_runner_on_the_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runhost_native.shutil, "which", lambda _name: None)
    monkeypatch.setattr(runhost_native.sys, "executable", str(tmp_path / "bin" / "python"))
    with pytest.raises(NativeUnavailableError, match="tranibor-runner"):
        NativeRunHost(directory=tmp_path / "native").check()


def test_windows_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runhost_native.sys, "platform", "win32")
    with pytest.raises(NativeUnavailableError, match="Windows"):
        NativeRunHost(directory=tmp_path / "native")
