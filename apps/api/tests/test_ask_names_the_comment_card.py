# SPDX-License-Identifier: Apache-2.0
"""S63-83: Ask, as the core installs it, knows it may offer a comment on a work item.

The house assistant's instructions list the cards it may be offered; a card they do not name is one Ask does
not think of proposing, and a session that wanted to leave a proof on an ended work item had no way to.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient

from .kits.ask_sources import _ask_turn
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401


async def test_ask_instructions_name_the_comment_card(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    await _ask_turn(client, upstream)
    sent: list[dict[str, Any]] = [body for (_, body) in upstream.model.requests]
    assert sent, "the turn reached the model"
    instructions = " ".join(str(m.get("content")) for m in sent[0]["messages"] if m.get("role") == "system")
    assert "propose_work_item_comment" in instructions, "Ask knows the card that comments on a work item"
    assert "ended" in " ".join(instructions.split()), "and that it serves a work item that has ended"
