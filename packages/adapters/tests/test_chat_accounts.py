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
from tranibor_adapters.fakes.chat_accounts import FakeEntra, FakeNotion, FakeSlack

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


ENTRA = {"client_id": "entra-client", "allowed_tenants": ["1a2b3c4d-2222-3333-4444-5555abcdef55"]}
TID = "1a2b3c4d-2222-3333-4444-5555abcdef55"
OID = "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"


def _entra(fake: FakeEntra):  # type: ignore[no-untyped-def]
    return chat_accounts("entra", {**ENTRA, "client_secret": fake.client_secret}, transport=fake.transport())


def _entra_code(fake: FakeEntra, url: str, tid: str = TID) -> str:
    return parse_qs(urlparse(fake.authorize(url, OID, tid)).query)["code"][0]


async def test_entra_reads_the_oid_and_the_tid_from_the_id_token_and_keeps_nothing() -> None:
    fake = FakeEntra()
    adapter = _entra(fake)
    url = adapter.authorize_url(
        redirect_uri=REDIRECT, state="s", code_challenge=_challenge("v" * 50), nonce="n1"
    )

    user = await adapter.sign_in(
        code=_entra_code(fake, url), redirect_uri=REDIRECT, code_verifier="v" * 50, nonce="n1"
    )

    assert (user.external_id, user.tenant) == (OID.lower(), TID), "a GUID is compared in lower case"
    assert user.login.startswith("Display ") and user.avatar_url is None
    assert all(token not in repr(adapter) for token in (*fake.tokens, fake.client_secret))
    assert not hasattr(user, "token")


async def test_entra_compares_a_directory_in_lower_case_whatever_its_spelling() -> None:
    fake = FakeEntra()
    capitals = TID.upper()
    assert capitals != TID
    adapter = chat_accounts(
        "entra",
        {**ENTRA, "allowed_tenants": [capitals], "client_secret": fake.client_secret},
        transport=fake.transport(),
    )
    assert adapter.allowed_tenants == (TID,)
    url = adapter.authorize_url(
        redirect_uri=REDIRECT, state="s", code_challenge=_challenge("v" * 50), nonce="n1"
    )
    # The directory writes its own id (tid and iss) in capitals.
    user = await adapter.sign_in(
        code=_entra_code(fake, url, tid=capitals), redirect_uri=REDIRECT, code_verifier="v" * 50, nonce="n1"
    )
    assert user.tenant == TID, "the instance is the lower-case spelling"


def _challenge(verifier: str) -> str:
    import base64
    import hashlib

    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


async def test_entra_refuses_a_wrong_verifier_nonce_audience_or_issuer() -> None:
    fake = FakeEntra()
    adapter = _entra(fake)
    url = adapter.authorize_url(
        redirect_uri=REDIRECT, state="s", code_challenge=_challenge("v" * 50), nonce="n1"
    )

    async def refused(code: str, verifier: str = "v" * 50, nonce: str = "n1") -> str:
        with pytest.raises(ChatAccountError) as bad:
            await adapter.sign_in(code=code, redirect_uri=REDIRECT, code_verifier=verifier, nonce=nonce)
        return bad.value.code

    assert await refused(_entra_code(fake, url), verifier="w" * 50) == "invalid_grant", "PKCE is enforced"
    assert await refused(_entra_code(fake, url), nonce="other") == "nonce_mismatch"
    assert await refused(_entra_code(fake, url), nonce="") == "nonce_mismatch", (
        "no nonce asked, none accepted"
    )
    fake.audience = "someone-else"
    assert await refused(_entra_code(fake, url)) == "wrong_audience"
    fake.audience = None
    assert await refused("nope") == "invalid_grant"
    # An ID token whose issuer is not the directory it names: a valid tid, an iss that says otherwise.
    assert await refused(_entra_code(fake, url, tid="not-a-guid")) == "wrong_issuer"
    fake.issuer_tenant = "99999999-8888-7777-6666-555555555555"
    assert await refused(_entra_code(fake, url)) == "wrong_issuer", "iss names another directory"
    fake.issuer_tenant, fake.issuer_suffix = None, ""
    assert await refused(_entra_code(fake, url)) == "wrong_issuer", "iss without /v2.0"
    fake.issuer_suffix = "/v2.0"
    # An ID token with no nonce claim at all: required, not merely compared when present.
    fake.omit_nonce = True
    assert await refused(_entra_code(fake, url)) == "nonce_mismatch"
    fake.omit_nonce = False


async def test_an_entra_response_without_an_id_token_or_an_oid_is_refused() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"access_token": "a"})

    adapter = chat_accounts("entra", ENTRA, transport=httpx.MockTransport(respond))
    with pytest.raises(ChatAccountError) as refused:
        await adapter.sign_in(code="c", redirect_uri=REDIRECT, code_verifier="v", nonce="n")
    assert refused.value.code == "no_id_token"


NOTION = {"client_id": "notion-client", "allowed_tenants": ["6a7b8c9d-0000-1111-2222-333344445555"]}


def _notion(fake: FakeNotion):  # type: ignore[no-untyped-def]
    return chat_accounts(
        "notion", {**NOTION, "client_secret": fake.client_secret}, transport=fake.transport()
    )


async def test_notion_names_the_person_and_the_workspace_in_the_token_response_and_drops_the_token() -> None:
    fake = FakeNotion()
    adapter = _notion(fake)
    url = adapter.authorize_url(redirect_uri=REDIRECT, state="s")
    assert parse_qs(urlparse(url).query)["owner"] == ["user"]

    def code(owner: str = "user") -> str:
        return parse_qs(urlparse(fake.authorize(url, "ABCD-1", "WS-1", owner=owner)).query)["code"][0]

    user = await adapter.sign_in(code=code(), redirect_uri=REDIRECT)
    assert (user.external_id, user.tenant) == ("abcd-1", "ws-1")
    assert user.avatar_url == "https://s3.notion.example/ABCD-1.png"
    assert all(token not in repr(user) for token in fake.tokens)
    with pytest.raises(ChatAccountError) as bot:
        await adapter.sign_in(code=code(owner="workspace"), redirect_uri=REDIRECT)
    assert bot.value.code == "owner_not_user"
    with pytest.raises(ChatAccountError) as nope:
        await adapter.sign_in(code="nope", redirect_uri=REDIRECT)
    assert nope.value.code == "invalid_grant"
    wrong = chat_accounts("notion", {**NOTION, "client_secret": "wrong"}, transport=fake.transport())
    with pytest.raises(ChatAccountError) as unauthorised:
        await wrong.sign_in(code=code(), redirect_uri=REDIRECT)
    assert unauthorised.value.code == "invalid_client"


def test_entra_and_notion_connectors_are_saved_only_with_their_tenants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    for type_name, config, host in (
        ("entra-oidc", ENTRA, "login.microsoftonline.com"),
        ("notion-oidc", NOTION, "api.notion.com"),
    ):
        validate_config("chat_account", type_name, config)
        assert egress_hosts("chat_account", type_name, config) == [(host, 443)]
        for bad in (
            {"client_id": "c"},
            {"client_id": "c", "allowed_tenants": []},
            {"client_id": "c", "allowed_tenants": ["T0123"]},
            {"allowed_tenants": config["allowed_tenants"]},
        ):
            with pytest.raises(ConfigurationError):
                validate_config("chat_account", type_name, bad)
    upper = {**ENTRA, "allowed_tenants": [TID.upper()], "client_secret": "s"}
    assert build("chat_account", "entra-oidc", upper).allowed_tenants == (TID,)
