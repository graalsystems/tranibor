"""A run that outlives its git token asks for another before it fetches the base and pushes.

LEARNING-173 (2026-12-20): an implementation of more than an hour ended with "push refused: remote: Invalid
username or token": the runner asked for the GitHub App's one-hour token at the clone, and still pushed
with it. The same dead token fetched the base before the scope check, which then measured from a stale
base."""

from __future__ import annotations

import json
from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_runner import runner as runner_module
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner
from tranibor_runner.workspace import CommandResult, Workspace

from .conftest import FakeInternalClient, agent_script, valid_result


class MintingClient(FakeInternalClient):
    """The API's answer: a new token at each ask, as the App mints one."""

    async def fetch_git_token(self) -> str | None:
        self.git_token_calls += 1
        return f"ghs_token_{self.git_token_calls}"


def _script(stage_input: StageInput, workspace: str) -> None:
    agent_script(
        {
            "turns": [
                {
                    "messages": ["ok"],
                    "writes": [{"path": "src/orders.py", "content": "x = 1\n"}],
                    "result": valid_result(),
                }
            ]
        },
        stage_input,
        workspace,
    )


@pytest.fixture
def pushed_with(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """The token each push of the run was given."""
    tokens: list[str | None] = []
    original = Workspace.push

    async def push(self: Workspace, branch: str, token: str | None = None) -> CommandResult:
        tokens.append(token)
        return await original(self, branch, token=None)

    monkeypatch.setattr(Workspace, "push", push)
    return tokens


async def test_a_run_older_than_its_token_pushes_with_a_new_one(
    stage_input: StageInput,
    runner_settings: Any,
    pushed_with: list[str | None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Past the renewal age, the push carries a token asked for after the clone's, and the journal says so."""
    monkeypatch.setattr(runner_module, "GIT_TOKEN_RENEW_AFTER_S", 0)
    _script(stage_input, runner_settings.workspace)
    client = MintingClient(stage_input)
    outcome = await Runner(runner_settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert client.git_token_calls > 1
    assert pushed_with and pushed_with[-1] not in (None, "ghs_token_1")
    renewed = [event["payload"] for event in client.events if event["type"] == "git.token_renewed"]
    assert renewed and all(payload == {"ok": True} for payload in renewed)
    assert "ghs_token_" not in json.dumps(client.events)


async def test_a_young_token_is_not_asked_for_again(
    stage_input: StageInput, runner_settings: Any, pushed_with: list[str | None]
) -> None:
    """A run shorter than the renewal age asks once, as before."""
    _script(stage_input, runner_settings.workspace)
    client = MintingClient(stage_input)
    outcome = await Runner(runner_settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert client.git_token_calls == 1
    assert pushed_with == ["ghs_token_1"]
    assert not [event for event in client.events if event["type"] == "git.token_renewed"]


async def test_a_failed_renewal_keeps_the_token_the_run_holds(
    stage_input: StageInput,
    runner_settings: Any,
    pushed_with: list[str | None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The API unreachable at renewal: the run keeps its token (GitLab's lasts a day) and says so."""
    monkeypatch.setattr(runner_module, "GIT_TOKEN_RENEW_AFTER_S", 0)
    _script(stage_input, runner_settings.workspace)

    class FailingOnRenewal(MintingClient):
        async def fetch_git_token(self) -> str | None:
            if self.git_token_calls:
                self.git_token_calls += 1
                raise RuntimeError("API unreachable")
            return await super().fetch_git_token()

    client = FailingOnRenewal(stage_input)
    outcome = await Runner(runner_settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert pushed_with == ["ghs_token_1"]
    renewed = [event["payload"] for event in client.events if event["type"] == "git.token_renewed"]
    assert renewed and all(payload == {"ok": False} for payload in renewed)
