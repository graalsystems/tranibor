"""The RFC 8693 client against the fake identity provider (S63-07, ADR 0135)."""

from __future__ import annotations

import pytest
from tranibor_adapters.fakes.identity_provider import ENDPOINT, FakeIdentityProvider
from tranibor_adapters.token_exchange import (
    GRANT_EXCHANGE,
    TOKEN_TYPE_ACCESS,
    ExchangeRefused,
    TokenExchangeClient,
    claims_of,
)


def _client(idp: FakeIdentityProvider) -> TokenExchangeClient:
    return TokenExchangeClient(
        ENDPOINT, client_id="tranibor", client_secret="s3cret", transport=idp.transport()
    )


async def test_the_exchange_sends_the_rfc_8693_request_and_returns_the_persons_token() -> None:
    idp = FakeIdentityProvider(access_tokens={"person-token": "sub-1"})
    issued = await _client(idp).exchange("person-token", audience="iris-mcp", actor="assistant:prep")
    (form,) = idp.requests
    assert form["grant_type"] == GRANT_EXCHANGE and form["subject_token"] == "person-token"
    assert (
        form["subject_token_type"] == TOKEN_TYPE_ACCESS and form["requested_token_type"] == TOKEN_TYPE_ACCESS
    )
    assert form["audience"] == "iris-mcp" and form["client_id"] == "tranibor"
    claims = claims_of(issued.access_token)
    assert (
        claims["sub"] == "sub-1"
        and claims["aud"] == "iris-mcp"
        and claims["act"] == {"sub": "assistant:prep"}
    )
    assert issued.access_token not in repr(issued), "a token never reaches a log through repr"


async def test_a_scope_is_sent_only_when_asked() -> None:
    idp = FakeIdentityProvider(access_tokens={"person-token": "sub-1"})
    await _client(idp).exchange("person-token", audience="iris-mcp")
    await _client(idp).exchange("person-token", audience="iris-mcp", scope="iris-mcp")
    unscoped, scoped = idp.requests
    assert "scope" not in unscoped and scoped["scope"] == "iris-mcp"


async def test_a_refusal_carries_the_providers_code_and_never_a_token() -> None:
    idp = FakeIdentityProvider(access_tokens={"person-token": "sub-1"}, allowed_audiences={"other"})
    with pytest.raises(ExchangeRefused) as refused:
        await _client(idp).exchange("person-token", audience="iris-mcp")
    assert refused.value.code == "access_denied" and "person-token" not in str(refused.value)
    with pytest.raises(ExchangeRefused) as unknown:
        await _client(idp).exchange("not-a-token", audience="other")
    assert unknown.value.code == "invalid_token"


async def test_the_refresh_grant_draws_an_access_token_and_reports_a_rotation() -> None:
    idp = FakeIdentityProvider(refresh_tokens={"rt": "sub-1"}, rotate=True)
    drawn = await _client(idp).refresh("rt")
    assert idp.access_tokens[drawn.access_token] == "sub-1"
    assert drawn.refresh_token is not None and drawn.refresh_token != "rt"
    with pytest.raises(ExchangeRefused):
        await _client(idp).refresh("revoked")


# ──────────────────── what Keycloak does with offline tokens (ADR 0137, 2026-12-19) ────────────────────


async def test_a_provider_like_keycloak_refuses_an_offline_token_by_exchange() -> None:
    idp = FakeIdentityProvider(access_tokens={"person-token": "sub-1"}, refuse_offline_exchange=True)
    with pytest.raises(ExchangeRefused) as refused:
        await _client(idp).offline("person-token")
    assert refused.value.code == "invalid_request" and refused.value.status == 400
    assert idp.offline_tokens == set()


async def test_a_code_granted_with_offline_access_answers_an_offline_refresh_token() -> None:
    import base64
    import hashlib
    from urllib.parse import parse_qs, urlparse

    import httpx
    from tranibor_adapters.fakes.identity_provider import AUTHORIZATION_ENDPOINT, USERINFO_ENDPOINT
    from tranibor_adapters.token_exchange import is_offline_token

    idp = FakeIdentityProvider(signed_in="sub-1", people={"sub-1": {"email": "jo@example.test"}})
    verifier = "v" * 48
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    transport = idp.transport()

    async def sign_in(scope: str) -> dict[str, object]:
        query = {
            "client_id": "tranibor",
            "redirect_uri": "http://console.test/callback",
            "scope": scope,
            "state": "s",
            "nonce": "n",
            "code_challenge": challenge,
        }
        async with httpx.AsyncClient(transport=transport) as http:
            back = await http.get(AUTHORIZATION_ENDPOINT, params=query)
            code = parse_qs(urlparse(back.headers["location"]).query)["code"][0]
            form = {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": "http://console.test/callback",
                "client_id": "tranibor",
                "code_verifier": verifier,
            }
            tokens: dict[str, object] = (await http.post(ENDPOINT, data=form)).json()
            replayed = await http.post(ENDPOINT, data=form)
            assert replayed.status_code == 400, "a code serves once"
            info = await http.get(
                USERINFO_ENDPOINT, headers={"authorization": f"Bearer {tokens['access_token']}"}
            )
            assert info.json() == {"sub": "sub-1", "email": "jo@example.test"}
        return tokens

    online = await sign_in("openid email")
    assert not is_offline_token(str(online["refresh_token"]), str(online["scope"]))
    offline = await sign_in("openid email offline_access")
    assert claims_of(str(offline["refresh_token"]))["typ"] == "Offline"
    assert is_offline_token(str(offline["refresh_token"]))
    assert offline["refresh_token"] in idp.offline_tokens
    assert claims_of(str(offline["id_token"]))["nonce"] == "n"
    # A provider that does not type its refresh tokens says `offline_access` in the granted scope.
    assert is_offline_token("opaque", "openid offline_access") and not is_offline_token("", "offline_access")


async def test_a_shared_offline_session_ends_every_offline_token_of_the_person_at_once() -> None:
    idp = FakeIdentityProvider(access_tokens={"person-token": "sub-1", "other-token": "sub-2"})
    first, second = await _client(idp).offline("person-token"), await _client(idp).offline("person-token")
    others = await _client(idp).offline("other-token")
    assert await _client(idp).revoke("http://fake-idp.test/revoke", first)
    assert second in idp.offline_tokens, "by default each token is revoked alone"
    idp.shared_offline_session = True
    third = await _client(idp).offline("person-token")
    assert await _client(idp).revoke("http://fake-idp.test/revoke", second)
    assert third not in idp.offline_tokens and third not in idp.refresh_tokens, "one session: all end"
    assert idp.offline_tokens == {others}, "the other person's offline session is not touched"
