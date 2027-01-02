# SPDX-License-Identifier: Apache-2.0
"""Microsoft Teams from the organisation's own bot: one person (ADR 0246 §4), or a channel (ADR 0310).

The organisation's bot (an Azure Bot over a single-tenant Entra application) opens a conversation and posts
one Adaptive Card there. The address says where: a person of its directory, named by their Entra object id,
gets a 1:1 conversation; a channel, named by its conversation id (`19:…@thread.tacv2`), gets a new post. A
project names a channel by pasting its link (`channel_of_link`), so nobody types an id.

The bot reaches a person only once it is installed for them, and a channel only once it is installed in the
channel's team, both a Teams gesture. Teams answers 403 (a channel: or 404) until then:
`TeamsBotNotInstalledError`, which a caller reads as "not reachable", not as an outage. The client secret goes
to the token endpoint only and the token to Teams only; neither is in an error.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final
from urllib.parse import quote, unquote, urlsplit

import httpx
from tranibor_core.domain import Message

from ..errors import AdapterError, ConfigurationError, NotReachableError, UpstreamError
from ..http.egress import guarded
from .teams import card

#: The connector's kind is `chat`, as Slack's: the organisation's application in a chat tool.
KIND: Final = "chat"
TYPE: Final = "teams"
LOGIN_URL: Final = "https://login.microsoftonline.com"
#: The Bot Framework's address of Teams in the public cloud. Not a setting: the bot's token goes there.
SERVICE_URL: Final = "https://smba.trafficmanager.net/teams"
SCOPE: Final = "https://api.botframework.com/.default"
EGRESS: Final = (("login.microsoftonline.com", 443), ("smba.trafficmanager.net", 443))
_GUID: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_CODE: Final = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
#: A channel's conversation id: `19:<id>@thread.tacv2` (and `thread.skype` for the oldest teams).
_CHANNEL_ID: Final = r"19:[A-Za-z0-9_.\-]{1,200}@thread\.(?:tacv2|skype)"
CHANNEL_ID: Final = re.compile(rf"^{_CHANNEL_ID}$")
#: The hosts a "Get link to channel" names, the classic one and the new one.
_LINK_HOSTS: Final = ("teams.microsoft.com", "teams.cloud.microsoft")
#: A destination's target: the channel's link, or its id. The schema already refuses what names no channel,
#: so the address a saved target says is never empty.
CHANNEL_TARGET: Final = {
    "type": "object",
    "properties": {
        "channel": {
            "type": "string",
            "title": "Channel",
            "x-help": "the channel's link (… › Get link to channel), or its id 19:…@thread.tacv2",
            "pattern": (
                r"^(https://(?:teams\.microsoft\.com|teams\.cloud\.microsoft)/l/channel/19(?:%3[aA]|:)[^/\s]+/"
                rf"\S*|{_CHANNEL_ID})$"
            ),
            "maxLength": 2048,
        }
    },
    "required": ["channel"],
    "additionalProperties": False,
}


class TeamsBotNotInstalledError(NotReachableError):
    """Teams refuses the bot this person or this channel: it is not installed for them, or in the channel's
    team, or they blocked it."""


def channel_of_link(text: str) -> str | None:
    """The conversation id a channel's link or id names; `None` when it names no channel."""
    text = text.strip()
    if CHANNEL_ID.match(text):
        return text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    segments = parts.path.split("/")
    if parts.scheme != "https" or parts.hostname not in _LINK_HOSTS or segments[1:3] != ["l", "channel"]:
        return None
    candidate = unquote(segments[3]) if len(segments) > 3 else ""
    return candidate if CHANNEL_ID.match(candidate) else None


def channel_address(target: Mapping[str, Any]) -> str:
    """The address of a destination's target: the channel's conversation id."""
    return channel_of_link(str(target["channel"])) or ""


def check_config(config: Mapping[str, Any]) -> None:
    """Saved only bound to one application and one directory, both GUIDs."""
    for name, what in (("app_id", "the bot's application (client) id"), ("tenant_id", "the directory id")):
        value = config.get(name)
        if not isinstance(value, str) or not _GUID.match(value):
            raise ConfigurationError(f"`{name}` is {what}, a GUID (xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx)")


def instance_of_config(config: Mapping[str, Any]) -> str | None:
    """The instance a person's linked account must belong to: the bot's own directory."""
    tenant = str(config.get("tenant_id") or "").lower()
    return f"{LOGIN_URL}/{tenant}" if tenant else None


def _code_of(response: httpx.Response) -> str:
    """The vendor's error code, when it is one; never its message, which may quote the request."""
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        return "no code"
    code = error.get("code") if isinstance(error, dict) else error
    return code if isinstance(code, str) and _CODE.match(code) else "no code"


class TeamsBotNotifier:
    """Sends a message to one person of the bot's directory, or to a channel of a team it is installed in."""

    channel_kind = "teams"

    def __init__(
        self,
        *,
        app_id: str,
        tenant_id: str,
        client_secret: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        check_config({"app_id": app_id, "tenant_id": tenant_id})
        if not client_secret:
            raise ConfigurationError("a Teams bot needs its `client_secret` (a sealed secret)")
        self._app_id = app_id.lower()
        self._tenant = tenant_id.lower()
        self._secret = client_secret
        self._transport = transport
        self._timeout_s = timeout_s

    def __repr__(self) -> str:
        return f"TeamsBotNotifier(app_id={self._app_id!r}, client_secret=<sealed>)"

    async def send(self, channel: str, message: Message) -> None:
        """`channel`: the person's Entra object id in the bot's directory, or a channel's conversation id."""
        to_channel = bool(CHANNEL_ID.match(channel))
        if not to_channel and not _GUID.match(channel):
            raise UpstreamError(
                "teams", "a person is named by their Entra object id, a channel by its id 19:…@thread.tacv2"
            )
        # `summary` is what the Teams notification shows: without it a card reads "sent a card". It says the
        # body's first line too: a person reads it on a locked phone, without opening the card.
        summary = " — ".join(part for part in (message.title, message.body.partition("\n")[0]) if part)
        activity = {**card(message), "summary": summary[:300]}
        async with httpx.AsyncClient(
            transport=guarded(self._transport), timeout=self._timeout_s, follow_redirects=False
        ) as http:
            headers = {"Authorization": f"Bearer {await self._token(http)}"}
            if to_channel:
                # One call: Teams opens a new post in the channel with the activity as its first message.
                await self._post(
                    http,
                    f"{SERVICE_URL}/v3/conversations",
                    refused="the bot is not installed in this channel's team: a member of the team adds it",
                    # Teams answers 404 for a team the bot is not in, 403 for a channel it may not post to.
                    refused_on=(403, 404),
                    headers=headers,
                    json={
                        "isGroup": True,
                        "bot": {"id": f"28:{self._app_id}"},
                        "tenantId": self._tenant,
                        "channelData": {"channel": {"id": channel}, "tenant": {"id": self._tenant}},
                        "activity": activity,
                    },
                )
                return
            opened = await self._post(
                http,
                f"{SERVICE_URL}/v3/conversations",
                refused="the bot is not installed for this person: a Teams administrator installs it",
                headers=headers,
                json={
                    "isGroup": False,
                    "bot": {"id": f"28:{self._app_id}"},
                    "members": [{"id": channel.lower()}],
                    "tenantId": self._tenant,
                    "channelData": {"tenant": {"id": self._tenant}},
                },
            )
            conversation = opened.get("id")
            if not isinstance(conversation, str) or not conversation:
                raise UpstreamError("teams", "the conversation opened has no id")
            url = f"{SERVICE_URL}/v3/conversations/{quote(conversation, safe='')}/activities"
            await self._post(http, url, headers=headers, json=activity)

    async def _token(self, http: httpx.AsyncClient) -> str:
        body = await self._post(
            http,
            f"{LOGIN_URL}/{self._tenant}/oauth2/v2.0/token",
            signing_in=True,
            data={
                "grant_type": "client_credentials",
                "client_id": self._app_id,
                "client_secret": self._secret,
                "scope": SCOPE,
            },
        )
        token = body.get("access_token")
        if not isinstance(token, str) or not token:
            raise UpstreamError("teams", "the token endpoint answered no token")
        return token

    async def _post(
        self,
        http: httpx.AsyncClient,
        url: str,
        *,
        signing_in: bool = False,
        refused: str = "the bot is not installed here",
        refused_on: tuple[int, ...] = (403,),
        **request: Any,
    ) -> dict[str, Any]:
        doing = "signing the bot in" if signing_in else "posting to Teams"
        try:
            response = await http.post(url, **request)
        except AdapterError:
            raise  # an egress refusal: it names the host to open
        except httpx.HTTPError as failure:
            raise UpstreamError("teams", f"{doing}: unreachable ({type(failure).__name__})") from None
        if response.status_code in refused_on and not signing_in:
            raise TeamsBotNotInstalledError("teams", f"{refused} ({_code_of(response)})")
        if not 200 <= response.status_code < 300:
            raise UpstreamError("teams", f"{doing}: {response.status_code} ({_code_of(response)})")
        try:
            body = response.json() if response.content else {}
        except ValueError:
            body = {}
        return body if isinstance(body, dict) else {}


__all__ = [
    "CHANNEL_ID",
    "CHANNEL_TARGET",
    "EGRESS",
    "KIND",
    "TYPE",
    "TeamsBotNotInstalledError",
    "TeamsBotNotifier",
    "channel_address",
    "channel_of_link",
    "check_config",
    "instance_of_config",
]
