# SPDX-License-Identifier: Apache-2.0
"""A recipe's run, ready to call its tools (S102-02, S102-04): the house assistant, the invented supplier
opened to Ask and called as the person, a discussion, and the card of a make that names tools, confirmed."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .ask_sources import SUPPLIER, _open_to_ask
from .conversations import ME
from .discussion_offers import _house
from .make_jobs import MAKE_REF, QUESTION, SCRIPT, _conversation
from .task_inputs import _actions, _call
from .user_exchange import _declare, _sign_in_sealed

INTERNAL = "/api/v1/internal/runs"
ARTIFACTS = "/api/v1/artifacts"
READ = f"{SUPPLIER}__suivi_commande"
TOOLS = [{"connector": SUPPLIER, "operations": ["suivi_commande"]}]
#: What the bridge sends with each call: the script's digest as the client computed it. The API keeps its own.
CLAIMED = {"X-Tranibor-Tool-Origin": "script", "X-Tranibor-Script": "5c" * 32}


async def _ready(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> str:
    """The house assistant, the supplier opened to Ask and called as the person, a discussion."""
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "job_images", {"make": MAKE_REF})
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    return await _conversation(client)


async def _confirmed(client: AsyncClient, conversation: str, tools: Any) -> Any:
    """The assistant proposes a make with `tools`; the person confirms its card."""
    told = await _call(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, "tools": tools}}
    )
    assert "NOTHING was started" in told, told
    (action,) = [a for a in await _actions(conversation) if a.status == "proposed"]
    return await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
