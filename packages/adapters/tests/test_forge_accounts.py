# SPDX-License-Identifier: Apache-2.0
"""A member's forge account, proven through the forge's OAuth sign-in (ADR 0161): GitHub, GitLab, Forgejo.

The authorization URL asks for the one scope that reads the user and carries PKCE `S256`; the code is
exchanged with the verifier and the client secret; the user read is the forge's numeric id, in each
provider's own shape. Against the fake forge, which checks what a real one checks."""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from tranibor_adapters import build, egress_hosts, validate_config
from tranibor_adapters.errors import AdapterError, ConfigurationError
from tranibor_adapters.fakes.forge_accounts import FakeForge
from tranibor_adapters.forge_accounts import (
    ForgeAccountError,
    ForgeAccounts,
    forge_accounts,
    lookup_user,
    normalise_base_url,
)

VERIFIER = "v" * 64
REDIRECT = "https://api.example.test/api/v1/auth/linked-accounts/callback"


def _challenge(verifier: str = VERIFIER) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _adapter(fake: FakeForge, provider: str, base_url: str | None = None) -> ForgeAccounts:
    config = {"client_id": fake.client_id, "client_secret": fake.client_secret}
    if base_url:
        config["base_url"] = base_url
    return forge_accounts(provider, config, transport=fake.transport())


@pytest.mark.parametrize(
    ("provider", "base_url", "authorize", "token", "user", "scope"),
    [
        (
            "github",
            None,
            "https://github.com/login/oauth/authorize",
            "https://github.com/login/oauth/access_token",
            "https://api.github.com/user",
            "read:user",
        ),
        (
            "github",
            "https://ghe.corp.example",
            "https://ghe.corp.example/login/oauth/authorize",
            "https://ghe.corp.example/login/oauth/access_token",
            "https://ghe.corp.example/api/v3/user",
            "read:user",
        ),
        (
            "gitlab",
            None,
            "https://gitlab.com/oauth/authorize",
            "https://gitlab.com/oauth/token",
            "https://gitlab.com/api/v4/user",
            "read_user",
        ),
        (
            "forgejo",
            "https://forge.corp.example/",
            "https://forge.corp.example/login/oauth/authorize",
            "https://forge.corp.example/login/oauth/access_token",
            "https://forge.corp.example/api/v1/user",
            "read:user",
        ),
    ],
)
async def test_each_forge_proves_the_signed_in_user_by_its_numeric_id(
    provider: str, base_url: str | None, authorize: str, token: str, user: str, scope: str
) -> None:
    fake = FakeForge()
    fake.user("octo", 4242)
    adapter = _adapter(fake, provider, base_url)
    url = adapter.authorize_url(redirect_uri=REDIRECT, state="the-state", code_challenge=_challenge())
    parsed = urlparse(url)
    query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == authorize
    assert query["scope"] == scope and query["code_challenge_method"] == "S256"
    assert query["state"] == "the-state" and query["redirect_uri"] == REDIRECT

    back = parse_qs(urlparse(fake.authorize(url, "octo")).query)
    access = await adapter.exchange_code(code=back["code"][0], redirect_uri=REDIRECT, code_verifier=VERIFIER)
    found = await adapter.read_user(access)

    assert found.external_id == "4242" and found.login == "octo"
    assert found.avatar_url and found.profile_url and found.profile_url.endswith("/octo")
    assert [str(r.url) for r in fake.requests] == [token, user]
    exchange = parse_qs(fake.requests[0].content.decode())
    assert exchange["code_verifier"] == [VERIFIER] and exchange["client_secret"] == [fake.client_secret]


async def test_a_wrong_verifier_or_a_replayed_code_is_refused() -> None:
    fake = FakeForge()
    adapter = _adapter(fake, "github")
    url = adapter.authorize_url(redirect_uri=REDIRECT, state="s", code_challenge=_challenge())
    code = parse_qs(urlparse(fake.authorize(url)).query)["code"][0]
    with pytest.raises(ForgeAccountError) as wrong:
        await adapter.exchange_code(code=code, redirect_uri=REDIRECT, code_verifier="w" * 64)
    assert wrong.value.code == "invalid_grant"
    with pytest.raises(ForgeAccountError) as replayed:
        await adapter.exchange_code(code=code, redirect_uri=REDIRECT, code_verifier=VERIFIER)
    assert replayed.value.code == "bad_verification_code", "GitHub answers 200 with an error field"


async def test_a_user_without_a_numeric_id_is_not_an_account() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "octo", "login": "octo"})

    adapter = forge_accounts("gitlab", {"client_id": "c"}, transport=httpx.MockTransport(respond))
    with pytest.raises(ForgeAccountError) as refused:
        await adapter.read_user("t")
    assert refused.value.code == "no_numeric_user_id"


async def test_an_unreadable_user_is_an_error_naming_the_status() -> None:
    adapter = forge_accounts(
        "forgejo",
        {"client_id": "c", "base_url": "https://forge.example"},
        transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"message": "Bad credentials"})),
    )
    with pytest.raises(ForgeAccountError) as refused:
        await adapter.read_user("t")
    assert refused.value.status == 401


@pytest.mark.parametrize(
    ("provider", "base_url", "url"),
    [
        ("github", "https://github.com", "https://api.github.com/users/Octo.Cat"),
        ("github", "https://ghe.corp.example", "https://ghe.corp.example/api/v3/users/Octo.Cat"),
        ("gitlab", "https://gitlab.com", "https://gitlab.com/api/v4/users?username=Octo.Cat"),
        ("forgejo", "https://forge.corp.example", "https://forge.corp.example/api/v1/users/Octo.Cat"),
    ],
)
async def test_a_login_is_looked_up_on_the_forges_public_profile_without_a_token(
    provider: str, base_url: str, url: str
) -> None:
    """ADR 0245: the numeric id and the login as the forge spells it, read anonymously."""
    fake = FakeForge()
    fake.user("octo.cat", 583231)

    user = await lookup_user(provider, base_url, "Octo.Cat", transport=fake.transport())

    assert (user.external_id, user.login) == ("583231", "octo.cat")
    [request] = fake.requests
    assert str(request.url) == url
    assert "authorization" not in request.headers


async def test_a_login_the_forge_does_not_know_or_cannot_name_is_refused() -> None:
    fake = FakeForge()
    for provider, base in (("github", "https://github.com"), ("gitlab", "https://gitlab.com")):
        with pytest.raises(ForgeAccountError) as unknown:
            await lookup_user(provider, base, "nobody", transport=fake.transport())
        assert unknown.value.code == "not_found"
    for bad in ("../admin", "a/b", "", "-x", "a b", "x" * 256):
        with pytest.raises(ConfigurationError):
            await lookup_user("github", "https://github.com", bad, transport=fake.transport())
    assert len(fake.requests) == 2, "a malformed login never reaches the forge"
    with pytest.raises(ConfigurationError):
        await lookup_user("bitbucket", "https://bitbucket.org", "octo", transport=fake.transport())


async def test_a_forge_that_does_not_answer_a_lookup_is_an_error_naming_it() -> None:
    def answer(status: int, body: object) -> httpx.MockTransport:
        return httpx.MockTransport(lambda request: httpx.Response(status, json=body))

    for transport, code in (
        (answer(500, {"message": "boom"}), "unreadable"),
        (answer(200, ["not", "an", "object"]), "unreadable"),
        (answer(200, {"id": "583231", "login": "octo"}), "no_numeric_user_id"),
    ):
        with pytest.raises(ForgeAccountError) as failed:
            await lookup_user("github", "https://github.com", "octo", transport=transport)
        assert failed.value.code == code

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(ForgeAccountError) as down:
        await lookup_user("github", "https://github.com", "octo", transport=httpx.MockTransport(unreachable))
    assert down.value.code == "unreachable"


async def test_a_forge_that_hides_its_profiles_is_named_private_unless_a_lookup_token_opens_it() -> None:
    """#2709: GHES in private mode or a restricted GitLab answers 401/403 to an anonymous lookup: `private`,
    not a forge failure; the instance connector's read-only token is sent as a bearer and opens it."""
    fake = FakeForge(private=True, lookup_tokens={"read-only"})
    fake.user("octo", 583231)
    for provider, base in (("github", "https://ghe.corp.example"), ("gitlab", "https://gitlab.corp.example")):
        with pytest.raises(ForgeAccountError) as hidden:
            await lookup_user(provider, base, "octo", transport=fake.transport())
        assert (hidden.value.code, hidden.value.status) == ("private", 401)
        with pytest.raises(ForgeAccountError) as wrong:
            await lookup_user(provider, base, "octo", token="stale", transport=fake.transport())
        assert wrong.value.code == "private"
        user = await lookup_user(provider, base, "octo", token="read-only", transport=fake.transport())
        assert user.external_id == "583231"
    assert fake.requests[-1].headers["authorization"] == "Bearer read-only"

    forbidden = httpx.MockTransport(lambda request: httpx.Response(403, json={"message": "Forbidden"}))
    with pytest.raises(ForgeAccountError) as refused:
        await lookup_user("gitlab", "https://gitlab.corp.example", "octo", transport=forbidden)
    assert refused.value.code == "private"
    spent = httpx.MockTransport(
        lambda request: httpx.Response(403, json={}, headers={"x-ratelimit-remaining": "0"})
    )
    with pytest.raises(ForgeAccountError) as limited:
        await lookup_user("github", "https://github.com", "octo", transport=spent)
    assert limited.value.code == "rate_limited"


async def test_a_forge_behind_an_authenticating_proxy_is_named_proxy() -> None:
    """#2709: a redirect to a sign-in page, or an HTML page where JSON was asked, is a proxy no server-side
    call gets through; the redirect is never followed."""
    fake = FakeForge(behind_proxy=True)
    with pytest.raises(ForgeAccountError) as redirected:
        await lookup_user("gitlab", "https://gitlab.corp.example", "octo", transport=fake.transport())
    assert (redirected.value.code, redirected.value.status) == ("proxy", 302)
    assert len(fake.requests) == 1, "the sign-in page is not followed"
    page = httpx.MockTransport(
        lambda request: httpx.Response(
            200, text="<html>Sign in</html>", headers={"content-type": "text/html; charset=utf-8"}
        )
    )
    with pytest.raises(ForgeAccountError) as html:
        await lookup_user("forgejo", "https://forge.corp.example", "octo", transport=page)
    assert html.value.code == "proxy"


def test_the_base_url_is_one_spelling_per_instance() -> None:
    assert normalise_base_url("https://Forge.Example:443/git/") == "https://forge.example/git"
    assert normalise_base_url("https://forge.example:8443") == "https://forge.example:8443"
    for bad in (
        "ftp://forge.example",
        "https://user:pw@forge.example",
        "https://forge.example/?a=1",
        "forge",
    ):
        with pytest.raises(ConfigurationError):
            normalise_base_url(bad)


def test_the_connector_types_declare_their_egress_and_check_their_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)  # the real factory, whatever ran before
    assert egress_hosts("forge_account", "github-oauth", {"client_id": "c"}) == [
        ("github.com", 443),
        ("api.github.com", 443),
    ]
    assert egress_hosts("forge_account", "forgejo-oauth", {"base_url": "https://git.corp.example"}) == [
        ("git.corp.example", 443)
    ]
    validate_config("forge_account", "gitlab-oauth", {"client_id": "c"})
    with pytest.raises(AdapterError):
        validate_config("forge_account", "forgejo-oauth", {"client_id": "c"})
    with pytest.raises(AdapterError):
        validate_config("forge_account", "github-oauth", {"client_id": "c", "base_url": "http://github.com"})
    built = build("forge_account", "gitlab-oauth", {"client_id": "c", "client_secret": "s3cret"})
    assert isinstance(built, ForgeAccounts) and built.provider == "gitlab"
    assert "s3cret" not in repr(built), "the client secret never reaches a log line"
