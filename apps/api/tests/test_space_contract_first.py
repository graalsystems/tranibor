"""S105-01 (ADR 0348): what the contract of a member's space declares before the API serves it is refused or
left out, never ignored nor answered with a value that is not true yet.

The contract lands first (ADR 0001): `again` on running a task and making an artifact again (S105-08),
`available_in_spaces` on a connector's update (S105-05) and `space_owner` in `Role`, which a member's space
gives and a membership never holds (S105-04). The fields a served answer gains (`available_in_spaces`,
`subject_project`, `discussions_about`) are optional in the contract and left out until a story fills them.
"""

from __future__ import annotations

import pytest
import tranibor_contracts as contracts
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"


async def test_a_membership_never_holds_the_space_owner_role(client: AsyncClient, admin: str) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    refused = await client.post(f"{ORG}/members", json={"email": "ada@northwind.dev", "role": "space_owner"})
    assert refused.status_code == 422, refused.text
    assert "space_owner" in refused.json()["detail"]
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(User).where(User.email == "ada@northwind.dev"))).first() is None
    # The same body with a membership's role is taken: the refusal is the role's, not the request's.
    added = await client.post(f"{ORG}/members", json={"email": "ada@northwind.dev", "role": "viewer"})
    assert added.status_code == 201, added.text


def test_the_administration_door_does_not_offer_the_space_owner_role() -> None:
    from tranibor_api.mcp.admin_tools import SETTABLE_ROLES

    assert "space_owner" not in SETTABLE_ROLES and "org_admin" not in SETTABLE_ROLES
    assert "viewer" in SETTABLE_ROLES


@pytest.mark.parametrize(
    "path",
    ["/api/v1/me/assistants/northwind/absent/tasks/absent/run", "/api/v1/artifacts/absent/again"],
    ids=["runMyTask", "makeArtifactAgain"],
)
@pytest.mark.parametrize("value", ["true", "false"])
async def test_again_is_refused_until_it_is_served(
    client: AsyncClient, admin: str, path: str, value: str
) -> None:
    """Refused before anything is looked up: without `again` the same call reaches the route (404 for an
    unknown task or artifact); with it, true or false, a 422 that names the story that serves it."""
    assert (await client.post(path)).status_code == 404
    refused = await client.post(path, params={"again": value})
    assert refused.status_code == 422, refused.text
    assert "S105-08" in refused.json()["detail"]


async def test_a_connector_update_refuses_available_in_spaces_until_it_is_served(
    client: AsyncClient, admin: str
) -> None:
    refused = await client.patch(f"{ORG}/connectors/absent", json={"available_in_spaces": True})
    assert refused.status_code == 422, refused.text
    assert (await client.patch(f"{ORG}/connectors/absent", json={})).status_code == 404


def test_the_fields_a_served_answer_gains_are_optional_and_left_out_until_they_are_served() -> None:
    from tranibor_api.schemas.measures import CostDiscussionsAbout, CostReport, CostRow
    from tranibor_api.schemas.projects import OrgConnectorDto

    schemas = contracts.load_openapi()["components"]["schemas"]
    row_schema = schemas["CostReport"]["properties"]["rows"]["items"]
    assert "subject_project" in row_schema["properties"] and "subject_project" not in row_schema["required"]
    assert "discussions_about" in schemas["CostReport"]["properties"]
    assert "discussions_about" not in schemas["CostReport"]["required"]
    assert "available_in_spaces" in schemas["OrgConnector"]["properties"]
    assert "available_in_spaces" not in schemas["OrgConnector"]["required"]

    assert "subject_project" not in CostRow(key="day").model_dump(mode="json")
    assert "discussions_about" not in CostReport(group_by="day").model_dump(mode="json")
    connector = OrgConnectorDto(name="tickets", kind="tracker", type="mcp")
    assert "available_in_spaces" not in connector.model_dump(mode="json")
    # Once a story fills them, they are answered.
    filled = CostReport(group_by="day", discussions_about=CostDiscussionsAbout(spent_usd=1.5, count=2))
    assert filled.model_dump(mode="json")["discussions_about"] == {"spent_usd": 1.5, "count": 2}
    assert CostRow(key="day", subject_project="billing-api").model_dump()["subject_project"] == "billing-api"
