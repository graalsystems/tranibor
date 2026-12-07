# SPDX-License-Identifier: Apache-2.0
"""Scriptable fake chat tools (ADR 0005): "Sign in with Slack" and `userInfo`, Microsoft Entra ID's OIDC
code flow with PKCE, and Notion's OAuth with `owner=user`, in memory (ADR 0245).

- `authorize(url, user_id, team)` plays the person signing in in their browser: it checks the authorization
  request (client, `response_type=code`, scopes) and answers the redirect, `redirect_uri?code=...&state=...`;
- the token endpoint takes the `authorization_code` grant (client secret, redirect URI);
- `userInfo` answers the person behind the bearer token with Slack's own claims.

`FakeEntra` and `FakeNotion` play the same part: `authorize(...)` checks the request (client, scopes, PKCE
challenge, `owner=user`) and answers the redirect; their token endpoints check the secret, the redirect URI
and, for Entra, the PKCE verifier, and answer the person.

Every request is recorded, and so is every token issued, so a test can prove none was kept.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ..chat_accounts import ENTRA_LOGIN, SCOPES


@dataclass
class FakeSlack:
    client_id: str = "slack-client"
    client_secret: str = "slack-client-secret"
    #: code -> (redirect URI, user id, team id, enterprise id)
    codes: dict[str, tuple[str, str, str, str | None]] = field(default_factory=dict)
    #: access token -> (user id, team id, enterprise id)
    tokens: dict[str, tuple[str, str, str | None]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    issued: int = 0

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.respond)

    def authorize(self, url: str, user_id: str, team: str, enterprise: str | None = None) -> str:
        """The person signs in and consents: the redirect the browser follows, or a `ValueError`."""
        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        if query.get("client_id") != self.client_id:
            raise ValueError("unknown client_id")
        if query.get("response_type") != "code":
            raise ValueError("response_type must be code")
        if query.get("scope") != SCOPES["slack"]:
            raise ValueError(f"unexpected scope {query.get('scope')!r}")
        redirect = query.get("redirect_uri", "")
        if not redirect:
            raise ValueError("redirect_uri is required")
        self.issued += 1
        code = f"slack-code-{self.issued}"
        self.codes[code] = (redirect, user_id, team, enterprise)
        return f"{redirect}?{urlencode({'code': code, 'state': query.get('state', '')})}"

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "POST" and path == "/api/openid.connect.token":
            return self._token(request)
        if request.method == "GET" and path == "/api/openid.connect.userInfo":
            return self._user(request)
        return httpx.Response(404, json={"ok": False, "error": "unknown_method"})

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if form.get("client_id") != self.client_id or form.get("client_secret") != self.client_secret:
            return httpx.Response(200, json={"ok": False, "error": "invalid_client_id"})
        issued = self.codes.pop(form.get("code", ""), None)
        if issued is None or form.get("redirect_uri") != issued[0]:
            return httpx.Response(200, json={"ok": False, "error": "invalid_code"})
        self.issued += 1
        token = f"xoxp-slack-token-{self.issued}"
        self.tokens[token] = issued[1:]
        return httpx.Response(200, json={"ok": True, "access_token": token, "token_type": "Bearer"})

    def _user(self, request: httpx.Request) -> httpx.Response:
        bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
        who = self.tokens.get(bearer)
        if who is None:
            return httpx.Response(200, json={"ok": False, "error": "invalid_auth"})
        user_id, team, enterprise = who
        body: dict[str, Any] = {
            "ok": True,
            "sub": user_id,
            "https://slack.com/user_id": user_id,
            "https://slack.com/team_id": team,
            "name": f"Display {user_id}",
            "picture": f"https://avatars.slack-edge.com/{user_id}.png",
        }
        if enterprise:
            body["https://slack.com/enterprise_id"] = enterprise
        return httpx.Response(200, json=body)


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


@dataclass
class FakeEntra:
    """Entra ID's authorize and token endpoints (`/organizations/oauth2/v2.0/...`)."""

    client_id: str = "entra-client"
    client_secret: str = "entra-client-secret"
    #: code -> (redirect URI, oid, tid, nonce, PKCE challenge, audience)
    codes: dict[str, tuple[str, str, str, str, str, str]] = field(default_factory=dict)
    #: every access token and ID token issued
    tokens: list[str] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)
    issued: int = 0
    #: scripted to misbehave: the audience of the next ID tokens, and whether their nonce is the asked one
    audience: str | None = None
    echo_nonce: bool = True
    #: the directory the `iss` claim names when it is not the `tid` one (another valid GUID)
    issuer_tenant: str | None = None
    #: a ``/v2.0``-less issuer, as a v1 endpoint would name it
    issuer_suffix: str = "/v2.0"
    #: leave the `nonce` claim out of the ID token altogether
    omit_nonce: bool = False

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.respond)

    def authorize(self, url: str, oid: str, tid: str) -> str:
        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        if not url.startswith(f"{ENTRA_LOGIN}/organizations/oauth2/v2.0/authorize?"):
            raise ValueError("not the authorize endpoint")
        if query.get("client_id") != self.client_id:
            raise ValueError("unknown client_id")
        if query.get("response_type") != "code":
            raise ValueError("response_type must be code")
        if query.get("scope") != SCOPES["entra"]:
            raise ValueError(f"unexpected scope {query.get('scope')!r}")
        if query.get("code_challenge_method") != "S256" or not query.get("code_challenge"):
            raise ValueError("PKCE with S256 is required")
        if not query.get("nonce"):
            raise ValueError("a nonce is required")
        redirect = query.get("redirect_uri", "")
        if not redirect:
            raise ValueError("redirect_uri is required")
        self.issued += 1
        code = f"entra-code-{self.issued}"
        nonce = query["nonce"] if self.echo_nonce else "another-nonce"
        self.codes[code] = (
            redirect,
            oid,
            tid,
            nonce,
            query["code_challenge"],
            self.audience or self.client_id,
        )
        return f"{redirect}?{urlencode({'code': code, 'state': query.get('state', '')})}"

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST" and request.url.path == "/organizations/oauth2/v2.0/token":
            return self._token(request)
        return httpx.Response(404, json={"error": "invalid_request"})

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if form.get("client_id") != self.client_id or form.get("client_secret") != self.client_secret:
            return httpx.Response(401, json={"error": "invalid_client"})
        issued = self.codes.pop(form.get("code", ""), None)
        if issued is None or form.get("redirect_uri") != issued[0]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        verifier = form.get("code_verifier", "")
        if _b64(hashlib.sha256(verifier.encode("ascii")).digest()) != issued[4]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        _, oid, tid, nonce, _, audience = issued
        self.issued += 1
        claims = {
            "iss": f"{ENTRA_LOGIN}/{self.issuer_tenant or tid}{self.issuer_suffix}",
            "aud": audience,
            "oid": oid,
            "tid": tid,
            "sub": f"pairwise-{oid}",
            "nonce": nonce,
            "name": f"Display {oid[:8]}",
        }
        if self.omit_nonce:
            del claims["nonce"]
        id_token = ".".join((_b64(b'{"alg":"none"}'), _b64(json.dumps(claims).encode()), _b64(b"unsigned")))
        access = f"entra-access-token-{self.issued}"
        self.tokens += [access, id_token]
        return httpx.Response(
            200,
            json={"token_type": "Bearer", "access_token": access, "id_token": id_token, "expires_in": 3600},
        )


@dataclass
class FakeNotion:
    """Notion's public-integration OAuth: authorize, and `POST /v1/oauth/token` with HTTP Basic."""

    client_id: str = "notion-client"
    client_secret: str = "notion-client-secret"
    #: code -> (redirect URI, user id, workspace id, owner type)
    codes: dict[str, tuple[str, str, str, str]] = field(default_factory=dict)
    tokens: list[str] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)
    issued: int = 0

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.respond)

    def authorize(self, url: str, user_id: str, workspace: str, owner: str = "user") -> str:
        query = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        if not url.startswith("https://api.notion.com/v1/oauth/authorize?"):
            raise ValueError("not the authorize endpoint")
        if query.get("client_id") != self.client_id:
            raise ValueError("unknown client_id")
        if query.get("response_type") != "code":
            raise ValueError("response_type must be code")
        if query.get("owner") != "user":
            raise ValueError("owner=user is required")
        redirect = query.get("redirect_uri", "")
        if not redirect:
            raise ValueError("redirect_uri is required")
        self.issued += 1
        code = f"notion-code-{self.issued}"
        # `owner` is what the integration ends up with: a workspace-level token is not a person's.
        self.codes[code] = (redirect, user_id, workspace, owner)
        return f"{redirect}?{urlencode({'code': code, 'state': query.get('state', '')})}"

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST" and request.url.path == "/v1/oauth/token":
            return self._token(request)
        return httpx.Response(404, json={"object": "error", "code": "invalid_request_url"})

    def _token(self, request: httpx.Request) -> httpx.Response:
        expected = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode("ascii")
        if request.headers.get("authorization") != f"Basic {expected}":
            return httpx.Response(401, json={"error": "invalid_client"})
        body = json.loads(request.content or b"{}")
        issued = self.codes.pop(str(body.get("code", "")), None)
        if (
            issued is None
            or body.get("redirect_uri") != issued[0]
            or body.get("grant_type") != "authorization_code"
        ):
            return httpx.Response(400, json={"error": "invalid_grant"})
        _, user_id, workspace, owner = issued
        self.issued += 1
        token = f"notion-access-token-{self.issued}"
        self.tokens.append(token)
        who: dict[str, Any] = (
            {
                "type": "user",
                "user": {
                    "object": "user",
                    "id": user_id,
                    "name": f"Display {user_id[:8]}",
                    "avatar_url": f"https://s3.notion.example/{user_id}.png",
                    "type": "person",
                    "person": {"email": "never-read@example.test"},
                },
            }
            if owner == "user"
            else {"type": "workspace", "workspace": True}
        )
        return httpx.Response(
            200,
            json={
                "access_token": token,
                "token_type": "bearer",
                "bot_id": "bot-1",
                "workspace_id": workspace,
                "workspace_name": "Northwind",
                "owner": who,
            },
        )


FakeChat = FakeSlack | FakeEntra | FakeNotion
_FAKES: dict[str, type[FakeChat]] = {"slack": FakeSlack, "entra": FakeEntra, "notion": FakeNotion}
_CURRENT: dict[str, FakeChat] = {}


def current_fake(provider: str) -> FakeChat:
    """The fake chat tool of TRANIBOR_FAKES=1: one per provider, scripted by the tests and the demo."""
    if provider not in _CURRENT:
        _CURRENT[provider] = _FAKES[provider]()
    return _CURRENT[provider]


def current_fake_slack() -> FakeSlack:
    fake = current_fake("slack")
    assert isinstance(fake, FakeSlack)
    return fake


def reset_fake_slack() -> FakeSlack:
    _CURRENT.pop("slack", None)
    return current_fake_slack()
