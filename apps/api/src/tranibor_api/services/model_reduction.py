# SPDX-License-Identifier: Apache-2.0
"""From 80 % of an installation's month, its discussions answer with the organisation's cheap tier (ADR 0389),
when the installation asks for it (`policy_overrides.cheaper_model_near_cap`, off by default).

The one resolution point is a discussion's turn: `restore` puts its own model back before the turn
is judged, `reduce` replaces it for this turn when the month is near its cap. `record.model` stays what the
turn calls, so its key, its ledger line and its journal agree; `record.reduced_from` keeps the way back.
`model_choice` is never touched. 100 % still refuses the turn."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AgentSessionRecord, AssistantInstallation, Project
from .assistant_access import caps_of, month_spend
from .conversation_models import cheaper_model
from .conversation_turns import compression_threshold, history_tokens
from .discussion_images import images_of, reads_images
from .model_catalogue import max_input_tokens_of

#: The setting of an installation, in its `policy_overrides`.
SETTING = "cheaper_model_near_cap"
#: From this share of the installation's month on.
NEAR_SHARE = 0.8


async def near_cap(session: AsyncSession, installation_id: str | None) -> bool:
    """Whether the installation asks for the cheaper model and its month has reached the share."""
    from .assistants import manifest

    row = await session.get(AssistantInstallation, installation_id) if installation_id else None
    if row is None or (row.policy_overrides or {}).get(SETTING) is not True:
        return False
    cap = caps_of(await manifest(session, row), row).get("per_installation_month_usd")
    return bool(cap) and await month_spend(session, row.id) >= NEAR_SHARE * float(cap or 0)


def restore(record: AgentSessionRecord) -> None:
    """The discussion's own model again."""
    if record.reduced_from is not None:
        record.model, record.reduced_from = record.reduced_from, None


async def _costs_the_history(
    session: AsyncSession, record: AgentSessionRecord, model: str, incoming: str
) -> bool:
    """Whether `model` would have the history compressed sooner than the discussion's own model does.
    What a compression leaves out does not come back to the turns when the discussion's model does."""
    own, cheaper = [
        compression_threshold(await max_input_tokens_of(session, record.org_id, name))
        for name in (record.model, model)
    ]
    return cheaper < own and history_tokens(record, incoming) > cheaper


async def reduce(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    spec: Any,
    incoming: str,
    *,
    images: bool,
) -> None:
    """Sets the cheaper model for this turn, or leaves the discussion's. A discussion that shows images
    keeps its model unless the cheaper one reads them too; so does one whose history, with the `incoming`
    message, would have to be compressed for the cheaper one."""
    if not await near_cap(session, record.installation_id):
        return
    model = await cheaper_model(session, record, project, spec)
    if model is None:
        return
    shows = images or bool(images_of(record.messages or []))
    if shows and not await reads_images(session, record.org_id, model):
        return
    if await _costs_the_history(session, record, model, incoming):
        return
    record.reduced_from, record.model = record.model, model
