"""`serve-turn` (S89-38, ADR 0262 §11, ADR 0264 §10): one conversation turn, run by Claude Code on its
person's own subscription, taken from the platform and answered to it.

The platform is a `FakeTurnApi` behind the real `TurnClient`; the CLI is `fixtures/fake_turn_agent.py`, which
records what the runner gave it (its environment, the configuration directory's settings, the project memory,
its MCP servers) and plays a scenario. The MCP listener is real, on a loopback port.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import stat
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from tranibor_contracts.enums import RunCredential, SubscriptionProvider
from tranibor_runner.config import RunnerSettings
from tranibor_runner.exits import Exit
from tranibor_runner.serve_turn import BUILTIN_TOOLS, TurnServer

pytestmark = pytest.mark.asyncio

CONVERSATION = "c0a8e3f1-6b2d-4e57-9a14-2f7d5c9b8e60"
API = "http://api.internal/api/v1/internal"
RUN_TOKEN = "turn-run-token-" + "b" * 20
#: The person's subscription token, as the daemon put it in the runner's environment. No shape on purpose.
TOKEN = "-".join(["canary", "subscription", "9f1c" * 8])
AGENT = Path(__file__).parent / "fixtures" / "fake_turn_agent.py"
INSTRUCTIONS = "You are the assistant of Acme. Answer briefly."


OPENAPI = contracts.load_openapi()
SCHEMAS: dict[str, Any] = OPENAPI["components"]["schemas"]
TURNS = f"/api/v1/internal/agent-sessions/{CONVERSATION}/turns"


def conforms(schema: str, document: Any) -> list[str]:
    """What is wrong with `document` as the contract's `schema` (empty when it conforms)."""
    validator = Draft202012Validator({"components": OPENAPI["components"], **SCHEMAS[schema]})
    return [f"{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in validator.iter_errors(document)]


def contract_turn(
    number: int = 1,
    *,
    history: list[dict[str, str]] | None = None,
    message: str = "How many tickets are open?",
    instructions: str = INSTRUCTIONS,
    max_tool_calls: int = 25,
    max_minutes: int = 2,
) -> dict[str, Any]:
    """`AgentSessionTurn` as the platform serves it to the runner that claimed turn `number`."""
    said = history or []
    return {
        "turn_id": f"turn-{CONVERSATION}-{number}",
        "input": message,
        "protocol": "responses",
        "number": number,
        "instructions": instructions,
        "instructions_sha256": hashlib.sha256(instructions.encode()).hexdigest(),
        "history": said,
        "answered_turns": sum(1 for m in said if m["role"] == "assistant"),
        "limits": {"max_tool_calls": max_tool_calls, "max_minutes": max_minutes, "builtin_web_tools": False},
    }


@dataclass
class FakeTurnApi:
    """`/internal/agent-sessions/{conversation}` as the contract (openapi `nextAgentSessionTurn`,
    `postAgentSessionTurnDeltas`, `postAgentSessionTurnResult`) says it: it serves only those routes for the
    turn, validates every request body against the operation's schema and answers with a body that validates
    too. A route or a field the contract does not have is a violation (a 422 to the runner, a failure of the
    test)."""

    turn: dict[str, Any]
    tools: dict[str, str] = field(default_factory=lambda: {"search_tickets": "3 tickets found."})
    lose_lease_on_delta: bool = False
    #: Answers the first batch 409 `delta_out_of_order`, as a journal with a hole would.
    hole_in_the_deltas: bool = False
    #: The chunks as the journal holds them, in order, by number.
    deltas: list[dict[str, Any]] = field(default_factory=list)
    #: `time.monotonic()` of each batch, as the platform received it.
    delta_times: list[float] = field(default_factory=list)
    batches: list[dict[str, Any]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    bodies: list[str] = field(default_factory=list)
    authorizations: set[str] = field(default_factory=set)
    violations: list[str] = field(default_factory=list)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def _violation(self, why: str) -> httpx.Response:
        self.violations.append(why)
        return httpx.Response(422, json={"code": "contract_violation", "detail": why})

    def _answer(self, schema: str, document: dict[str, Any]) -> httpx.Response:
        wrong = conforms(schema, document)
        assert not wrong, f"the fake answers off the contract: {wrong}"
        return httpx.Response(200, json=document)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.authorizations.add(request.headers.get("authorization", ""))
        self.bodies.append(str(request.url) + request.content.decode())
        route = f"{request.method} {request.url.path}"
        path = request.url.path.removeprefix(f"/api/v1/internal/agent-sessions/{CONVERSATION}")
        turn_id = self.turn["turn_id"]
        if route == f"GET {TURNS}/next":
            return self._answer("AgentSessionTurn", self.turn)
        if route == f"POST {TURNS}/{turn_id}/deltas":
            body = json.loads(request.content)
            if wrong := conforms("AgentSessionTurnDeltas", body):
                return self._violation(f"deltas body: {wrong}")
            if self.lose_lease_on_delta:
                return httpx.Response(409, json={"code": "lease_lost"})
            if self.hole_in_the_deltas:
                return httpx.Response(409, json={"code": "delta_out_of_order"})
            last = self.deltas[-1]["n"] if self.deltas else 0
            for chunk in body["chunks"]:
                if chunk["n"] > last + 1:
                    return httpx.Response(409, json={"code": "delta_out_of_order"})
                if chunk["n"] == last + 1:
                    self.deltas.append(chunk)
                    last += 1
            self.batches.append(body)
            self.delta_times.append(time.monotonic())
            return self._answer("AgentSessionTurnDeltasRecorded", {"last_n": last})
        if route == f"POST {TURNS}/{turn_id}":
            body = json.loads(request.content)
            wrong = conforms("AgentSessionTurnResult", body)
            if unknown := set(body) - set(SCHEMAS["AgentSessionTurnResult"]["properties"]):
                wrong.append(f"fields the contract does not name: {sorted(unknown)}")
            if wrong:
                return self._violation(f"result body: {wrong}")
            self.results.append(body)
            return httpx.Response(200, json={"status": "recorded", "turn_id": turn_id})
        if path == "/tools":
            return httpx.Response(
                200, json={"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in self.tools]}
            )
        if path.startswith("/tools/"):
            name = path.removeprefix("/tools/")
            self.tool_calls.append((name, json.loads(request.content)["arguments"]))
            answer = {"text": self.tools[name], "status_code": 200, "remaining": None, "suspicions": []}
            return httpx.Response(200, json=answer)
        return self._violation(f"{route} is not a route of the contract for a runner's turn")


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
    api: FakeTurnApi | None = None,
    stop_early: bool = False,
    env: dict[str, str] | None = None,
    max_turns: int = 25,
    hook: Callable[[TurnServer], None] | None = None,
    stop_when_prompted: bool = False,
) -> Ran:
    dump = tmp / f"dump-{number}-{len(list(tmp.glob('dump-*')))}.jsonl"
    turn = contract_turn(
        number,
        history=history,
        message=message,
        instructions=instructions,
        max_tool_calls=max_turns,
    )
    api = api or FakeTurnApi(turn)
    settings = _settings(tmp, number)
    server = TurnServer(settings)
    server.api_transport = api.transport()
    exported = {"FAKE_TURN_DUMP": str(dump), "FAKE_TURN_SCRIPT": json.dumps(script or [{"say": ["Four."]}])}
    server.command = ["/usr/bin/env", *(f"{k}={v}" for k, v in {**exported, **(env or {})}.items())]
    server.command += [sys.executable, str(AGENT)]
    if stop_early:
        server.stop()
    if hook is not None:
        hook(server)

    async def stop_once_prompted() -> None:
        while not (dump.exists() and '"kind": "blocked"' in dump.read_text()):
            await asyncio.sleep(0.02)
        server.stop()

    stopper = asyncio.create_task(stop_once_prompted()) if stop_when_prompted else None
    try:
        code = await server.serve()
    finally:
        if stopper is not None:
            stopper.cancel()
    events = [json.loads(line) for line in dump.read_text().splitlines()] if dump.exists() else []
    assert not api.violations, api.violations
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
    assert not [n for n in env if n.startswith("ANTHROPIC_") and "MODEL" in n], "no model pin: none is sent"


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


async def test_the_turn_s_mcp_listener_answers_only_a_caller_that_holds_the_turn_s_bearer(
    tmp_path: Path,
) -> None:
    script = [
        {
            "mcp": [
                {"list": True, "anonymous": True},
                {"name": "search_tickets", "arguments": {}, "anonymous": True},
                {"list": True},
            ],
            "say": ["ok"],
        }
    ]
    ran = await run_turn(tmp_path, script=script)

    refused_list, refused_call, allowed = ran.all("mcp")
    assert refused_list["answer"] == {"http_status": 401}
    assert refused_call["answer"] == {"http_status": 401}
    assert ran.api.tool_calls == [], "a process that does not hold the bearer reaches no tool"
    assert [t["name"] for t in allowed["answer"]["result"]["tools"]] == ["search_tickets"]
    header = ran.first("session/new")["params"]["mcpServers"][0]["headers"]
    assert len(header) == 1 and header[0]["name"] == "Authorization"
    assert header[0]["value"].startswith("Bearer ") and len(header[0]["value"]) > 30
    assert header[0]["value"] not in json.dumps(
        [p.read_text(errors="ignore") for p in ran.state.rglob("*") if p.is_file()]
    ), "the bearer is not kept"


async def test_the_listener_port_is_bound_once_by_the_kernel_not_probed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A probe-then-bind (`bind(0)`, close, bind again) is what leaves a gap: no socket may be bound and
    # released to draw the listener's port, and the URL names a port that really answers.
    import socket

    bound: list[int] = []
    original = socket.socket.bind

    def counting(self: socket.socket, address: Any) -> None:
        original(self, address)
        if isinstance(address, tuple) and address[0] == "127.0.0.1":
            bound.append(self.getsockname()[1])

    monkeypatch.setattr(socket.socket, "bind", counting)
    script = [{"mcp": [{"list": True}], "say": ["ok"]}]
    ran = await run_turn(tmp_path, script=script)

    url = ran.first("session/new")["params"]["mcpServers"][0]["url"]
    port = int(re.search(r":(\d+)/", url).group(1))  # type: ignore[union-attr]
    assert bound.count(port) == 1, "the listener's port was bound once, and never before as a probe"
    assert ran.all("mcp")[0]["answer"]["result"]["tools"]


# ───────────────────────── session/load, or a recap ─────────────────────────


async def test_a_turn_reopens_the_cli_s_session_when_the_platforms_history_is_what_it_left(
    tmp_path: Path,
) -> None:
    first = await run_turn(tmp_path, script=[{"say": ["Four."]}])
    assert first.first("session/new") and first.api.results[0]["status"] == "answered"

    history = [
        {"role": "user", "text": "How many tickets are open?"},
        {"role": "assistant", "text": "Four."},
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
    assert second.api.results[0]["continuity"] == "loaded"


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
        {"role": "user", "text": "How many tickets are open?"},
        {"role": "assistant", "text": "Four."},
    ]
    number, instructions = 2, INSTRUCTIONS
    if what == "history":
        history[1]["text"] = "Five."  # the platform's history is not what the runner left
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
    assert "How many tickets are open?" in prompt and history[1]["text"] in prompt
    assert prompt.endswith("And closed?")
    assert second.api.results[0]["continuity"] == "recap"


async def test_a_session_the_cli_lost_is_replaced_and_the_history_recapped(tmp_path: Path) -> None:
    await run_turn(tmp_path, script=[{"say": ["Four."]}])
    for lost in (tmp_path / "fake-sessions").iterdir():
        lost.unlink()
    history = [
        {"role": "user", "text": "How many tickets are open?"},
        {"role": "assistant", "text": "Four."},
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
    assert result["status"] == "answered" and result["text"] == "Four tickets."
    assert "error" not in result and result["continuity"] == "new"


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
    assert result["status"] == "subscription_unauthorized"
    assert "tranibor-outpost personal login claude" in result["error"]
    assert ran.exit is Exit.SUBSCRIPTION_SIGNED_OUT
    assert not (ran.state / "memory.json").exists(), "a failed turn leaves nothing to resume"


async def test_a_signed_out_cli_before_the_session_is_the_same_failure(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path, env={"FAKE_TURN_SIGNED_OUT": "1"})

    assert ran.api.results[0]["status"] == "subscription_unauthorized"
    assert ran.exit is Exit.SUBSCRIPTION_SIGNED_OUT


async def test_a_plan_at_its_limit_ends_the_turn_limited_in_the_cli_s_words(tmp_path: Path) -> None:
    limit = "You've hit your session limit · resets 3pm (Europe/Paris)"
    script = [{"error": {"code": -32603, "message": limit}}]
    ran = await run_turn(tmp_path, script=script)

    (result,) = ran.api.results
    assert result["status"] == "subscription_limited" and "resets 3pm" in result["error"]
    assert ran.exit is Exit.SUBSCRIPTION_LIMIT


async def test_a_turn_past_its_tool_calls_is_stopped_by_the_runner(tmp_path: Path) -> None:
    script = [{"permissions": ["mcp__tranibor__a", "mcp__tranibor__b", "mcp__tranibor__c"], "say": ["x"]}]
    ran = await run_turn(tmp_path, script=script, max_turns=2)

    (result,) = ran.api.results
    assert result["status"] == "max_turns"


async def test_a_lost_lease_stops_the_turn_and_posts_no_answer(tmp_path: Path) -> None:
    api = FakeTurnApi(contract_turn(1, message="hi", instructions=""), lose_lease_on_delta=True)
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
    api = FakeTurnApi(contract_turn(1, message="hi") | {"turn_id": "turn-someone-else-1"})
    ran = await run_turn(tmp_path, api=api)

    assert ran.exit is Exit.INPUT_NOT_FOUND and ran.events == []


# ───────────────────────── what a session/load replays is not the turn's ─────────────────────────


async def test_a_loaded_history_full_of_tool_calls_is_not_counted_against_the_new_turn(
    tmp_path: Path,
) -> None:
    await run_turn(tmp_path, script=[{"say": ["Four."]}])
    history = [
        {"role": "user", "text": "How many tickets are open?"},
        {"role": "assistant", "text": "Four."},
    ]
    second = await run_turn(
        tmp_path,
        number=2,
        history=history,
        message="And closed?",
        script=[{"tools": 2, "say": ["Nine."]}],
        max_turns=5,
        env={"FAKE_TURN_REPLAY_TOOLS": "30"},
    )

    assert second.all("session/load"), "the session was loaded, its 30 calls replayed"
    (result,) = second.api.results
    assert result["status"] == "answered", "30 replayed calls are not 30 tool calls of this turn"
    assert result["text"] == "Nine." and said(second.api) == "Nine."
    assert result["tool_calls"] == 2, "only this turn's calls are counted"
    assert result["turns"] == 1


# ───────────────────────── the counts and the streaming ─────────────────────────


async def test_the_result_carries_the_counts_of_the_turn(tmp_path: Path) -> None:
    script = [{"tools": 3, "say": [f"word{i} " for i in range(30)]}]
    ran = await run_turn(tmp_path, script=script)

    (result,) = ran.api.results
    assert result["tool_calls"] == 3
    assert result["adapter_version"], "the adapter's version the runner pins is reported"
    assert result["turns"] == 1
    assert len(ran.api.deltas) >= 1


async def test_deltas_go_out_during_the_turn_not_only_at_its_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tranibor_runner.serve_turn.FLUSH_CHARS", 10**9)
    monkeypatch.setattr("tranibor_runner.serve_turn.FLUSH_SECONDS", 0.05)
    # Each chunk comes 0.12 s after the last: the time threshold alone lets deltas out.
    script = [{"say": ["x" * 120] * 6, "gap": 0.12}]
    ran = await run_turn(tmp_path, script=script)

    api = ran.api
    assert len(api.deltas) >= 4, "a delta per elapsed stretch, not one at the end"
    assert api.delta_times[0] < ran.first("last_chunk")["at"], (
        "a delta reached the platform before the last chunk"
    )
    assert said(api) == "x" * 720


async def test_a_delta_goes_out_when_enough_characters_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tranibor_runner.serve_turn.FLUSH_CHARS", 200)
    monkeypatch.setattr("tranibor_runner.serve_turn.FLUSH_SECONDS", 10**9)
    script = [{"say": ["y" * 100] * 10}]
    ran = await run_turn(tmp_path, script=script)

    sizes = [len(delta["text"]) for delta in ran.api.deltas]
    # 200 waiting chars flush all but the held-back tail (96); the end flushes the rest.
    assert sizes == [104, 200, 200, 200, 200, 96], sizes
    assert said(ran.api) == "y" * 1000


# ───────────────────────── a cancel reaches the agent ─────────────────────────


async def test_a_lost_lease_cancels_the_agent_and_the_turn_ends_silent(tmp_path: Path) -> None:
    api = FakeTurnApi(contract_turn(1, message="hi", instructions=""), lose_lease_on_delta=True)
    script = [{"say": ["a" * 5000], "block": True}]
    ran = await run_turn(tmp_path, api=api, script=script)

    assert ran.all("cancel"), "the agent got session/cancel: it was blocked and nothing else would end it"
    assert ran.api.results == [] and ran.exit is Exit.OK


async def test_a_sigterm_mid_prompt_cancels_the_agent_and_posts_cancelled_whatever_it_answers(
    tmp_path: Path,
) -> None:
    # The agent ends its prompt with a clean `end_turn` after the cancel: only the stop flag says cancelled.
    script = [{"say": ["half an ans"], "block": True, "end": "end_turn"}]
    ran = await run_turn(tmp_path, script=script, stop_when_prompted=True)

    assert ran.all("cancel")
    (result,) = ran.api.results
    assert result["status"] == "cancelled" and result["text"] == ""
    assert not (ran.state / "memory.json").exists()


async def test_a_sigterm_after_the_agent_finished_does_not_take_the_answer_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_runner.serve_turn import DeltaStream

    holder: list[TurnServer] = []
    original = DeltaStream.flush

    async def flush_then_cancel(self: DeltaStream, *, final: bool = False) -> None:
        if final:
            holder[0].stop()  # the cancel arrives once prompt() has returned
        await original(self, final=final)

    monkeypatch.setattr(DeltaStream, "flush", flush_then_cancel)
    ran = await run_turn(tmp_path, script=[{"say": ["Four."]}], hook=holder.append)

    (result,) = ran.api.results
    assert result["status"] == "answered" and result["text"] == "Four."
    assert (ran.state / "memory.json").exists()


# ───────────────────────── guards that had no test ─────────────────────────


async def test_the_cli_settings_hold_no_project_server_no_hook_and_no_model_pin(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path)

    settings = json.loads(ran.first("start")["settings"])
    assert settings["enableAllProjectMcpServers"] is False
    assert settings["enabledMcpjsonServers"] == []
    assert settings["hooks"] == {} and settings["env"] == {}
    assert settings["permissions"]["allow"] == []
    assert "model" not in settings, "the platform pins no model: the CLI's default for the plan applies"


async def test_a_provider_or_a_credential_that_is_not_a_claude_subscription_is_refused(
    tmp_path: Path,
) -> None:
    for update in (
        {"run_provider": SubscriptionProvider.GOOGLE},
        {"run_credential": RunCredential.GATEWAY},
    ):
        server = TurnServer(_settings(tmp_path, 1).model_copy(update=update))

        def refuse(request: httpx.Request) -> httpx.Response:
            raise AssertionError(f"called the platform: {request.url}")

        server.api_transport = httpx.MockTransport(refuse)
        assert await server.serve() is Exit.SUBSCRIPTION_OFF_RUNNER, update


async def test_a_turn_number_the_run_id_does_not_name_is_refused(tmp_path: Path) -> None:
    api = FakeTurnApi(contract_turn(2, message="hi"))
    ran = await run_turn(tmp_path, number=1, api=api)

    assert ran.exit is Exit.INPUT_NOT_FOUND and ran.events == [] and api.results == []


async def test_a_conversation_id_that_could_climb_out_of_the_state_directory_is_refused(
    tmp_path: Path,
) -> None:
    for name in ("..", "a/b", "a.b", "-x"):
        settings = _settings(tmp_path, 1).model_copy(update={"run_id": f"turn-{name}-1"})
        server = TurnServer(settings)

        def refuse(request: httpx.Request) -> httpx.Response:
            raise AssertionError(f"called the platform: {request.url}")

        server.api_transport = httpx.MockTransport(refuse)
        assert await server.serve() is Exit.INPUT_NOT_FOUND, name
        assert not (tmp_path / "state").exists()


async def test_the_state_directories_are_the_runner_s_alone(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path)

    for path in (ran.state.parent, ran.state, *(ran.state / n for n in ("config", "home", "workspace"))):
        assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0, path


async def test_the_cli_cannot_have_the_runner_write_a_file(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path, script=[{"fs_write": "workspace-note.txt", "say": ["ok"]}])

    answer = ran.first("fs_write")["answer"]
    assert "error" in answer, "the runner refused the CLI's write"
    assert not list(ran.state.rglob("workspace-note.txt"))


async def test_a_failed_turn_posts_no_text(tmp_path: Path) -> None:
    script = [{"say": ["a partial answer"], "error": {"code": -32603, "message": "boom"}}]
    ran = await run_turn(tmp_path, script=script)

    (result,) = ran.api.results
    assert result["status"] == "failed" and result["error"]
    assert result["text"] == "", "no half answer rides on a failed turn"
    assert "a partial answer" in said(ran.api), "(it was streamed as deltas; only the result is empty)"


async def test_the_bare_tool_prefix_is_not_a_tool(tmp_path: Path) -> None:
    script = [{"permissions": ["mcp__tranibor__", "mcp__tranibor__x"], "say": ["ok"]}]
    ran = await run_turn(tmp_path, script=script)

    answers = {event["tool"]: event["option"] for event in ran.all("permission")}
    assert answers == {"mcp__tranibor__": "reject", "mcp__tranibor__x": "allow"}


async def test_a_signed_out_cli_is_read_from_its_stderr_too(tmp_path: Path) -> None:
    script = [{"stderr": ["Not logged in · Please run /login"], "say": ["Four."]}]
    ran = await run_turn(tmp_path, script=script)

    (result,) = ran.api.results
    assert result["status"] == "subscription_unauthorized"
    assert ran.exit is Exit.SUBSCRIPTION_SIGNED_OUT


# ───────────────────────── the contract's routes and bodies ─────────────────────────


async def test_the_runner_speaks_only_the_contracts_routes_for_a_turn(tmp_path: Path) -> None:
    ran = await run_turn(tmp_path, script=[{"say": ["Four."]}])

    calls = [(b.split("?")[0].removeprefix("http://api.internal")) for b in ran.api.bodies]
    turn_id = ran.api.turn["turn_id"]
    assert calls[0].endswith(f"{CONVERSATION}/turns/next")
    assert calls[-1].startswith(f"/api/v1/internal/agent-sessions/{CONVERSATION}/turns/{turn_id}")
    assert ran.api.violations == []
    (result,) = ran.api.results
    assert set(result) <= set(SCHEMAS["AgentSessionTurnResult"]["properties"])


async def test_a_long_answer_goes_in_numbered_chunks_of_the_contracts_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tranibor_runner.serve_turn.FLUSH_CHARS", 10**9)
    monkeypatch.setattr("tranibor_runner.serve_turn.FLUSH_SECONDS", 10**9)
    ran = await run_turn(tmp_path, script=[{"say": ["z" * 20_000]}])

    assert [d["n"] for d in ran.api.deltas] == [1, 2, 3]
    assert max(len(d["text"]) for d in ran.api.deltas) <= 8192
    assert said(ran.api) == "z" * 20_000 == ran.api.results[0]["text"]
    assert all(1 <= len(batch["chunks"]) <= 64 for batch in ran.api.batches)


async def test_a_hole_in_the_journal_stops_the_deltas_not_the_answer(tmp_path: Path) -> None:
    api = FakeTurnApi(contract_turn(1), hole_in_the_deltas=True)
    ran = await run_turn(tmp_path, api=api, script=[{"say": ["Four."]}])

    (result,) = ran.api.results
    assert result["status"] == "answered" and result["text"] == "Four.", "the answer carries the whole text"
    assert ran.exit is Exit.OK and len(ran.api.bodies) and not ran.api.deltas
