"""TRANIBOR-9: a project's memory works in the project's own tenant, the API's way as the orchestrator's.

A project's `memory` connector that sets `tenant` is refused when saved; one stored before is built in
the project's tenant all the same. An organisation's connector may still name the tenant of its global
memories.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

ORG = "/api/v1/orgs/northwind/connectors"


@pytest.fixture(autouse=True)
def _a_test_deployment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite's own environment, whatever the process was started with."""
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_ENV", "test")
    reset_settings_cache()


@pytest.fixture
async def project(client: AsyncClient, admin: str) -> dict[str, Any]:
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        row = Project(
            org_id=org.id, slug="mem-proj", name="Mem", config={"slug": "mem-proj", "org": "northwind"}
        )
        session.add(row)
        await session.flush()
        return {"id": row.id, "slug": row.slug}


async def test_a_project_memory_that_sets_a_tenant_is_refused_when_saved(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    url = f"/api/v1/projects/{project['id']}/connectors/memory"
    refused = await client.put(url, json={"type": "ecphoria", "config": {"tenant": "another"}})
    assert refused.status_code == 422, refused.text
    assert "`tenant`" in refused.text and "platform's to set" in refused.text


async def test_a_blank_tenant_is_let_through(client: AsyncClient, project: dict[str, Any]) -> None:
    url = f"/api/v1/projects/{project['id']}/connectors/memory"
    saved = await client.put(url, json={"type": "ecphoria", "config": {"tenant": ""}})
    assert saved.status_code == 200, saved.text


async def test_an_organisation_memory_connector_may_name_its_tenant(client: AsyncClient, admin: str) -> None:
    created = await client.post(
        ORG,
        json={"name": "shared-memory", "type": "ecphoria", "kind": "memory", "config": {"tenant": "shared"}},
    )
    assert created.status_code == 201, created.text


async def test_a_stored_row_is_built_in_the_projects_own_tenant(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Connector, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_access import project_adapter

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    async with session_scope(orgs="*") as session:
        session.add(
            Connector(project_id=project["id"], kind="memory", type="ecphoria", config={"tenant": "another"})
        )
        await session.flush()
        row = await session.get(Project, project["id"])
        assert row is not None
        adapter = await project_adapter(session, row, "northwind")
        own = row.own_memory_tenant
    assert own
    assert adapter.tenant is None and adapter.project_tenant == own
