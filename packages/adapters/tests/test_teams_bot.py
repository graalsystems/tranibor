# SPDX-License-Identifier: Apache-2.0
"""The Teams bot tells one person, named by their Entra object id (ADR 0246 §4)."""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest
import tranibor_adapters
from tranibor_adapters import build, spec_of
from tranibor_adapters.errors import AdapterError, ConfigurationError, UpstreamError
from tranibor_adapters.fakes.teams import FakeTeamsBot
from tranibor_adapters.notify.teams_bot import (
    TeamsBotNotifier,
    TeamsBotNotInstalledError,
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
    assert activity["summary"] == "A step is waiting for you"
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
