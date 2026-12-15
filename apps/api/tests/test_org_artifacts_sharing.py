# SPDX-License-Identifier: Apache-2.0
"""The organisation setting `artifacts.sharing` (S95-05, ADR 0295 §10).

`PATCH /orgs/{org}` with `artifacts_sharing`: `all` (the default), `not_restricted` or `off`, `null` for the
default. Its administrator only, audited in `org.update`, stored under the key
`tranibor_core.artifact_sharing` reads, shown to every member in `GET /orgs`. No migration: the setting is a
key of the organisation's existing `settings` column, so an organisation that never chose reads `all`.
`artifact_policy.may_share` is what sharing asks (S95-06, `test_person_artifacts_sharing.py`).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.services import artifact_policy
from tranibor_core.artifact_sharing import CHOICES, DEFAULT, ORG_SETTING, artifact_sharing_of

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
        return await artifact_policy.sharing(session, org_id)


async def _shown(client: AsyncClient) -> Any:
    (organisation,) = (await client.get(ORG)).json()["items"]
    return organisation["artifacts_sharing"]


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        (None, "all"),
        ({}, "all"),
        ({"artifacts.sharing": "all"}, "all"),
        ({"artifacts.sharing": "not_restricted"}, "not_restricted"),
        ({"artifacts.sharing": "off"}, "off"),
        # no choice was made: the documented default
        ({"artifacts.sharing": None}, "all"),
        ({"artifacts": {"sharing": "off"}}, "all"),
        # a choice this build cannot read is never read as the widest one (S95-06, after review)
        ({"artifacts.sharing": "anything"}, "off"),
        ({"artifacts.sharing": "OFF"}, "off"),
        ({"artifacts.sharing": ""}, "off"),
        ({"artifacts.sharing": False}, "off"),
        ({"artifacts.sharing": ["all"]}, "off"),
    ],
)
def test_the_setting_reads_all_when_unset_and_off_when_it_is_not_a_choice(
    settings: dict[str, object] | None, expected: str
) -> None:
    assert artifact_sharing_of(settings) == expected
    assert (ORG_SETTING, DEFAULT, CHOICES) == ("artifacts.sharing", "all", ("all", "not_restricted", "off"))


async def test_an_organisation_that_cannot_be_read_shares_nothing(client: AsyncClient, admin: str) -> None:
    """The helper a share and a publish ask: `all` for an organisation that made no choice, `off` for one
    the session does not find. What cannot be read lets nothing be shared."""
    from tranibor_api.db.session import session_scope

    assert await _read_helper() == "all"
    async with session_scope(orgs="*") as session:
        assert await artifact_policy.sharing(session, "00000000-0000-0000-0000-000000000000") == "off"


@pytest.mark.parametrize(
    ("setting", "restricted", "allowed"),
    [
        ("all", False, True),
        ("all", True, True),
        ("not_restricted", False, True),
        ("not_restricted", True, False),
        ("off", False, False),
        ("off", True, False),
    ],
)
def test_what_the_setting_lets_a_revision_be_shared(setting: Any, restricted: bool, allowed: bool) -> None:
    revision: Any = SimpleNamespace(restricted=restricted)
    assert artifact_policy.may_share(setting, revision) is allowed


async def test_an_organisation_that_never_chose_shares_all(client: AsyncClient, admin: str) -> None:
    assert await _shown(client) == "all"
    assert ORG_SETTING not in await _stored()
    assert await _read_helper() == "all"


async def test_its_administrator_sets_each_value_then_returns_to_the_default(
    client: AsyncClient, admin: str
) -> None:
    for value in ("not_restricted", "off", "all"):
        chosen = await client.patch(f"{ORG}/northwind", json={"artifacts_sharing": value})
        assert chosen.status_code == 200, chosen.text
        assert chosen.json()["artifacts_sharing"] == value
        assert (await _stored())[ORG_SETTING] == value
        assert await _read_helper() == value, "the helper reads what the API wrote"
        assert await _shown(client) == value

    assert (await client.patch(f"{ORG}/northwind", json={"artifacts_sharing": "off"})).status_code == 200
    renamed = await client.patch(f"{ORG}/northwind", json={"name": "Northwind"})
    assert renamed.json()["artifacts_sharing"] == "off", "a request without the field leaves it"

    default = await client.patch(f"{ORG}/northwind", json={"artifacts_sharing": None})
    assert default.status_code == 200 and default.json()["artifacts_sharing"] == "all"
    assert ORG_SETTING not in await _stored(), "`null` removes the choice"
    assert await _read_helper() == "all"

    rows = [a for a in (await client.get("/api/v1/audit")).json()["items"] if a["action"] == "org.update"]
    changes = {
        (r["payload"]["before"]["artifacts_sharing"], r["payload"]["after"]["artifacts_sharing"])
        for r in rows
    }
    assert changes == {
        ("all", "not_restricted"),
        ("not_restricted", "off"),
        ("off", "all"),
        ("all", "off"),
        ("off", "off"),
    }


async def test_a_fourth_value_is_refused(client: AsyncClient, admin: str) -> None:
    for value in ("members", "on", True, "OFF", "restricted", ""):
        refused = await client.patch(f"{ORG}/northwind", json={"artifacts_sharing": value})
        assert refused.status_code == 422, (value, refused.text)
    assert ORG_SETTING not in await _stored()


async def test_a_project_owner_cannot_change_it_and_a_member_reads_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    assert (await client.patch(f"{ORG}/northwind", json={"artifacts_sharing": "off"})).status_code == 200
    member = {"email": "lead@northwind.dev", "role": "project_owner"}
    assert (await client.post(f"{ORG}/northwind/members", json=member)).status_code in {200, 201}
    await login(client, "lead@northwind.dev")
    for attempt in ("all", None):
        refused = await client.patch(f"{ORG}/northwind", json={"artifacts_sharing": attempt})
        assert refused.status_code == 403, refused.text
    assert (await _stored())[ORG_SETTING] == "off"
    assert await _shown(client) == "off"


async def test_a_platform_administrator_who_is_not_its_administrator_cannot_change_it(
    client: AsyncClient, admin: str
) -> None:
    """He renames the organisation (an instance gesture), and is refused its switches: what its members
    share is the organisation's choice. Refused before anything else of the request is applied."""
    from sqlalchemy import delete, select
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.edition import reset

    from .kits.organisation import declare_administrator

    await declare_administrator({"platform@example.dev"})
    try:
        await login(client, "platform@example.dev")
        async with session_scope(orgs="*") as session:  # the dev login enrolled him: he is an outsider
            me = (
                await session.execute(select(User).where(User.email == "platform@example.dev"))
            ).scalar_one()
            await session.execute(delete(Membership).where(Membership.user_id == me.id))
        for attempt in ("off", None):
            refused = await client.patch(
                f"{ORG}/northwind", json={"name": "Globex", "artifacts_sharing": attempt}
            )
            assert refused.status_code == 403, refused.text
            assert "org_admin" in refused.text
        assert ORG_SETTING not in await _stored()
        renamed = await client.patch(f"{ORG}/northwind", json={"name": "Globex"})
        assert renamed.status_code == 200, "the same person, without the switch, is let through"
        assert renamed.json()["artifacts_sharing"] == "all"
    finally:
        reset()
