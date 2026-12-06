"""`serve-turn` (S89-38, ADR 0262 §11, ADR 0264 §10): one conversation turn, run by Claude Code on its
person's own subscription, taken from the platform and answered to it.

The platform is a `FakeTurnApi` behind the real `TurnClient`; the CLI is `fixtures/fake_turn_agent.py`, which
records what the runner gave it (its environment, the configuration directory's settings, the project memory,
its MCP servers) and plays a scenario. The MCP listener is real, on a loopback port.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from tranibor_contracts.enums import RunCredential, SubscriptionProvider
from tranibor_runner.config import RunnerSettings
from tranibor_runner.exits import Exit
from tranibor_runner.serve_turn import BUILTIN_TOOLS, TurnServer

from .conftest import free_port

pytestmark = pytest.mark.asyncio

CONVERSATION = "c0a8e3f1-6b2d-4e57-9a14-2f7d5c9b8e60"
API = "http://api.internal/api/v1/internal"
RUN_TOKEN = "turn-run-token-" + "b" * 20
#: The person's subscription token, as the daemon put it in the runner's environment. No shape on purpose.
TOKEN = "-".join(["canary", "subscription", "9f1c" * 8])
AGENT = Path(__file__).parent / "fixtures" / "fake_turn_agent.py"
INSTRUCTIONS = "You are the assistant of Acme. Answer briefly."


@dataclass
class FakeTurnApi:
    """`/internal/agent-sessions/{conversation}`: the turn, then what the runner posts."""

    turn: dict[str, Any]
    tools: dict[str, str] = field(default_factory=lambda: {"search_tickets": "3 tickets found."})
    lose_lease_on_delta: bool = False
    deltas: list[dict[str, Any]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    bodies: list[str] = field(default_factory=list)
    authorizations: set[str] = field(default_factory=set)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.authorizations.add(request.headers.get("authorization", ""))
        self.bodies.append(str(request.url) + request.content.decode())
        path = request.url.path.removeprefix(f"/api/v1/internal/agent-sessions/{CONVERSATION}")
        if path == "/turn":
            return httpx.Response(200, json=self.turn)
        if path == "/turn/deltas":
            if self.lose_lease_on_delta:
                return httpx.Response(409, json={"code": "lease_lost"})
            self.deltas.append(json.loads(request.content))
            return httpx.Response(200, json={"status": "recorded"})
        if path == "/turn/result":
            self.results.append(json.loads(request.content))
            return httpx.Response(200, json={"status": "recorded"})
        if path == "/tools":
            return httpx.Response(
                200, json={"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in self.tools]}
            )
        if path.startswith("/tools/"):
            name = path.removeprefix("/tools/")
            self.tool_calls.append((name, json.loads(request.content)["arguments"]))
            answer = {"text": self.tools[name], "status_code": 200, "remaining": None, "suspicions": []}
            return httpx.Response(200, json=answer)
        return httpx.Response(404)


@dataclass
class Ran:
    exit: Exit
    api: FakeTurnApi
    events: list[dict[str, Any]]
    state: Path

    def first(self, kind: str) -> dict[str, Any]:
        return next(event for event in self.events if event["kind"] == kind)

    def all(self, kind: str) -> list[dict[str, Any]]:
        return [event for event in self.events if event["kind"] == kind]


@pytest.fixture(autouse=True)
def the_runners_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The daemon's environment: the person's token, and what must never reach the CLI."""
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", TOKEN)
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        monkeypatch.setenv(name, "gateway-" + name.lower())
    monkeypatch.setenv("NODE_OPTIONS", "--require /nonexistent/steer.js")


def _settings(tmp: Path, number: int) -> RunnerSettings:
    """What the daemon's environment makes of the runner's settings for a turn it claimed."""
    return RunnerSettings(
        run_id=f"turn-{CONVERSATION}-{number}", api_url=API, run_token=RUN_TOKEN
    ).model_copy(
        update={
            "run_place": "outpost:op-1",
            "run_credential": RunCredential.SUBSCRIPTION,
            "run_provider": SubscriptionProvider.ANTHROPIC,
            "turn_state_dir": tmp / "state",
        }
    )


async def run_turn(
    tmp: Path,
    *,
    number: int = 1,
    history: list[dict[str, str]] | None = None,
    message: str = "How many tickets are open?",
    instructions: str = INSTRUCTIONS,
    script: list[dict[str, Any]] | None = None,
    model: str | None = "claude-sonnet-4-5-20250929",
    api: FakeTurnApi | None = None,
    stop_early: bool = False,
    env: dict[str, str] | None = None,
    max_turns: int = 25,
) -> Ran:
    dump = tmp / f"dump-{number}-{len(list(tmp.glob('dump-*')))}.jsonl"
    turn = {
        "conversation_id": CONVERSATION,
        "turn": number,
        "instructions": instructions,
        "history": history or [],
        "message": message,
        "model": model,
        "max_turns": max_turns,
        "max_minutes": 2,
    }
    api = api or FakeTurnApi(turn)
    settings = _settings(tmp, number)
    server = TurnServer(settings)
    server.api_transport = api.transport()
    server.mcp_port = free_port()
    exported = {"FAKE_TURN_DUMP": str(dump), "FAKE_TURN_SCRIPT": json.dumps(script or [{"say": ["Four."]}])}
    server.command = ["/usr/bin/env", *(f"{k}={v}" for k, v in {**exported, **(env or {})}.items())]
    server.command += [sys.executable, str(AGENT)]
    if stop_early:
        server.stop()
    code = await server.serve()
    events = [json.loads(line) for line in dump.read_text().splitlines()] if dump.exists() else []
    return Ran(code, api, events, tmp / "state" / CONVERSATION)


def said(api: FakeTurnApi) -> str:
    return "".join(delta["text"] for delta in api.deltas)


# ───────────────────────── the CLI's walls ─────────────────────────


async def test_the_cli_runs_in_a_runner_owned_configuration_with_only_the_mcp_loopback(
    tmp_path: Path,
) -> None:
    ran = await run_turn(tmp_path)

    assert ran.exit is Exit.OK
    start = ran.first("start")
    config = Path(start["env"]["CLAUDE_CONFIG_DIR"])
    assert config == ran.state / "config", "the configuration directory is the runner's, per conversation"
    assert start["env"]["HOME"] == str(ran.state / "home"), "never the person's home"
    assert start["cwd"] == str(ran.state / "workspace")
    # The instructions are the project memory: the CLAUDE.md of the CLI's working directory.
    assert start["memory"] == INSTRUCTIONS
    # The one MCP server is the runner's loopback, and it is the only one.
    servers = ran.first("session/new")["params"]["mcpServers"]
    assert [s["name"] for s in servers] == ["tranibor"]
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+/mcp/tranibor", servers[0]["url"])
    assert ran.first("initialize")["params"]["clientCapabilities"] == {
        "fs": {"readTextFile": False, "writeTextFile": False},
        "terminal": False,
    }, "the runner serves the CLI no file and no terminal"


async def test_every_builtin_tool_is_denied_twice(tmp_path: Path) -> None:
    script = [
        {
            "permissions": [
                "Bash",
                "Write",
                "Read",
                "WebFetch",
                "mcp__other__search",
                "mcp__tranibor__search_tickets",
            ],
            "say": ["ok"],
        }
    ]
    ran = await run_turn(tmp_path, script=script)

    # First wall: the CLI's own settings.
    denied = json.loads(ran.first("start")["settings"])["permissions"]["deny"]
    assert set(BUILTIN_TOOLS) <= set(denied)
    assert {"Bash", "Read", "Edit", "Write", "WebFetch", "WebSearch", "Glob", "Grep", "Task"} <= set(denied)
    # Second wall: the permission handler, whatever the settings say.
    answers = {event["tool"]: event["option"] for event in ran.all("permission")}
    assert answers == {
        "Bash": "reject",
        "Write": "reject",
        "Read": "reject",
        "WebFetch": "reject",
        "mcp__other__search": "reject",
        "mcp__tranibor__search_tickets": "allow",
    }


async def test_the_cli_gets_the_token_by_name_and_no_gateway_variable(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path)

    env = ran.first("start")["env"]
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        assert name not in env, f"{name} would outrank the subscription"
    assert "NODE_OPTIONS" not in env, "nothing of the runner's environment beyond the allowlist"
    assert "TRANIBOR_RUN_TOKEN" not in env and RUN_TOKEN not in json.dumps(env)
    assert env["ANTHROPIC_MODEL"] == "claude-sonnet-4-5-20250929", "the provider's own id, pinned"


async def test_the_platforms_tools_are_served_on_the_loopback_with_the_turn_token(tmp_path: Path) -> None:
    script = [
        {
            "mcp": [
                {"list": True},
                {"name": "search_tickets", "arguments": {"q": "open", "note": "key " + TOKEN}},
            ],
            "say": ["Four."],
        }
    ]
    ran = await run_turn(tmp_path, script=script)

    listed, called = ran.all("mcp")
    assert [t["name"] for t in listed["answer"]["result"]["tools"]] == ["search_tickets"]
    assert called["answer"]["result"]["content"][0]["text"].startswith("3 tickets found.")
    assert ran.api.tool_calls[0][0] == "search_tickets"
    assert TOKEN not in json.dumps(ran.api.tool_calls), "the argument left the runner scrubbed"
    assert ran.api.authorizations == {f"Bearer {RUN_TOKEN}"}, "the turn's own token, nothing else"


# ───────────────────────── session/load, or a recap ─────────────────────────


async def test_a_turn_reopens_the_cli_s_session_when_the_platforms_history_is_what_it_left(
    tmp_path: Path,
) -> None:
    first = await run_turn(tmp_path, script=[{"say": ["Four."]}])
    assert first.first("session/new") and first.api.results[0]["status"] == "done"

    history = [
        {"role": "user", "content": "How many tickets are open?"},
        {"role": "assistant", "content": "Four."},
    ]
    second = await run_turn(
        tmp_path, number=2, history=history, message="And closed?", script=[{"say": ["Nine."]}]
    )

    assert not second.all("session/new"), "the same session, loaded"
    (kept,) = (tmp_path / "fake-sessions").iterdir()
    assert second.first("session/load")["params"]["sessionId"] == kept.name == first_session(first, tmp_path)
    assert second.first("prompt")["text"] == "And closed?", "no recap: the CLI remembers"
    assert said(second.api) == "Nine.", "the replay of the loaded history is not the turn's to say"
    assert second.api.results[0]["text"] == "Nine."


def first_session(ran: Ran, tmp: Path) -> str:
    """The id of the session the first turn opened: the one the runner remembered."""
    return str(json.loads((ran.state / "memory.json").read_text())["acp_session_id"])


@pytest.mark.parametrize(
    "what",
    ["history", "instructions", "skipped-turn"],
)
async def test_a_turn_the_runner_cannot_vouch_for_opens_a_new_session_with_a_recap(
    tmp_path: Path, what: str
) -> None:
    await run_turn(tmp_path, script=[{"say": ["Four."]}])
    history = [
        {"role": "user", "content": "How many tickets are open?"},
        {"role": "assistant", "content": "Four."},
    ]
    number, instructions = 2, INSTRUCTIONS
    if what == "history":
        history[1]["content"] = "Five."  # the platform's history is not what the runner left
    elif what == "instructions":
        instructions = INSTRUCTIONS + " Be formal."
    else:
        number = 3  # a turn the runner never saw lies between
    second = await run_turn(
        tmp_path, number=number, history=history, instructions=instructions, message="And closed?"
    )

    assert not second.all("session/load")
    assert second.first("session/new")
    prompt = second.first("prompt")["text"]
    assert "How many tickets are open?" in prompt and history[1]["content"] in prompt
    assert prompt.endswith("And closed?")


async def test_a_session_the_cli_lost_is_replaced_and_the_history_recapped(tmp_path: Path) -> None:
    await run_turn(tmp_path, script=[{"say": ["Four."]}])
    for lost in (tmp_path / "fake-sessions").iterdir():
        lost.unlink()
    history = [
        {"role": "user", "content": "How many tickets are open?"},
        {"role": "assistant", "content": "Four."},
    ]
    second = await run_turn(tmp_path, number=2, history=history, message="And closed?")

    assert second.all("session/load") and second.all("session/new")
    assert "Four." in second.first("prompt")["text"]
    assert second.exit is Exit.OK


async def test_between_turns_the_runner_keeps_no_credential_and_no_text(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path)

    memory = json.loads((ran.state / "memory.json").read_text())
    assert set(memory) == {"acp_session_id", "turn", "instructions_digest", "history_digest"}
    for path in ran.state.rglob("*"):
        if path.is_file():
            body = path.read_text(errors="ignore")
            assert TOKEN not in body and RUN_TOKEN not in body, path
    assert (ran.state / "memory.json").stat().st_mode & 0o077 == 0


# ───────────────────────── deltas and the answer ─────────────────────────


async def test_deltas_are_batched_numbered_and_never_hold_half_a_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Flush every few chunks: the token's pieces would go out in different deltas if nothing held them.
    monkeypatch.setattr("tranibor_runner.serve_turn.FLUSH_CHARS", 16)
    pieces = [f"word{i} " for i in range(40)]
    # The token is split over three chunks, in the middle of the text.
    cut = [TOKEN[:20], TOKEN[20:45], TOKEN[45:]]
    script = [{"say": [*pieces[:20], "key: ", *cut, " end ", *pieces[20:]]}]
    ran = await run_turn(tmp_path, script=script)

    api = ran.api
    assert [d["n"] for d in api.deltas] == list(range(1, len(api.deltas) + 1))
    assert len(api.deltas) < len(pieces), "batched, not one post per chunk"
    assert TOKEN not in said(api)
    assert not any(TOKEN[:20] in d["text"] for d in api.deltas), "not even its beginning"
    assert "[SUBSCRIPTION CREDENTIAL REMOVED]" in said(api)
    assert said(api) == api.results[0]["text"], "the deltas end to end are the answer"
    assert all(TOKEN not in body for body in api.bodies), "no URL or body that left holds the token"


async def test_the_answer_is_posted_once_with_the_counts(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path, script=[{"say": ["Four ", "tickets."]}])

    (result,) = ran.api.results
    assert result["status"] == "done" and result["text"] == "Four tickets." and result["turn"] == 1
    assert result["reason"] is None


# ───────────────────────── how a turn fails ─────────────────────────


async def test_a_signed_out_cli_ends_the_turn_unauthorized_and_says_how_to_sign_in(tmp_path: Path) -> None:
    script = [
        {
            "say": ["Not logged in · Please run /login"],
            "error": {"code": -32000, "message": "Authentication required"},
        }
    ]
    ran = await run_turn(tmp_path, script=script)

    (result,) = ran.api.results
    assert result["status"] == "failed" and result["reason"] == "subscription_unauthorized"
    assert "tranibor-outpost personal login claude" in result["summary"]
    assert ran.exit is Exit.SUBSCRIPTION_SIGNED_OUT
    assert not (ran.state / "memory.json").exists(), "a failed turn leaves nothing to resume"


async def test_a_signed_out_cli_before_the_session_is_the_same_failure(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path, env={"FAKE_TURN_SIGNED_OUT": "1"})

    assert ran.api.results[0]["reason"] == "subscription_unauthorized"
    assert ran.exit is Exit.SUBSCRIPTION_SIGNED_OUT


async def test_a_plan_at_its_limit_ends_the_turn_limited_in_the_cli_s_words(tmp_path: Path) -> None:
    limit = "You've hit your session limit · resets 3pm (Europe/Paris)"
    script = [{"error": {"code": -32603, "message": limit}}]
    ran = await run_turn(tmp_path, script=script)

    (result,) = ran.api.results
    assert result["reason"] == "subscription_limited" and "resets 3pm" in result["summary"]
    assert ran.exit is Exit.SUBSCRIPTION_LIMIT


async def test_a_turn_past_its_tool_calls_is_stopped_by_the_runner(tmp_path: Path) -> None:
    script = [{"permissions": ["mcp__tranibor__a", "mcp__tranibor__b", "mcp__tranibor__c"], "say": ["x"]}]
    ran = await run_turn(tmp_path, script=script, max_turns=2)

    (result,) = ran.api.results
    assert result["status"] == "failed" and result["reason"] == "max_turns"


async def test_a_lost_lease_stops_the_turn_and_posts_no_answer(tmp_path: Path) -> None:
    api = FakeTurnApi(
        {
            "conversation_id": CONVERSATION,
            "turn": 1,
            "message": "hi",
            "instructions": "",
            "history": [],
            "model": None,
        },
        lose_lease_on_delta=True,
    )
    ran = await run_turn(tmp_path, api=api, script=[{"say": ["a" * 5000]}])

    assert ran.api.results == [], "a turn that no longer speaks for the conversation answers nothing"
    assert ran.exit is Exit.OK
    assert not (ran.state / "memory.json").exists()


async def test_a_cancel_ends_the_turn_cancelled(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path, stop_early=True, script=[{"say": ["late"], "end": "cancelled"}])

    (result,) = ran.api.results
    assert result["status"] == "cancelled"


async def test_a_turn_off_a_personal_outpost_starts_nothing(tmp_path: Path) -> None:
    settings = _settings(tmp_path, 1).model_copy(update={"run_place": ""})
    server = TurnServer(settings)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"called the platform: {request.url}")

    server.api_transport = httpx.MockTransport(refuse)
    assert await server.serve() is Exit.SUBSCRIPTION_OFF_RUNNER
    assert not (tmp_path / "state").exists()


async def test_a_turn_id_that_names_another_conversation_is_refused(tmp_path: Path) -> None:
    api = FakeTurnApi({"conversation_id": "someone-else", "turn": 1, "message": "hi"})
    ran = await run_turn(tmp_path, api=api)

    assert ran.exit is Exit.INPUT_NOT_FOUND and ran.events == []
