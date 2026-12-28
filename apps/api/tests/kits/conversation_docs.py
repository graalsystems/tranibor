"""What the tests of a discussion that reads documentation share (S63-182, S63-185, ADR 0150): the names the
readers have in a discussion, and one question asked to an installed assistant."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient

from ..agent_scopes_kit import as_user
from .conversation_steps import PERSON, about, installed, person
from .conversations import ME

SEARCH, READ = "platform_docs_search", "platform_docs_read"


async def ask(client: AsyncClient, offline: Path) -> tuple[str, dict[str, Any]]:
    await installed(client, offline)
    await person(client)
    conversation = await about(PERSON, ("organisation", None))
    await as_user(client, PERSON)
    sent = await client.post(f"{ME}/{conversation}/messages", json={"input": "How do I reassign it?"})
    assert sent.status_code == 200, sent.text
    return conversation, sent.json()
