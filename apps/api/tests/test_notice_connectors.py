"""The organisation offers its members their notice channels: `/orgs/{org}/notice-connectors` (ADR 0246 §4).

The administrator names the connector of each channel; a member reads and orders those channels and no other;
the delivery goes through the connector named. Teams runs for real over the fake Bot Framework.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import tranibor_adapters
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.teams import FakeTeamsBot
from tranibor_adapters.notify.web_push import generate_vapid_private_key

from .kits.human_actor import _member, _session

pytestmark = pytest.mark.asyncio

ORG = "/api/v1/orgs/northwind"
PATH = f"{ORG}/notice-connectors"
MINE = "/api/v1/me/notice-channels"
LEA = "lea@northwind.dev"
ADMIN = "admin@northwind.dev"
TENANT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
OTHER_TENANT = "ffffffff-bbbb-cccc-dddd-eeeeeeeeeeee"
OID = "99999999-8888-7777-6666-555555555555"
BOT = {"app_id": "11111111-2222-3333-4444-555555555555", "tenant_id": TENANT}
SECRET = "made-up-bot-secret"  # gitleaks:allow
SMTP = {"host": "smtp.northwind.example", "port": 465, "from_address": "t@northwind.example"}


@pytest.fixture
def web_push_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY", generate_vapid_private_key())


@pytest.fixture
def teams(monkeypatch: pytest.MonkeyPatch) -> FakeTeamsBot:
    fake = FakeTeamsBot(client_secret=SECRET)
    monkeypatch.setattr(tranibor_adapters, "FAKE_TEAMS_BOT", fake)
    return fake


class Mail:
    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[tuple[str, Any]] = []
        self.configurations: list[dict[str, Any]] = []
        self.error = error

    async def send(self, channel: str, message: Any) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append((channel, message))


@pytest.fixture
def mail() -> Iterator[Mail]:
    from tranibor_api.services import personal_notices

    recorder = Mail()

    def factory(channel: str, configuration: dict[str, Any]) -> Mail:
        assert channel == "email"
        recorder.configurations.append(configuration)
        return recorder

    personal_notices.set_notifier_factory(factory)
    yield recorder
    personal_notices.set_notifier_factory(None)


async def _declare(
    client: AsyncClient, name: str, kind: str, type_: str, config: Any, **secrets: str
) -> None:
    body = {"name": name, "kind": kind, "type": type_, "config": config, "allow_egress": True}
    made = await client.post(f"{ORG}/connectors", json={**body, "secret_values": secrets})
    assert made.status_code == 201, made.text


async def _bot(client: AsyncClient, name: str = "teams-bot") -> None:
    await _declare(client, name, "chat", "teams", BOT, client_secret=SECRET)


async def _link(email: str, *, tenant: str = TENANT, verified: bool = True) -> None:
    from tranibor_api.db.models import LinkedAccount, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        user_id = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        session.add(
            LinkedAccount(
                org_id=org_id,
                user_id=user_id,
                provider="entra",
                base_url=f"https://login.microsoftonline.com/{tenant}",
                external_id=OID,
                login="Lea",
                verified=verified,
            )
        )


async def _lea(app: Any, client: AsyncClient) -> AsyncClient:
    await _member(client, LEA, "contributor", [])
    return await _session(app, LEA)


async def _deliver_one(email: str) -> Any:
    from tranibor_api.db.models import Organization, PersonalNotice, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        user_id = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        payload = {"title": "A step is waiting for you", "line": "p · K-1", "url": "https://c.example/1"}
        await personal_notices.queue(
            session, org_id=org_id, user_id=user_id, kind="human_step", reference="r1", payload=payload
        )
    async with session_scope(orgs="*") as session:
        await personal_notices.deliver_due(session)
    async with session_scope(orgs="*") as session:
        return (await session.execute(select(PersonalNotice))).scalar_one()


def _by_channel(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["channel"]: row for row in view["channels"]}


async def test_an_organisation_that_named_nothing_offers_nothing(
    client: AsyncClient, admin: str, app: Any
) -> None:
    """Fails with the former fixed list, which offered a Slack no organisation had connected."""
    read = (await client.get(PATH)).json()
    assert {c: row["state"] for c, row in _by_channel(read).items()} == {
        "teams": "off",
        "slack": "off",
        "email": "off",
    }
    assert read["web_push"] is False
    lea = await _lea(app, client)
    mine = (await lea.get(MINE, params={"org": "northwind"})).json()
    assert (mine["channels"], mine["offered"], mine["is_default"]) == ([], [], True)
    put = await lea.put(MINE, json={"org": "northwind", "channels": ["slack"]})
    assert put.status_code == 422 and "slack" in put.json()["detail"]


@pytest.mark.usefixtures("web_push_key")
async def test_members_are_offered_teams_and_email_and_no_slack(
    client: AsyncClient, admin: str, app: Any
) -> None:
    await _bot(client)
    await _declare(client, "relay", "notify", "email", SMTP)
    put = await client.put(PATH, json={"teams": "teams-bot", "email": "relay"})
    assert put.status_code == 200, put.text
    named = _by_channel(put.json())
    assert (named["teams"]["connector"], named["teams"]["state"]) == ("teams-bot", "ready")
    assert named["teams"]["connector_type"] == "chat/teams" and named["teams"]["choices"] == ["teams-bot"]
    assert named["email"]["members_can_link"] is None and named["teams"]["members_can_link"] is False
    lea = await _lea(app, client)
    mine = (await lea.get(MINE, params={"org": "northwind"})).json()
    assert mine["channels"] == ["web_push", "teams", "email"]
    assert {o["channel"]: o["reach"] for o in mine["offered"]} == {
        "web_push": "no_device",
        "teams": "link_account",
        "email": "ready",
    }
    await _link(LEA)
    mine = (await lea.get(MINE, params={"org": "northwind"})).json()
    assert {o["channel"]: o["reach"] for o in mine["offered"]}["teams"] == "ready"


async def test_a_teams_notice_reaches_the_person_through_the_connector_named(
    client: AsyncClient, admin: str, app: Any, teams: FakeTeamsBot
) -> None:
    await _bot(client)
    assert (await client.put(PATH, json={"teams": "teams-bot"})).status_code == 200
    await _lea(app, client)
    await _link(LEA)
    row = await _deliver_one(LEA)
    assert (row.status, row.channel) == ("sent", "teams"), row.outcomes
    ((to, activity),) = teams.sent
    assert to == OID and activity["summary"] == "A step is waiting for you"


@pytest.mark.parametrize("link", [{"verified": False}, {"tenant": OTHER_TENANT}])
async def test_a_teams_account_nobody_proved_here_is_not_reachable(
    client: AsyncClient, admin: str, app: Any, teams: FakeTeamsBot, link: dict[str, Any]
) -> None:
    await _bot(client)
    await client.put(PATH, json={"teams": "teams-bot"})
    await _lea(app, client)
    await _link(LEA, **link)
    assert (await _deliver_one(LEA)).status == "undelivered"
    assert teams.requests == []


async def test_a_person_without_the_bot_gets_the_next_channel_at_once(
    client: AsyncClient, admin: str, app: Any, teams: FakeTeamsBot
) -> None:
    """Fails when Teams' 403 is an outage: the notice would wait five attempts before the e-mail."""
    from tranibor_api.services import personal_notices

    await _bot(client)
    await _declare(client, "relay", "notify", "email", SMTP)
    await client.put(PATH, json={"teams": "teams-bot", "email": "relay"})
    await _lea(app, client)
    await _link(LEA)
    teams.not_installed.add(OID)
    recorder = Mail()

    class Email:
        async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
            recorder.sent.append((who.user.email, payload))
            return "sent"

    personal_notices.set_channels({"email": Email()})
    try:
        row = await _deliver_one(LEA)
    finally:
        personal_notices.set_channels(None)
    assert (row.status, row.channel) == ("sent", "email") and [to for to, _ in recorder.sent] == [LEA]


async def test_a_connector_is_named_only_when_it_can_carry_the_channel(
    client: AsyncClient, admin: str
) -> None:
    await _declare(client, "relay", "notify", "email", SMTP)
    await _declare(client, "deaf", "chat", "slack", {"team_id": "T0NORTH"}, signing_secret="s" * 24)
    for body, word in (
        ({"teams": "nowhere"}, "chat/teams"),
        ({"teams": "relay"}, "chat/teams"),
        ({"slack": "deaf"}, "bot_token"),
    ):
        refused = await client.put(PATH, json=body)
        assert refused.status_code == 422 and word in refused.json()["detail"], refused.text
    assert (await client.put(PATH, json={"sms": "relay"})).status_code == 422


async def test_a_connector_deleted_since_is_missing_and_no_longer_offered(
    client: AsyncClient, admin: str, app: Any
) -> None:
    await _bot(client)
    await _declare(client, "relay", "notify", "email", SMTP)
    await client.put(PATH, json={"teams": "teams-bot", "email": "relay"})
    assert (await client.delete(f"{ORG}/connectors/relay")).status_code == 204
    assert _by_channel((await client.get(PATH)).json())["email"]["state"] == "missing"
    lea = await _lea(app, client)
    assert (await lea.get(MINE, params={"org": "northwind"})).json()["channels"] == ["teams"]
    kept = await client.put(PATH, json={"teams": "teams-bot", "email": "relay"})
    assert kept.status_code == 200, "a stale name does not block the other channels"


async def test_an_order_outlives_an_offer_withdrawn(client: AsyncClient, admin: str, app: Any) -> None:
    await _bot(client)
    await _declare(client, "relay", "notify", "email", SMTP)
    await client.put(PATH, json={"teams": "teams-bot", "email": "relay"})
    lea = await _lea(app, client)
    await lea.put(MINE, json={"org": "northwind", "channels": ["email", "teams"]})
    await client.put(PATH, json={"teams": "teams-bot"})
    assert (await lea.get(MINE, params={"org": "northwind"})).json()["channels"] == ["teams"]
    await client.put(PATH, json={"teams": "teams-bot", "email": "relay"})
    assert (await lea.get(MINE, params={"org": "northwind"})).json()["channels"] == ["email", "teams"]


async def test_only_the_administrator_reads_names_and_tries(
    client: AsyncClient, admin: str, app: Any
) -> None:
    lea = await _lea(app, client)
    assert (await lea.get(PATH)).status_code == 403
    assert (await lea.put(PATH, json={})).status_code == 403
    assert (await lea.post(f"{PATH}/email/test")).status_code == 403


async def test_the_test_goes_to_the_administrator_with_the_connector_s_settings(
    client: AsyncClient, admin: str, mail: Mail
) -> None:
    await _declare(client, "relay", "notify", "email", SMTP, password="made-up")  # gitleaks:allow
    assert (await client.post(f"{PATH}/email/test")).status_code == 422, "not offered yet"
    await client.put(PATH, json={"email": "relay"})
    tried = await client.post(f"{PATH}/email/test")
    assert tried.status_code == 200 and tried.json() == {"outcome": "sent", "detail": None}
    assert [to for to, _ in mail.sent] == [ADMIN]
    (configuration,) = mail.configurations
    assert (configuration["host"], configuration["port"]) == ("smtp.northwind.example", 465)


async def test_a_failed_test_says_why(client: AsyncClient, admin: str, mail: Mail) -> None:
    from tranibor_adapters.errors import UpstreamError

    mail.error = UpstreamError("email", "SMTP delivery to smtp.northwind.example:465 failed: refused")
    await _declare(client, "relay", "notify", "email", SMTP)
    await client.put(PATH, json={"email": "relay"})
    tried = (await client.post(f"{PATH}/email/test")).json()
    assert tried["outcome"] == "failed" and "smtp.northwind.example:465" in tried["detail"]


async def test_a_teams_test_names_the_step_that_is_missing(
    client: AsyncClient, admin: str, teams: FakeTeamsBot
) -> None:
    await _bot(client)
    await client.put(PATH, json={"teams": "teams-bot"})
    assert (await client.post(f"{PATH}/teams/test")).json()["outcome"] == "link_account"
    await _link(ADMIN)
    teams.not_installed.add(OID)
    assert (await client.post(f"{PATH}/teams/test")).json()["outcome"] == "not_installed"
    teams.not_installed.clear()
    assert (await client.post(f"{PATH}/teams/test")).json()["outcome"] == "sent"
    assert [to for to, _ in teams.sent] == [OID]


async def test_the_choice_is_audited_and_leaves_the_other_settings(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import AuditLog, Organization
    from tranibor_api.db.session import session_scope

    await client.put(f"{ORG}/security", json={"approval_freshness_s": 600})
    await _bot(client)
    await client.put(PATH, json={"teams": "teams-bot"})
    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(AuditLog).where(AuditLog.action == "org.notice_connectors"))
        (row,) = rows.scalars().all()
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        assert (organisation.settings or {})["approval_freshness_s"] == 600
    assert row.payload["connectors"] == {"teams": "teams-bot"}
