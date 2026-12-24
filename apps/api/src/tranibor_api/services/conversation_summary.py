# SPDX-License-Identifier: Apache-2.0
"""The summary of the turns compression drops, written by the model (S63-46, ADR 0134 point 4).

One more call on the turn's own key, like the title (`conversation_title.py`): its cost is the turn's and is
booked with it. Any failure (a refusal, a spent key, a gateway down, an empty answer) returns `None`, and
`compress_history` falls back to its deterministic cut: a summary is never a reason to fail a turn."""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_cache import with_prompt_cache

from ..config import get_settings
from ..db.models import AgentSessionRecord
from ..db.session import outside_the_transaction
from ..logging import get_logger
from .conversation_turns import SUMMARY_MODEL_CHARS, TRANSCRIPT_CHARS, SummaryWriter

log = get_logger(__name__)

#: Named in the request, so a gateway (and a test) can tell it from the turn's own calls.
PURPOSE = "conversation_summary"
#: Room for `SUMMARY_MODEL_CHARS` in any language.
SUMMARY_TOKENS = 2000
INSTRUCTION = (
    "Summarise the earlier part of a conversation between a person and an assistant, so that the "
    "conversation can go on without it. Keep what the person asked and every decision taken; every figure "
    "with its unit and what it measures, every name, identifier and date, written as they were; and every "
    "question still open. Keep all of the summary so far that still holds, and say so when a later turn "
    f"changes it. At most {SUMMARY_MODEL_CHARS // 8} words, in the language of the person. Answer with the "
    "summary only."
)


def summary_writer(session: AsyncSession, record: AgentSessionRecord, key: str) -> SummaryWriter:
    async def write(earlier: str, transcript: str) -> str | None:
        return await model_summary(session, record, key, earlier, transcript)

    return write


async def model_summary(
    session: AsyncSession, record: AgentSessionRecord, key: str, earlier: str, transcript: str
) -> str | None:
    """The summary of `transcript` (after `earlier`, the summary so far), on the turn's key; `None` when
    the model cannot write it."""
    from .agent_sessions import _OVERRIDES
    from .gateway import org_gateway_url

    try:
        gateway_url = await org_gateway_url(session, record.org_id) or get_settings().gateway_url
        text = f"Summary so far:\n{earlier}\n\n" if earlier else ""
        text += f"Turns to add to it:\n{transcript[-TRANSCRIPT_CHARS:]}"
        body: dict[str, Any] = {
            "model": record.model,
            "max_tokens": SUMMARY_TOKENS,
            "metadata": {"purpose": PURPOSE},
            "messages": [
                {"role": "system", "content": INSTRUCTION},
                {"role": "user", "content": text},
            ],
        }
        async with (
            outside_the_transaction(session),
            httpx.AsyncClient(transport=_OVERRIDES.get("transport"), timeout=60) as http,
        ):
            reply = await http.post(
                f"{gateway_url.rstrip('/')}/chat/completions",
                json=with_prompt_cache(body),
                headers={"Authorization": f"Bearer {key}"},
            )
        if reply.status_code != 200:
            return None
        message = reply.json()["choices"][0]["message"]
        return str(message.get("content") or "").strip() or None
    except Exception as failure:  # the cut summary stands in
        log.warning("conversation.summary_failed", session_id=record.id, error=type(failure).__name__)
        return None
