"""A Slack notice carries links, never a decision button (ADR 0246, S89-69).

No Slack interactivity endpoint exists, so a button that is not a link posts back to nothing.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from tranibor_adapters.notify.slack import SlackNotifier
from tranibor_core.domain import Message, MessageAction


async def _sent(message: Message, *, bot: bool) -> dict[str, Any]:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    notifier = (
        SlackNotifier(bot_token="xoxb-test", client=client)
        if bot
        else SlackNotifier(webhook_url="https://hooks.slack.test/x", client=client)
    )
    await notifier.send("#c", message)
    return sent[0]


def _buttons(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        element for block in payload["blocks"] if block["type"] == "actions" for element in block["elements"]
    ]


@pytest.mark.parametrize("bot", [True, False], ids=["bot", "webhook"])
async def test_a_notice_has_no_button_that_needs_interactivity(bot: bool) -> None:
    message = Message(
        title="Approval needed",
        url="https://tranibor.test/p/1",
        actions=[
            MessageAction(id="approve", label="Approve", style="primary"),
            MessageAction(id="send_back", label="Send back", style="danger"),
        ],
    )
    buttons = _buttons(await _sent(message, bot=bot))
    assert [b["action_id"] for b in buttons] == ["tranibor:open"]
    assert [b["url"] for b in buttons] == ["https://tranibor.test/p/1"]
    assert all("value" not in b for b in buttons)


async def test_without_a_link_the_message_has_no_actions_block() -> None:
    message = Message(title="t", actions=[MessageAction(id="approve", label="Approve")])
    assert _buttons(await _sent(message, bot=True)) == []
