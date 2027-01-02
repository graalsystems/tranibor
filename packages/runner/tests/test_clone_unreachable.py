"""A clone the network cut for good ends the run with exit 36, a refused one with 20 (TRANIBOR-23).

Exit 36 is the platform's: the interpreter gives the attempt back. Exit 20 is the repository's (a wrong URL,
a refused token) and keeps counting against the step.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_runner import workspace as workspace_module
from tranibor_runner.exits import Exit
from tranibor_runner.git_retry import FETCH_BASE_RETRY_DELAYS, GIT_RETRY_DELAYS
from tranibor_runner.runner import Runner
from tranibor_runner.workspace import CommandResult, Workspace

from .conftest import FakeInternalClient, loopback_ports, port_of

CUT = "fatal: unable to access 'https://github.com/acme/api.git/': Could not resolve host: github.com"
REFUSED = "remote: Invalid username or token.\nfatal: Authentication failed for 'https://x/'"


def _fail_every_fetch(monkeypatch: pytest.MonkeyPatch, output: str) -> None:
    real = workspace_module.run_command

    async def run(command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and "fetch" in command:
            return CommandResult(128, "", output)
        return await real(command, **kwargs)

    monkeypatch.setattr(workspace_module, "run_command", run)
    monkeypatch.setattr(Workspace, "git_retry_delays", (0.0,) * len(GIT_RETRY_DELAYS))
    monkeypatch.setattr(Workspace, "base_retry_delays", (0.0,) * len(FETCH_BASE_RETRY_DELAYS))


async def test_a_clone_the_network_cut_for_good_exits_36_and_says_why(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_every_fetch(monkeypatch, CUT)
    client = FakeInternalClient(stage_input)

    outcome = await Runner(runner_settings, client).execute(stage_input, client)  # type: ignore[arg-type]

    assert outcome.exit_code is Exit.CLONE_UNREACHABLE
    kinds = [event["type"] for event in client.events]
    assert kinds.count("git.retry") == len(GIT_RETRY_DELAYS)
    failed = next(event for event in client.events if event["type"] == "run.failed")
    assert failed["payload"]["phase"] == "clone"
    assert "Could not resolve host" in failed["payload"]["error"]


async def test_a_clone_the_forge_refused_still_exits_20_after_one_try(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_every_fetch(monkeypatch, REFUSED)
    client = FakeInternalClient(stage_input)

    outcome = await Runner(runner_settings, client).execute(stage_input, client)  # type: ignore[arg-type]

    assert outcome.exit_code is Exit.CLONE_FAILED
    assert "git.retry" not in [event["type"] for event in client.events]


async def test_a_clone_the_network_cut_twice_then_let_through_runs_the_step(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = workspace_module.run_command
    cuts = {"left": 2}

    async def run(command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and "fetch" in command and cuts["left"] > 0:
            cuts["left"] -= 1
            return CommandResult(128, "", CUT)
        return await real(command, **kwargs)

    monkeypatch.setattr(workspace_module, "run_command", run)
    monkeypatch.setattr(Workspace, "git_retry_delays", (0.0,) * len(GIT_RETRY_DELAYS))
    client = FakeInternalClient(stage_input)
    runner = Runner(runner_settings, client)  # type: ignore[arg-type]
    runner.loopback_ports = loopback_ports(avoid=[port_of(runner_settings.tools_url)])

    outcome = await runner.execute(stage_input, client)  # type: ignore[arg-type]

    assert outcome.exit_code is not Exit.CLONE_UNREACHABLE
    assert outcome.exit_code is not Exit.CLONE_FAILED
    assert [event["type"] for event in client.events].count("git.retry") == 2
