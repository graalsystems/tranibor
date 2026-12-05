# SPDX-License-Identifier: Apache-2.0
"""A member's account in a chat tool, proven through the vendor's own sign-in (ADR 0245 §1, §4).

Three providers, each by the vendor's own sign-in; the person's browser is sent to the vendor, the vendor
hands back a code, and the code is exchanged for who the person is:

- `slack`, "Sign in with Slack" (OpenID Connect, scopes `openid profile`): the Slack user id and the team id,
  read from `openid.connect.userInfo`. Instance `https://slack.com/<team_id>`.
- `entra`, Microsoft Entra ID by OpenID Connect with PKCE (scopes `openid profile`): the `oid` of the person
  within the `tid` of their directory, from the ID token the token endpoint hands back (checked for `iss`,
  `aud` and `nonce`; its signature is not, it comes straight from the endpoint over TLS: OIDC Core §3.1.3.7,
  ADR 0100). Instance `https://login.microsoftonline.com/<tid>`. An `oid` is only unique within its tenant.
- `notion`, OAuth with `owner=user`: the token response itself names the person (`owner.user.id`) and the
  workspace (`workspace_id`); a token that is not a person's is refused. Instance
  `https://www.notion.so/<workspace>`.

The connector (kind `chat_account`, type `<provider>-oidc`) carries the OAuth client and `allowed_tenants`,
the team, directory or workspace ids whose accounts may be linked; it is required and never empty, so an
application that any tenant may install proves nobody that was not named.

The token is used for that one read and dropped: nothing here stores it, and `sign_in` returns the person,
never a token. A name, a handle or an avatar is shown, never matched (ADR 0245 §2). No business logic: the
API decides what a proven account is allowed to do, which is to address an event to its member.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from typing import Any, Final, Literal
from urllib.parse import urlencode, urlparse

import httpx
from tranibor_core.egress import EgressRefusedError

from .errors import AdapterError, ConfigurationError
from .http.egress import guarded

ChatProvider = Literal["slack", "entra", "notion"]
PROVIDERS: Final[tuple[ChatProvider, ...]] = ("slack", "entra", "notion")
#: The connector kind whose instances hold a chat tool's OAuth client (ADR 0245 §4).
KIND: Final = "chat_account"
SLACK_COM: Final = "https://slack.com"
#: The one scope pair each provider is asked for: who the person is, nothing more.
#: Notion has no scope: what it shares is chosen on its consent page.
SCOPES: Final[dict[str, str]] = {"slack": "openid profile", "entra": "openid profile", "notion": ""}
ENTRA_LOGIN: Final = "https://login.microsoftonline.com"
NOTION_API: Final = "https://api.notion.com"
NOTION_WEB: Final = "https://www.notion.so"
#: Where a provider's instances live, whatever their tenant: the console's "instance" of a connector.
AUTHORITY: Final[dict[str, str]] = {"slack": SLACK_COM, "entra": ENTRA_LOGIN, "notion": NOTION_WEB}
_GUID: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
#: The tenant ids of these providers are GUIDs, compared in lower case.
_GUID_TENANTS: Final = ("entra", "notion")
TIMEOUT_S: Final = 10.0
_SLACK_AUTHORIZE: Final = f"{SLACK_COM}/openid/connect/authorize"
_SLACK_TOKEN: Final = f"{SLACK_COM}/api/openid.connect.token"
_SLACK_USERINFO: Final = f"{SLACK_COM}/api/openid.connect.userInfo"
_USER_CLAIM: Final = "https://slack.com/user_id"
_TEAM_CLAIM: Final = "https://slack.com/team_id"
_ENTERPRISE_CLAIM: Final = "https://slack.com/enterprise_id"
_ENTRA_AUTHORIZE: Final = f"{ENTRA_LOGIN}/organizations/oauth2/v2.0/authorize"
_ENTRA_TOKEN: Final = f"{ENTRA_LOGIN}/organizations/oauth2/v2.0/token"
_NOTION_AUTHORIZE: Final = f"{NOTION_API}/v1/oauth/authorize"
_NOTION_TOKEN: Final = f"{NOTION_API}/v1/oauth/token"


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
    return f"{AUTHORITY[provider]}/{tenant}" if provider in AUTHORITY else ""


def allowed_tenants(config: dict[str, Any], provider: str = "slack") -> tuple[str, ...]:
    raw = config.get("allowed_tenants")
    if not isinstance(raw, list):
        return ()
    found = (item.strip() for item in raw if isinstance(item, str) and item.strip())
    return tuple(item.lower() if provider in _GUID_TENANTS else item for item in found)


def egress_of(provider: str, config: dict[str, Any]) -> list[tuple[str, int]]:
    """The hosts the platform calls: the vendor's token endpoint (Slack's sign-in and API answer at
    `slack.com`, Entra at `login.microsoftonline.com`, Notion at `api.notion.com`)."""
    host = {"slack": SLACK_COM, "entra": ENTRA_LOGIN, "notion": NOTION_API}[provider]
    return [(str(urlparse(host).hostname), 443)]


_TENANT_WORDS: Final = {
    "slack": ("the Slack application's client id", "the Slack team ids whose accounts may be linked"),
    "entra": (
        "the Entra application's (client) id",
        "the Entra directory (tenant) ids whose accounts may be linked",
    ),
    "notion": (
        "the Notion integration's OAuth client id",
        "the Notion workspace ids whose accounts may be linked",
    ),
}


def check_config(provider: str, config: dict[str, Any]) -> None:
    """Saved only with a `client_id` and at least one allowed team, directory or workspace."""
    client, tenants = _TENANT_WORDS[provider]
    if not str(config.get("client_id") or "").strip():
        raise ConfigurationError(f"`client_id` is {client}")
    raw = config.get("allowed_tenants")
    if not isinstance(raw, list) or not allowed_tenants(config, provider):
        raise ConfigurationError(f"`allowed_tenants` lists {tenants}; it is never empty")
    if len(allowed_tenants(config, provider)) != len(raw):
        raise ConfigurationError("`allowed_tenants` holds ids, as text")
    if provider in _GUID_TENANTS and not all(_GUID.match(item) for item in allowed_tenants(config, provider)):
        raise ConfigurationError("`allowed_tenants` holds GUIDs (xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx)")


class ChatAccountError(AdapterError):
    """The vendor refused or could not be read. `code` is its error, never a token."""

    def __init__(self, code: str, status: int = 0) -> None:
        super().__init__(f"the chat tool answered {status or 'nothing'}: {code}")
        self.code = code
        self.status = status


@dataclass(frozen=True, slots=True)
class ChatUser:
    """The person behind a sign-in: what a linked chat account records."""

    #: The user id within its tenant: the only thing ever matched.
    external_id: str
    #: The tenant (Slack team, Entra directory, Notion workspace) the id belongs to; the instance follows.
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

    def authorize_url(
        self, *, redirect_uri: str, state: str, code_challenge: str = "", nonce: str = ""
    ) -> str:
        """Where the person's browser goes to sign in. `code_challenge` (PKCE, S256) and `nonce` are Entra's;
        Slack and Notion ignore them."""
        query = {"response_type": "code", "client_id": self.client_id, "redirect_uri": redirect_uri}
        if self.scope:
            query["scope"] = self.scope
        query["state"] = state
        if self.provider == "entra":
            query.update({"code_challenge": code_challenge, "code_challenge_method": "S256", "nonce": nonce})
            return f"{_ENTRA_AUTHORIZE}?{urlencode(query)}"
        if self.provider == "notion":
            # `owner=user`: a token that stands for the person, not for the workspace.
            return f"{_NOTION_AUTHORIZE}?{urlencode({**query, 'owner': 'user'})}"
        return f"{_SLACK_AUTHORIZE}?{urlencode(query)}"

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT_S, transport=guarded(self.transport), follow_redirects=False)

    async def sign_in(
        self, *, code: str, redirect_uri: str, code_verifier: str = "", nonce: str = ""
    ) -> ChatUser:
        """Who the person is, for the `code` their sign-in returned. The token is used inside and dropped:
        it is not returned. Raises `ChatAccountError` with the vendor's error code."""
        if self.provider == "entra":
            return await self._entra(code, redirect_uri, code_verifier, nonce)
        if self.provider == "notion":
            return await self._notion(code, redirect_uri)
        return await self.read_user(await self.exchange_code(code=code, redirect_uri=redirect_uri))

    async def exchange_code(self, *, code: str, redirect_uri: str) -> str:
        """Slack's access token for `code`. Raises `ChatAccountError` with Slack's error code."""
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
        """The person behind Slack's `access_token`: their user id within their team, never a name."""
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

    async def _post(
        self, url: str, *, headers: dict[str, str] | None = None, **request: Any
    ) -> dict[str, Any]:
        try:
            async with self._client() as http:
                response = await http.post(
                    url, headers={"Accept": "application/json", **(headers or {})}, **request
                )
        except httpx.HTTPError as failure:
            raise ChatAccountError(_unreachable(failure)) from failure
        body = _json_object(response)
        if response.status_code >= 400:
            error = body.get("error")
            code = error if isinstance(error, str) else "invalid_response"
            raise ChatAccountError(code[:80], response.status_code)
        return body

    async def _entra(self, code: str, redirect_uri: str, code_verifier: str, nonce: str) -> ChatUser:
        """Entra: the code is exchanged with the client secret and the PKCE verifier; the ID token names the
        person (`oid`) in their directory (`tid`). Checked as ADR 0100 does: issuer, audience, nonce."""
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "code_verifier": code_verifier,
            "scope": self.scope,
        }
        body = await self._post(_ENTRA_TOKEN, data=form)
        claims = _jwt_claims(body.get("id_token"))
        oid, tid = claims.get("oid"), claims.get("tid")
        if not isinstance(oid, str) or not _GUID.match(oid.lower()) or not isinstance(tid, str):
            raise ChatAccountError("no_oid_or_tid")
        tenant = tid.lower()
        if not _GUID.match(tenant) or claims.get("iss") != f"{ENTRA_LOGIN}/{tid}/v2.0":
            raise ChatAccountError("wrong_issuer")
        audience = claims.get("aud")
        if audience != self.client_id and not (isinstance(audience, list) and self.client_id in audience):
            raise ChatAccountError("wrong_audience")
        # Required, not merely checked when present: an ID token that carries no nonce was not asked for here.
        if not nonce or claims.get("nonce") != nonce:
            raise ChatAccountError("nonce_mismatch")
        name = claims.get("name") or claims.get("preferred_username") or oid
        return ChatUser(external_id=oid.lower(), tenant=tenant, login=str(name)[:255], avatar_url=None)

    async def _notion(self, code: str, redirect_uri: str) -> ChatUser:
        """Notion: the token response names the person and the workspace; the token itself is not read."""
        basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode("ascii")
        body = await self._post(
            _NOTION_TOKEN,
            json={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri},
            headers={"Authorization": f"Basic {basic}"},
        )
        owner = body.get("owner")
        if not isinstance(owner, dict) or owner.get("type") != "user":
            # `owner=user` was asked for: a workspace-level token proves no person.
            raise ChatAccountError("owner_not_user")
        person = owner.get("user")
        workspace = body.get("workspace_id")
        person_id = person.get("id") if isinstance(person, dict) else None
        if not isinstance(person_id, str) or not person_id or not isinstance(workspace, str) or not workspace:
            raise ChatAccountError("no_user_or_workspace_id")
        assert isinstance(person, dict)
        return ChatUser(
            external_id=person_id.lower()[:64],
            tenant=workspace.lower(),
            login=str(person.get("name") or person_id)[:255],
            avatar_url=_https_or_none(person.get("avatar_url")),
        )


def _jwt_claims(token: Any) -> dict[str, Any]:
    """The claims of an ID token received straight from the token endpoint (unsigned is fine: ADR 0100)."""
    if not isinstance(token, str) or token.count(".") != 2:
        raise ChatAccountError("no_id_token")
    segment = token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
    except (ValueError, UnicodeDecodeError) as bad:
        raise ChatAccountError("unreadable_id_token") from bad
    if not isinstance(claims, dict):
        raise ChatAccountError("unreadable_id_token")
    return claims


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
        allowed_tenants=allowed_tenants(config, provider),
        transport=transport,
    )


__all__ = [
    "AUTHORITY",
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
