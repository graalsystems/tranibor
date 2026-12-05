# SPDX-License-Identifier: Apache-2.0
"""A member's account in a chat tool, proven through the vendor's own sign-in (ADR 0245 §1, §4).

One provider here: `slack`, by "Sign in with Slack" (OpenID Connect, scopes `openid` and `profile`). The
person's browser is sent to Slack, Slack hands back a code, the code is exchanged for a token, and the
token reads who the person is: the Slack user id and the team id, from `openid.connect.userInfo`. The
instance is `https://slack.com/<team_id>`, so the same user id in another team is another account.

The connector (kind `chat_account`, type `slack-oidc`) carries the OAuth client and `allowed_tenants`, the
team ids whose accounts may be linked; it is required and never empty, so a Slack application that any
team may install proves nobody that was not named.

The token is used for that one read and dropped: nothing here stores it, and no method returns it past
`exchange_code`. A name, a handle or an avatar is shown, never matched (ADR 0245 §2). No business logic:
the API decides what a proven account is allowed to do, which is to address an event to its member.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final, Literal
from urllib.parse import urlencode, urlparse

import httpx
from tranibor_core.egress import EgressRefusedError

from .errors import AdapterError, ConfigurationError
from .http.egress import guarded

ChatProvider = Literal["slack"]
PROVIDERS: Final[tuple[ChatProvider, ...]] = ("slack",)
#: The connector kind whose instances hold a chat tool's OAuth client (ADR 0245 §4).
KIND: Final = "chat_account"
SLACK_COM: Final = "https://slack.com"
#: The one scope pair each provider is asked for: who the person is, nothing more.
SCOPES: Final[dict[str, str]] = {"slack": "openid profile"}
TIMEOUT_S: Final = 10.0
_SLACK_AUTHORIZE: Final = f"{SLACK_COM}/openid/connect/authorize"
_SLACK_TOKEN: Final = f"{SLACK_COM}/api/openid.connect.token"
_SLACK_USERINFO: Final = f"{SLACK_COM}/api/openid.connect.userInfo"
_USER_CLAIM: Final = "https://slack.com/user_id"
_TEAM_CLAIM: Final = "https://slack.com/team_id"
_ENTERPRISE_CLAIM: Final = "https://slack.com/enterprise_id"


def connector_type(provider: str) -> str:
    """The connector type that holds `provider`'s OAuth client: `slack-oidc`."""
    return f"{provider}-oidc"


def provider_of_type(type_name: str) -> ChatProvider | None:
    for provider in PROVIDERS:
        if connector_type(provider) == type_name:
            return provider
    return None


def instance_of(provider: str, tenant: str) -> str:
    """The instance of a tenant: `https://slack.com/T0123`; its identity, so its spelling is fixed."""
    return f"{SLACK_COM}/{tenant}" if provider == "slack" else ""


def allowed_tenants(config: dict[str, Any]) -> tuple[str, ...]:
    raw = config.get("allowed_tenants")
    if not isinstance(raw, list):
        return ()
    return tuple(str(item).strip() for item in raw if isinstance(item, str) and item.strip())


def egress_of(provider: str, config: dict[str, Any]) -> list[tuple[str, int]]:
    """The hosts the platform calls: Slack's sign-in and API answer at `slack.com`."""
    return [(str(urlparse(SLACK_COM).hostname), 443)]


def check_config(provider: str, config: dict[str, Any]) -> None:
    """Saved only with a `client_id` and at least one allowed team."""
    if not str(config.get("client_id") or "").strip():
        raise ConfigurationError("`client_id` is the Slack application's client id")
    raw = config.get("allowed_tenants")
    if not isinstance(raw, list) or not allowed_tenants(config):
        raise ConfigurationError(
            "`allowed_tenants` lists the Slack team ids whose accounts may be linked; it is never empty"
        )
    if len(allowed_tenants(config)) != len(raw):
        raise ConfigurationError("`allowed_tenants` holds team ids, as text")


class ChatAccountError(AdapterError):
    """The vendor refused or could not be read. `code` is its error, never a token."""

    def __init__(self, code: str, status: int = 0) -> None:
        super().__init__(f"the chat tool answered {status or 'nothing'}: {code}")
        self.code = code
        self.status = status


@dataclass(frozen=True, slots=True)
class ChatUser:
    """The person behind a token: what a linked chat account records."""

    #: The user id within its tenant: the only thing ever matched.
    external_id: str
    #: The tenant (Slack team) the id belongs to; the instance is built from it.
    tenant: str
    #: Shown, never matched.
    login: str
    avatar_url: str | None


@dataclass(frozen=True, slots=True)
class ChatAccounts:
    """One OAuth client at one chat tool."""

    provider: ChatProvider
    client_id: str
    client_secret: str = field(default="", repr=False)
    allowed_tenants: tuple[str, ...] = ()
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False)

    @property
    def scope(self) -> str:
        return SCOPES[self.provider]

    def authorize_url(self, *, redirect_uri: str, state: str) -> str:
        """Where the person's browser goes to sign in with Slack."""
        query = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "scope": self.scope,
            "state": state,
        }
        return f"{_SLACK_AUTHORIZE}?{urlencode(query)}"

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT_S, transport=guarded(self.transport), follow_redirects=False)

    async def exchange_code(self, *, code: str, redirect_uri: str) -> str:
        """The access token for `code`. Raises `ChatAccountError` with Slack's error code."""
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        try:
            async with self._client() as http:
                response = await http.post(_SLACK_TOKEN, data=form, headers={"Accept": "application/json"})
        except httpx.HTTPError as failure:
            raise ChatAccountError(_unreachable(failure)) from failure
        body = _json_object(response)
        token = body.get("access_token")
        # Slack answers 200 with `ok: false` and an `error` for a refused code.
        if response.status_code >= 400 or body.get("ok") is False or not isinstance(token, str) or not token:
            raise ChatAccountError(str(body.get("error") or "invalid_response")[:80], response.status_code)
        return token

    async def read_user(self, access_token: str) -> ChatUser:
        """The person behind `access_token`: their user id within their team, never inferred from a name."""
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        try:
            async with self._client() as http:
                response = await http.get(_SLACK_USERINFO, headers=headers)
        except httpx.HTTPError as failure:
            raise ChatAccountError(_unreachable(failure)) from failure
        body = _json_object(response)
        if response.status_code >= 400 or body.get("ok") is False:
            raise ChatAccountError(str(body.get("error") or "user_unreadable")[:80], response.status_code)
        return self._user(body)

    def _user(self, body: dict[str, Any]) -> ChatUser:
        user_id, team = body.get(_USER_CLAIM), body.get(_TEAM_CLAIM)
        if not isinstance(user_id, str) or not user_id or not isinstance(team, str) or not team:
            raise ChatAccountError("no_user_or_team_id")
        if body.get(_ENTERPRISE_CLAIM):
            # An Enterprise Grid user id spans the workspaces of its organisation: which instance it is
            # is not settled (ADR 0245 §2), so it is refused as a foreign workspace.
            raise ChatAccountError("enterprise_grid")
        name = body.get("name") or body.get("given_name") or user_id
        picture = body.get("picture")
        return ChatUser(
            external_id=user_id[:64],
            tenant=team,
            login=str(name)[:255],
            avatar_url=_https_or_none(picture),
        )


def _unreachable(failure: httpx.HTTPError) -> str:
    """`egress_refused` when the organisation's allowlist kept the host closed, `unreachable` otherwise."""
    return "egress_refused" if isinstance(failure, EgressRefusedError) else "unreachable"


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _https_or_none(value: Any) -> str | None:
    """A URL the console may show as an image: `https` only, bounded."""
    if not isinstance(value, str) or len(value) > 1024:
        return None
    return value if urlparse(value).scheme == "https" else None


def chat_accounts(
    provider: str,
    config: dict[str, Any],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ChatAccounts:
    """The adapter for one client, from its RESOLVED configuration (`client_secret` included)."""
    if provider not in PROVIDERS:
        raise ConfigurationError(f"unknown chat tool `{provider}`: one of {', '.join(PROVIDERS)}")
    check_config(provider, config)
    return ChatAccounts(
        provider=provider,
        client_id=str(config["client_id"]).strip(),
        client_secret=str(config.get("client_secret") or ""),
        allowed_tenants=allowed_tenants(config),
        transport=transport,
    )


__all__ = [
    "KIND",
    "PROVIDERS",
    "SCOPES",
    "SLACK_COM",
    "ChatAccountError",
    "ChatAccounts",
    "ChatProvider",
    "ChatUser",
    "allowed_tenants",
    "chat_accounts",
    "check_config",
    "connector_type",
    "egress_of",
    "instance_of",
    "provider_of_type",
]
