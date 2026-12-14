# SPDX-License-Identifier: Apache-2.0
"""The organisation setting `artifacts.pages` (S95-15, ADR 0301 point 11): which pages and diagrams a model
wrote run in the console's frame.

`PATCH /orgs/{org}` with `artifacts_pages`: `not_sourced` (the default), `all` or `off`, `null` for the
default. Its administrator only, audited in `org.update`, shown to every member in `GET /orgs`. What it closes
is in `test_artifact_pages.py`: the address, and an address already given."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core.artifact_pages import CHOICES, ORG_SETTING, artifact_pages_of

from .conftest import login

ORG = "/api/v1/orgs"


async def _stored() -> dict[str, Any]:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        return dict(organisation.settings or {})


async def _shown(client: AsyncClient) -> Any:
    (organisation,) = (await client.get(ORG)).json()["items"]
    return organisation["artifacts_pages"]


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        (None, "not_sourced"),
        ({}, "not_sourced"),
        ({"artifacts.pages": "not_sourced"}, "not_sourced"),
        ({"artifacts.pages": None}, "not_sourced"),
        ({"artifacts": {"pages": "off"}}, "not_sourced"),
        ({"artifacts.pages": "all"}, "all"),
        ({"artifacts.pages": "off"}, "off"),
        # a choice this build cannot read is never read as the open one
        ({"artifacts.pages": "ALL"}, "off"),
        ({"artifacts.pages": "anything"}, "off"),
        ({"artifacts.pages": ""}, "off"),
        ({"artifacts.pages": True}, "off"),
        ({"artifacts.pages": ["all"]}, "off"),
    ],
)
def test_the_setting_reads_not_sourced_when_unset_and_off_when_it_is_not_a_choice(
    settings: dict[str, object] | None, expected: str
) -> None:
    assert artifact_pages_of(settings) == expected
    assert ORG_SETTING == "artifacts.pages" and CHOICES == ("all", "not_sourced", "off")


async def test_its_administrator_turns_it_off_and_back(client: AsyncClient, admin: str) -> None:
    assert await _shown(client) == "not_sourced" and ORG_SETTING not in await _stored()
    for value in ("off", "all", "not_sourced", "off"):
        chosen = await client.patch(f"{ORG}/northwind", json={"artifacts_pages": value})
        assert (chosen.status_code, chosen.json()["artifacts_pages"]) == (200, value)
        assert (await _stored())[ORG_SETTING] == value and await _shown(client) == value
    renamed = await client.patch(f"{ORG}/northwind", json={"name": "Northwind"})
    assert renamed.json()["artifacts_pages"] == "off", "a request without the field leaves it"
    default = await client.patch(f"{ORG}/northwind", json={"artifacts_pages": None})
    assert (default.status_code, default.json()["artifacts_pages"]) == (200, "not_sourced")
    assert ORG_SETTING not in await _stored(), "`null` removes the choice"
    rows = [a for a in (await client.get("/api/v1/audit")).json()["items"] if a["action"] == "org.update"]
    changes = {
        (r["payload"]["before"]["artifacts_pages"], r["payload"]["after"]["artifacts_pages"]) for r in rows
    }
    assert changes == {
        ("not_sourced", "off"),
        ("off", "all"),
        ("all", "not_sourced"),
        ("off", "off"),
        ("off", "not_sourced"),
    }


async def test_another_value_is_refused(client: AsyncClient, admin: str) -> None:
    for value in ("on", "ALL", True, "download", ""):
        refused = await client.patch(f"{ORG}/northwind", json={"artifacts_pages": value})
        assert refused.status_code == 422, (value, refused.text)
    assert ORG_SETTING not in await _stored()


async def test_a_project_owner_cannot_change_it_and_a_member_reads_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    assert (await client.patch(f"{ORG}/northwind", json={"artifacts_pages": "off"})).status_code == 200
    member = {"email": "lead@northwind.dev", "role": "project_owner"}
    assert (await client.post(f"{ORG}/northwind/members", json=member)).status_code in {200, 201}
    await login(client, "lead@northwind.dev")
    for attempt in ("all", None):
        refused = await client.patch(f"{ORG}/northwind", json={"artifacts_pages": attempt})
        assert refused.status_code == 403, refused.text
    assert (await _stored())[ORG_SETTING] == "off" and await _shown(client) == "off"
