"""An installed assistant's readiness sees what leaves a bound need without tools (S63-89, issue #2671).

Each guard has its test:
- a `required` operation the organisation keeps `forbidden`, or under `approval` for a read need, is a
  readiness item (`need_closed`): the installation is not `ready`, since the broker offers no tool for it;
  the connector type's own floor (`connectors.human_floor`) counts as the organisation's policy does;
- the same on an optional need is a warning, and the installation stays `ready`;
- a `selected_projects` connector the audience members' personal spaces were never turned on for is no
  warning when the administrator bound the need while it was restricted (`lifts_availability`, S63-89, ADR
  0133 amendment; that the turn is offered the tools is `test_discussion_tools`'). Restricted after the
  binding, it is a warning (`need_unreachable`) naming the people, or counting those with no space yet, and
  it never holds the installation back: `incomplete` would refuse every new conversation. A write governed in
  the console under the connector's identity is one whatever the binding (`test_discussion_tools`), and the
  people it names are read in the platform scope: on PostgreSQL, under RLS, an administrator sees every
  member's space, not only their own (#2744);
- the audience is recognised under a namespaced group (`tranibor:<org>:<group>`) as under its bare name.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from .conftest import login, without_postgres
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
    the connector is restricted, the readiness names who it leaves out, never holding the installation back,
    until the administrator binds the need again while it is restricted (`lifts_availability`)."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, OrgConnector, User
    from tranibor_api.db.models.connectors import OrgConnectorProject
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.personal_spaces import personal_space

    await _member(client, "reader@northwind.dev", ["investors"])
    await _ready_install(client, audience_groups=["investors"])
    assert (await _readiness(client))["warnings"] == []

    await _set_connector("news-feed", availability="selected_projects")
    body = await _readiness(client)
    assert body["status"] == "ready" and body["items"] == []
    (warning,) = body["warnings"]
    assert (warning["kind"], warning["need"]) == ("need_unreachable", "news")
    assert "1 member(s) of the audience have no personal space yet" in warning["message"]

    # Once the person has a space, the warning names them until the connector is turned on for it.
    async with session_scope() as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        user = (await session.execute(select(User).where(User.email == "reader@northwind.dev"))).scalar_one()
        space = await personal_space(session, organisation, user)
        space_id, org_id = space.id, organisation.id
    (warning,) = (await _readiness(client))["warnings"]
    assert "reader@northwind.dev" in warning["message"] and "no personal space" not in warning["message"]

    async with session_scope() as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == "news-feed"))
        ).scalar_one()
        link = OrgConnectorProject(org_id=org_id, connector_id=connector.id, project_id=space_id)
        session.add(link)
    body = await _readiness(client)
    assert body["status"] == "ready" and body["warnings"] == []

    # Turned off again, then the administrator binds the need while it is restricted: the binding lifts it.
    async with session_scope() as session:
        for row in (await session.execute(select(OrgConnectorProject))).scalars():
            await session.delete(row)
    assert (await _readiness(client))["warnings"] != []
    assert (await _bind(client, "news", "news-feed")).status_code == 200
    assert (await _readiness(client))["warnings"] == []


def test_the_audience_is_read_under_a_namespaced_group_as_under_its_bare_name() -> None:
    from tranibor_api.db.models import AssistantInstallation
    from tranibor_api.services.assistant_reach import _audience

    row = AssistantInstallation(audience_groups=["tranibor:northwind:investors", "tranibor:other:ops"])
    names = _audience(row, "northwind")
    assert "investors" in names and "ops" not in names


# -- on PostgreSQL: RLS shows a personal space to its owner alone ------------------------------------------


@pytest.fixture
async def organisation_a(pg_app: Any) -> str:
    """The organisation `a`, which sign-in joins (`OIDC_DEFAULT_ORG=a`)."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = Organization(slug="a", name="A")
        session.add(organisation)
        await session.flush()
        return organisation.id


@without_postgres
async def test_an_administrator_sees_every_member_s_space_and_what_it_reaches(
    pg_app: Any, organisation_a: str
) -> None:
    """Prod, 0.30.6 (#2744): the administrator asking for readiness saw only their own space, so the two other
    members of the audience, whose spaces exist and reach the connector, were counted as having none. Here
    the write need is governed in the console under the connector's identity, the case `unproposable_item`
    still warns about, bound to a `selected_projects` connector turned on for all three spaces."""
    from sqlalchemy import select
    from tranibor_api.db.models import (
        AssistantInstallation,
        AssistantToolBinding,
        Organization,
        OrgConnector,
        User,
    )
    from tranibor_api.db.models.connectors import OrgConnectorProject
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.services.assistant_access import MEMBERS
    from tranibor_api.services.assistant_reach import (
        _audience_spaces,
        governed_by_service,
        unproposable_item,
    )
    from tranibor_api.services.personal_spaces import personal_space

    people = ("admin@a.test", "dev@a.test", "ops@a.test")
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        for email in people:
            await login(client, email)
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, organisation_a)
        assert organisation is not None
        users = {u.email: u for u in (await session.execute(select(User))).scalars()}
        connector = OrgConnector(
            org_id=organisation_a,
            name="broker",
            kind="mcp",
            type="mcp",
            config={},
            availability="selected_projects",
        )
        session.add(connector)
        await session.flush()
        for email in people:
            space = await personal_space(session, organisation, users[email])
            session.add(
                OrgConnectorProject(org_id=organisation_a, connector_id=connector.id, project_id=space.id)
            )
        installation = AssistantInstallation(
            org_id=organisation_a,
            slug="back-office",
            plugin="p",
            plugin_version="1",
            manifest_digest="d",
            assistant_name="a",
            audience_groups=[MEMBERS],
        )
        session.add(installation)
        await session.flush()
        session.add(
            AssistantToolBinding(
                org_id=organisation_a,
                installation_id=installation.id,
                need="orders",
                connector_id=connector.id,
                operations=["place_order"],
                identity="service",
                approval="console",
            )
        )
        ids = installation.id, connector.id, users["admin@a.test"].id

    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ids[2])
        row = await session.get(AssistantInstallation, ids[0])
        connector_row = await session.get(OrgConnector, ids[1])
        assert row is not None and connector_row is not None
        binding = (await session.execute(select(AssistantToolBinding))).scalar_one()
        assert governed_by_service(binding, {"access": "write"}), "the case the readiness still warns about"
        spaces = await _audience_spaces(session, row)
        assert sorted(u.email for u, space in spaces.values() if space is not None) == sorted(people)
        assert await unproposable_item(session, row, "orders", connector_row) is None
