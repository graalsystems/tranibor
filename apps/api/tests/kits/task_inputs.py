# SPDX-License-Identifier: Apache-2.0
"""Helpers of the research-task tests: a conversation of the house assistant, its calls and notes."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .assistant_install import ORG
from .assistant_tasks import _installation_id, _ready, _subscriber

PERSON = "mine@northwind.dev"

SUMMARY = [f"Summary line {n}" for n in range(1, 9)]
REPORT = (
    "# Report\n\n## Summary\n\n"
    + "\n".join(SUMMARY)
    + "\n\n## Findings\n\nSecret details nobody quotes.\n\n## Sources\n\n- https://example.test/a\n- https://example.test/b\n"
)


async def _conversation(client: AsyncClient) -> str:
    from .conversations import _open

    spec = {"instructions": "Help.", "runtime": {"kind": "prompt"}}
    made = await client.post(f"{ORG}/agents", json={"slug": "helper", "display_name": "h", "spec": spec})
    assert made.status_code == 201, made.text
    return await _open("northwind", PERSON, installation_id=await _installation_id())


async def _call(conversation: str, arguments: dict[str, Any]) -> str:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_extras import conversation_extras

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        extras = await conversation_extras(session, record, [])
        return await extras.call(session, "run_task", arguments)


async def _actions(conversation: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import ConversationAction
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list(
            (
                await session.execute(
                    select(ConversationAction).where(ConversationAction.conversation_id == conversation)
                )
            ).scalars()
        )
        for row in rows:
            session.expunge(row)
        return rows


async def _messages(conversation: str) -> list[str]:
    from .conversations import _record

    record = await _record(conversation)
    return [str(m["content"]) for m in record.messages if m.get("role") == "system"]


async def _report_data(conversation: str) -> list[dict[str, Any]]:
    from .conversations import _record

    record = await _record(conversation)
    return [m for m in record.messages if str(m.get("content")).startswith("Report text (data")]


async def _setup(client: AsyncClient, app: Any) -> tuple[AsyncClient, str]:
    await _ready(client)
    mine = await _subscriber(client, app, PERSON)
    return mine, await _conversation(client)
