"""A person's order of notice channels: `/me/notice-channels` (S89-71, ADR 0246 section 4).

The routes read and write the order `personal_notices.order_of` reads, and the delivery follows what the
route wrote (the test that holds it fails with the delivery reading the default).
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .conftest import login
from .kits.human_actor import _member, _session

pytestmark = pytest.mark.asyncio

LEA = "lea@northwind.dev"
PATH = "/api/v1/me/notice-channels"
NAMED = ["teams", "slack", "email"]
DEFAULT = ["web_push", *NAMED]


@pytest.fixture(autouse=True)
def every_channel_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    """What the organisation offers is `test_notice_connectors.py`'s; here it offers these names."""
    from tranibor_api.services import personal_notices

    async def everything(session: Any, organisation: Any) -> list[str]:
        return list(DEFAULT)

    monkeypatch.setattr(personal_notices, "offered", everything)
    monkeypatch.setattr(personal_notices, "named_connectors", lambda organisation: list(NAMED))


class Recorder:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        self.sent.append(payload)
        return "sent"


async def _person(app: Any, client: AsyncClient, email: str = LEA) -> AsyncClient:
    if not client.cookies.get("tranibor_session"):
        await login(client, "admin@northwind.dev")
    await _member(client, email, "contributor", [])
    return await _session(app, email)


async def test_a_person_with_no_order_reads_the_default(client: AsyncClient, org: str, app: Any) -> None:
    lea = await _person(app, client)
    response = await lea.get(PATH, params={"org": "northwind"})
    assert response.status_code == 200, response.text
    read = response.json()
    assert (read["org"], read["channels"], read["is_default"]) == ("northwind", DEFAULT, True)
    assert read["offered"] == [
        {"channel": "web_push", "label": None, "reach": "no_device"},
        {"channel": "teams", "label": None, "reach": "link_account"},
        {"channel": "slack", "label": None, "reach": "link_account"},
        {"channel": "email", "label": None, "reach": "link_account"},
    ]


async def test_the_order_written_is_the_order_read_and_may_be_empty(
    client: AsyncClient, org: str, app: Any
) -> None:
    lea = await _person(app, client)
    put = await lea.put(PATH, json={"org": "northwind", "channels": ["email", "slack"]})
    assert put.status_code == 200, put.text
    assert put.json()["channels"] == ["email", "slack"] and put.json()["is_default"] is False
    assert (await lea.get(PATH, params={"org": "northwind"})).json()["channels"] == ["email", "slack"]
    again = await lea.put(PATH, json={"org": "northwind", "channels": []})
    assert again.status_code == 200
    assert again.json()["channels"] == [] and again.json()["is_default"] is False
    assert (await lea.get(PATH, params={"org": "northwind"})).json()["channels"] == []


@pytest.mark.parametrize("channels", [["slack", "slack"], ["sms"], ["web_push", "slack", "email", "email"]])
async def test_a_repeated_or_unoffered_channel_is_a_422(
    client: AsyncClient, org: str, app: Any, channels: list[str]
) -> None:
    lea = await _person(app, client)
    response = await lea.put(PATH, json={"org": "northwind", "channels": channels})
    assert response.status_code == 422, response.text
    assert (await lea.get(PATH, params={"org": "northwind"})).json()["is_default"] is True


async def test_an_organisation_the_caller_is_not_in_is_a_404(client: AsyncClient, org: str, app: Any) -> None:
    lea = await _person(app, client)
    assert (await lea.get(PATH, params={"org": "nowhere"})).status_code == 404
    put = await lea.put(PATH, json={"org": "nowhere", "channels": ["email"]})
    assert put.status_code == 404


async def test_the_routes_need_a_session_and_refuse_a_token(client: AsyncClient, admin: str) -> None:
    token = (await client.post("/api/v1/me/tokens", json={"name": "ci"})).json()["token"]
    client.cookies.clear()
    assert (await client.get(PATH, params={"org": "northwind"})).status_code == 401
    header = {"Authorization": f"Bearer {token}"}
    got = await client.get(PATH, params={"org": "northwind"}, headers=header)
    put = await client.put(PATH, json={"org": "northwind", "channels": ["email"]}, headers=header)
    assert got.status_code == 403 and put.status_code == 403


async def test_one_person_s_order_is_not_another_s(client: AsyncClient, org: str, app: Any) -> None:
    lea = await _person(app, client)
    max_ = await _person(app, client, "max@northwind.dev")
    assert (await lea.put(PATH, json={"org": "northwind", "channels": ["email"]})).status_code == 200
    assert (await max_.get(PATH, params={"org": "northwind"})).json()["is_default"] is True


async def test_a_change_is_audited(client: AsyncClient, org: str, app: Any) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    lea = await _person(app, client)
    await lea.put(PATH, json={"org": "northwind", "channels": ["slack"]})
    async with session_scope(orgs="*") as session:
        rows = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "notice.channels")))
            .scalars()
            .all()
        )
    assert len(rows) == 1 and rows[0].payload["channels"] == ["slack"]


async def test_the_delivery_follows_the_order_the_route_wrote(
    client: AsyncClient, org: str, app: Any
) -> None:
    """Fails when `deliver_due` ignores the stored order: the default would try Slack before e-mail."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    lea = await _person(app, client)
    assert (await lea.put(PATH, json={"org": "northwind", "channels": ["email", "slack"]})).status_code == 200
    async with session_scope(orgs="*") as session:
        user_id = (await session.execute(select(User.id).where(User.email == LEA))).scalar_one()
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        await personal_notices.queue(
            session,
            org_id=org_id,
            user_id=user_id,
            kind="human_step",
            reference="r1",
            payload={
                "kind": "human_step",
                "title": "t",
                "line": "l",
                "url": "https://c.example/x",
                "refs": {},
            },
        )
    slack, email = Recorder(), Recorder()
    personal_notices.set_channels({"web_push": _Down(), "slack": slack, "email": email})
    try:
        async with session_scope(orgs="*") as session:
            await personal_notices.deliver_due(session)
    finally:
        personal_notices.set_channels(None)
    assert email.sent and not slack.sent


class _Down:
    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        return "not_reachable"
