# SPDX-License-Identifier: Apache-2.0
"""S63-157: Ask, as the core installs it, may write an answer of 32 000 tokens.

Found in production on 2026-12-21 (discussion 299b8cc8): writing a tool of six sections, Ask's `run_task`
call was cut three times at the platform's default output limit, 16 000 tokens, and nothing was made.
S63-150 makes the cut seen and named (`output_cut`); this gives the house assistant room for a script of
several hundred lines and its page. The limit is an upper bound, not a spend: an answer that stops
sooner costs what it wrote. A larger tool is built in steps, a first make then revisions by edits: its
instructions say so.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient

from .kits.ask_sources import _ask_turn
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401


async def test_a_turn_of_ask_asks_the_model_for_answers_of_32_000_tokens(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_core.prompt_loop import DEFAULT_MAX_OUTPUT_TOKENS

    await _house(client)
    await _ask_turn(client, upstream)
    sent: list[dict[str, Any]] = [body for (_, body) in upstream.model.requests]
    assert sent, "the turn reached the model"
    assert {body["max_tokens"] for body in sent} == {32_000}, "a tool's script and its page fit in one answer"
    assert DEFAULT_MAX_OUTPUT_TOKENS == 16_000, "the platform's default is unchanged: only Ask asks for more"
    instructions = " ".join(str(m.get("content")) for m in sent[0]["messages"] if m.get("role") == "system")
    assert "built in steps" in " ".join(instructions.split()), "a tool past one answer is made in steps"
