# SPDX-License-Identifier: Apache-2.0
"""A member's Slack account, proven through "Sign in with Slack" (ADR 0245 §1, §4): the adapter's half.

The authorization URL asks for `openid profile`; the code is exchanged with the client secret; the user read
is the Slack user id and its team id from the claims, and an Enterprise Grid user is refused. The connector is
saved only with `client_id` and a non-empty `allowed_tenants`."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from tranibor_adapters import build, egress_hosts, validate_config
from tranibor_adapters.chat_accounts import ChatAccountError, chat_accounts
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.fakes.chat_accounts import FakeSlack

REDIRECT = "https://api.example.test/api/v1/auth/linked-accounts/callback"
CONFIG = {"client_id": "slack-client", "allowed_tenants": ["T1"]}


def _adapter(fake: FakeSlack):  # type: ignore[no-untyped-def]
    return chat_accounts("slack", {**CONFIG, "client_secret": fake.client_secret}, transport=fake.transport())


async def test_the_sign_in_reads_the_user_id_and_the_team_and_keeps_nothing() -> None:
    fake = FakeSlack()
    adapter = _adapter(fake)
    url = adapter.authorize_url(redirect_uri=REDIRECT, state="s")
    assert url.startswith("https://slack.com/openid/connect/authorize?")
    assert parse_qs(urlparse(url).query)["scope"] == ["openid profile"]

    token = await adapter.exchange_code(code=_code(fake, url), redirect_uri=REDIRECT)
    user = await adapter.read_user(token)

    assert (user.external_id, user.tenant, user.login) == ("U1", "T1", "Display U1")
    assert user.avatar_url == "https://avatars.slack-edge.com/U1.png"
    assert token not in repr(adapter) and "slack-client-secret" not in repr(adapter)
    assert adapter.allowed_tenants == ("T1",)


def _code(
    fake: FakeSlack, url: str, user: str = "U1", team: str = "T1", enterprise: str | None = None
) -> str:
    redirect = fake.authorize(url, user, team, enterprise)
    return parse_qs(urlparse(redirect).query)["code"][0]


async def test_a_refused_code_and_an_enterprise_grid_user_are_refused() -> None:
    fake = FakeSlack()
    adapter = _adapter(fake)
    with pytest.raises(ChatAccountError) as bad:
        await adapter.exchange_code(code="nope", redirect_uri=REDIRECT)
    assert bad.value.code == "invalid_code"
    url = adapter.authorize_url(redirect_uri=REDIRECT, state="s")
    token = await adapter.exchange_code(code=_code(fake, url, enterprise="E1"), redirect_uri=REDIRECT)
    with pytest.raises(ChatAccountError) as grid:
        await adapter.read_user(token)
    assert grid.value.code == "enterprise_grid"
    with pytest.raises(ChatAccountError) as anonymous:
        await adapter.read_user("not-a-token")
    assert anonymous.value.code == "invalid_auth"


async def test_a_response_without_the_ids_is_refused() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "name": "someone"})

    adapter = chat_accounts("slack", CONFIG, transport=httpx.MockTransport(respond))
    with pytest.raises(ChatAccountError) as refused:
        await adapter.read_user("t")
    assert refused.value.code == "no_user_or_team_id"


def test_the_connector_is_saved_only_with_its_teams(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)  # the real factory, whatever ran before
    validate_config("chat_account", "slack-oidc", CONFIG)
    for bad in (
        {"client_id": "c"},
        {"client_id": "c", "allowed_tenants": []},
        {"client_id": "c", "allowed_tenants": ["T1", 5]},
        {"allowed_tenants": ["T1"]},
    ):
        with pytest.raises(ConfigurationError):
            validate_config("chat_account", "slack-oidc", bad)
    assert egress_hosts("chat_account", "slack-oidc", CONFIG) == [("slack.com", 443)]
    built = build("chat_account", "slack-oidc", {**CONFIG, "client_secret": "s"})
    assert built.allowed_tenants == ("T1",)
