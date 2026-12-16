# SPDX-License-Identifier: Apache-2.0
"""A chat vendor's delivery reaches a personal installation through its relay hostname, and nothing of the
machines' does (ADR 0244 §10, §11; S89-70).

The installation's relay door is the edge's `Caddyfile.relay`, read as Caddy routes it (the matchers of its
two handlers, case-insensitive, `*` as a glob; the listener sets `X-Tranibor-Door: relay` over whatever the
client sent), in front of the real API application, in the personal posture, with the real chat door, the real
connector and a real Slack signature. What is proved:

1. a delivery signed with the connector's secret, posted to `https://<relay host>/api/v1/webhooks/chat/...`,
   is verified at the installation (accepted and journaled); a changed body, or a header that claims the
   loopback door, changes nothing;
2. the run's API, the outposts' door and the owner's sign-in answer 404 on that hostname, at the edge and,
   when a request got past it, at the API;
3. the readiness item `webhooks-reachable` is `done` when the probe of the relay hostname finds the chat door
   answering and the run's API closed, `todo` when nothing answers there (an agent asleep, no route), and
   `todo` when the run's API, the owner's sign-in or the outposts' door answers; it exists only in
   the personal posture with an https `public_url`.

It does NOT prove: the relay, the agent or TLS (`test_relay_end_to_end.py` carries a real phone through them),
Slack's own delivery, or that the API container can reach its own relay hostname in the bundle.
"""

from __future__ import annotations

import fnmatch
import hashlib
import hmac
import json
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

CADDYFILE = Path(__file__).resolve().parents[2] / "deploy" / "personal" / "Caddyfile.relay"
HOST = "me.relay.example"
ORG = "/api/v1/orgs/northwind"
TEAM = "T0NORTH"
SECRET = "8f742231b10e8888abcd99yyyzzz85a5"  # Slack's documentation example, not a credential
DOOR = "/api/v1/webhooks/chat/northwind/slack-main"
INTERNAL = (
    "/api/v1/internal/runs/r1/events",
    "/Api/V1/Internal/runs/r1/events",
    "/outposts/v1/poll",
    "/api/v1/auth/owner",
    "/auth/owner",
)


def _matcher(name: str) -> list[str]:
    line = next(ln for ln in CADDYFILE.read_text().splitlines() if re.match(rf"\s*@{name}\s+path\s", ln))
    return line.split()[2:]


def _listener_header() -> tuple[str, str] | None:
    """The listener's `request_header` directive, as the file says it (None when it has none)."""
    found = [ln.split() for ln in CADDYFILE.read_text().splitlines() if re.match(r"\s*request_header\s", ln)]
    assert len(found) <= 1, found
    return (found[0][1], found[0][2]) if found else None


class Edge(httpx.AsyncBaseTransport):
    """`Caddyfile.relay` as Caddy answers it: the listener's door header, the 404 handler, the API handler;
    anything else is the console, which this file does not run (a 404 of its own, no problem document)."""

    def __init__(self, app: Any) -> None:
        self.api = ASGITransport(app=app)
        self.closed = _matcher("loopback_only")
        self.routed = _matcher("api")
        self.door = _listener_header()

    def _matches(self, patterns: list[str], path: str) -> bool:
        return any(fnmatch.fnmatchcase(path.lower(), p.lower()) for p in patterns)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if self._matches(self.closed, path):
            return httpx.Response(404)
        if not self._matches(self.routed, path):
            return httpx.Response(404, text="console")
        if self.door is not None:
            request.headers[self.door[0]] = self.door[1]
        return await self.api.handle_async_request(request)


def sign(body: bytes, *, secret: str = SECRET) -> dict[str, str]:
    stamp = int(time.time())
    digest = hmac.new(secret.encode(), b"v0:" + str(stamp).encode() + b":" + body, hashlib.sha256).hexdigest()
    return {
        "X-Slack-Request-Timestamp": str(stamp),
        "X-Slack-Signature": f"v0={digest}",
        "Content-Type": "application/json",
    }


def delivery(event_id: str) -> bytes:
    return json.dumps(
        {
            "team_id": TEAM,
            "type": "event_callback",
            "event_id": event_id,
            "event_time": int(time.time()),
            "authorizations": [{"team_id": TEAM, "user_id": "U0BOT", "is_bot": True}],
            "event": {
                "type": "app_mention",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "hello",
                "channel": "C1",
            },
        }
    ).encode()


async def _outcomes() -> list[str]:
    from tranibor_api.db.models import ChatEventRecord
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return [r.outcome for r in (await session.execute(select(ChatEventRecord))).scalars()]


@pytest.fixture
async def installation(
    client: AsyncClient, admin: str, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    """An organisation with a Slack connector, then the application switched to the personal posture with a
    relay hostname, as `tranibor local relay enable` leaves it."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services import readiness

    made = await client.post(
        f"{ORG}/connectors",
        json={
            "name": "slack-main",
            "kind": "chat",
            "type": "slack",
            "config": {"team_id": TEAM},
            "secret_values": {"signing_secret": SECRET},
            "allow_egress": True,
        },
    )
    assert made.status_code == 201, made.text
    # FastAPI (0.165) builds every route's dependant on the first request that matches no route, once
    # per application: about 1 s here, over 5 s on a CI runner loaded by four workers and coverage, where
    # the probe then read "no answer within 5 s" (main, 2026-12-10). A process pays it once, at its first
    # 404; each test builds a new application, so the fixture pays it here and the probe keeps its
    # production deadline.
    assert (await client.get("/api/v1/no-such-route")).status_code == 404
    monkeypatch.setenv("TRANIBOR_ENV", "personal")
    monkeypatch.setenv("TRANIBOR_DEV_LOGIN_ENABLED", "false")
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", f"https://{HOST}")
    reset_settings_cache()
    readiness.forget_webhook_probe()
    yield client._transport.app  # type: ignore[attr-defined]
    readiness.PROBE_TRANSPORT = None
    readiness.forget_webhook_probe()
    reset_settings_cache()


@pytest.fixture
async def phone(installation: Any) -> AsyncIterator[AsyncClient]:
    """A client at the relay hostname: the edge, then the API."""
    async with AsyncClient(transport=Edge(installation), base_url=f"https://{HOST}") as http:
        yield http


async def test_a_signed_delivery_through_the_relay_is_verified_at_the_installation(
    phone: AsyncClient,
) -> None:
    body = delivery("Ev1")
    # The client claims the loopback door: the listener replaces it; the delivery is verified all the same.
    accepted = await phone.post(DOOR, content=body, headers={**sign(body), "X-Tranibor-Door": "loopback"})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json() == {"status": "accepted"}
    assert await _outcomes() == ["unmatched"]
    # A changed body, a wrong secret: refused at the installation, which holds the secret.
    changed = await phone.post(DOOR, content=body + b" ", headers=sign(body))
    wrong = await phone.post(DOOR, content=body, headers=sign(body, secret="not-the-secret"))
    assert (changed.status_code, wrong.status_code) == (401, 401)
    assert (await _outcomes()).count("refused") == 1  # the second refusal is collapsed within the minute


def test_the_listener_sets_the_relay_door_header_over_the_client_s() -> None:
    assert _listener_header() == ("X-Tranibor-Door", "relay")


async def test_the_run_s_api_the_outposts_and_the_owner_stay_404_through_the_relay(
    installation: Any, phone: AsyncClient
) -> None:
    for path in INTERNAL:
        assert (await phone.get(path)).status_code == 404, path
    # A request that got past the edge (a misrouted one) is refused by the API for its door.
    async with AsyncClient(transport=ASGITransport(app=installation), base_url="http://api") as direct:
        for path in INTERNAL:
            reply = await direct.get(path, headers={"X-Tranibor-Door": "relay"})
            assert reply.status_code == 404, path


async def test_the_readiness_item_says_whether_a_delivery_would_arrive(
    installation: Any, phone: AsyncClient
) -> None:
    from tranibor_api.services import readiness

    readiness.PROBE_TRANSPORT = Edge(installation)
    fact = await readiness.probe_webhook_reach(HOST)
    (done,) = readiness.item_webhook_reach(_facts(fact))
    assert (fact.reached, fact.internal_open) == (True, False)
    assert (done.id, done.state) == ("webhooks-reachable", "done")

    # An agent asleep: the relay closes the connection, nothing answers.
    readiness.forget_webhook_probe()
    readiness.PROBE_TRANSPORT = httpx.MockTransport(_refuse)
    asleep = await readiness.probe_webhook_reach(HOST)
    (todo,) = readiness.item_webhook_reach(_facts(asleep))
    assert (todo.state, asleep.reached) == ("todo", False)
    assert "ConnectError" in todo.detail and "tranibor local relay status" in todo.detail

    # An edge that sends everything to the console: a 404 that is not this API's.
    readiness.forget_webhook_probe()
    readiness.PROBE_TRANSPORT = httpx.MockTransport(lambda r: httpx.Response(404, text="console"))
    console = await readiness.probe_webhook_reach(HOST)
    assert readiness.item_webhook_reach(_facts(console))[0].state == "todo"

    # An edge that lets the run's API through: the item is `todo` even though webhooks arrive.
    readiness.forget_webhook_probe()
    api = ASGITransport(app=installation)

    async def open_edge(request: httpx.Request) -> httpx.Response:
        request.headers["X-Tranibor-Door"] = "loopback"
        return await api.handle_async_request(request)

    readiness.PROBE_TRANSPORT = _Fn(open_edge)
    leaky = await readiness.probe_webhook_reach(HOST)
    (leak,) = readiness.item_webhook_reach(_facts(leaky))
    assert (leaky.reached, leaky.internal_open, leak.state) == (True, True, "todo")
    assert "reachable from the internet" in leak.detail

    # An edge that lets only the outposts' door through (where outposts are enrolled): it answers 401.
    readiness.forget_webhook_probe()

    async def outposts_only(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/outposts"):
            # The door's own refusal of an unsigned poll (it is mounted only when TRANIBOR_OUTPOSTS is on,
            # which this application does not set: a 404 there would hide the leak this case simulates).
            return httpx.Response(401)
        return await Edge(installation).handle_async_request(request)

    readiness.PROBE_TRANSPORT = _Fn(outposts_only)
    door = await readiness.probe_webhook_reach(HOST)
    assert (door.reached, door.internal_open) == (True, True)
    assert readiness.item_webhook_reach(_facts(door))[0].state == "todo"


async def test_a_hanging_relay_costs_one_bounded_probe_shared_by_concurrent_loads(
    installation: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from tranibor_api.services import readiness

    calls = 0

    async def hang(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(30)
        return httpx.Response(404)

    monkeypatch.setattr(readiness, "PROBE_TIMEOUT", 0.3)
    readiness.PROBE_TRANSPORT = _Fn(hang)
    started = asyncio.get_running_loop().time()
    facts = await asyncio.gather(*(readiness.probe_webhook_reach(HOST) for _ in range(5)))
    elapsed = asyncio.get_running_loop().time() - started
    assert elapsed < 1.0, f"the probe is not bounded as a whole: {elapsed:.1f} s"
    assert calls == len(readiness.INTERNAL_PROBES) + 1, "concurrent loads each launched their own probe"
    assert all(not f.reached and "no answer" in (f.error or "") for f in facts)
    # The answer is cached: a later load does not probe again.
    await readiness.probe_webhook_reach(HOST)
    assert calls == len(readiness.INTERNAL_PROBES) + 1


async def test_the_readiness_of_a_project_carries_the_item_only_for_a_personal_relay_host(
    installation: Any, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services import readiness

    assert readiness.relay_host(f"https://{HOST}", "personal") == HOST
    assert readiness.relay_host(f"https://{HOST}", "prod") is None  # not a personal installation
    assert readiness.relay_host("http://127.0.0.1:3000", "personal") is None  # no relay enabled
    assert readiness.relay_host("", "personal") is None
    assert readiness.relay_host("http://me.relay.example", "personal") is None  # http, a public name
    assert readiness.item_webhook_reach(_facts(None)) == []

    # Through the readiness of the project: the personal posture, the relay host, the probe going to the edge.
    readiness.PROBE_TRANSPORT = Edge(installation)
    facts = await _load(project["id"])
    assert facts.webhook_reach is not None and facts.webhook_reach.reached
    ids = {i.id: i.state for i in readiness.evaluate(facts).items}
    assert ids["webhooks-reachable"] == "done"

    # The same installation on its loopback door only (no relay hostname): no item, and no probe.
    readiness.forget_webhook_probe()
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", "http://127.0.0.1:3000")
    reset_settings_cache()
    alone = await _load(project["id"])
    assert alone.webhook_reach is None
    assert "webhooks-reachable" not in {i.id for i in readiness.evaluate(alone).items}

    # A public name over http: no item either.
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", f"http://{HOST}")
    reset_settings_cache()
    plain = await _load(project["id"])
    assert plain.webhook_reach is None


async def test_the_probe_is_cached_for_a_minute(installation: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.services import readiness

    calls: list[str] = []

    def count(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(404)

    readiness.PROBE_TRANSPORT = httpx.MockTransport(count)
    now = [1000.0]
    monkeypatch.setattr(readiness.time, "monotonic", lambda: now[0])
    first = await readiness.probe_webhook_reach(HOST)
    round_size = len(calls)
    assert round_size == 1 + len(readiness.INTERNAL_PROBES)
    assert await readiness.probe_webhook_reach(HOST) is first
    now[0] += readiness.PROBE_TTL - 1
    await readiness.probe_webhook_reach(HOST)
    assert len(calls) == round_size  # still cached
    now[0] += 2
    await readiness.probe_webhook_reach(HOST)
    assert len(calls) == 2 * round_size  # expired: a second round
    await readiness.probe_webhook_reach("other.relay.example")
    assert len(calls) == 3 * round_size  # another host is not served from the cache


async def _load(project_id: str) -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import readiness

    async with session_scope() as session:
        project = (await session.execute(select(Project).where(Project.id == project_id))).scalar_one()
        return await readiness.load_facts(session, project, "northwind")


class _Fn(httpx.AsyncBaseTransport):
    def __init__(self, fn: Any) -> None:
        self.fn = fn

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self.fn(request)


def _refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("the relay closed the connection", request=request)


def _facts(reach: Any) -> Any:
    from datetime import UTC, datetime

    from tranibor_api.services.readiness import Facts
    from tranibor_contracts import ProjectConfig

    return Facts(
        slug="desk",
        status="active",
        provision_failure=None,
        config=ProjectConfig.model_validate({"slug": "desk", "org": "northwind"}),
        workflows=(),
        default_workflow=None,
        requirements=(),
        connectors={},
        provided=frozenset(),
        webhook_reach=reach,
        now=datetime(2026, 12, 6, tzinfo=UTC),
    )
