"""S89-94 (ADR 0304 §1): what a run on its person's own subscription used is asked of the vendor's CLI, and
two lines of its journal say it: the tokens of each turn by model, and how full the plan is.

The fake ACP agent relays the CLI's own messages the way the pinned adapter does: only to a session that
asked for them (`_meta.claudeCode.emitRawSDKMessages`), and only the types it asked for. A gateway run asks
for nothing: its gateway counts its tokens."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from tranibor_contracts import StageInput
from tranibor_core.subscription_usage import MODEL_USAGE_EVENT, PLAN_USAGE_EVENT
from tranibor_runner.client import InternalClient
from tranibor_runner.runner import SAVED_SESSION, EventJournal
from tranibor_runner.subscription_meter import SDK_MESSAGE, SubscriptionMeter

from .conftest import valid_result
from .test_claude_subscription import TOKEN, TOKEN_VARIABLE, _claude_code, _execute, _subscription

pytestmark = pytest.mark.usefixtures("adapter_on_the_path")

RESETS = "2026-12-18T20:00:00+00:00"
#: What the pinned CLI sent on 2026-12-15 before the first answer, and the same a little later.
PLAN = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed",
        "rateLimitType": "seven_day",
        "unifiedWindows": {"seven_day": {"utilization": 0.45, "resetsAt": 1797624000}},
    },
    "session_id": "sess-fake-1",
}


def _result(plain: int, out: int, read: int = 0, **more: Any) -> dict[str, Any]:
    tally = {"inputTokens": plain, "outputTokens": out, "cacheReadInputTokens": read}
    return {"type": "result", "result": "done", "modelUsage": {"claude-sonnet-5-5": tally}, **more}


def _said(client: Any, type_: str) -> list[dict[str, Any]]:
    return [event["payload"] for event in client.events if event["type"] == type_]


def _turn(*messages: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"messages": ["done"], "result": valid_result(), "sdk_messages": list(messages), **more}


@pytest.fixture
def stage(stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StageInput:
    monkeypatch.setenv(TOKEN_VARIABLE, TOKEN)
    return _claude_code(stage_input, tmp_path / "prompts.json")


@pytest.mark.parametrize("place", ["platform", "outpost:op-1"])
async def test_a_subscription_run_journals_its_tokens_and_the_plan_s_windows_numbers_only(
    stage: StageInput, runner_settings: Any, place: str
) -> None:
    other = {"type": "assistant", "message": {"content": "never asked for"}}
    turn = _turn(PLAN, PLAN, other, _result(12, 34, 500))

    outcome, client = await _execute(stage, _subscription(runner_settings, place), {"turns": [turn]})

    assert outcome.exit_code.name == "OK", outcome.detail
    assert _said(client, MODEL_USAGE_EVENT) == [
        {
            "models": {
                "claude-sonnet-5-5": {
                    "tokens_in": 512,
                    "tokens_out": 34,
                    "tokens_cached": 500,
                    "tokens_cache_write": 0,
                }
            }
        }
    ]
    assert _said(client, PLAN_USAGE_EVENT) == [
        {"windows": {"seven_day": {"used": 0.45, "resets_at": RESETS}}}
    ], "said once for the same thing, and nothing else of the message"
    journal = json.dumps(client.events)
    assert "never asked for" not in journal and SDK_MESSAGE not in journal and TOKEN not in journal


async def test_a_gateway_run_s_session_asks_for_nothing(
    stage: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its gateway counts its tokens, and there is no plan: the same agent, with the same words to relay."""
    import tranibor_runner.runner as module

    asked: list[Any] = []
    real = module.AcpClient

    def spy(*args: Any, **kwargs: Any) -> Any:
        asked.append(kwargs.get("session_meta"))
        return real(*args, **kwargs)

    monkeypatch.setattr(module, "AcpClient", spy)
    outcome, client = await _execute(stage, runner_settings, {"turns": [_turn(PLAN, _result(12, 34))]})
    assert outcome.exit_code.name == "OK", outcome.detail
    assert asked == [None]
    assert _said(client, MODEL_USAGE_EVENT) == [] and _said(client, PLAN_USAGE_EVENT) == []


async def test_a_run_that_takes_up_its_conversation_counts_its_own_turns_only(
    stage: StageInput, runner_settings: Any
) -> None:
    saved = runner_settings.workspace / SAVED_SESSION
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps({"backend": "claude-code", "session_id": "sess-before"}), encoding="utf-8")
    own = {"input_tokens": 5, "output_tokens": 6}
    script = {"load_session": True, "turns": [_turn(_result(9000, 8000, usage=own))]}

    outcome, client = await _execute(stage, _subscription(runner_settings), script)

    assert outcome.exit_code.name == "OK", outcome.detail
    assert [e["type"] for e in client.events if e["type"].startswith("session/load")] == ["session/load"]
    [line] = _said(client, MODEL_USAGE_EVENT)
    [tally] = line["models"].values()
    assert (tally["tokens_in"], tally["tokens_out"]) == (5, 6), "not the turns before the question"


async def test_a_turn_the_limit_stopped_still_says_what_it_used_and_which_window_is_full(
    stage: StageInput, runner_settings: Any
) -> None:
    """The run ends on the limit, and its person is told until when: the window is in its journal."""
    full = {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": "rejected", "rateLimitType": "five_hour", "resetsAt": 1797624000},
    }
    turn = {"sdk_messages": [full, _result(7, 1, is_error=True)], "exit": 3}
    outcome, client = await _execute(stage, _subscription(runner_settings), {"turns": [turn]})
    assert outcome.exit_code.name != "OK"
    [windows] = _said(client, PLAN_USAGE_EVENT)
    assert windows == {"windows": {"five_hour": {"used": 1.0, "resets_at": RESETS}}}
    [line] = _said(client, MODEL_USAGE_EVENT)
    assert line["models"]["claude-sonnet-5-5"]["tokens_in"] == 7


async def test_how_full_the_plan_is_leaves_at_once(tmp_path: Path) -> None:
    """The person's next run is placed on it while this one goes on: it waits for no batch."""

    class _Client:
        def __init__(self) -> None:
            self.batches: list[list[dict[str, Any]]] = []

        async def post_events(self, events: list[dict[str, Any]]) -> int:
            self.batches.append(list(events))
            return len(events)

    client = _Client()
    journal = EventJournal(client=cast(InternalClient, client), path=tmp_path / "journal.jsonl")
    meter = SubscriptionMeter(journal.record)
    await meter(SDK_MESSAGE, {"message": _result(1, 1)})
    assert client.batches == []
    await meter(SDK_MESSAGE, {"message": PLAN})
    assert [event["type"] for event in client.batches[0]] == [MODEL_USAGE_EVENT, PLAN_USAGE_EVENT]


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("_claude/other", {"message": PLAN}),
        (SDK_MESSAGE, {}),
        (SDK_MESSAGE, {"message": "result"}),
        (SDK_MESSAGE, {"message": {"type": "result"}}),
        (SDK_MESSAGE, {"message": {"type": "rate_limit_event", "rate_limit_info": None}}),
    ],
)
async def test_what_the_meter_cannot_read_it_ignores(method: str, params: dict[str, Any]) -> None:
    async def record(type_: str, payload: dict[str, Any]) -> None:
        raise AssertionError(f"{type_} {payload}")

    await SubscriptionMeter(record)(method, params)


async def test_a_turn_s_model_round_trips_are_journaled_beside_its_tokens(
    stage: StageInput, runner_settings: Any
) -> None:
    """ADR 0326: a subscription run has no gateway to count its model calls, and recorded `requests: 0` on
    2026-12-17. The CLI counts each turn's round trips (`num_turns`): the line says them."""
    turn = _turn(_result(12, 34, 500, num_turns=5))
    outcome, client = await _execute(stage, _subscription(runner_settings), {"turns": [turn]})
    assert outcome.exit_code.name == "OK", outcome.detail
    [line] = _said(client, MODEL_USAGE_EVENT)
    assert line["requests"] == 5 and line["models"]["claude-sonnet-5-5"]["tokens_out"] == 34


async def test_a_turn_that_says_only_its_round_trips_is_journaled() -> None:
    said: list[tuple[str, dict[str, Any]]] = []

    async def record(type_: str, payload: dict[str, Any]) -> None:
        said.append((type_, payload))

    meter = SubscriptionMeter(record)
    await meter(SDK_MESSAGE, {"message": {"type": "result", "num_turns": 2}})
    await meter(SDK_MESSAGE, {"message": {"type": "result", "num_turns": "2"}})
    assert said == [(MODEL_USAGE_EVENT, {"models": {}, "requests": 2})]
