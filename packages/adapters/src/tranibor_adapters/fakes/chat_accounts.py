# SPDX-License-Identifier: Apache-2.0
"""A scriptable fake Slack (ADR 0005): "Sign in with Slack" and `userInfo`, in memory (ADR 0245).

- `authorize(url, user_id, team)` plays the person signing in in their browser: it checks the authorization
  request (client, `response_type=code`, scopes) and answers the redirect, `redirect_uri?code=...&state=...`;
- the token endpoint takes the `authorization_code` grant (client secret, redirect URI);
- `userInfo` answers the person behind the bearer token with Slack's own claims.

Every request is recorded, and so is every token issued, so a test can prove none was kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ..chat_accounts import SCOPES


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


_CURRENT: list[FakeSlack] = []


def current_fake_slack() -> FakeSlack:
    """The fake Slack of TRANIBOR_FAKES=1: one, scripted by the tests and the demo."""
    if not _CURRENT:
        _CURRENT.append(FakeSlack())
    return _CURRENT[0]


def reset_fake_slack() -> FakeSlack:
    _CURRENT.clear()
    return current_fake_slack()
