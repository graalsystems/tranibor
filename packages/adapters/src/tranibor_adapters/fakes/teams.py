# SPDX-License-Identifier: Apache-2.0
"""A Teams incoming webhook / Workflows URL that records what is posted to it (S63-25).

Scriptable: `fail_with(status)` makes the next posts answer that status, `unreachable` makes them fail as a
dead host does, `cards()` reads what Teams would have shown. Under `TRANIBOR_FAKES=1` the Teams notifier is
built over `transport()`, so the real card, the guarded transport and the egress allowlist are what run.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs

import httpx


class FakeTeamsWebhook:
    def __init__(self) -> None:
        #: (url, parsed JSON body) of every post, in order.
        self.posts: list[tuple[str, dict[str, Any]]] = []
        self.status = 202
        self.unreachable = False

    def fail_with(self, status: int) -> None:
        self.status = status

    def cards(self) -> list[dict[str, Any]]:
        """The Adaptive Card of each post."""
        return [post["attachments"][0]["content"] for _, post in self.posts]

    def texts(self) -> list[str]:
        """Every text a card shows, for assertions that do not care about the layout."""
        found: list[str] = []
        for card in self.cards():
            for block in card["body"]:
                if "text" in block:
                    found.append(str(block["text"]))
                found.extend(f"{f['title']}: {f['value']}" for f in block.get("facts", []))
        return found

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if self.unreachable:
            raise httpx.ConnectError("fake teams is down", request=request)
        self.posts.append((str(request.url), json.loads(request.content)))
        return httpx.Response(self.status, text="")

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)


class FakeTeamsBot:
    """The Bot Framework's token endpoint and Teams' conversations, as `TeamsBotNotifier` calls them.

    Scriptable: `not_installed` holds the object ids (403) and the channel ids (404) Teams refuses;
    `client_secret`, when set, is the one accepted. `sent` holds (object id or channel id, activity)."""

    def __init__(self, *, client_secret: str | None = None) -> None:
        self.client_secret = client_secret
        self.not_installed: set[str] = set()
        #: (Entra object id or channel id, activity) of every message delivered, in order.
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.requests: list[httpx.Request] = []

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.url.host == "login.microsoftonline.com":
            form = parse_qs(request.content.decode())
            if self.client_secret is not None and form.get("client_secret") != [self.client_secret]:
                return httpx.Response(
                    401, json={"error": "invalid_client", "error_description": "AADSTS7000215"}
                )
            return httpx.Response(200, json={"access_token": "fake-bot-token", "expires_in": 3599})
        if request.headers.get("Authorization") != "Bearer fake-bot-token":
            return httpx.Response(401, json={"error": {"code": "Unauthorized", "message": "no"}})
        body = json.loads(request.content)
        if path.endswith("/v3/conversations") and body.get("isGroup"):
            channel = body["channelData"]["channel"]["id"]
            if channel in self.not_installed:
                refusal = {"code": "NotFound", "message": "The bot is not part of the conversation roster"}
                return httpx.Response(404, json={"error": refusal})
            self.sent.append((channel, body["activity"]))
            return httpx.Response(201, json={"id": f"{channel};messageid=1", "activityId": "1"})
        if path.endswith("/v3/conversations"):
            person = body["members"][0]["id"]
            if person in self.not_installed:
                refusal = {"code": "ForbiddenOperationException", "message": "The bot is not installed"}
                return httpx.Response(403, json={"error": refusal})
            return httpx.Response(201, json={"id": f"a:{person}"})
        self.sent.append((path.split("/")[-2].removeprefix("a:"), body))
        return httpx.Response(201, json={"id": "1"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)
