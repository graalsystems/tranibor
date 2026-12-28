"""A model granted to projects and asked for, the foundation (S106-40, ADR 0384): the service that writes
the grants and its audit lines, what a deletion takes with it, and the inputs the contract declares before
the API serves them.

The tests' own sessions take the platform scope (`orgs="*"`): without one, row-level security on PostgreSQL
shows them no row, which SQLite does not do."""

from __future__ import annotations

from typing import Any

import pytest
import tranibor_contracts as contracts
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from tranibor_api import schemas
from tranibor_api.db.models import AuditLog, ModelCatalogueRow, Organization, Project
from tranibor_api.db.models.gateway import ModelCatalogueGrantRow, ModelRequestRow
from tranibor_api.db.session import session_scope
from tranibor_api.errors import ApiError
from tranibor_api.rbac import Principal
from tranibor_api.services import model_grants, spaces

BY = Principal(user_id="u-admin", email="admin@northwind.dev")
BASE = "/api/v1/orgs/northwind/models"


async def _entry(org_id: str, name: str = "acme/large") -> str:
    async with session_scope(orgs="*") as session:
        row = ModelCatalogueRow(org_id=org_id, model_name=name, source="manual", enabled=False)
        session.add(row)
        await session.flush()
        return row.id


async def _project_row(org_id: str, slug: str, **fields: Any) -> str:
    async with session_scope(orgs="*") as session:
        row = Project(org_id=org_id, slug=slug, name=slug, **fields)
        session.add(row)
        await session.flush()
        return row.id


async def _org_id(slug: str = "northwind") -> str:
    async with session_scope(orgs="*") as session:
        found = await session.execute(select(Organization.id).where(Organization.slug == slug))
        return found.scalar_one()


async def _lines() -> list[tuple[str, str]]:
    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(AuditLog).where(AuditLog.action.like("model.grant.%")).order_by(AuditLog.id)
            )
        ).scalars()
        return [(line.action, line.payload["project"]) for line in rows]


async def _rows(model: type[Any]) -> int:
    async with session_scope(orgs="*") as session:
        return len((await session.execute(select(model))).scalars().all())


async def test_a_grant_is_written_once_and_said_once(project: dict[str, Any]) -> None:
    org = await _org_id()
    entry_id = await _entry(org)
    for _ in range(2):
        async with session_scope(orgs="*") as session:
            entry = await session.get_one(ModelCatalogueRow, entry_id)
            held = await session.get_one(Project, project["id"])
            row = await model_grants.grant(session, entry, held, BY)
            assert (row.granted_by, row.org_id, row.request_id) == ("admin@northwind.dev", org, None)
    assert await _rows(ModelCatalogueGrantRow) == 1
    async with session_scope(orgs="*") as session:
        assert await model_grants.grants_of(session, org) == {entry_id: ["billing-api"]}
    assert await _lines() == [("model.grant.added", "billing-api")]
    async with session_scope(orgs="*") as session:
        line = (
            await session.execute(select(AuditLog).where(AuditLog.action == "model.grant.added"))
        ).scalar_one()
        assert (line.org_id, line.target_type, line.target_id) == (org, "model", entry_id)
        assert line.payload["model"] == "acme/large"


async def test_a_revocation_removes_the_grant_and_an_absent_one_is_silent(project: dict[str, Any]) -> None:
    org = await _org_id()
    entry_id = await _entry(org)
    async with session_scope(orgs="*") as session:
        entry = await session.get_one(ModelCatalogueRow, entry_id)
        held = await session.get_one(Project, project["id"])
        await model_grants.grant(session, entry, held, BY)
        assert await model_grants.revoke(session, entry, held, BY) is True
        assert await model_grants.revoke(session, entry, held, BY) is False
        assert await model_grants.grants_of(session, org) == {}
    assert await _lines() == [("model.grant.added", "billing-api"), ("model.grant.removed", "billing-api")]


async def test_replace_makes_the_list_the_one_given_and_says_each_change(project: dict[str, Any]) -> None:
    org = await _org_id()
    entry_id = await _entry(org)
    for slug in ("alpha", "beta"):
        await _project_row(org, slug)
    async with session_scope(orgs="*") as session:
        entry = await session.get_one(ModelCatalogueRow, entry_id)
        assert await model_grants.replace(session, entry, ["beta", "billing-api", "beta"], BY) == [
            "beta",
            "billing-api",
        ]
        assert await model_grants.replace(session, entry, ["billing-api", "alpha"], BY) == [
            "alpha",
            "billing-api",
        ]
        assert await model_grants.grants_of(session, org) == {entry_id: ["alpha", "billing-api"]}
    assert await _lines() == [
        ("model.grant.added", "beta"),
        ("model.grant.added", "billing-api"),
        ("model.grant.removed", "beta"),
        ("model.grant.added", "alpha"),
    ]


async def test_a_slug_that_names_no_project_of_the_organisation_changes_nothing(
    project: dict[str, Any],
) -> None:
    """A project of another organisation and a member's space name none (ADR 0348)."""
    org = await _org_id()
    entry_id = await _entry(org)
    async with session_scope(orgs="*") as session:
        other = Organization(slug="other", name="Other")
        session.add(other)
        await session.flush()
        session.add(Project(org_id=other.id, slug="theirs", name="theirs"))
    space = spaces.personal_slug("u-1")
    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import User

        session.add(User(id="u-1", email="member@northwind.dev", display_name="Member"))
    await _project_row(org, space, kind=spaces.PERSONAL, owner_user_id="u-1")
    async with session_scope(orgs="*") as session:
        entry = await session.get_one(ModelCatalogueRow, entry_id)
        held = await session.get_one(Project, project["id"])
        await model_grants.grant(session, entry, held, BY)
        for slug in ("nowhere", "theirs", space):
            with pytest.raises(ApiError) as refused:
                await model_grants.replace(session, entry, [slug], BY)
            assert refused.value.status_code == 422 and f"`{slug}`" in str(refused.value.detail)
        for slug in ("theirs", space):
            target = (await session.execute(select(Project).where(Project.slug == slug))).scalar_one()
            with pytest.raises(ApiError) as refused:
                await model_grants.grant(session, entry, target, BY)
            assert refused.value.status_code == 422
        assert await model_grants.grants_of(session, org) == {entry_id: ["billing-api"]}
    assert await _lines() == [("model.grant.added", "billing-api")]


def _request(org: str, entry: str, project: str, **fields: Any) -> ModelRequestRow:
    return ModelRequestRow(
        org_id=org,
        entry_id=entry,
        project_id=project,
        requested_by="member@northwind.dev",
        reason="the long documents",
        **fields,
    )


async def test_one_request_waits_per_model_and_project(project: dict[str, Any]) -> None:
    org = await _org_id()
    entry_id = await _entry(org)
    async with session_scope(orgs="*") as session:
        session.add(_request(org, entry_id, project["id"], status="refused"))
        session.add(_request(org, entry_id, project["id"]))
    with pytest.raises(IntegrityError):
        async with session_scope(orgs="*") as session:
            session.add(_request(org, entry_id, project["id"]))
    with pytest.raises(IntegrityError):
        async with session_scope(orgs="*") as session:
            session.add(_request(org, entry_id, project["id"], status="expired"))


@pytest.mark.parametrize("deleted", [Project, ModelCatalogueRow, Organization])
async def test_a_deletion_takes_the_grants_and_the_requests(
    project: dict[str, Any], deleted: type[Any]
) -> None:
    org = await _org_id()
    entry_id = await _entry(org)
    async with session_scope(orgs="*") as session:
        asked = _request(org, entry_id, project["id"], status="approved", decision_scope="project")
        session.add(asked)
        await session.flush()
        entry = await session.get_one(ModelCatalogueRow, entry_id)
        held = await session.get_one(Project, project["id"])
        granted = await model_grants.grant(session, entry, held, BY, request_id=asked.id)
        assert granted.request_id == asked.id
    target = {Project: project["id"], ModelCatalogueRow: entry_id, Organization: org}[deleted]
    async with session_scope(orgs="*") as session:
        await session.execute(delete(deleted).where(deleted.id == target))
    assert (await _rows(ModelCatalogueGrantRow), await _rows(ModelRequestRow)) == (0, 0)


async def test_the_inputs_declared_first_are_refused_and_nothing_else_changes(
    client: AsyncClient, admin: str
) -> None:
    """S106-41 serves `include` and `granted_projects`: until then a 422, not a silent success."""
    created = await client.post(BASE, json={"model_name": "acme/large"})
    assert created.status_code == 201, created.text
    assert created.json()["granted_projects"] == []
    entry_id = created.json()["id"]
    refused = await client.patch(f"{BASE}/{entry_id}", json={"enabled": False, "granted_projects": []})
    assert refused.status_code == 422 and "granted_projects" in refused.text
    [entry] = (await client.get(BASE)).json()["entries"]
    assert entry["enabled"] is True
    refused = await client.get(f"{BASE}/usable", params={"include": "all"})
    assert refused.status_code == 422 and "include=all" in refused.text
    answered = await client.get(f"{BASE}/usable", params={"include": "usable"})
    assert answered.status_code == 200
    for item in answered.json()["items"]:
        assert not {"availability", "availability_reason", "requestable", "granted"} & set(item)
        assert "pending_request_id" not in item


def test_the_dtos_and_the_contract_name_the_same_fields() -> None:
    declared = contracts.load_openapi()["components"]["schemas"]
    for name in (
        "ModelRequest",
        "ModelRequestCreate",
        "ModelRequestApprove",
        "ModelRequestRefuse",
        "ModelRequestPage",
        "UsableModel",
        "ModelCatalogueEntry",
        "ModelCataloguePatch",
    ):
        model = getattr(schemas, name)
        assert set(model.model_fields) <= set(declared[name]["properties"]), name
        if name.startswith("ModelRequest"):
            assert set(declared[name]["properties"]) == set(model.model_fields), name
    for name, field in (
        ("UsableModel", "availability"),
        ("UsableModel", "availability_reason"),
        ("UsableModel", "requestable"),
        ("UsableModel", "pending_request_id"),
        ("UsableModel", "granted"),
        ("ModelCatalogueEntry", "granted_projects"),
        ("ModelCataloguePatch", "granted_projects"),
    ):
        assert field in getattr(schemas, name).model_fields, (name, field)
    from typing import get_args

    assert list(get_args(schemas.ModelAvailability)) == declared["ModelAvailability"]["enum"]
    assert list(get_args(schemas.ModelRequestStatus)) == declared["ModelRequestStatus"]["enum"]
