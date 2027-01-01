# SPDX-License-Identifier: Apache-2.0
"""The same project slug in two organisations has two workflows and two memories (S112-03).

`northwind` and `client-b` each have a project `devis`. Both file `DEVIS-1`: before, one interpreter
`wi-devis-DEVIS-1` was started, for the first, and the second's decisions were signalled to it. The memory
tenant was the bare slug too. What was stored before keeps its name; a name without the organisation is
used only once its workflow said whose it is.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from httpx import AsyncClient
from structlog.testing import capture_logs

from .conftest import login

ADMIN = "admin@northwind.dev"


@dataclass
class Side:
    org_id: str
    org: str
    project: str
    pid: str


async def _side(client: AsyncClient, org: str, slug: str) -> Side:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    created = await client.post(
        f"/api/v1/orgs/{org}/projects",
        json={"slug": slug, "name": slug, "config": {"slug": slug, "org": org}},
    )
    assert created.status_code == 201, created.text
    pid = str(created.json()["id"])
    put = await client.put(
        f"/api/v1/projects/{pid}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert put.status_code in {200, 201}, put.text
    async with session_scope() as session:
        org_id = (await session.execute(select(Organization.id).where(Organization.slug == org))).scalar_one()
    return Side(str(org_id), org, slug, pid)


@pytest.fixture
async def two_devis(client: AsyncClient, admin: str) -> AsyncIterator[tuple[Side, Side]]:
    """`devis` in `northwind` and in `client-b`, read by one administrator."""
    from tranibor_api import edition

    edition.declare(edition.ENTERPRISE)
    try:
        created = await client.post("/api/v1/orgs", json={"slug": "client-b", "name": "Client B"})
        assert created.status_code == 201, created.text
        await login(client, ADMIN)
        yield await _side(client, "northwind", "devis"), await _side(client, "client-b", "devis")
    finally:
        edition.reset()


def _fake() -> Any:
    from tranibor_api.temporal import FakeTemporal, get_temporal

    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    return fake


async def _file(client: AsyncClient, side: Side, **more: Any) -> dict[str, Any]:
    created = await client.post(f"/api/v1/projects/{side.pid}/work-items", json={"title": "A quote", **more})
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _row(item_id: str) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(WorkItem, item_id)


async def _store(item_id: str, workflow_id: str | None) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        (await session.get(WorkItem, item_id)).temporal_wf_id = workflow_id  # type: ignore[union-attr]


async def _ask(side: Side, item_id: str) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        session.add(
            HumanRequest(
                work_item_id=item_id,
                project_id=side.pid,
                kind="approval",
                payload={"summary": "Send?"},
                requested_at=utcnow(),
            )
        )


def _running(workflow_id: str, org_id: str | None) -> None:
    """A workflow that runs under `workflow_id`, with the memo its start wrote (`None`: an old one)."""
    fake = _fake()
    fake.started[workflow_id] = {}
    fake.memos[workflow_id] = org_id


def _signalled(workflow_id: str) -> list[str]:
    return [name for wid, name, _ in _fake().signals if wid == workflow_id]


# ───────────────────────── the workflows ─────────────────────────


async def test_the_same_slug_in_two_organisations_starts_two_interpreters(
    client: AsyncClient, two_devis: tuple[Side, Side]
) -> None:
    a, b = two_devis
    first, second = await _file(client, a), await _file(client, b)

    assert first["tracker_key"] == second["tracker_key"] == "DEVIS-1"
    assert first["temporal_wf_id"] == "wi-northwind/devis/DEVIS-1"
    assert second["temporal_wf_id"] == "wi-client-b/devis/DEVIS-1"
    fake = _fake()
    assert fake.started[first["temporal_wf_id"]]["work_item_id"] == first["id"]
    assert fake.started[second["temporal_wf_id"]]["work_item_id"] == second["id"]
    assert fake.memos[second["temporal_wf_id"]] == b.org_id


async def test_a_decision_reaches_the_workflow_of_its_own_organisation(
    client: AsyncClient, two_devis: tuple[Side, Side]
) -> None:
    a, b = two_devis
    first, second = await _file(client, a), await _file(client, b)
    await _ask(b, second["id"])

    answered = await client.post(f"/api/v1/work-items/{second['id']}/decisions", json={"kind": "approve"})

    assert answered.status_code == 202, answered.text
    assert _signalled(second["temporal_wf_id"]) == ["human_decision"]
    assert _signalled(first["temporal_wf_id"]) == []


def test_hyphens_do_not_make_two_names_meet() -> None:
    from tranibor_api.temporal import findings_id, interpreter_id, provisioning_id

    assert interpreter_id("a-b", "c", "K-1") != interpreter_id("a", "b-c", "K-1")
    assert findings_id("a-b", "c") != findings_id("a", "b-c")
    assert provisioning_id("a-b", "c") != provisioning_id("a", "b-c")


async def test_a_stored_name_of_another_organisation_is_never_used(
    client: AsyncClient, two_devis: tuple[Side, Side]
) -> None:
    """What the bug left: `client-b`'s work items store the names of `northwind`'s workflows."""
    a, b = two_devis
    theirs = [await _file(client, a) for _ in range(3)]
    ours = [await _file(client, b) for _ in range(3)]
    former = [f"wi-devis-DEVIS-{n}" for n in (1, 2, 3)]
    fake = _fake()
    for workflow_id, mine, other in zip(former, ours, theirs, strict=True):
        _running(workflow_id, a.org_id)
        await _store(mine["id"], workflow_id)
        await _store(other["id"], workflow_id)
        fake.gone.add(mine["temporal_wf_id"])  # nothing runs under the new name, as a real server answers
    _running("findings-devis", a.org_id)
    _running("prov-devis", a.org_id)

    # A decision: nothing to receive it, and the other's workflow receives nothing either.
    await _ask(b, ours[0]["id"])
    refused = await client.post(f"/api/v1/work-items/{ours[0]['id']}/decisions", json={"kind": "approve"})
    assert refused.status_code == 409, refused.text

    # A stop: the work item closes here, and the line says it never started.
    with capture_logs() as logs:
        stopped = await client.post(f"/api/v1/work-items/{ours[1]['id']}/actions", json={"action": "stop"})
    assert stopped.status_code == 202, stopped.text
    assert any(line["event"] == "workitem.never_started" for line in logs), logs
    row = await _row(ours[1]["id"])
    assert row.temporal_wf_id is None and row.start_held and row.closed_at is not None

    # An erasure: it cancels its own names only.
    assert (await client.delete(f"/api/v1/projects/{b.pid}")).status_code == 204
    erased = await client.post(f"/api/v1/projects/{b.pid}/erase", json={"confirm": "devis"})
    assert erased.status_code == 200, erased.text

    for workflow_id in [*former, "findings-devis", "prov-devis"]:
        assert _signalled(workflow_id) == [], workflow_id
        assert workflow_id not in fake.cancelled, workflow_id
    assert ours[2]["temporal_wf_id"] in fake.cancelled

    # The owner of those names keeps them.
    paused = await client.post(f"/api/v1/work-items/{theirs[0]['id']}/actions", json={"action": "pause"})
    assert paused.status_code == 202, paused.text
    assert _signalled(former[0]) == ["control"]


async def test_a_work_item_started_before_keeps_the_name_it_has(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """Stored or not: a work item whose interpreter runs under the former name is still reached."""
    stored = await _file(client, Side("", "northwind", "billing-api", project["id"]), start=False)
    unstored = await _file(client, Side("", "northwind", "billing-api", project["id"]), start=False)
    fake = _fake()
    names = [f"wi-billing-api-{item['tracker_key']}" for item in (stored, unstored)]
    for name in names:
        _running(name, None)  # an old workflow: no memo, and nobody else has this slug
    await _store(stored["id"], names[0])

    for item in (stored, unstored):
        paused = await client.post(f"/api/v1/work-items/{item['id']}/actions", json={"action": "pause"})
        assert paused.status_code == 202, paused.text

    if not (await _row(unstored["id"])).temporal_wf_id:
        started = await client.post(
            f"/api/v1/work-items/{unstored['id']}/actions", json={"action": "mark_agent_ready"}
        )
        assert started.status_code == 202, started.text
    assert [_signalled(name) for name in names] == [["control"], ["control"]]
    assert (await _row(stored["id"])).temporal_wf_id == names[0]
    assert (await _row(unstored["id"])).temporal_wf_id == names[1], "no second interpreter beside the first"
    assert not [wid for wid in fake.started if wid.startswith("wi-northwind/")]


async def test_the_relay_and_the_catch_up_leave_another_organisation_s_name_to_a_person(
    client: AsyncClient, two_devis: tuple[Side, Side]
) -> None:
    from tranibor_api.services.work_item_relay import start_unstarted_work_items
    from tranibor_orchestrator.activities.tracker import reconcile_tracker
    from tranibor_orchestrator.train_client import clear_fake_signals, fake_starts

    a, b = two_devis
    await _file(client, a)
    second = await _file(client, b)
    fake = _fake()
    _running("wi-devis-DEVIS-1", a.org_id)
    await _store(second["id"], "wi-devis-DEVIS-1")
    del fake.started[second["temporal_wf_id"]]
    clear_fake_signals()

    from datetime import timedelta

    assert second["id"] not in await start_unstarted_work_items(grace=timedelta(0))
    row = await _row(second["id"])
    assert row.temporal_wf_id is None and row.start_held

    await reconcile_tracker({"project_slug": "devis", "project_org_id": b.org_id})
    assert not fake_starts(), "starting by itself what somebody filed long ago would surprise"
    assert second["temporal_wf_id"] not in fake.started


async def test_a_finding_s_work_item_gets_its_name_from_the_activity(
    client: AsyncClient, two_devis: tuple[Side, Side]
) -> None:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import interpreter_id
    from tranibor_orchestrator.activities.findings import triage_finding

    _, b = two_devis
    async with session_scope() as session:
        finding = Finding(
            project_id=b.pid,
            type="bug",
            severity="high",
            title="The total is wrong",
            evidence="line 3",
            estimate="S",
            status="pending",
        )
        session.add(finding)

    outcome = await triage_finding({"project_slug": "devis", "finding_id": finding.id})

    assert outcome["agent_ready"], outcome
    key = outcome["work_item_key"]
    assert outcome["workflow_id"] == interpreter_id("client-b", "devis", key)
    assert outcome["org_id"] == b.org_id
    assert (await _row(outcome["work_item_id"])).temporal_wf_id == outcome["workflow_id"]


# ───────────────────────── the memories ─────────────────────────


@pytest.fixture(params=["ecphoria", "lexical"])
def real_memory(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """The real memory adapter, in both processes, under the other fakes; Ecphoria's server is faked, one
    store per tenant, as it is."""
    from tranibor_adapters import registry
    from tranibor_adapters.memory.ecphoria import TENANT_HEADER, EcphoriaMemory

    kind = str(request.param)
    stores: dict[str, list[dict[str, Any]]] = {}

    async def server(self: Any, method: str, path: str, *, project: str, timeout: float, **kw: Any) -> Any:
        rows = stores.setdefault(self._headers(project)[TENANT_HEADER], [])
        if path == "/api/v1/memories/search":
            return {"results": [{"memory": row, "score": 1.0} for row in rows]}
        rows.append({"id": str(len(rows) + 1), **kw["json"]})
        return {"id": str(len(rows))}

    monkeypatch.setattr(EcphoriaMemory, "_request", server)
    monkeypatch.setattr(
        registry, "BUILT_UNDER_FAKES", registry.BUILT_UNDER_FAKES | {("memory", kind), ("memory", "fake")}
    )
    monkeypatch.setattr(registry, "default_memory_type", lambda: kind)
    built = registry.AdapterSet.from_connectors.__func__

    def from_connectors(cls: Any, connectors: dict[str, dict[str, Any]]) -> Any:
        adapters = built(cls, connectors)
        # What `from_connectors` gives a project without a memory connector.
        spec = connectors.get("memory") or {"config": {"org": registry.EVERY_ORG}}
        # As the real one does: what the platform sets for a project is not read from its row (TRANIBOR-9).
        config = registry.without_project_deployment_fields("memory", spec.get("config"))
        adapters.memory = registry.build("memory", spec.get("type", kind), config)
        return adapters

    monkeypatch.setattr(registry.AdapterSet, "from_connectors", classmethod(from_connectors))
    return kind


async def _alert(side: Side, service: str) -> None:
    from tranibor_orchestrator.activities.memory import ingest_alert

    labels = {"service": service, "alertname": f"down-{service}", "severity": "high"}
    done = await ingest_alert(
        {
            "project_slug": side.project,
            "project_org_id": side.org_id,
            "event": {"delivery_id": f"alert-{service}", "payload": {"labels": labels}},
        }
    )
    assert done == {"ingested": True}


async def _recall(client: AsyncClient, side: Side) -> str:
    found = await client.get(f"/api/v1/projects/{side.pid}/memory/search", params={"q": "alerte down"})
    assert found.status_code == 200, found.text
    return " ".join(row["content"] for row in found.json())


async def test_two_projects_of_one_slug_have_two_memories(
    client: AsyncClient, two_devis: tuple[Side, Side], real_memory: str
) -> None:
    a, b = two_devis
    await _alert(a, "north")
    await _alert(b, "south")

    mine, theirs = await _recall(client, a), await _recall(client, b)

    assert "down-north" in mine and "down-south" not in mine, mine
    assert "down-south" in theirs and "down-north" not in theirs, theirs


async def test_a_tenant_stored_on_a_project_is_read_by_nobody_and_the_organisation_s_is_read(
    client: AsyncClient, two_devis: tuple[Side, Side], real_memory: str
) -> None:
    from tranibor_api.db.models import Connector, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_access import global_adapter, project_adapter
    from tranibor_orchestrator.activities.base import load_project

    if real_memory != "ecphoria":
        pytest.skip("only Ecphoria has tenants")
    a, _ = two_devis
    declared = await client.post(
        "/api/v1/orgs/northwind/connectors",
        json={
            "name": "memory",
            "kind": "memory",
            "type": "ecphoria",
            "config": {"tenant": "the-organisation-s"},
        },
    )

    assert declared.status_code == 201, declared.text
    async with session_scope(orgs="*") as session:
        # A row stored before the declaration refused it (TRANIBOR-9): the API no longer writes one.
        session.add(
            Connector(project_id=a.pid, kind="memory", type="ecphoria", config={"tenant": "shared-by-choice"})
        )
        await session.flush()
        bundle = await load_project(session, a.pid)
        api = await project_adapter(session, bundle.project, a.org)
        organisation = await session.get(Organization, a.org_id)
        assert organisation is not None
        everyone = await global_adapter(session, organisation)

    for memory in (bundle.adapters.memory, api):
        assert memory.tenant is None and memory.project_tenant == f"{a.org_id}.devis"
    assert everyone.tenant == "the-organisation-s"


async def test_a_new_project_s_tenant_is_its_own_and_a_shared_one_is_said(
    client: AsyncClient, two_devis: tuple[Side, Side]
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_access import warn_of_shared_tenants

    a, b = two_devis
    async with session_scope() as session:
        rows = [await session.get(Project, side.pid) for side in (a, b)]
        assert [row.memory_tenant for row in rows] == [f"{a.org_id}.devis", f"{b.org_id}.devis"]  # type: ignore[union-attr]
        with capture_logs() as quiet:
            await warn_of_shared_tenants(session)
        assert not quiet
        for row in rows:
            row.memory_tenant = "devis"  # type: ignore[union-attr]  # as the migration leaves them
        await session.flush()
        with capture_logs() as logs:
            await warn_of_shared_tenants(session)

    (line,) = logs
    assert line["event"] == "memory.tenant_shared" and line["log_level"] == "warning"
    assert sorted(line["projects"]) == sorted([a.pid, b.pid])


def test_an_agent_s_own_memory_is_not_its_project_s() -> None:
    from tranibor_adapters.memory.ecphoria import TENANT_HEADER, EcphoriaMemory

    def tenants(adapter: EcphoriaMemory) -> list[str]:
        names = ("devis", "devis#agent:scribe", "devis#memory:notes")
        served = [adapter.mcp_server(n, writes=True).scope_arguments["tenant_id"] for n in names]
        assert served == [adapter._headers(n)[TENANT_HEADER] for n in names]
        return served

    assert tenants(EcphoriaMemory("http://m", project_tenant="o1.devis")) == [
        "o1.devis",
        "o1.devis#agent:scribe",
        "o1.devis",
    ]
    # A tenant an administrator configured holds them all, told apart by their namespace, as before.
    assert tenants(EcphoriaMemory("http://m", tenant="acme", project_tenant="o1.devis")) == ["acme"] * 3
    # A project made before: its slug, so no memory moves.
    assert tenants(EcphoriaMemory("http://m", project_tenant="devis")) == [
        "devis",
        "devis#agent:scribe",
        "devis",
    ]


async def test_a_project_s_workflows_are_found_after_its_organisation_is_renamed(
    client: AsyncClient, two_devis: tuple[Side, Side]
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import (
        findings_id,
        former_findings_id,
        former_provisioning_id,
        provisioning_id,
        workflow_of_project,
    )

    a, b = two_devis
    old = (findings_id("northwind", "devis"), provisioning_id("northwind", "devis"))
    theirs = findings_id("client-b", "devis")
    for workflow_id in old:
        _running(workflow_id, a.org_id)
    _running(theirs, b.org_id)
    renamed = await client.patch("/api/v1/orgs/northwind", json={"slug": "trust"})
    assert renamed.status_code == 200, renamed.text

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, a.pid)
    assert project is not None
    found = (
        await workflow_of_project(findings_id("trust", "devis"), former_findings_id("devis"), project),
        await workflow_of_project(
            provisioning_id("trust", "devis"), former_provisioning_id("devis"), project
        ),
    )
    assert found == old

    assert (await client.delete(f"/api/v1/projects/{a.pid}")).status_code == 204
    erased = await client.post(f"/api/v1/projects/{a.pid}/erase", json={"confirm": "devis"})
    assert erased.status_code == 200, erased.text
    assert set(old) <= set(_fake().cancelled) and theirs not in _fake().cancelled
