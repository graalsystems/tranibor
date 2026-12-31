"""A push the network cut is tried again, a push the forge refused never is (TRANIBOR-23).

A push cut by the egress proxy's restart used to end the step `done` with nothing on the remote. The tests
cut the first pushes of a real workspace over a real local remote, by wrapping `run_command`.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_runner import workspace as workspace_module
from tranibor_runner.exits import Exit
from tranibor_runner.git_retry import FETCH_BASE_RETRY_DELAYS, GIT_RETRY_DELAYS
from tranibor_runner.runner import Runner
from tranibor_runner.workspace import CommandResult, Workspace

from .conftest import FakeInternalClient, agent_script, loopback_ports, port_of, valid_result

CUT = "fatal: unable to access 'https://github.com/acme/api.git/': Failed to connect to proxy port 3128"
NON_FAST_FORWARD = " ! [rejected]        work -> work (non-fast-forward)\nerror: failed to push some refs"
TOKEN = "ghs_s3cret"  # gitleaks:allow
BRANCH = "tranibor/1-total"


class PushCuts:
    """`run_command` with the first `cuts` pushes failing with `output`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, cuts: int, output: str = CUT) -> None:
        self.cuts, self.output, self.calls = cuts, output, 0
        self.real = workspace_module.run_command
        monkeypatch.setattr(workspace_module, "run_command", self._run)

    async def _run(self, command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and "push" in command:
            self.calls += 1
            if self.calls <= self.cuts:
                return CommandResult(128, "", self.output)
        return await self.real(command, **kwargs)


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Workspace, "git_retry_delays", (0.0,) * len(GIT_RETRY_DELAYS))
    monkeypatch.setattr(Workspace, "base_retry_delays", (0.0,) * len(FETCH_BASE_RETRY_DELAYS))


async def _committed(stage_input: StageInput, tmp_path: Path) -> tuple[Workspace, list[dict[str, Any]]]:
    told: list[dict[str, Any]] = []

    async def on_retry(event: dict[str, Any]) -> None:
        told.append(event)

    workspace = Workspace(tmp_path / "ws")
    workspace.on_git_retry = on_retry
    await workspace.prepare(stage_input)
    (workspace.path / "src" / "orders.py").write_text("def total(lines):\n    return 0\n", encoding="utf-8")
    assert await workspace.commit("fix(orders): total") is not None
    return workspace, told


def _remote_head(origin: Path) -> str:
    found = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{BRANCH}"],
        cwd=origin,
        capture_output=True,
        text=True,
        check=False,
    )
    return found.stdout.strip()


async def test_a_push_the_network_cut_is_tried_again_and_lands(
    stage_input: StageInput, toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cuts = PushCuts(monkeypatch, cuts=2)
    workspace, told = await _committed(stage_input, tmp_path)

    pushed = await workspace.push(BRANCH)

    assert pushed.ok
    assert (pushed.attempts, pushed.retryable) == (3, False)
    assert _remote_head(toy_repo) == await workspace.head_sha(), "the commit is on the remote"
    assert [(e["phase"], e["attempt"]) for e in told] == [("push", 1), ("push", 2)]
    assert cuts.calls == 3


async def test_a_push_the_forge_refused_is_tried_once(
    stage_input: StageInput, toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cuts = PushCuts(monkeypatch, cuts=99, output=NON_FAST_FORWARD)
    workspace, told = await _committed(stage_input, tmp_path)

    pushed = await workspace.push(BRANCH)

    assert not pushed.ok
    assert (pushed.attempts, pushed.retryable) == (1, False)
    assert cuts.calls == 1
    assert told == []
    assert _remote_head(toy_repo) == ""


async def test_a_push_the_network_keeps_cutting_says_it_spent_the_whole_schedule(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cuts = PushCuts(monkeypatch, cuts=99)
    workspace, told = await _committed(stage_input, tmp_path)

    pushed = await workspace.push(BRANCH)

    assert not pushed.ok
    assert (pushed.attempts, pushed.retryable) == (1 + len(GIT_RETRY_DELAYS), True)
    assert cuts.calls == 1 + len(GIT_RETRY_DELAYS)
    assert len(told) == len(GIT_RETRY_DELAYS)


async def test_a_push_that_failed_after_it_landed_is_found_up_to_date_by_the_next_try(
    stage_input: StageInput, toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The proxy was cut after the remote took the push but before git heard: the next try pushes nothing
    new and succeeds, instead of failing the step for a branch that is in fact there."""
    workspace, _ = await _committed(stage_input, tmp_path)
    real = workspace_module.run_command
    calls = {"n": 0}

    async def landed_then_cut(command: Any, **kwargs: Any) -> CommandResult:
        done = await real(command, **kwargs)
        if isinstance(command, list) and "push" in command:
            calls["n"] += 1
            if calls["n"] == 1:
                return CommandResult(128, "", "fatal: the remote end hung up unexpectedly")
        return done

    monkeypatch.setattr(workspace_module, "run_command", landed_then_cut)

    pushed = await workspace.push(BRANCH)

    assert pushed.ok
    assert pushed.attempts == 2
    assert _remote_head(toy_repo) == await workspace.head_sha()


async def test_what_a_push_says_holds_no_token(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    PushCuts(monkeypatch, cuts=99, output=f"{CUT} (Authorization: Basic {TOKEN})")
    workspace, told = await _committed(stage_input, tmp_path)

    pushed = await workspace.push(BRANCH, token=TOKEN)

    assert TOKEN not in pushed.output
    assert told, "retries were told"
    assert TOKEN not in str(told)


async def _run(stage_input: StageInput, settings: Any) -> tuple[Any, FakeInternalClient]:
    agent_script(
        {
            "turns": [
                {
                    "writes": [{"path": "src/orders.py", "content": "def total(lines):\n    return 0\n"}],
                    "result": valid_result(),
                }
            ]
        },
        stage_input,
        settings.workspace,
    )
    client = FakeInternalClient(stage_input)
    runner = Runner(settings, client)  # type: ignore[arg-type]
    runner.loopback_ports = loopback_ports(avoid=[port_of(settings.tools_url)])
    return await runner.execute(stage_input, client), client  # type: ignore[arg-type]


async def test_the_journal_says_how_many_tries_a_push_took(
    stage_input: StageInput, toy_repo: Path, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    PushCuts(monkeypatch, cuts=2)

    outcome, client = await _run(stage_input, runner_settings)

    assert outcome.exit_code is Exit.OK
    pushed = next(event["payload"] for event in client.events if event["type"] == "git.push")
    assert (pushed["ok"], pushed["attempts"], pushed["retryable"]) == (True, 3, False)
    assert [e["payload"]["phase"] for e in client.events if e["type"] == "git.retry"] == ["push", "push"]
    assert _remote_head(toy_repo), "the work branch is on the remote"
