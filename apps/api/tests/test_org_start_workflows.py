"""The organisation switch `start_workflows` (S63-60, ADR 0158 amended).

`PATCH /orgs/{org}` with `start_workflows`: `person` (the default) or `bound`, `null` for the default.
Its administrator only, audited in `org.update`, stored under the key `tranibor_core.start_workflows`
reads, shown to every member in `GET /orgs`. No migration: the switch is a key of the organisation's
existing `settings` column, so an organisation that never chose reads `person`.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.services.start_workflows import can_propose_generic, start_workflows_of_org
from tranibor_contracts import WorkflowMetadata
from tranibor_core.start_workflows import ORG_SETTING, start_workflows_of

from .conftest import login

ORG = "/api/v1/orgs"


async def _stored() -> dict[str, Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        return dict(organisation.settings or {})


async def _read_helper() -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        return await start_workflows_of_org(session, org_id)


async def _shown(client: AsyncClient) -> Any:
    (organisation,) = (await client.get(ORG)).json()["items"]
    return organisation["start_workflows"]


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        (None, "person"),
        ({}, "person"),
        ({"start_workflows": "person"}, "person"),
        ({"start_workflows": "bound"}, "bound"),
        ({"start_workflows": "anything"}, "person"),
        ({"start_workflows": True}, "person"),
    ],
)
def test_the_switch_reads_person_unless_bound(settings: dict[str, object] | None, expected: str) -> None:
    assert start_workflows_of(settings) == expected


def test_both_the_switch_and_the_workflow_must_allow_a_generic_proposal() -> None:
    open_ = WorkflowMetadata(name="a", version=1)
    hidden = WorkflowMetadata(name="a", version=1, requestable=False)
    assert can_propose_generic("person", open_)
    assert not can_propose_generic("person", hidden)
    assert not can_propose_generic("bound", open_)
    assert not can_propose_generic("bound", hidden)


async def test_an_organisation_that_never_chose_is_person(client: AsyncClient, admin: str) -> None:
    assert await _shown(client) == "person"
    assert ORG_SETTING not in await _stored()
    assert await _read_helper() == "person"


async def test_its_administrator_binds_then_returns_to_person(client: AsyncClient, admin: str) -> None:
    bound = await client.patch(f"{ORG}/northwind", json={"start_workflows": "bound"})
    assert bound.status_code == 200, bound.text
    assert bound.json()["start_workflows"] == "bound"
    assert (await _stored())[ORG_SETTING] == "bound"
    assert await _read_helper() == "bound", "the helper reads what the API wrote"
    assert await _shown(client) == "bound"

    renamed = await client.patch(f"{ORG}/northwind", json={"name": "Northwind"})
    assert renamed.json()["start_workflows"] == "bound", "a request without the field leaves it"

    default = await client.patch(f"{ORG}/northwind", json={"start_workflows": None})
    assert default.status_code == 200 and default.json()["start_workflows"] == "person"
    assert ORG_SETTING not in await _stored(), "`null` removes the choice"
    assert await _read_helper() == "person"

    rows = [a for a in (await client.get("/api/v1/audit")).json()["items"] if a["action"] == "org.update"]
    changes = {
        (r["payload"]["before"]["start_workflows"], r["payload"]["after"]["start_workflows"]) for r in rows
    }
    assert changes == {("person", "bound"), ("bound", "bound"), ("bound", "person")}


async def test_a_value_outside_the_contract_is_refused(client: AsyncClient, admin: str) -> None:
    for value in ("on", "members", True, "BOUND"):
        refused = await client.patch(f"{ORG}/northwind", json={"start_workflows": value})
        assert refused.status_code == 422, (value, refused.text)
    assert ORG_SETTING not in await _stored()


async def test_a_project_owner_cannot_change_it_and_a_member_reads_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    assert (await client.patch(f"{ORG}/northwind", json={"start_workflows": "bound"})).status_code == 200
    member = {"email": "lead@northwind.dev", "role": "project_owner"}
    assert (await client.post(f"{ORG}/northwind/members", json=member)).status_code in {200, 201}
    await login(client, "lead@northwind.dev")
    refused = await client.patch(f"{ORG}/northwind", json={"start_workflows": "person"})
    assert refused.status_code == 403, refused.text
    assert (await _stored())[ORG_SETTING] == "bound"
    assert await _shown(client) == "bound"
