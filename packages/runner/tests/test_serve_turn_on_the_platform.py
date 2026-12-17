"""`serve-turn` in a pod of the platform, on the AI account its person lent (S89-97, ADR 0307).

What differs from a turn on their own machine (`test_serve_turn`), with the same fake platform and the same
fake CLI. The pinned CLI was tried by hand against a server playing the vendor (the pull request says how)."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_runner import cli, serve_turn
from tranibor_runner.config import RunnerSettings
from tranibor_runner.exits import Exit
from tranibor_runner.serve_turn import TurnServer

from .test_serve_turn import (
    API,
    CONVERSATION,
    RUN_TOKEN,
    TOKEN,
    FakeTurnApi,
    Ran,
    contract_turn,
    run_turn,
    the_runners_environment,  # noqa: F401  (a fixture)
)

RESETS = 1797624000
RESULT = {
    "type": "result",
    "modelUsage": {
        "claude-sonnet-5-5": {
            "inputTokens": 10,
            "outputTokens": 7,
            "cacheReadInputTokens": 100,
            "cacheCreationInputTokens": 20,
        },
        "claude-haiku-5-5": {"inputTokens": 1, "outputTokens": 1},
    },
}
PLAN = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed",
        "unifiedWindows": {"five_hour": {"utilization": 0.12, "resetsAt": RESETS}},
    },
}


@pytest.fixture(autouse=True)
def _no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.delenv(name, raising=False)


def _in_a_pod(server: TurnServer) -> None:
    server.settings.run_place = "platform"


def _turn(number: int = 1, **more: Any) -> dict[str, Any]:
    limits = {"max_tool_calls": more.pop("max_tool_calls", 25)}
    turn = contract_turn(number, history=more.pop("history", None), **limits)
    return {**turn, "model": "claude-sonnet-5-5", "effort": "high", "tools_on_demand": True, **more}


async def _serve(tmp: Path, turn: dict[str, Any] | None = None, **more: Any) -> Ran:
    turn = turn or _turn()
    api = more.pop("api", None) or FakeTurnApi(turn)
    return await run_turn(tmp, number=turn["number"], api=api, hook=_in_a_pod, **more)


async def test_the_cli_takes_the_turn_s_model_and_effort_and_loads_its_tools_on_demand(
    tmp_path: Path,
) -> None:
    ran = await _serve(tmp_path)

    assert ran.exit is Exit.OK and ran.api.results[0]["status"] == "answered"
    start = ran.first("start")
    assert json.loads(start["settings"])["model"] == "claude-sonnet-5-5"
    assert start["env"]["CLAUDE_CODE_EFFORT_LEVEL"] == "high"
    assert start["env"]["ENABLE_TOOL_SEARCH"] == "true", "a name each, and the rest when it is used"
    asked = ran.first("session/new")["params"]["_meta"]["claudeCode"]
    assert asked["options"] == {"tools": ["ToolSearch"]}, "none of its own tools"
    assert {m["type"] for m in asked["emitRawSDKMessages"]} == {"result", "rate_limit_event"}
    assert start["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    assert not {n for n in start["env"] if n.startswith("ANTHROPIC_")} and RUN_TOKEN not in json.dumps(start)


async def test_nothing_of_a_turn_is_left_in_the_pod_and_the_next_is_told_the_history(tmp_path: Path) -> None:
    first = await _serve(tmp_path)
    start = first.first("start")
    assert start["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    for place in (start["env"]["CLAUDE_CONFIG_DIR"], start["env"]["HOME"], start["cwd"]):
        assert not Path(place).exists(), place
    assert not first.state.exists(), "nor where a person's machine keeps its conversations"

    said = [
        {"role": "user", "text": "How many tickets are open?"},
        {"role": "assistant", "text": "Four."},
    ]
    second = await _serve(tmp_path, _turn(2, history=said))
    assert second.all("session/load") == [], "no session to reopen"
    assert second.api.results[0]["continuity"] == "recap"
    assert "You: Four." in second.first("prompt")["text"]


async def test_the_result_says_the_tokens_the_calls_and_the_plan(tmp_path: Path) -> None:
    turn = _turn()
    script = {
        "mcp": [{"name": "search_tickets", "arguments": {"q": "open"}}] * 2,
        "tools": 5,  # the CLI's updates say a call several times, its own ToolSearch among them
        "sdk_messages": [PLAN, RESULT],
        "say": ["Four."],
    }
    ran = await _serve(tmp_path, turn, script=[script])
    (result,) = ran.api.results
    assert result["used"] == {
        "tokens_in": 131,
        "tokens_out": 8,
        "tokens_cached": 100,
        "tokens_cache_write": 20,
    }
    assert result["windows"] == {"five_hour": {"used": 0.12, "resets_at": "2026-12-18T20:00:00+00:00"}}
    assert result["tool_calls"] == 2, "the platform's own"


async def test_a_turn_on_a_person_s_machine_says_neither(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path, script=[{"sdk_messages": [PLAN, RESULT], "say": ["Four."]}])
    assert not {"used", "windows"} & set(ran.api.results[0])
    start = ran.first("start")
    assert not {"ENABLE_TOOL_SEARCH", "CLAUDE_CODE_DISABLE_AUTO_MEMORY"} & set(start["env"])
    assert "model" not in json.loads(start["settings"])


@pytest.mark.parametrize(
    ("calls", "cap", "status"), [(4, 2, "answered"), (5, 2, "max_turns"), (9, 0, "answered")]
)
async def test_a_tool_s_loading_is_no_call_of_the_platform_s_and_no_ceiling_is_none(
    tmp_path: Path, calls: int, cap: int, status: str
) -> None:
    turn = _turn(max_tool_calls=cap)
    ran = await _serve(tmp_path, turn, script=[{"tools": calls, "say": ["Done."]}])
    assert ran.api.results[0]["status"] == status, ran.api.results[0]


@pytest.mark.parametrize(
    ("plan", "status"),
    [
        ({"say": ["You've hit your session limit · resets 7:41pm (UTC)"]}, "subscription_limited"),
        (
            {
                "say": ["Failed to authenticate. API Error: 401 OAuth authentication is invalid"],
                "error": {"code": -32000, "message": "Authentication required"},
            },
            "subscription_unauthorized",
        ),
    ],
    ids=["at-its-limit", "signed-out"],
)
async def test_what_the_cli_says_of_the_account_is_no_word_of_the_answer(
    tmp_path: Path, plan: dict[str, Any], status: str
) -> None:
    """The pinned CLI says both as if it answered (seen on 2026-12-16): shown, they would keep the gateway
    from taking the message up."""
    ran = await _serve(tmp_path, script=[plan])
    assert ran.api.results[0]["status"] == status and ran.api.deltas == []
    assert "on your runner" not in ran.api.results[0]["error"], "their person has none"


@dataclass
class _Slow:
    """A platform that answers a call in a while, and says how many it had at once."""

    running: int = 0
    most: int = 0
    order: list[str] = field(default_factory=list)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        self.running += 1
        self.most = max(self.most, self.running)
        await asyncio.sleep(0.02)
        self.order.append(str(arguments["n"]))
        self.running -= 1
        return {"text": "ok", "status_code": 200, "remaining": None, "suspicions": []}


async def test_the_turn_s_calls_reach_the_platform_one_at_a_time() -> None:
    platform = _Slow()
    tools = serve_turn.TurnToolsMcp(platform)  # type: ignore[arg-type]
    await asyncio.gather(*(tools._call("t", {"n": n}) for n in range(4)))
    assert platform.most == 1 and platform.order == ["0", "1", "2", "3"] and tools.calls == 4


async def test_the_cli_goes_out_by_the_runner_s_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://egress.internal:3128")
    monkeypatch.setenv("TRANIBOR_EGRESS_AUTH", "run")
    ran = await _serve(tmp_path)
    given = ran.first("start")["env"]["HTTPS_PROXY"]
    assert given.startswith("http://127.0.0.1:") and "@" not in given
    assert "egress.internal" not in json.dumps(ran.first("start")["env"])


async def test_another_provider_s_token_serves_no_turn(tmp_path: Path) -> None:
    api = FakeTurnApi(_turn())

    def google(server: TurnServer) -> None:
        _in_a_pod(server)
        server.settings.run_provider = SubscriptionProvider.GOOGLE

    ran = await run_turn(tmp_path, api=api, hook=google)
    assert ran.exit is Exit.SUBSCRIPTION_OFF_RUNNER and api.bodies == [] and ran.events == []


async def test_a_warm_runner_given_a_turn_serves_it_and_runs_no_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sandbox pool's assignment names no command: the run id says what it is."""
    served: list[str] = []
    run_id = f"turn-{CONVERSATION}-1"

    class Server:
        key_line = "key"

        def __init__(self, port: int) -> None: ...
        async def start(self) -> None: ...
        async def close(self) -> None: ...
        async def wait(self) -> Any:
            return SimpleNamespace(env={}, run_id=run_id, api_url=API, run_token=RUN_TOKEN)

    async def serve(settings: RunnerSettings) -> Exit:
        served.append(settings.run_id)
        return Exit.OK

    class Stage:
        def __init__(self, *_: Any) -> None:
            raise AssertionError("no stage runs")

    monkeypatch.setattr(cli, "AssignmentServer", Server)
    monkeypatch.setattr(serve_turn, "serve_turn", serve)
    monkeypatch.setattr(cli, "Runner", Stage)
    monkeypatch.setattr(os, "environ", dict(os.environ))
    outcome, _ = await cli._serve_then_run(0, None)
    assert served == [run_id] and outcome.exit_code is Exit.OK
