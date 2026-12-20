"""A stage longer than its git token's hour asks for a new one before it delivers (2026-12-20).

An implement stage ran 2 h 19: the installation token minted at its start had expired, its push answered
`Invalid username or token`, and the work stayed in a pod that disappears. The runner now asks again
when the token in hand is older than `GIT_TOKEN_RENEWAL_S`, and keeps the old one if asking fails."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_runner import runner as runner_module
from tranibor_runner import workspace as workspace_module
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner

from .conftest import FakeInternalClient, agent_script, valid_result

TURNS = {"turns": [{"writes": [{"path": "src/orders.py", "content": "x = 1\n"}], "result": valid_result()}]}


class _Minting(FakeInternalClient):
    """Mints `tok-1`, `tok-2`… one per call, or fails from the call `fail_from` on."""

    fail_from: int | None = None

    async def fetch_git_token(self) -> str | None:
        self.git_token_calls += 1
        if self.fail_from is not None and self.git_token_calls >= self.fail_from:
            raise RuntimeError("api unavailable")
        return f"tok-{self.git_token_calls}"


@pytest.fixture
def pushed_with(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    tokens: list[str | None] = []
    real = workspace_module.Workspace.push

    async def recording(self: Any, branch: str, token: str | None = None) -> Any:
        tokens.append(token)
        return await real(self, branch, token=None)

    monkeypatch.setattr(workspace_module.Workspace, "push", recording)
    return tokens


async def _run(stage_input: StageInput, settings: Any, client: _Minting) -> tuple[Any, _Minting]:
    agent_script(TURNS, stage_input, settings.workspace)
    outcome = await Runner(settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    return outcome, client


def _token_events(client: FakeInternalClient) -> list[dict[str, Any]]:
    return [e["payload"] for e in client.events if e["type"] == "git.token"]


async def test_a_stage_past_the_renewal_age_pushes_with_a_new_token(
    stage_input: StageInput,
    runner_settings: Any,
    pushed_with: list[str | None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_module, "GIT_TOKEN_RENEWAL_S", 0)
    outcome, client = await _run(stage_input, runner_settings, _Minting(stage_input))
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert client.git_token_calls == 2
    assert pushed_with == ["tok-2"], "the push carries the token minted before delivery, not the clone's"
    assert _token_events(client) == [{"ok": True, "renewal": True}]
    assert "tok-" not in str(client.events)


async def test_a_short_stage_keeps_the_token_it_cloned_with(
    stage_input: StageInput, runner_settings: Any, pushed_with: list[str | None]
) -> None:
    outcome, client = await _run(stage_input, runner_settings, _Minting(stage_input))
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert client.git_token_calls == 1
    assert pushed_with == ["tok-1"]
    assert _token_events(client) == []


async def test_a_failed_renewal_keeps_the_token_in_hand_and_says_so(
    stage_input: StageInput,
    runner_settings: Any,
    pushed_with: list[str | None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_module, "GIT_TOKEN_RENEWAL_S", 0)
    client = _Minting(stage_input)
    client.fail_from = 2
    outcome, client = await _run(stage_input, runner_settings, client)
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert pushed_with == ["tok-1"]
    events = _token_events(client)
    assert len(events) == 1 and events[0]["ok"] is False and events[0]["renewal"] is True
    assert "api unavailable" in events[0]["error"]


async def test_the_scope_check_fetches_the_base_with_a_new_token(
    stage_input: StageInput,
    runner_settings: Any,
    pushed_with: list[str | None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The scope check runs after the agent, past the hour on a long stage: its fetch asks again too.

    LEARNING-173 (2026-12-20): the fetch was refused with the clone's token, and the check measured from the
    base the run started from."""
    fetched_with: list[str | None] = []
    real = workspace_module.Workspace.fetch_base

    async def recording(self: Any, token: str | None = None, tokens: Any = None) -> Any:
        fetched_with.append(token)
        return await real(self, None, tokens)

    monkeypatch.setattr(workspace_module.Workspace, "fetch_base", recording)
    monkeypatch.setattr(runner_module, "GIT_TOKEN_RENEWAL_S", 0)
    beyond = {"path": "docs/notes.md", "content": "out of scope\n"}
    turns = {"turns": [{"writes": [TURNS["turns"][0]["writes"][0], beyond], "result": valid_result()}]}
    agent_script(turns, stage_input, runner_settings.workspace)
    client = _Minting(stage_input)
    await Runner(runner_settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    assert fetched_with, "a write beyond the scope makes the check fetch the base"
    assert fetched_with[0] not in (None, "tok-1"), fetched_with
    assert _token_events(client)[0] == {"ok": True, "renewal": True}


def test_the_renewal_age_leaves_room_before_the_hour() -> None:
    """The fetch of the base and the push run after the renewal: they must start well inside the hour."""
    assert 30 * 60 <= runner_module.GIT_TOKEN_RENEWAL_S <= 50 * 60
