# SPDX-License-Identifier: Apache-2.0
"""Slack notifier: a message carries links, never a decision button (ADR 0246)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from tranibor_contracts import wire
from tranibor_core.domain import Message

from ..errors import UpstreamError

SEVERITY_EMOJI = {"info": "ℹ️", "success": "✅", "warning": "⚠️", "error": "🔴"}


def instance_of_config(config: Mapping[str, Any]) -> str | None:
    """The instance a person's linked account must belong to: the connector's own team."""
    team = str(config.get("team_id") or "")
    return f"https://slack.com/{team}" if team else None


def direct_messages(configuration: dict[str, Any]) -> SlackNotifier:
    """What tells one person from the organisation's `chat/slack` application: its bot, never a webhook."""
    return SlackNotifier(bot_token=str(configuration["bot_token"]))


class SlackNotifier:
    """Sends through an incoming webhook (simple) or `chat.postMessage` (blocks)."""

    def __init__(
        self,
        *,
        webhook_url: str = "",
        bot_token: str = "",
        default_channel: str = "",
        public_url: str = "",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.webhook_url = webhook_url
        self.bot_token = bot_token
        self.default_channel = default_channel
        self.public_url = public_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=15.0)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send(self, channel: str, message: Message) -> None:
        blocks = self._blocks(message)
        payload: dict[str, Any] = {"text": message.title, "blocks": blocks}
        if self.bot_token:
            if not (channel or self.default_channel):
                raise UpstreamError("slack", "no channel: name one on the project or on the connector")
            response = await self._client.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {self.bot_token}"},
                json={**payload, "channel": channel or self.default_channel},
            )
            body = response.json() if response.content else {}
            if not body.get("ok", False):
                raise UpstreamError("slack", f"chat.postMessage: {body.get('error', response.text[:200])}")
            return
        if not self.webhook_url:
            raise UpstreamError("slack", "neither `bot_token` nor `webhook_url` is configured")
        response = await self._client.post(self.webhook_url, json=payload)
        if response.status_code >= 400:
            raise UpstreamError("slack", f"webhook → {response.status_code}: {response.text[:200]}")

    def _blocks(self, message: Message) -> list[dict[str, Any]]:
        emoji = SEVERITY_EMOJI.get(message.severity, "ℹ️")
        blocks: list[dict[str, Any]] = [
            {"type": "header", "text": {"type": "plain_text", "text": f"{emoji} {message.title}"[:150]}}
        ]
        if message.body:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": message.body[:2900]}})
        if message.context:
            fields = [
                {"type": "mrkdwn", "text": f"*{key}*\n{value}"}
                for key, value in list(message.context.items())[:8]
            ]
            blocks.append({"type": "section", "fields": fields})
        # A decision is never a button: no Slack interactivity endpoint exists, so a button that is not a link
        # would post back to nothing (ADR 0246). `message.actions` is ignored here, as in the Teams card.
        elements: list[dict[str, Any]] = []
        if message.url:
            elements.append(
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Open in Tranibor"},
                    "url": message.url,
                    "action_id": wire.chat_action("open"),
                }
            )
        if elements:
            blocks.append({"type": "actions", "elements": [_clean(e) for e in elements]})
        return blocks

    async def test(self) -> dict[str, Any]:
        if self.bot_token:
            response = await self._client.post(
                "https://slack.com/api/auth.test", headers={"Authorization": f"Bearer {self.bot_token}"}
            )
            body = response.json() if response.content else {}
            return {"ok": bool(body.get("ok")), "team": body.get("team")}
        return {"ok": bool(self.webhook_url), "mode": "webhook"}


def _clean(element: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in element.items() if value is not None}
