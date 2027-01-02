# SPDX-License-Identifier: Apache-2.0
"""The Teams bot tells one person, named by their Entra object id (ADR 0246 §4), or a channel (ADR 0310)."""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest
import tranibor_adapters
from jsonschema import Draft202012Validator
from tranibor_adapters import build, spec_of
from tranibor_adapters.errors import AdapterError, ConfigurationError, UpstreamError
from tranibor_adapters.fakes.teams import FakeTeamsBot
from tranibor_adapters.notices import send_notice
from tranibor_adapters.notify.teams_bot import (
    TeamsBotNotifier,
    TeamsBotNotInstalledError,
    channel_of_link,
    check_config,
    instance_of_config,
)
from tranibor_core.domain import Message
from tranibor_core.egress import AllowedRule, EgressPolicy, EgressRefusedError, use_policy

APP = "11111111-2222-3333-4444-555555555555"
TENANT = "AAAAAAAA-bbbb-cccc-dddd-eeeeeeeeeeee"
LEA = "99999999-8888-7777-6666-555555555555"
SECRET = "made-up-bot-secret"  # gitleaks:allow
NOTICE = Message(title="A step is waiting for you", body="billing-api · BIL-1", url="https://c.example/i/1")


def _open(*hosts: str) -> EgressPolicy:
    names = hosts or ("login.microsoftonline.com", "smba.trafficmanager.net")
    return EgressPolicy(org="northwind", rules=tuple(AllowedRule(h) for h in names), mode="enforce")


def _bot(fake: FakeTeamsBot, secret: str = SECRET) -> TeamsBotNotifier:
    return TeamsBotNotifier(app_id=APP, tenant_id=TENANT, client_secret=secret, transport=fake.transport())


async def test_the_person_gets_one_card_with_the_link_and_a_readable_toast() -> None:
    fake = FakeTeamsBot(client_secret=SECRET)
    with use_policy(_open()):
        await _bot(fake).send(LEA.upper(), NOTICE)
    ((to, activity),) = fake.sent
    assert to == LEA
    assert activity["summary"] == "A step is waiting for you — billing-api · BIL-1"
    card = activity["attachments"][0]["content"]
    assert card["actions"] == [
        {"type": "Action.OpenUrl", "title": "Open in Tranibor", "url": "https://c.example/i/1"}
    ]


async def test_the_bot_signs_in_to_its_own_directory_and_names_it_to_teams() -> None:
    fake = FakeTeamsBot(client_secret=SECRET)
    with use_policy(_open()):
        await _bot(fake).send(LEA, NOTICE)
    token, opened, _ = fake.requests
    assert token.url.path == f"/{TENANT.lower()}/oauth2/v2.0/token"
    assert parse_qs(token.content.decode())["scope"] == ["https://api.botframework.com/.default"]
    body = json.loads(opened.content)
    assert body["bot"] == {"id": f"28:{APP}"} and body["tenantId"] == TENANT.lower()
    assert all(SECRET not in str(r.url) and SECRET.encode() not in r.content for r in fake.requests[1:])


async def test_a_person_without_the_bot_is_told_apart_from_an_outage() -> None:
    fake = FakeTeamsBot()
    fake.not_installed.add(LEA)
    with use_policy(_open()), pytest.raises(TeamsBotNotInstalledError, match="ForbiddenOperationException"):
        await _bot(fake).send(LEA, NOTICE)
    assert fake.sent == []


async def test_a_wrong_secret_is_an_error_without_the_secret() -> None:
    with use_policy(_open()), pytest.raises(UpstreamError) as refused:
        await _bot(FakeTeamsBot(client_secret="another")).send(LEA, NOTICE)  # gitleaks:allow
    assert not isinstance(refused.value, TeamsBotNotInstalledError)
    assert "invalid_client" in str(refused.value) and SECRET not in str(refused.value)
    assert SECRET not in repr(_bot(FakeTeamsBot()))


async def test_an_unreachable_teams_is_an_upstream_error() -> None:
    def dead(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    bot = TeamsBotNotifier(
        app_id=APP, tenant_id=TENANT, client_secret=SECRET, transport=httpx.MockTransport(dead)
    )
    with use_policy(_open()), pytest.raises(UpstreamError, match="unreachable"):
        await bot.send(LEA, NOTICE)


async def test_a_host_the_organisation_has_not_opened_is_refused() -> None:
    fake = FakeTeamsBot()
    with use_policy(_open("login.microsoftonline.com")), pytest.raises(EgressRefusedError):
        await _bot(fake).send(LEA, NOTICE)
    assert fake.sent == []


@pytest.mark.parametrize("person", ["lea@northwind.dev", "#general", "", "29:abc"])
async def test_only_an_object_id_names_a_person(person: str) -> None:
    fake = FakeTeamsBot()
    with use_policy(_open()), pytest.raises(UpstreamError):
        await _bot(fake).send(person, NOTICE)
    assert fake.requests == []


@pytest.mark.parametrize(
    "config",
    [{}, {"app_id": APP}, {"app_id": APP, "tenant_id": "northwind"}, {"app_id": 7, "tenant_id": TENANT}],
)
def test_a_connector_is_saved_only_with_its_two_guids(config: dict[str, object]) -> None:
    with pytest.raises(ConfigurationError):
        check_config(config)


def test_the_type_seals_its_secret_offers_no_operation_and_names_its_hosts() -> None:
    spec = spec_of("chat", "teams")
    assert spec is not None and spec.operations == () and spec.secret_fields == ("client_secret",)
    assert spec.egress is not None
    assert {host for host, _ in spec.egress({})} == {"login.microsoftonline.com", "smba.trafficmanager.net"}


def test_the_instance_is_the_one_a_linked_entra_account_has() -> None:
    assert instance_of_config({"tenant_id": TENANT}) == f"https://login.microsoftonline.com/{TENANT.lower()}"


async def test_the_fakes_run_the_real_bot_over_the_fake_framework(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_FAKES", "1")
    monkeypatch.setattr(tranibor_adapters, "FAKE_TEAMS_BOT", None)
    config = {"app_id": APP, "tenant_id": TENANT, "client_secret": SECRET}
    with use_policy(_open()):
        await build("chat", "teams", config).send(LEA, NOTICE)
    assert [to for to, _ in tranibor_adapters.FAKE_TEAMS_BOT.sent] == [LEA]
    with pytest.raises(AdapterError):
        build("chat", "teams", {"app_id": APP, "tenant_id": TENANT})


# ───────────────────────────── a channel (ADR 0310) ─────────────────────────────

CHANNEL = "19:a1b2c3d4e5f60718293a4b5c6d7e8f90@thread.tacv2"
LINK = (
    "https://teams.microsoft.com/l/channel/19%3aa1b2c3d4e5f60718293a4b5c6d7e8f90%40thread.tacv2/General"
    f"?groupId=0f0f0f0f-1111-2222-3333-444444444444&tenantId={TENANT.lower()}"
)


async def test_a_channel_gets_one_new_post_with_the_card_in_a_single_call() -> None:
    fake = FakeTeamsBot(client_secret=SECRET)
    with use_policy(_open()):
        await _bot(fake).send(CHANNEL, NOTICE)
    ((to, activity),) = fake.sent
    assert to == CHANNEL and activity["summary"] == "A step is waiting for you — billing-api · BIL-1"
    _, opened = fake.requests
    body = json.loads(opened.content)
    assert body["isGroup"] is True and "members" not in body
    assert body["channelData"] == {"channel": {"id": CHANNEL}, "tenant": {"id": TENANT.lower()}}
    assert body["bot"] == {"id": f"28:{APP}"}


async def test_a_channel_of_a_team_without_the_bot_is_told_apart_from_an_outage() -> None:
    fake = FakeTeamsBot()
    fake.not_installed.add(CHANNEL)
    with use_policy(_open()), pytest.raises(TeamsBotNotInstalledError, match="channel's team"):
        await _bot(fake).send(CHANNEL, NOTICE)
    assert fake.sent == []


async def test_a_404_for_a_person_stays_an_outage() -> None:
    def gone(request: httpx.Request) -> httpx.Response:
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(404, json={"error": {"code": "NotFound"}})

    bot = TeamsBotNotifier(
        app_id=APP, tenant_id=TENANT, client_secret=SECRET, transport=httpx.MockTransport(gone)
    )
    with use_policy(_open()), pytest.raises(UpstreamError) as failed:
        await bot.send(LEA, NOTICE)
    assert not isinstance(failed.value, TeamsBotNotInstalledError)


@pytest.mark.parametrize(
    "text",
    [
        CHANNEL,
        LINK,
        f"  {LINK}  ",
        LINK.replace("teams.microsoft.com", "teams.cloud.microsoft"),
        LINK.replace("%3a", "%3A").replace("%40", "@"),
        "19:abc-DEF_1.2@thread.skype",
    ],
)
def test_a_channel_is_named_by_its_link_or_its_id(text: str) -> None:
    expected = "19:abc-DEF_1.2@thread.skype" if "skype" in text else CHANNEL
    assert channel_of_link(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "#general",
        LEA,
        LINK.replace("https://", "http://"),
        LINK.replace("teams.microsoft.com", "teams.microsoft.com.evil.example"),
        LINK.replace("/l/channel/", "/l/chat/"),
        "https://teams.microsoft.com/l/channel/",
        "https://teams.microsoft.com/l/channel/19%3ano-thread/General",
        "19:abc@thread.tacv2/../x",
    ],
)
def test_what_names_no_channel_is_none(text: str) -> None:
    assert channel_of_link(text) is None


def test_the_schema_of_a_destination_takes_exactly_what_names_a_channel() -> None:
    spec = spec_of("chat", "teams")
    assert spec is not None and spec.notifies is not None
    place, address = spec.notifies.place, spec.notifies.address
    assert place is not None and address is not None
    validator = Draft202012Validator(dict(place))
    for good in (CHANNEL, LINK, LINK.replace("teams.microsoft.com", "teams.cloud.microsoft")):
        assert validator.is_valid({"channel": good}) and address({"channel": good}) == CHANNEL
    for bad in (
        "#general",
        LEA,
        LINK.replace("https://", "http://"),
        "https://teams.microsoft.com/l/chat/x/y",
    ):
        assert not validator.is_valid({"channel": bad}), bad
    assert not validator.is_valid({"channel": CHANNEL, "extra": 1})


async def test_a_saved_channel_is_reached_through_send_notice() -> None:
    fake = FakeTeamsBot(client_secret=SECRET)
    config = {"app_id": APP, "tenant_id": TENANT, "client_secret": SECRET}
    spec = spec_of("chat", "teams")
    assert spec is not None and spec.notifies is not None and spec.notifies.address is not None
    address = spec.notifies.address({"channel": LINK})
    original = TeamsBotNotifier.__init__

    def with_fake(self: TeamsBotNotifier, **kwargs: object) -> None:
        original(self, **{**kwargs, "transport": fake.transport()})  # type: ignore[arg-type]

    with use_policy(_open()), pytest.MonkeyPatch.context() as patch:
        patch.setattr(TeamsBotNotifier, "__init__", with_fake)
        await send_notice("chat", "teams", config, address, NOTICE)
    assert [to for to, _ in fake.sent] == [CHANNEL]
