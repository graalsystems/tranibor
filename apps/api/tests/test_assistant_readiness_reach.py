"""An installed assistant's readiness sees what leaves a bound need without tools (S63-89, issue #2671).

Each guard has its test:
- a `required` operation the organisation keeps `forbidden`, or under `approval` for a read need, is a
  readiness item (`need_closed`): the installation is not `ready`, since the broker offers no tool for it;
  the connector type's own floor (`connectors.human_floor`) counts as the organisation's policy does;
- the same on an optional need is a warning, and the installation stays `ready`;
- a `selected_projects` connector that is not available in the members' spaces is no
  warning when the administrator bound the need while it was restricted (`lifts_availability`, S63-89, ADR
  0133 amendment; that the turn is offered the tools is `test_discussion_tools`'). Restricted after the
  binding, it is a warning (`need_unreachable`) until the administrator makes it available in spaces (ADR
  0348 §6, which replaced turning it on for each person's space, S105-05), and it never holds the
  installation back: `incomplete` would refuse every new conversation. A write governed in the console under
  the connector's identity is one whatever the binding (`test_discussion_tools`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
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
    _type_keeps_under_approval,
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


async def test_a_read_operation_its_type_keeps_under_approval_holds_the_installation_back(
    client: AsyncClient,
    org: str,
    offline: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The organisation's policy says `allowed`, the type's floor says `approval`: the broker drops the
    operation from a conversation's read tools, so the readiness says it, not `ready`."""
    await _ready_install(client)
    assert (await _readiness(client))["status"] == "ready"

    _type_keeps_under_approval(monkeypatch, "get_article")
    body = await _readiness(client)
    assert body["status"] == "incomplete"
    (item,) = body["items"]
    assert (item["kind"], item["need"], item["fix_by"]) == ("need_closed", "news", "org_admin")
    assert "`get_article` (under approval)" in item["message"], item["message"]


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


async def test_a_restriction_set_after_the_binding_is_a_warning_that_never_blocks(
    client: AsyncClient,
    org: str,
    offline: Path,  # noqa: F811
) -> None:
    """The need was bound while its connector was open to every project, so the binding lifts nothing: once
    the connector is restricted, the readiness says it leaves the members' spaces out, never holding the
    installation back, until the administrator makes it available in spaces (ADR 0348 §6, S105-05) or binds
    the need again while it is restricted (`lifts_availability`)."""
    await _member(client, "reader@northwind.dev", ["investors"])
    await _ready_install(client, audience_groups=["investors"])
    assert (await _readiness(client))["warnings"] == []

    await _set_connector("news-feed", availability="selected_projects")
    body = await _readiness(client)
    assert body["status"] == "ready" and body["items"] == []
    (warning,) = body["warnings"]
    assert (warning["kind"], warning["need"]) == ("need_unreachable", "news")
    assert "not available in the members' spaces" in warning["message"], warning["message"]

    # Available in spaces: it reaches every member's space, and the warning goes.
    made = await client.patch(f"{ORG}/connectors/news-feed", json={"available_in_spaces": True})
    assert made.status_code == 200 and made.json()["available_in_spaces"] is True, made.text
    body = await _readiness(client)
    assert body["status"] == "ready" and body["warnings"] == []

    # Taken out of spaces again, then the administrator binds the need while it is restricted: the binding
    # lifts it.
    await _set_connector("news-feed", available_in_spaces=False)
    assert (await _readiness(client))["warnings"] != []
    assert (await _bind(client, "news", "news-feed")).status_code == 200
    assert (await _readiness(client))["warnings"] == []
