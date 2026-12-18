# SPDX-License-Identifier: Apache-2.0
"""The organisation setting `artifacts.records` (S97-09e, ADR 0314 §6): whether a page reaches the records its
manifest declares, through the console's relay.

`PATCH /orgs/{org}` with `artifacts_records`: `off` (the default) or `on`, `null` for the default. Its
administrator only, audited in `org.update`, shown to every member in `GET /orgs`. What it closes is in
`test_artifact_page_records.py`: the channel a page's address offers."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core.artifact_records_setting import CHOICES, DEFAULT, ORG_SETTING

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
    return organisation["artifacts_records"]


async def test_it_is_off_until_its_administrator_turns_it_on(client: AsyncClient, admin: str) -> None:
    assert (ORG_SETTING, CHOICES, DEFAULT) == ("artifacts.records", ("on", "off"), "off")
    assert await _shown(client) == "off" and ORG_SETTING not in await _stored()
    for value in ("on", "off", "on"):
        chosen = await client.patch(f"{ORG}/northwind", json={"artifacts_records": value})
        assert (chosen.status_code, chosen.json()["artifacts_records"]) == (200, value)
        assert (await _stored())[ORG_SETTING] == value and await _shown(client) == value
    renamed = await client.patch(f"{ORG}/northwind", json={"name": "Northwind"})
    assert renamed.json()["artifacts_records"] == "on", "a request without the field leaves it"
    default = await client.patch(f"{ORG}/northwind", json={"artifacts_records": None})
    assert (default.status_code, default.json()["artifacts_records"]) == (200, "off")
    assert ORG_SETTING not in await _stored(), "`null` removes the choice"
    rows = [a for a in (await client.get("/api/v1/audit")).json()["items"] if a["action"] == "org.update"]
    shown = [(r["payload"]["before"], r["payload"]["after"]) for r in rows]
    changes = {(before["artifacts_records"], after["artifacts_records"]) for before, after in shown}
    assert changes == {("off", "on"), ("on", "off"), ("on", "on")}


async def test_another_value_is_refused(client: AsyncClient, admin: str) -> None:
    for value in ("all", "ON", True, "yes", ""):
        refused = await client.patch(f"{ORG}/northwind", json={"artifacts_records": value})
        assert refused.status_code == 422, (value, refused.text)
    assert ORG_SETTING not in await _stored()


async def test_a_project_owner_cannot_change_it_and_a_member_reads_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    assert (await client.patch(f"{ORG}/northwind", json={"artifacts_records": "on"})).status_code == 200
    member = {"email": "lead@northwind.dev", "role": "project_owner"}
    assert (await client.post(f"{ORG}/northwind/members", json=member)).status_code in {200, 201}
    await login(client, "lead@northwind.dev")
    for attempt in ("off", None):
        refused = await client.patch(f"{ORG}/northwind", json={"artifacts_records": attempt})
        assert refused.status_code == 403, refused.text
    assert (await _stored())[ORG_SETTING] == "on" and await _shown(client) == "on"
