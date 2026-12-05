"""An installed assistant's readiness sees what leaves a bound need without tools (S63-89, issue #2671).

Each guard has its test:
- a `required` operation the organisation keeps `forbidden`, or under `approval` for a read need, is a
  readiness item (`need_closed`): the installation is not `ready`, since the broker offers no tool for it;
- the same on an optional need is a warning, and the installation stays `ready`;
- a `selected_projects` connector the audience members' personal spaces were never turned on for is no
  warning at all: a bound need reaches its connector whatever its availability (S63-89, ADR 0133 amendment),
  so `need_unreachable` is no longer produced. That the turn is offered the tools is
  `test_discussion_tools`'.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient

from .kits.assistant_install import (
    BANK,
    MARKET,
    NEWS,
    ORG,
    _bind,
    _connector,
    _install,
    _member,
    _plugin,
    offline,  # noqa: F401
)

READINESS = f"{ORG}/assistants/investment-assistant/readiness"


async def _set_operation(name: str, **values: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (
            await session.execute(select(ConnectorOperation).where(ConnectorOperation.name == name))
        ).scalar_one()
        for key, value in values.items():
            setattr(row, key, value)


async def _set_connector(name: str, **values: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == name))).scalar_one()
        for key, value in values.items():
            setattr(row, key, value)


async def _readiness(client: AsyncClient) -> dict[str, Any]:
    response = await client.get(READINESS)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _kinds(items: list[dict[str, Any]]) -> list[tuple[str, str | None]]:
    return [(i["kind"], i["need"]) for i in items]


async def _ready_install(client: AsyncClient, **extra: Any) -> None:
    await _plugin(client)
    await _install(client, **extra)
    await _connector("news-feed", NEWS)
    await _connector("markets", MARKET)
    assert (await _bind(client, "news", "news-feed")).status_code == 200
    assert (await _bind(client, "market_data", "markets")).status_code == 200


async def test_a_closed_required_operation_holds_the_installation_back(
    client: AsyncClient,
    org: str,
    offline: Path,  # noqa: F811
) -> None:
    await _ready_install(client)
    assert (await _readiness(client))["status"] == "ready"

    await _set_operation("get_article", policy="forbidden")
    body = await _readiness(client)
    assert body["status"] == "incomplete"
    assert _kinds(body["items"]) == [("need_closed", "news")]
    (item,) = body["items"]
    assert "`get_article`" in item["message"] and item["fix_by"] == "org_admin"

    # Under approval, a read need's operation offers no tool either.
    await _set_operation("get_article", policy="approval")
    assert _kinds((await _readiness(client))["items"]) == [("need_closed", "news")]

    await _set_operation("get_article", policy="allowed")
    body = await _readiness(client)
    assert body["status"] == "ready" and body["items"] == []


async def test_a_closed_optional_operation_is_a_warning(
    client: AsyncClient,
    org: str,
    offline: Path,  # noqa: F811
) -> None:
    await _ready_install(client)
    await _connector("bank", BANK, identity_modes=["user_consent"])
    assert (await _bind(client, "bank_accounts", "bank")).status_code == 200
    await _set_operation("list_accounts", policy="forbidden")

    body = await _readiness(client)
    assert body["status"] == "ready" and body["items"] == []
    assert ("need_closed", "bank_accounts") in _kinds(body["warnings"])


async def test_a_selected_projects_connector_the_audience_never_turned_on_is_no_warning(
    client: AsyncClient,
    org: str,
    offline: Path,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.personal_spaces import personal_space

    await _member(client, "reader@northwind.dev", ["investors"])
    await _ready_install(client, audience_groups=["investors"])
    await _set_connector("news-feed", availability="selected_projects")
    body = await _readiness(client)
    assert (body["status"], body["items"], body["warnings"]) == ("ready", [], []), "a member with no space"

    async with session_scope() as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        user = (await session.execute(select(User).where(User.email == "reader@northwind.dev"))).scalar_one()
        await personal_space(session, organisation, user)
    body = await _readiness(client)
    assert (body["status"], body["items"], body["warnings"]) == ("ready", [], []), "a space never turned on"
