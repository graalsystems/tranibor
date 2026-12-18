"""Erasing a project for good (ADR 0313): `POST /projects/{id}/erase`.

Archiving (`DELETE /projects/{id}`) stops a project and keeps everything. Erasing removes it: its work items
and their files, its settings and secrets, what named it by its slug; its spend stays as the organisation's,
and its slug is never given again.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.storage import FakeObjectStore


@pytest.fixture
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api import object_store as module

    before = module._store
    fake = FakeObjectStore()
    module._store = fake
    yield fake
    module._store = before


async def _archived(client: AsyncClient, slug: str) -> dict[str, Any]:
    created = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": slug, "name": slug.title(), "config": {"slug": slug, "org": "northwind"}},
    )
    assert created.status_code == 201, created.text
    assert (await client.delete(f"/api/v1/projects/{created.json()['id']}")).status_code == 204
    return dict(created.json())


async def _fill(project: dict[str, Any], store: FakeObjectStore) -> dict[str, str]:
    """An open work item with one file output, a cost line, a budget alert and a sealed secret."""
    from tranibor_api.db.models import (
        ArtifactRecord,
        BudgetAlert,
        CostLedger,
        KnowledgeBase,
        KnowledgeGrant,
        Project,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Project.org_id).where(Project.id == project["id"]))
        ).scalar_one()
        item = WorkItem(project_id=project["id"], tracker_key="OLD-1", title="old", state="doing")
        session.add(item)
        await session.flush()
        key = f"orgs/{org_id}/work-items/{item.id}/artifacts/report/0"
        await store.put(key, b"%PDF", "application/pdf")
        session.add(
            ArtifactRecord(
                org_id=org_id, work_item_id=item.id, name="report", version=1, type="report", kind="file",
                media_type="application/pdf", digest="sha256:0", size=4, storage_key=key, run_id="r",
            )
        )  # fmt: skip
        line = CostLedger(
            project_id=project["id"], work_item_id=item.id, cost_usd=1.25, model="m", ts=datetime.now(UTC)
        )
        session.add(line)
        session.add(
            BudgetAlert(
                org_id=org_id, scope="project", subject=project["slug"], period="day",
                period_key="2026-12-17", threshold=80,
            )
        )  # fmt: skip
        base = KnowledgeBase(
            org_id=org_id, slug=f"{project['slug']}-kb", name="KB", scope="projects",
            projects=[project["slug"], "other"], owner_project=project["slug"],
        )  # fmt: skip
        session.add(base)
        await session.flush()
        session.add(
            KnowledgeGrant(
                org_id=org_id, knowledge_base_id=base.id, subject_type="project", subject=project["slug"],
                role="viewer",
            )
        )  # fmt: skip
        await get_secret_store().put(
            session, org_id, f"project/{project['slug']}/github/token", "t0k3n", None
        )
        await session.flush()
        return {"item": item.id, "file": key, "cost": line.id, "org": org_id, "base": base.id}


def _erase(client: AsyncClient, project: dict[str, Any], confirm: str | None = None) -> Any:
    return client.post(
        f"/api/v1/projects/{project['id']}/erase", json={"confirm": confirm or project["slug"]}
    )


async def test_erasing_removes_the_project_and_its_files_and_keeps_its_spend(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import (
        AuditLog,
        BudgetAlert,
        CostLedger,
        ErasedProject,
        KnowledgeBase,
        KnowledgeGrant,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store
    from tranibor_api.temporal import get_temporal

    project = await _archived(client, "old-probe")
    filled = await _fill(project, store)

    erased = await _erase(client, project)

    assert erased.status_code == 200, erased.text
    body = erased.json()
    assert body["slug"] == "old-probe"
    assert (body["work_items"], body["artifacts"], body["cost_lines_kept"], body["secrets"]) == (1, 1, 1, 1)
    assert body["knowledge_grants"] == 1
    assert (await client.get(f"/api/v1/projects/{project['id']}")).status_code == 404
    assert filled["file"] not in store.objects, "the file goes with its work item"
    assert "wi-old-probe-OLD-1" in get_temporal().cancelled, "what still ran is cancelled"
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(WorkItem).where(WorkItem.id == filled["item"]))).first() is None
        line = (await session.execute(select(CostLedger).where(CostLedger.id == filled["cost"]))).scalar_one()
        assert (line.project_id, line.org_id, line.work_item_id) == (None, filled["org"], None)
        assert line.cost_usd == 1.25, "the month's spend does not drop"
        assert (await session.execute(select(BudgetAlert))).first() is None
        assert (await session.execute(select(KnowledgeGrant))).first() is None, "no grant names it any more"
        base = (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.id == filled["base"]))
        ).scalar_one()
        assert (base.projects, base.owner_project) == (["other"], None), "the base stays, without it"
        assert await get_secret_store().meta(session, filled["org"], ["project/old-probe/github/token"]) == {}
        kept = (await session.execute(select(ErasedProject))).scalar_one()
        assert (kept.slug, kept.project_id, kept.name) == ("old-probe", project["id"], "Old-Probe")
        audit = (
            await session.execute(select(AuditLog.payload).where(AuditLog.action == "project.erase"))
        ).scalar_one()
        assert audit["work_items"] == 1 and audit["cost_lines_kept"] == 1


async def test_an_erased_slug_is_not_given_again(client: AsyncClient, admin: str) -> None:
    project = await _archived(client, "reused")
    assert (await _erase(client, project)).status_code == 200

    again = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "reused", "name": "Reused", "config": {"slug": "reused", "org": "northwind"}},
    )

    assert again.status_code == 409
    assert "erased" in again.text


async def test_only_an_archived_project_is_erased_and_only_by_its_repeated_slug(
    client: AsyncClient, admin: str
) -> None:
    created = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "alive", "name": "Alive", "config": {"slug": "alive", "org": "northwind"}},
    )
    project = dict(created.json())

    assert (await _erase(client, project)).status_code == 409, "archive it first"
    assert (await client.delete(f"/api/v1/projects/{project['id']}")).status_code == 204
    assert (await _erase(client, project, confirm="other")).status_code == 422
    assert (await client.get(f"/api/v1/projects/{project['id']}")).status_code == 200, "nothing went"


async def test_erasing_needs_a_recent_sign_in(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import freshness

    project = await _archived(client, "stale")
    later = time.time() + 16 * 60
    monkeypatch.setattr(freshness.time, "time", lambda: later)

    refused = await _erase(client, project)

    assert refused.status_code == 401 and refused.json()["errors"][0]["error"] == "step_up_required"
    monkeypatch.undo()
    assert (await client.get(f"/api/v1/projects/{project['id']}")).status_code == 200


async def test_a_store_that_keeps_a_file_erases_nothing(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    project = await _archived(client, "kept")
    filled = await _fill(project, store)
    store.fail_next()

    refused = await _erase(client, project)

    assert refused.status_code == 502, refused.text
    assert (await client.get(f"/api/v1/projects/{project['id']}")).status_code == 200
    assert filled["file"] in store.objects
