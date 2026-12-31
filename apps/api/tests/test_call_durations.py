# SPDX-License-Identifier: Apache-2.0
"""How long calls take, on `/metrics` (S40-29): the API's requests, its calls to connectors, its MCP door."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api import call_durations
from tranibor_api.metrics import registry

from .conftest import login
from .kits.mcp_docs import rpc, token
from .test_broker import _prepare, supplier  # noqa: F401  # the broker's fixture and its run


def _count(series: str, **labels: str) -> float:
    return registry.get_sample_value(f"{series}_count", labels) or 0.0


def _calls(tool: str, origin: str, outcome: str) -> float:
    return _count(
        "tranibor_connector_call_seconds",
        connector="fournisseur",
        tool=tool,
        origin=origin,
        outcome=outcome,
    )


async def test_a_request_is_timed_under_its_route_never_its_address(client: AsyncClient) -> None:
    def seen(route: str) -> float:
        return _count("tranibor_http_request_seconds", method="GET", route=route)

    route = "/projects/{id}"  # as the router declares it, like `http_requests_total`
    known, unknown = seen(route), seen("unmatched")
    await client.get("/api/v1/projects/a-name-nobody-should-read")
    await client.get("/an-address-nobody-serves/a-name-nobody-should-read")
    assert (seen(route), seen("unmatched")) == (known + 1, unknown + 1)
    lines = (await client.get("/metrics")).text.splitlines()
    timed = [line for line in lines if line.startswith("tranibor_http_request_seconds")]
    assert timed and not [line for line in timed if "nobody" in line]


async def test_a_runs_call_and_an_approved_actions_are_told_apart(
    client: AsyncClient,
    project: dict[str, Any],
    supplier: Any,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, _connector_call

    base, headers = await _prepare(client, project, ["*"])
    by_run, by_action = _calls("stock", "run", "ok"), _calls("stock", "action", "ok")
    assert (await client.post(f"{base}/fournisseur__stock", headers=headers, json={})).status_code == 200
    assert (_calls("stock", "run", "ok"), _calls("stock", "action", "ok")) == (by_run + 1, by_action)

    async with session_scope() as session:
        stored = (await session.execute(select(Project).where(Project.id == project["id"]))).scalar_one()
        action = Action(id="a-timed", project_id=project["id"], kind="x", title="t", status="approved")
        await _connector_call(
            EffectContext(session, action, stored, key="a-timed:0"),
            {"connector": "fournisseur", "operation": "stock", "arguments": {}},
        )
    assert (_calls("stock", "run", "ok"), _calls("stock", "action", "ok")) == (by_run + 1, by_action + 1)


async def test_a_call_without_a_run_is_asks_and_its_failure_is_said(
    client: AsyncClient,
    project: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import nullcontext
    from types import SimpleNamespace

    from tranibor_api.services import broker, egress

    monkeypatch.setattr(egress, "egress_scope_for_org", lambda *_: nullcontext())
    tool: Any = SimpleNamespace(
        connector=SimpleNamespace(name="fournisseur", org_id="o-1"),
        operation=SimpleNamespace(name="stock"),
    )
    answers = {
        "ok": (200, {"content": []}),
        "error": (502, {"error": "fournisseur unreachable"}),
        "refused": (422, {"error": "no account", "type": broker.NOT_CONNECTED}),
    }
    for outcome, answer in answers.items():

        async def gives(*_: Any, _answer: Any = answer, **__: Any) -> Any:
            return _answer

        monkeypatch.setattr(broker, "_call", gives)
        before = _calls("stock", "ask", outcome)
        assert await broker.call(None, tool, {}) == answer  # type: ignore[arg-type]
        assert _calls("stock", "ask", outcome) == before + 1, outcome


async def test_the_doors_tools_are_timed_by_name_and_an_unknown_one_is_not(client: AsyncClient) -> None:
    def seen(tool: str, outcome: str = "ok") -> float:
        return _count("tranibor_mcp_tool_seconds", tool=tool, outcome=outcome)

    await login(client, "admin@northwind.dev")
    key = await token(client, "mcp:read")
    before = seen("list_projects")
    for name in ("list_projects", "a-name-anyone-may-invent"):
        assert (await rpc(client, key, "tools/call", {"name": name, "arguments": {}})).status_code == 200
    assert seen("list_projects") == before + 1
    assert "a-name-anyone-may-invent" not in (await client.get("/metrics")).text


async def test_an_exception_and_a_cancelled_call_are_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    before = {o: _calls("slow", "ask", o) for o in ("error", "cancelled")}
    with (
        pytest.raises(ValueError, match="broken"),
        call_durations.connector_call("fournisseur", "slow", "ask"),
    ):
        raise ValueError("broken")
    with (
        pytest.raises(asyncio.CancelledError),
        call_durations.connector_call("fournisseur", "slow", "ask"),
    ):
        raise asyncio.CancelledError
    assert {o: _calls("slow", "ask", o) - n for o, n in before.items()} == {"error": 1, "cancelled": 1}


def test_a_connector_with_many_tools_does_not_grow_the_series_without_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(call_durations, "_seen", set())
    monkeypatch.setattr(call_durations, "MOST_TOOLS", 2)
    named = [call_durations._named("c", tool) for tool in ("a", "b", "z", "a")]
    assert named == ["a", "b", call_durations.OTHER, "a"]


def test_the_types_of_a_refusal_are_those_the_broker_answers() -> None:
    from tranibor_api.services import broker, member_secrets

    assert {broker.NOT_CONNECTED, broker.UNAVAILABLE, member_secrets.MISSING} < call_durations.REFUSED_TYPES
