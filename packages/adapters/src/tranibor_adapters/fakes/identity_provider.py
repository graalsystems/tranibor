# SPDX-License-Identifier: Apache-2.0
"""A scriptable fake identity provider (ADR 0005): the token endpoint of ADR 0135, in memory.

It serves the RFC 8693 exchange and the refresh grant. Tokens it issues are unsigned JWT-shaped
strings (`claims_of` reads them): `sub` is the person, `aud` the requested audience, `act` the actor
when the request names one (as a provider with a mapper would). Every request is recorded.

It also signs a person in by the authorization code (`/authorize`, the `authorization_code` grant with PKCE,
`/userinfo`), as the person `signed_in` names, so a sign-in round trip runs end to end against it. A code
granted with the `offline_access` scope answers an OFFLINE refresh token, which says so as Keycloak's does
(`typ: Offline`). Two of Keycloak's behaviours are scriptable (ADR 0137, amendment of 2026-12-19):
`refuse_offline_exchange` refuses an offline token by exchange as its standard token exchange does, and
`shared_offline_session` ends every offline token of a person when one of them is revoked, since they share
one offline session of the client."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlencode

import httpx

from ..token_exchange import GRANT_EXCHANGE, OFFLINE_SCOPE, TOKEN_TYPE_REFRESH

ISSUER = "http://fake-idp.test"
ENDPOINT = f"{ISSUER}/token"
REVOCATION_ENDPOINT = f"{ISSUER}/revoke"
AUTHORIZATION_ENDPOINT = f"{ISSUER}/authorize"
USERINFO_ENDPOINT = f"{ISSUER}/userinfo"


#: Every token any fake provider issued, so a fake MCP server can tell a token this "identity provider" signed
#: from one nobody issued (S63-131, ADR 0286): a real server verifies a signature, the fake looks it up.
_MINTED: set[str] = set()


def minted_by_a_fake_provider(bearer: str) -> bool:
    """Whether a fake identity provider issued `bearer` (an exchanged or refreshed access token, or one a
    test declared as a person's)."""
    return bearer in _MINTED


def _jwt(claims: dict[str, Any]) -> str:
    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none'})}.{part(claims)}.fake"


@dataclass
class FakeIdentityProvider:
    #: access token of a person -> their subject
    access_tokens: dict[str, str] = field(default_factory=dict)
    #: refresh token -> subject
    refresh_tokens: dict[str, str] = field(default_factory=dict)
    #: the audiences a client may exchange towards; `None`: any
    allowed_audiences: set[str] | None = None
    #: a refresh grant answers a NEW refresh token (rotation)
    rotate: bool = False
    #: forms of every request received
    requests: list[dict[str, str]] = field(default_factory=list)
    issued: int = 0
    #: offline refresh tokens it issued (scope `offline_access`), and the ones revoked at its endpoint
    offline_tokens: set[str] = field(default_factory=set)
    revoked: list[str] = field(default_factory=list)
    #: Keycloak's standard token exchange: an offline token is never issued by exchange
    refuse_offline_exchange: bool = False
    #: Keycloak's offline session: a person's offline tokens for one client end together
    shared_offline_session: bool = False
    #: whether the client may be granted `offline_access`: Keycloak silently drops a scope it may not
    offline_scope_granted: bool = True
    #: the subject the provider's own session signs in at `/authorize`; `None`: nobody is signed in there
    signed_in: str | None = None
    #: the claims `/userinfo` answers for a subject, beside `sub`
    people: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: the authorization requests received (their query), and the codes not yet exchanged
    authorizations: list[dict[str, str]] = field(default_factory=list)
    codes: dict[str, dict[str, str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _MINTED.update(self.access_tokens)

    @staticmethod
    def _minted(token: str) -> str:
        _MINTED.add(token)
        return token

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.respond)

    def respond(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/authorize":
            return self._authorize({k: v[0] for k, v in parse_qs(request.url.query.decode()).items()})
        if request.url.path == "/userinfo":
            return self._userinfo(request.headers.get("authorization", ""))
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.requests.append(form)
        if request.url.path == "/revoke":
            self._revoke(form.get("token", ""))
            return httpx.Response(200)
        grant = form.get("grant_type", "")
        if grant == "authorization_code":
            return self._code_grant(form)
        if grant == GRANT_EXCHANGE:
            subject = self.access_tokens.get(form.get("subject_token", ""))
            if subject is None:
                return httpx.Response(400, json={"error": "invalid_token"})
            if form.get("requested_token_type") == TOKEN_TYPE_REFRESH and self.refuse_offline_exchange:
                # What Keycloak 26 answers (event TOKEN_EXCHANGE_ERROR, observed in production 2026-12-19).
                return httpx.Response(
                    400,
                    json={
                        "error": "invalid_request",
                        "error_description": "requested_token_type unsupported",
                    },
                )
            if form.get("requested_token_type") == TOKEN_TYPE_REFRESH:
                if form.get("scope") != OFFLINE_SCOPE:
                    return httpx.Response(400, json={"error": "invalid_scope"})
                self.issued += 1
                offline = f"offline-of-{subject}-{self.issued}"
                self.refresh_tokens[offline] = subject
                self.offline_tokens.add(offline)
                fresh = f"access-of-{subject}-{self.issued}"
                self.access_tokens[fresh] = subject
                self._minted(fresh)
                return httpx.Response(
                    200, json={"access_token": fresh, "refresh_token": offline, "expires_in": 60}
                )
            audience = form.get("audience", "")
            if self.allowed_audiences is not None and audience not in self.allowed_audiences:
                return httpx.Response(403, json={"error": "access_denied"})
            claims: dict[str, Any] = {"sub": subject, "aud": audience, "azp": form.get("client_id", "")}
            if form.get("requested_actor"):
                claims["act"] = {"sub": form["requested_actor"]}
            self.issued += 1
            exchanged = self._minted(_jwt({**claims, "jti": self.issued}))
            return httpx.Response(200, json={"access_token": exchanged, "expires_in": 60})
        if grant == "refresh_token":
            subject = self.refresh_tokens.get(form.get("refresh_token", ""))
            if subject is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.issued += 1
            fresh = f"access-of-{subject}-{self.issued}"
            self.access_tokens[fresh] = subject
            self._minted(fresh)
            body: dict[str, Any] = {"access_token": fresh, "expires_in": 60}
            if self.rotate:
                body["refresh_token"] = f"refresh-of-{subject}-{self.issued}"
                self.refresh_tokens[body["refresh_token"]] = subject
            return httpx.Response(200, json=body)
        return httpx.Response(400, json={"error": "unsupported_grant_type"})

    def _revoke(self, token: str) -> None:
        subject = self.refresh_tokens.pop(token, None)
        self.revoked.append(token)
        if token not in self.offline_tokens:
            return
        self.offline_tokens.discard(token)
        if self.shared_offline_session and subject is not None:
            # One offline session per person and client: revoking one of its tokens ends all of them.
            for other in [t for t in self.offline_tokens if self.refresh_tokens.get(t) == subject]:
                self.offline_tokens.discard(other)
                self.refresh_tokens.pop(other, None)

    def _authorize(self, query: dict[str, str]) -> httpx.Response:
        """The authorization endpoint: the person `signed_in` signs in without being asked anything, and the
        browser goes back to `redirect_uri` with a code bound to the request's scope, nonce and challenge."""
        self.authorizations.append(query)
        target = query.get("redirect_uri", "")
        if self.signed_in is None:
            answer = {"error": "login_required", "state": query.get("state", "")}
            return httpx.Response(302, headers={"location": f"{target}?{urlencode(answer)}"})
        self.issued += 1
        code = f"code-{self.issued}"
        self.codes[code] = {
            "subject": self.signed_in,
            "scope": query.get("scope", ""),
            "nonce": query.get("nonce", ""),
            "client_id": query.get("client_id", ""),
            "redirect_uri": target,
            "challenge": query.get("code_challenge", ""),
        }
        answer = {"code": code, "state": query.get("state", "")}
        return httpx.Response(302, headers={"location": f"{target}?{urlencode(answer)}"})

    def _code_grant(self, form: dict[str, str]) -> httpx.Response:
        """The `authorization_code` grant: a code serves once, with its redirect URI and its PKCE verifier."""
        grant = self.codes.pop(form.get("code", ""), None)
        if grant is None or form.get("redirect_uri") != grant["redirect_uri"]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        verifier = form.get("code_verifier", "")
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        if base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=") != grant["challenge"]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        subject, scope = grant["subject"], grant["scope"]
        if not self.offline_scope_granted:
            scope = " ".join(s for s in scope.split() if s != "offline_access")
        self.issued += 1
        access = self._minted(f"access-of-{subject}-{self.issued}")
        self.access_tokens[access] = subject
        offline = "offline_access" in scope.split()
        refresh = _jwt({"typ": "Offline" if offline else "Refresh", "sub": subject, "jti": self.issued})
        self.refresh_tokens[refresh] = subject
        if offline:
            self.offline_tokens.add(refresh)
        id_claims = {"iss": ISSUER, "aud": grant["client_id"], "sub": subject, "nonce": grant["nonce"]}
        body = {
            "access_token": access,
            "refresh_token": refresh,
            "id_token": _jwt(id_claims),
            "expires_in": 60,
            "scope": scope,
        }
        return httpx.Response(200, json=body)

    def _userinfo(self, authorization: str) -> httpx.Response:
        subject = self.access_tokens.get(authorization.removeprefix("Bearer ").strip())
        if subject is None:
            return httpx.Response(401, json={"error": "invalid_token"})
        return httpx.Response(200, json={**self.people.get(subject, {}), "sub": subject})


def current_fake_identity_provider() -> FakeIdentityProvider:
    """The fake identity provider of TRANIBOR_FAKES=1: one, scripted by the tests and the demo."""
    import tranibor_adapters as package

    if package.FAKE_IDP is None:
        package.FAKE_IDP = FakeIdentityProvider()
    found: FakeIdentityProvider = package.FAKE_IDP
    return found
