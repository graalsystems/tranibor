"""The organisation offers its members their notice channels: `/orgs/{org}/notice-connectors` (ADR 0246 §4).

The administrator lists the connectors that tell the members, in order; a member reads and orders those and no
other; the delivery goes through them. Teams runs for real over the fake Bot Framework, and a provider that
only this file registers goes the whole way with nothing of it in the core (ADR 0294 §1).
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

    async def sender(kind: str, type_: str, configuration: dict[str, Any], to: str, message: Any) -> None:
        assert (kind, type_) == ("notify", "email")
        recorder.configurations.append(configuration)
        await recorder.send(to, message)

    personal_notices.set_sender(sender)
    yield recorder
    personal_notices.set_sender(None)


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


def _rows(view: dict[str, Any], of: str = "offered") -> dict[str, dict[str, Any]]:
    return {row["connector"]: row for row in view[of]}


def _offer(*names: str) -> dict[str, list[str]]:
    return {"connectors": list(names)}


async def test_an_organisation_that_named_nothing_offers_nothing(
    client: AsyncClient, admin: str, app: Any
) -> None:
    """Fails with the former fixed list, which offered a Slack no organisation had connected."""
    read = (await client.get(PATH)).json()
    assert (read["offered"], read["available"], read["web_push"]) == ([], [], False)
    assert {"chat/teams", "chat/slack", "notify/email"} <= {p["connector_type"] for p in read["providers"]}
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
    put = await client.put(PATH, json=_offer("teams-bot", "relay"))
    assert put.status_code == 200, put.text
    named = _rows(put.json())
    assert list(named) == ["teams-bot", "relay"] and put.json()["available"] == []
    bot, relay = named["teams-bot"], named["relay"]
    assert (bot["state"], bot["connector_type"], bot["label"]) == ("ready", "chat/teams", "Microsoft Teams")
    assert (bot["members_can_link"], bot["sign_in_type"]) == (False, "chat_account/entra-oidc")
    assert (relay["members_can_link"], relay["sign_in_type"]) == (None, None)
    lea = await _lea(app, client)
    mine = (await lea.get(MINE, params={"org": "northwind"})).json()
    assert mine["channels"] == ["web_push", "teams-bot", "relay"]
    assert {o["channel"]: o["reach"] for o in mine["offered"]} == {
        "web_push": "no_device",
        "teams-bot": "link_account",
        "relay": "ready",
    }
    await _link(LEA)
    mine = (await lea.get(MINE, params={"org": "northwind"})).json()
    assert {o["channel"]: o["reach"] for o in mine["offered"]}["teams-bot"] == "ready"


async def test_a_teams_notice_reaches_the_person_through_the_connector_named(
    client: AsyncClient, admin: str, app: Any, teams: FakeTeamsBot
) -> None:
    await _bot(client)
    assert (await client.put(PATH, json=_offer("teams-bot"))).status_code == 200
    await _lea(app, client)
    await _link(LEA)
    row = await _deliver_one(LEA)
    assert (row.status, row.channel) == ("sent", "teams-bot"), row.outcomes
    ((to, activity),) = teams.sent
    assert to == OID and activity["summary"] == "A step is waiting for you — p · K-1"


@pytest.mark.parametrize("link", [{"verified": False}, {"tenant": OTHER_TENANT}])
async def test_a_teams_account_nobody_proved_here_is_not_reachable(
    client: AsyncClient, admin: str, app: Any, teams: FakeTeamsBot, link: dict[str, Any]
) -> None:
    await _bot(client)
    await client.put(PATH, json=_offer("teams-bot"))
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
    await client.put(PATH, json=_offer("teams-bot", "relay"))
    await _lea(app, client)
    await _link(LEA)
    teams.not_installed.add(OID)
    recorder = Mail()

    class Email:
        async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
            recorder.sent.append((who.user.email, payload))
            return "sent"

    personal_notices.set_channels({"relay": Email()})
    try:
        row = await _deliver_one(LEA)
    finally:
        personal_notices.set_channels(None)
    assert (row.status, row.channel) == ("sent", "relay") and [to for to, _ in recorder.sent] == [LEA]


async def test_a_connector_is_named_only_when_it_can_carry_the_channel(
    client: AsyncClient, admin: str
) -> None:
    await _declare(client, "relay", "notify", "email", SMTP)
    await _declare(client, "deaf", "chat", "slack", {"team_id": "T0NORTH"}, signing_secret="s" * 24)
    sign_in = {"client_id": "11111111-2222-3333-4444-555555555555", "allowed_tenants": [TENANT]}
    await _declare(client, "sign-in", "chat_account", "entra-oidc", sign_in, client_secret="made-up")
    for name, word in (
        ("nowhere", "nowhere"),
        ("sign-in", "can tell a person"),
        ("deaf", "bot_token"),
    ):
        refused = await client.put(PATH, json=_offer(name))
        assert refused.status_code == 422 and word in refused.json()["detail"], refused.text
    assert (await client.put(PATH, json=_offer("relay", "relay"))).status_code == 422, "once each"
    assert (await client.put(PATH, json={"teams": "relay"})).status_code == 422, "the former shape"


async def test_a_connector_deleted_since_is_missing_and_no_longer_offered(
    client: AsyncClient, admin: str, app: Any
) -> None:
    await _bot(client)
    await _declare(client, "relay", "notify", "email", SMTP)
    await client.put(PATH, json=_offer("teams-bot", "relay"))
    assert (await client.delete(f"{ORG}/connectors/relay")).status_code == 204
    assert _rows((await client.get(PATH)).json())["relay"]["state"] == "missing"
    lea = await _lea(app, client)
    assert (await lea.get(MINE, params={"org": "northwind"})).json()["channels"] == ["teams-bot"]
    kept = await client.put(PATH, json=_offer("teams-bot", "relay"))
    assert kept.status_code == 200, "a stale name does not block the other channels"


async def test_an_order_outlives_an_offer_withdrawn(client: AsyncClient, admin: str, app: Any) -> None:
    await _bot(client)
    await _declare(client, "relay", "notify", "email", SMTP)
    await client.put(PATH, json=_offer("teams-bot", "relay"))
    lea = await _lea(app, client)
    await lea.put(MINE, json={"org": "northwind", "channels": ["relay", "teams-bot"]})
    await client.put(PATH, json=_offer("teams-bot"))
    assert (await lea.get(MINE, params={"org": "northwind"})).json()["channels"] == ["teams-bot"]
    await client.put(PATH, json=_offer("teams-bot", "relay"))
    assert (await lea.get(MINE, params={"org": "northwind"})).json()["channels"] == ["relay", "teams-bot"]


async def test_only_the_administrator_reads_names_and_tries(
    client: AsyncClient, admin: str, app: Any
) -> None:
    lea = await _lea(app, client)
    assert (await lea.get(PATH)).status_code == 403
    assert (await lea.put(PATH, json=_offer())).status_code == 403
    assert (await lea.post(f"{PATH}/relay/test")).status_code == 403


async def test_the_test_goes_to_the_administrator_with_the_connector_s_settings(
    client: AsyncClient, admin: str, mail: Mail
) -> None:
    await _declare(client, "relay", "notify", "email", SMTP, password="made-up")  # gitleaks:allow
    assert (await client.post(f"{PATH}/relay/test")).status_code == 422, "not offered yet"
    await client.put(PATH, json=_offer("relay"))
    tried = await client.post(f"{PATH}/relay/test")
    assert tried.status_code == 200 and tried.json() == {"outcome": "sent", "detail": None}
    assert [to for to, _ in mail.sent] == [ADMIN]
    (configuration,) = mail.configurations
    assert (configuration["host"], configuration["port"]) == ("smtp.northwind.example", 465)


async def test_a_failed_test_says_why(client: AsyncClient, admin: str, mail: Mail) -> None:
    from tranibor_adapters.errors import UpstreamError

    mail.error = UpstreamError("email", "SMTP delivery to smtp.northwind.example:465 failed: refused")
    await _declare(client, "relay", "notify", "email", SMTP)
    await client.put(PATH, json=_offer("relay"))
    tried = (await client.post(f"{PATH}/relay/test")).json()
    assert tried["outcome"] == "failed" and "smtp.northwind.example:465" in tried["detail"]


async def test_a_teams_test_names_the_step_that_is_missing(
    client: AsyncClient, admin: str, teams: FakeTeamsBot
) -> None:
    await _bot(client)
    await client.put(PATH, json=_offer("teams-bot"))
    assert (await client.post(f"{PATH}/teams-bot/test")).json()["outcome"] == "link_account"
    await _link(ADMIN)
    teams.not_installed.add(OID)
    refused = (await client.post(f"{PATH}/teams-bot/test")).json()
    assert refused["outcome"] == "not_reachable" and "not installed" in refused["detail"]
    teams.not_installed.clear()
    assert (await client.post(f"{PATH}/teams-bot/test")).json()["outcome"] == "sent"
    assert [to for to, _ in teams.sent] == [OID]


async def test_the_administrator_downloads_the_application_the_bot_needs(
    client: AsyncClient, admin: str, app: Any
) -> None:
    import io
    import json
    import zipfile

    await _bot(client)
    await _declare(client, "relay", "notify", "email", SMTP)
    offered = _rows((await client.put(PATH, json=_offer("teams-bot", "relay"))).json())
    assert offered["teams-bot"]["package"] == "tranibor-teams.zip" and offered["relay"]["package"] is None
    got = await client.get(f"{PATH}/teams-bot/package")
    assert got.status_code == 200 and got.headers["content-type"] == "application/zip"
    assert got.headers["content-disposition"] == 'attachment; filename="tranibor-teams.zip"'
    archive = zipfile.ZipFile(io.BytesIO(got.content))
    assert json.loads(archive.read("manifest.json"))["bots"][0]["botId"] == BOT["app_id"]
    assert all(SECRET.encode() not in archive.read(name) for name in archive.namelist())
    assert (await client.get(f"{PATH}/relay/package")).status_code == 404
    assert (await client.get(f"{PATH}/nowhere/package")).status_code == 404
    lea = await _lea(app, client)
    assert (await lea.get(f"{PATH}/teams-bot/package")).status_code == 403


async def test_the_choice_is_audited_and_leaves_the_other_settings(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import AuditLog, Organization
    from tranibor_api.db.session import session_scope

    await client.put(f"{ORG}/security", json={"approval_freshness_s": 600})
    await _bot(client)
    await client.put(PATH, json=_offer("teams-bot"))
    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(AuditLog).where(AuditLog.action == "org.notice_connectors"))
        (row,) = rows.scalars().all()
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        assert (organisation.settings or {})["approval_freshness_s"] == 600
    assert row.payload["connectors"] == ["teams-bot"]


async def test_two_connectors_of_one_type_are_offered_side_by_side(
    client: AsyncClient, admin: str, app: Any, mail: Mail
) -> None:
    """Fails when a channel is a word of the core: one connector per word, so one relay at most."""
    await _declare(client, "relay", "notify", "email", SMTP)
    await _declare(client, "backup", "notify", "email", {**SMTP, "host": "smtp2.northwind.example"})
    put = await client.put(PATH, json=_offer("backup", "relay"))
    assert put.status_code == 200 and list(_rows(put.json())) == ["backup", "relay"]
    await _lea(app, client)
    assert (await _deliver_one(LEA)).channel == "backup", "the organisation's order is the default"
    assert [c["host"] for c in mail.configurations] == ["smtp2.northwind.example"]


@pytest.fixture
def pager() -> Iterator[list[tuple[dict[str, Any], str, str]]]:
    """A provider no module of the platform knows: registered as an extension registers its own."""
    from tranibor_adapters import ConnectorTypeSpec, registry
    from tranibor_adapters.notices import NoticeSpec

    sent: list[tuple[dict[str, Any], str, str]] = []

    class Pager:
        def __init__(self, configuration: dict[str, Any]) -> None:
            self.configuration = configuration

        async def send(self, channel: str, message: Any) -> None:
            sent.append((self.configuration, channel, message.title))

    spec = ConnectorTypeSpec(
        "Acme pager",
        ("notify",),
        {"type": "object", "properties": {"desk": {"type": "string"}}, "required": ["desk"]},
        ("pager_key",),
        egress=lambda configuration: [],
        notifies=NoticeSpec("Acme pager", "email", needs="pager_key", sender=Pager),
    )
    registry.register("notify", "acme-pager", spec)(Pager)
    yield sent
    registry._REGISTRY.pop(("notify", "acme-pager"))
    registry._SPECS.pop(("notify", "acme-pager"))


async def test_a_provider_the_core_does_not_know_goes_the_whole_way(
    client: AsyncClient, admin: str, app: Any, pager: list[tuple[dict[str, Any], str, str]]
) -> None:
    """ADR 0294 §1: registered here alone, it is listed, set up, offered, ordered, tried and delivered."""
    providers = {p["connector_type"]: p for p in (await client.get(PATH)).json()["providers"]}
    assert providers["notify/acme-pager"] == {
        "connector_type": "notify/acme-pager",
        "label": "Acme pager",
        "needs": "pager_key",
        "elsewhere": [],
        "reaches": "email",
    }
    await _declare(client, "pager", "notify", "acme-pager", {"desk": "ops"}, pager_key="made-up")
    assert list(_rows((await client.get(PATH)).json(), "available")) == ["pager"]
    assert (await client.put(PATH, json=_offer("pager"))).status_code == 200
    lea = await _lea(app, client)
    mine = (await lea.get(MINE, params={"org": "northwind"})).json()
    assert mine["offered"] == [{"channel": "pager", "label": "Acme pager", "reach": "ready"}]
    assert (await lea.put(MINE, json={"org": "northwind", "channels": ["pager"]})).status_code == 200
    assert (await client.post(f"{PATH}/pager/test")).json()["outcome"] == "sent"
    row = await _deliver_one(LEA)
    assert (row.status, row.channel) == ("sent", "pager")
    assert [(c["desk"], c["pager_key"], to) for c, to, _ in pager] == [
        ("ops", "made-up", ADMIN),
        ("ops", "made-up", LEA),
    ]


async def test_a_channel_withdrawn_before_the_delivery_carries_nothing(
    client: AsyncClient, admin: str, app: Any, mail: Mail
) -> None:
    await _declare(client, "relay", "notify", "email", SMTP)
    await client.put(PATH, json=_offer("relay"))
    lea = await _lea(app, client)
    await lea.put(MINE, json={"org": "northwind", "channels": ["relay"]})
    await client.put(PATH, json=_offer())
    assert (await _deliver_one(LEA)).status == "undelivered" and mail.sent == []
