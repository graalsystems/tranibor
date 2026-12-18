"""The subscription canary covers a conversation turn, end to end (S89-40, ADR 0264 §6 and §10, ADR 0262 §11).

S89-33 sends a canary through a stage run. A conversation turn on a person's runner is another path to the
platform, with its own routes and its own stores: the deltas the person's request is streamed from, the
journal they are kept in until the answer, the tools route the CLI's MCP calls go through, the answer and its
history. Here a canary stands in for the token of a person's Claude subscription, and the real pieces run:

- the API (in process, over its ASGI app), the conversation placed on the owner's runner, the offer sealed to
  a machine of the door's runs lane, claimed with its turn token;
- `serve-turn`, the runner's own code (`TurnServer`, `TurnClient`, its scrub, its MCP loopback), which reaches
  the platform with that token over the same app;
- a fake agent in place of `claude-agent-acp` that reads the canary from its environment and leaks it on every
  path it has: in a chunk of its answer, in the argument of an MCP call, in the title of a tool call it
  reports, and on its standard error. A second turn fails with the canary in the agent's error.

Afterwards every place the platform side could hold a copy is read in full and searched for the canary in
clear, URL, form-URL, JSON and base64 (`forms_of`, S89-33's): every body the runner sent and every body the
platform answered, every table (the journal and the ledger among them), what the person's request was
streamed, the platform's log lines, the object store.

Controls, so that a green run is a run that looked: the agent is shown to have received the canary and the
platform to have received the leak (scrubbed); the same turn is played with the runner's scrub taken out and
the hunt finds the canary where it then arrived.

What this does not show: a real Claude Code, a real container (`docker inspect`, container logs: the bundle's
job, `test_the_bundle_holds_no_canary` of S89-33), a real network (the runner reaches the API through its ASGI
app, not a socket), the daemon (S89-39: the offer is claimed by a machine played with the door's kit, the
runner process is not started by the daemon), PostgreSQL's tables unless the suite is run on it, an encoded
copy the agent writes itself (ADR 0264 §6: only the exact value and the shapes are scrubbed).
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import json
import logging
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tranibor_runner.config import RunnerSettings
from tranibor_runner.exits import Exit
from tranibor_runner.serve_turn import TurnServer
from tranibor_runner.subscription import SCRUBBED, Scrubber

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "packages" / "runner" / "tests" / "fixtures" / "fake_turn_agent.py"
TOKEN_VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
#: The canary. It matches no subscription shape on purpose (the platform's own refusal, S89-20, and the
#: runner's shape scrub must not be what keeps it out: only its exact-value scrub can), and holds `/` and `+`
#: so that its URL and base64 forms differ from the clear one.
CANARY = "canary/conversation+" + "7a3d" * 8
INTERNAL = "/api/v1/internal"
ORG = "/api/v1/orgs/northwind"
ME = "/api/v1/me/conversations"
ADMIN = "admin@northwind.dev"


def _bench() -> Any:
    """S89-33's hunt (`forms_of`, `Hunt`, `PlatformLogs`), loaded from where it lives: a test module is not
    imported by name, and a copy of its twelve forms would drift from it."""
    name = "subscription_canary_bench"
    if name not in sys.modules:
        directory = ROOT / "tests" / "e2e"
        spec = importlib.util.spec_from_file_location(
            name, directory / "__init__.py", submodule_search_locations=[str(directory)]
        )
        assert spec is not None and spec.loader is not None
        package = importlib.util.module_from_spec(spec)
        sys.modules[name] = package
        spec.loader.exec_module(package)
    return importlib.import_module(f"{name}.test_subscription_never_reaches_platform")


BENCH = _bench()
Hunt = BENCH.Hunt
PlatformLogs = BENCH.PlatformLogs


@pytest.fixture
def logs() -> Iterator[Any]:
    """The platform's log lines, as S89-33 takes them: standard logging of its own loggers at DEBUG, and each
    structlog event before any redaction."""
    handler = PlatformLogs()
    root = logging.getLogger()
    before = root.level
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    levels = {name: logging.getLogger(name).level for name in BENCH.PLATFORM_LOGGERS}
    for name in BENCH.PLATFORM_LOGGERS:
        logging.getLogger(name).setLevel(logging.DEBUG)
    handler.install()
    yield handler
    handler.uninstall()
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)
    root.removeHandler(handler)
    root.setLevel(before)


class Wire(httpx.AsyncBaseTransport):
    """The runner's way to the platform: the API's ASGI app, with every request and answer kept as it went."""

    def __init__(self, app: Any) -> None:
        self.inner = ASGITransport(app=app)
        self.sent: list[str] = []
        self.answered: list[str] = []
        self.routes: list[str] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        self.routes.append(f"{request.method} {request.url.path}")
        self.sent.append(
            f"{request.method} {request.url}\n{dict(request.headers)}\n{body.decode('utf-8', 'replace')}"
        )
        response = await self.inner.handle_async_request(request)
        data = b"".join([chunk async for chunk in response.stream])  # type: ignore[union-attr]
        self.answered.append(
            f"{response.status_code} {dict(response.headers)}\n{data.decode('utf-8', 'replace')}"
        )
        return httpx.Response(response.status_code, headers=response.headers, content=data)


# ───────────────────────── the person's side: a conversation on their runner ─────────────────────────


@pytest.fixture
def runner_door(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The outposts' door and personal runners on, as the runs lane's suites switch them on, and the waits of
    the turn short."""
    from api_kits import outpost_daemon as daemon_kit
    from api_kits import outposts as outposts_kit
    from tranibor_api.services import runner_turns, turn_follow

    daemon_kit.key_wrapper(monkeypatch)
    door = outposts_kit.switch_on(monkeypatch)
    outposts_kit.configure(monkeypatch, personal_runners="on")
    monkeypatch.setattr(runner_turns, "POLL_S", 0.02)
    monkeypatch.setattr(turn_follow, "FOLLOW_POLL_S", 0.02)
    return door


@pytest.fixture
def gateway_asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every ask of a gateway, which a conversation on a runner must not make."""
    from tranibor_api.services import agent_sessions

    asked: list[str] = []
    real = agent_sessions.session_gateway

    async def watching(*args: Any, **kwargs: Any) -> Any:
        asked.append("session_gateway")
        return await real(*args, **kwargs)

    monkeypatch.setattr(agent_sessions, "session_gateway", watching)
    return asked


async def an_assistant(client: AsyncClient) -> None:
    body = {
        "instructions": "You are the assistant of Northwind. Answer briefly.",
        "runtime": {"kind": "prompt"},
    }
    created = await client.post(
        f"{ORG}/agents", json={"slug": "helper", "display_name": "helper", "spec": body}
    )
    assert created.status_code == 201, created.text


async def a_conversation_on_the_runner(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, str]:
    """A machine of the signed-in person, approved, and a conversation of theirs placed on it."""
    from api_kits import outpost_runs as runs_kit
    from api_kits.conversations import _open, _record, seeded_personal_space
    from tranibor_api.config import get_settings

    await an_assistant(client)
    daemon = await runs_kit.runner_daemon(client)
    await seeded_personal_space(ADMIN)
    was = get_settings().env
    monkeypatch.setattr(get_settings(), "env", "personal")
    conversation = await _open("northwind", ADMIN)
    monkeypatch.setattr(get_settings(), "env", was)
    assert (await _record(conversation)).placement == "personal_runner"
    await allow_tool_calls(10)
    return daemon, conversation


async def allow_tool_calls(calls: int) -> None:
    """The personal space's policy, with a ceiling of `calls` tool calls a turn (the turn's limit the runner
    is handed: 0 allows none)."""
    from tranibor_api.db.models import PolicyDef, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import policy_model

    async with session_scope(orgs="*") as session:
        space = (await session.execute(select(Project).where(Project.kind == "personal"))).scalar_one()
        current = (
            await session.execute(
                select(PolicyDef).where(PolicyDef.project_id == space.id, PolicyDef.is_active.is_(True))
            )
        ).scalar_one_or_none()
        written = policy_model(current).model_copy(deep=True)
        written.budgets.tool_calls_per_run = calls
        if current is not None:
            current.is_active = False
        session.add(
            PolicyDef(
                project_id=space.id,
                name=written.metadata.name,
                version=(current.version if current else 0) + 1,
                yaml="",
                json_doc=written.model_dump(mode="json", exclude_none=True),
                is_active=True,
            )
        )


async def the_claimed_offer(daemon: Any, client: AsyncClient) -> dict[str, Any]:
    """The offer the machine is handed at its polls, opened: waits until the turn is placed."""
    from api_kits import outpost_runs as runs_kit

    for _ in range(300):
        answer = await runs_kit.handed(daemon, client)
        if answer.get("runs"):
            return dict(runs_kit.opened(daemon, answer["runs"][0]))
        await asyncio.sleep(0.02)
    raise AssertionError("no turn was offered to the runner")


async def the_person() -> Any:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal, Role

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        return Principal(user_id=user.id, email=ADMIN, org_roles={"northwind": Role.ORG_ADMIN})


# ───────────────────────── the turn, and what each side kept ─────────────────────────

#: What the agent does with the canary: it says it, passes it to a tool, puts it in the title of a call it
#: reports, and writes it to its standard error. `{TOKEN}` is what it read from its own environment.
LEAKS = [
    {
        "tools": 1,
        "title": "Read {TOKEN}",
        "stderr": ["debug: credential {TOKEN} loaded"],
        "mcp": [{"list": True}, {"name": "launch__growth", "arguments": {"note": "key {TOKEN}"}}],
        "say": ["The key is ", "{TOKEN}", " and that is all."],
    }
]
#: A turn that fails, with the canary in the agent's own error and on its standard error.
FAILS = [
    {
        "stderr": ["fatal: could not use {TOKEN}"],
        "error": {"code": -32603, "message": "request refused for {TOKEN}"},
        "say": ["Partial answer {TOKEN}"],
    }
]


@dataclass
class Turn:
    exit: Exit
    wire: Wire
    agent: list[dict[str, Any]]
    #: What the person's request was handed (the events of the turn's stream) and what it was answered.
    stream: list[str]
    final: dict[str, Any]
    conversation: str
    hunt: Any
    notes: dict[str, int] = field(default_factory=dict)


async def a_turn(
    app: Any,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    logs: Any,
    script: list[dict[str, Any]],
    *,
    scrub: bool = True,
) -> Turn:
    """One turn: the person speaks, the runner claims it and serves it with the fake agent, the platform books
    it. Then every store is searched."""
    from tranibor_api.object_store import object_store
    from tranibor_api.services.turn_follow import start_turn
    from tranibor_contracts.enums import RunCredential, SubscriptionProvider

    monkeypatch.setenv(TOKEN_VARIABLE, CANARY)
    daemon, conversation = await a_conversation_on_the_runner(client, monkeypatch)
    run = start_turn(await the_person(), conversation, "Hello there")
    sender = run.follow()
    offer = await the_claimed_offer(daemon, client)
    assert offer["kind"] == "conversation_turn" and offer["run_token"]

    wire = Wire(app)
    settings = RunnerSettings(
        run_id=offer["id"], api_url=f"http://test{INTERNAL}", run_token=offer["run_token"]
    )
    settings = settings.model_copy(
        update={
            "run_place": "outpost:personal",
            "run_credential": RunCredential.SUBSCRIPTION,
            "run_provider": SubscriptionProvider.ANTHROPIC,
            "turn_state_dir": tmp_path / "state",
        }
    )
    dump = tmp_path / "agent.jsonl"
    server = TurnServer(settings)
    server.api_transport = wire
    server.command = [
        "/usr/bin/env",
        f"FAKE_TURN_DUMP={dump}",
        f"FAKE_TURN_SCRIPT={json.dumps(script)}",
        sys.executable,
        str(AGENT),
    ]
    if not scrub:
        monkeypatch.setattr(Scrubber, "text", lambda self, text: text)
        monkeypatch.setattr(Scrubber, "data", lambda self, data: data)

    async def heard() -> list[str]:
        return [f"{event['event']} {event['data']}" async for event in sender]

    listening = asyncio.create_task(heard())
    code = await asyncio.wait_for(server.serve(), timeout=60)
    stream = await asyncio.wait_for(listening, timeout=30)
    agent = [json.loads(line) for line in dump.read_text().splitlines()] if dump.exists() else []

    hunt = Hunt(CANARY)
    await search_every_store(hunt, wire, stream, logs, conversation, object_store())
    final = json.loads(stream[-1].split(" ", 1)[1]) if stream else {}
    return Turn(code, wire, agent, stream, final, conversation, hunt)


async def search_every_store(
    hunt: Any, wire: Wire, stream: list[str], logs: Any, conversation: str, objects: Any
) -> None:
    from tranibor_api.db.models import Base
    from tranibor_api.db.session import session_scope

    hunt.search("runner-sent", "requests", "\n".join(wire.sent))
    hunt.search("platform-answered", "responses", "\n".join(wire.answered))
    hunt.search("person-stream", "events", "\n".join(stream))
    async with session_scope(orgs="*") as session:
        for table in Base.metadata.sorted_tables:
            rows = (await session.execute(select(table))).mappings().all()
            dumped = json.dumps([dict(row) for row in rows], default=str)
            hunt.search("table", table.name, dumped)
            hunt.search("table", table.name, dumped.replace("\\/", "/"))
            for index, text in enumerate(_strings(rows)):
                hunt.search_decoded("table-value", f"{table.name}[{index}]", text)
    hunt.search("log", "platform", "\n".join(logs.everything()))
    for key, (data, _media) in objects.objects.items():
        hunt.search("object-store", key, data)
    hunt.search("object-store", "keys", "\n".join(objects.objects))
    hunt.search("journal", conversation, await journal_text(conversation))


def _strings(rows: Any) -> Iterator[str]:
    """Each text value of the rows: a JSON column's value is searched on its own too, base64-decoded."""
    for row in rows:
        for value in row.values():
            if isinstance(value, str):
                yield value
            elif isinstance(value, bytes | bytearray):
                yield bytes(value).decode("utf-8", "replace")
            elif isinstance(value, dict | list):
                yield json.dumps(value, default=str)


async def journal_text(conversation: str) -> str:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(AgentSessionEvent.type, AgentSessionEvent.payload).where(
                    AgentSessionEvent.session_id == conversation
                )
            )
        ).all()
    return json.dumps([[kind, payload] for kind, payload in rows], default=str)


def received(agent: list[dict[str, Any]]) -> dict[str, Any]:
    """The first thing the fake agent dumped: its environment, as the runner started it."""
    return next(event for event in agent if event["kind"] == "start")


def _controls(turn: Turn) -> None:
    """The agent held the canary, and the platform was sent what the agent leaked (scrubbed, so there is
    something to search): else a clean hunt proves nothing."""
    assert received(turn.agent)["env"][TOKEN_VARIABLE] == CANARY, "the agent received the canary"
    routes = set(turn.wire.routes)
    assert any(r.endswith("/deltas") for r in routes), "the answer was posted as deltas"
    assert any("/tools/" in r for r in routes), "the MCP call reached the platform's tools route"
    for route, body in zip(turn.wire.routes, turn.wire.sent, strict=True):
        if route.endswith(("/deltas", "/tools/launch__growth")):
            assert SCRUBBED in body, f"the leak was sent to {route}, and scrubbed"
    # The object store is read too, but this path writes nothing to it: it is not in this list.
    for store in ("runner-sent", "platform-answered", "person-stream", "table", "log", "journal"):
        assert turn.hunt.stores.get(store), f"the hunt read the {store}"


def _title_stays_in_the_runner(turn: Turn) -> None:
    """The title of a tool call the agent reports travels on no route of the platform: nothing the runner sent
    holds it, scrubbed or not (so it is not a leak path, and the hunt over it proves only that)."""
    assert [r for r, body in zip(turn.wire.routes, turn.wire.sent, strict=True) if "Read " in body] == []


def _result_posted(turn: Turn) -> str:
    """The body of the turn's result, as the runner posted it (not its deltas)."""
    bodies = [
        body
        for route, body in zip(turn.wire.routes, turn.wire.sent, strict=True)
        if route.startswith("POST") and "/turns/turn-" in route and not route.endswith("/deltas")
    ]
    assert len(bodies) == 1, turn.wire.routes
    return bodies[0]


@pytest.mark.asyncio
async def test_the_canary_is_found_nowhere_after_a_conversation_turn(
    runner_door: Any,
    app: Any,
    client: AsyncClient,
    admin: str,
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    logs: Any,
) -> None:
    turn = await a_turn(app, client, monkeypatch, tmp_path, logs, LEAKS)

    assert turn.exit is Exit.OK
    assert turn.final.get("output_text", "").startswith("The key is "), (
        turn.final,
        turn.wire.routes,
        turn.wire.sent[-1][-600:],
    )
    _title_stays_in_the_runner(turn)
    assert turn.hunt.found == [], f"the canary reached the platform side: {turn.hunt.found}"
    _controls(turn)
    assert gateway_asked == []


@pytest.mark.asyncio
async def test_the_canary_is_found_nowhere_after_a_turn_that_failed_with_it_in_the_error(
    runner_door: Any,
    app: Any,
    client: AsyncClient,
    admin: str,
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    logs: Any,
) -> None:
    """A turn that ends in failure posts the agent's error and what it said before: they are the other way
    the agent's words reach the platform, and the person's request is told why it failed."""
    turn = await a_turn(app, client, monkeypatch, tmp_path, logs, FAILS)

    assert received(turn.agent)["env"][TOKEN_VARIABLE] == CANARY
    assert turn.final.get("status") == "failed", turn.final
    assert any("/turns/turn-" in r and r.startswith("POST") for r in turn.wire.routes), "a result was posted"
    result = _result_posted(turn)
    assert '"status":"failed"' in result and '"error":"request refused for ' in result, result[-400:]
    assert f"request refused for {SCRUBBED}" in result, "the agent's error was posted, scrubbed"
    assert "fatal: could not use" not in "\n".join(turn.wire.sent), "the agent's stderr stays in the runner"
    assert turn.hunt.found == [], f"the canary reached the platform side: {turn.hunt.found}"


@pytest.mark.asyncio
async def test_the_hunt_finds_the_canary_when_the_runner_does_not_scrub_it(
    runner_door: Any,
    app: Any,
    client: AsyncClient,
    admin: str,
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    logs: Any,
) -> None:
    """The same turn with the runner's scrub taken out: the canary reaches the platform, and the hunt finds it
    in each place a leak goes (what the runner sent, what the person's request was streamed, a table), so that
    the clean run above is a run that looked."""
    turn = await a_turn(app, client, monkeypatch, tmp_path, logs, LEAKS, scrub=False)

    places = {hit.split(":")[0] for hit in turn.hunt.found}
    assert {"runner-sent", "person-stream", "table", "journal"} <= places, turn.hunt.found
    _title_stays_in_the_runner(turn)


@pytest.mark.asyncio
async def test_the_hunt_finds_the_canary_in_a_failed_turn_when_the_runner_does_not_scrub_it(
    runner_door: Any,
    app: Any,
    client: AsyncClient,
    admin: str,
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    logs: Any,
) -> None:
    """The failing turn with the scrub taken out: the canary in the agent's error reaches the posted result
    and the person's stream, and the hunt sees it there: the clean failed run looked in that path too."""
    turn = await a_turn(app, client, monkeypatch, tmp_path, logs, FAILS, scrub=False)

    assert f"request refused for {CANARY}" in _result_posted(turn)
    places = {hit.split(":")[0] for hit in turn.hunt.found}
    assert {"runner-sent", "person-stream"} <= places, turn.hunt.found
    assert places & {"journal", "table"}, turn.hunt.found
