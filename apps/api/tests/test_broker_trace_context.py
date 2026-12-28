"""The broker carries the run's W3C trace context to the connector it calls (ADR 0169 §6).

A tool call must be found in the called system's logs: the connector receives a `traceparent` whose
trace id is the run's (derived from the run id, ADR 0018), on a read, on a job step's call and on the
governed write an action plays; `tool.called` records that trace id. With tracing on, the parent span
is the call's own `execute_tool` span; with it off, the run's stage span and the sampled flag clear.
Only trace identifiers travel: never the run token, never a credential, never a person.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from tranibor_core import telemetry

from .test_broker import _prepare, supplier  # noqa: F401  # the broker's fixture and its run

RUN = "run-courtier-1"
TRACEPARENT = re.compile(r"^00-(?P<trace>[0-9a-f]{32})-(?P<span>[0-9a-f]{16})-(?P<flags>0[01])$")


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    telemetry.configure_tracing("tranibor-api", exporter)
    yield exporter
    telemetry.shutdown_tracing()


def _tool_calls(server: Any) -> list[dict[str, str]]:
    """The headers of every `tools/call` request the fake server received."""
    return [headers for method, headers, _ in server.received if method == "tools/call"]


async def _called_events(run_id: str) -> list[dict[str, Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(Event).where(Event.type == "tranibor.tool.called"))).scalars()
        return [dict(e.payload) for e in rows if e.subject == run_id]


async def test_a_read_carries_the_runs_trace_id_and_the_event_records_it(
    client: AsyncClient,
    project: dict[str, Any],
    supplier: Any,  # noqa: F811
) -> None:
    base, headers = await _prepare(client, project, ["*"])

    response = await client.post(
        f"{base}/fournisseur__suivi_commande", headers=headers, json={"numero": "42"}
    )

    assert response.status_code == 200, response.text
    (sent,) = _tool_calls(supplier)
    match = TRACEPARENT.match(sent["traceparent"])
    assert match, sent
    trace_id, stage_span = telemetry.run_trace_ids(RUN)
    assert match["trace"] == f"{trace_id:032x}", "the run's own trace id"
    assert match["span"] == f"{stage_span:016x}", "tracing is off: the run's stage span is the parent"
    assert match["flags"] == "00", "nothing is exported, so the parent is not declared sampled"
    assert "tracestate" not in sent
    (event,) = await _called_events(RUN)
    assert event["trace_id"] == match["trace"], "what the operator searches the remote logs for"


async def test_only_the_tool_call_carries_it_and_nothing_secret_rides_along(
    client: AsyncClient,
    project: dict[str, Any],
    supplier: Any,  # noqa: F811
) -> None:
    base, headers = await _prepare(client, project, ["*"])
    run_token = headers["Authorization"].removeprefix("Bearer ")
    assert (await client.post(f"{base}/fournisseur__stock", headers=headers, json={})).status_code == 200

    for method, received, _ in supplier.received:
        assert ("traceparent" in received) == (method == "tools/call"), method
        assert received["authorization"] == "Bearer cle-fournisseur", "the connector's own key, untouched"
        assert run_token not in str(received)
    (sent,) = _tool_calls(supplier)
    assert set(sent) & {"idempotency-key", "x-tranibor-user", "x-forwarded-user"} == set()


async def test_with_tracing_on_the_parent_is_the_calls_execute_tool_span(
    client: AsyncClient,
    project: dict[str, Any],
    supplier: Any,  # noqa: F811
    spans: InMemorySpanExporter,
) -> None:
    base, headers = await _prepare(client, project, ["*"])

    assert (await client.post(f"{base}/fournisseur__stock", headers=headers, json={})).status_code == 200

    (span,) = [s for s in spans.get_finished_spans() if s.name.startswith("execute_tool")]
    (sent,) = _tool_calls(supplier)
    match = TRACEPARENT.match(sent["traceparent"])
    assert match
    assert span.context is not None
    assert match["trace"] == f"{span.context.trace_id:032x}"
    assert match["span"] == f"{span.context.span_id:016x}", "the remote's span is a child of our tool span"
    assert match["flags"] == "01"


async def test_a_job_steps_call_carries_it_like_an_agents(
    client: AsyncClient,
    project: dict[str, Any],
    supplier: Any,  # noqa: F811
) -> None:
    """ADR 0056: a job step reaches the connector through the same route; it must be as traceable."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    await _prepare(client, project, ["*"])
    async with session_scope() as session:
        template = await session.get(Run, RUN)
        assert template is not None
        session.add(
            Run(
                id="run-job-trace",
                work_item_id=template.work_item_id,
                project_id=project["id"],
                stage_role="snapshot",
                transition_id="t-snapshot",
                status="running",
                backend="job",
                stage_input={"job": {"command": ["x"], "tools": {"fournisseur": ["stock"]}}},
            )
        )
    token = mint_run_token(
        "run-job-trace", project_slug="billing-api", work_item_key="northwind/x#1", ttl_minutes=30
    )

    call = await client.post(
        "/api/v1/internal/runs/run-job-trace/tools/fournisseur__stock",
        headers={"Authorization": f"Bearer {token}"},
        json={},
    )

    assert call.status_code == 200, call.text
    (sent,) = _tool_calls(supplier)
    match = TRACEPARENT.match(sent["traceparent"])
    assert match
    assert match["trace"] == f"{telemetry.run_trace_ids('run-job-trace')[0]:032x}"
    (event,) = await _called_events("run-job-trace")
    assert event["trace_id"] == match["trace"]


async def test_a_call_that_did_not_leave_records_no_trace_id(
    client: AsyncClient,
    project: dict[str, Any],
    supplier: Any,  # noqa: F811
) -> None:
    """Under approval the call only proposes an action: nothing was sent, so no trace id is claimed."""
    base, headers = await _prepare(client, project, ["*"])

    proposed = await client.post(f"{base}/fournisseur__commander_poste", headers=headers, json={})

    assert proposed.json()["status_code"] == 202
    assert _tool_calls(supplier) == []
    (event,) = await _called_events(RUN)
    assert "trace_id" not in event


async def test_a_governed_write_carries_the_trace_and_a_key_stable_across_retries(
    client: AsyncClient,
    project: dict[str, Any],
    supplier: Any,  # noqa: F811
) -> None:
    """The action's effect is played by a workflow, later, possibly more than once: each delivery carries
    the run's trace id and the same `Idempotency-Key`, which a server may honour."""
    from sqlalchemy import select
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, _connector_call

    await _prepare(client, project, ["*"])
    params = {"connector": "fournisseur", "operation": "commander_poste", "arguments": {"modele": "x14"}}
    async with session_scope() as session:
        stored = (await session.execute(select(Project).where(Project.id == project["id"]))).scalar_one()
        action = Action(
            id="a-trace", project_id=project["id"], kind="x", title="t", status="approved", run_id=RUN
        )
        action.effects = [{"effect": "connector.call", "with": params}]
        action.decisions = [{"by": "ops@northwind.dev", "decision": "approve"}]
        for _ in range(2):  # the same effect, delivered twice
            await _connector_call(EffectContext(session, action, stored, key="a-trace:0"), dict(params))
        await _connector_call(EffectContext(session, action, stored, key="a-trace:1"), dict(params))

    first, again, other = _tool_calls(supplier)
    assert first["idempotency-key"] == again["idempotency-key"] == "a-trace:0"
    assert other["idempotency-key"] == "a-trace:1"
    for sent in (first, again, other):
        match = TRACEPARENT.match(sent["traceparent"])
        assert match and match["trace"] == f"{telemetry.run_trace_ids(RUN)[0]:032x}"


async def test_a_read_effect_carries_the_trace_but_no_idempotency_key(
    client: AsyncClient,
    project: dict[str, Any],
    supplier: Any,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, _connector_call

    await _prepare(client, project, ["*"])
    async with session_scope() as session:
        stored = (await session.execute(select(Project).where(Project.id == project["id"]))).scalar_one()
        action = Action(
            id="a-read", project_id=project["id"], kind="x", title="t", status="approved", run_id=RUN
        )
        await _connector_call(
            EffectContext(session, action, stored, key="a-read:0"),
            {"connector": "fournisseur", "operation": "stock", "arguments": {}},
        )

    (sent,) = _tool_calls(supplier)
    assert "traceparent" in sent and "idempotency-key" not in sent


def test_a_connector_at_an_outpost_is_not_claimed_to_have_received_a_trace() -> None:
    """An outpost's rendezvous has no field for a header: its `tool.called` must not say one was sent."""
    from tranibor_api.services.broker import trace_id_sent
    from tranibor_api.services.mcp_gateway import OUTPOST_TYPE

    run = SimpleNamespace(id=RUN)
    direct = SimpleNamespace(connector=SimpleNamespace(kind="mcp", type="mcp"))
    outpost = SimpleNamespace(connector=SimpleNamespace(kind="mcp", type=OUTPOST_TYPE))
    directory = SimpleNamespace(connector=SimpleNamespace(kind="directory", type="ldap"))

    assert trace_id_sent(direct, run) == f"{telemetry.run_trace_ids(RUN)[0]:032x}"  # type: ignore[arg-type]
    assert trace_id_sent(outpost, run) is None  # type: ignore[arg-type]
    assert trace_id_sent(directory, run) is None  # type: ignore[arg-type]
    assert trace_id_sent(direct, None) is None  # type: ignore[arg-type]
