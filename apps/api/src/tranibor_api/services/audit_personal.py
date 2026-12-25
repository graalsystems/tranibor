# SPDX-License-Identifier: Apache-2.0
"""Who did a personal gesture is for that person alone, at the reading layer (ADR 0359).

A conversation opened or deleted, a person's memory corrected or exported, an automation of theirs paused:
each leaves an audit row, and the row names its actor, because the chain is the evidence and the export to a
SIEM carries it. Whoever reads the log through the platform and is not that person sees the gesture and not
who made it.

This masks what the platform shows. It hides nothing from somebody who holds the database or the export."""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_, func, or_

from ..db.models import AuditLog
from ..schemas import AuditEntry

#: The closed set of actions that are a person's own use of the platform.
PERSONAL_ACTIONS = frozenset(
    {
        "conversation.create",
        "conversation.delete",
        "conversation.extend",
        "conversation.stop",
        "conversation.model",
        "conversation.file.upload",
        "conversation.file.erase",
        "assistant.memory.edit",
        "assistant.memory.erase",
        "assistant.memory.export",
        "assistant.task.update",
        "assistant.task.delete",
        "assistant.erasure.by_user",
        # Their own automations, switched or removed from their space (ADR 0348 §8).
        "space_automation.pause",
        "space_automation.resume",
        "space_automation.delete",
    }
)
#: `artifact.erase` is personal when the person's deletion of a discussion took the artifact with it: its row
#: names the discussion (`origin`), and would name who deleted it.
_WITH_ITS_DISCUSSION = ("artifact.erase", "conversation deleted")
#: Payload keys that hold words a person chose: not shown to anybody else.
_WORDS = ("filename", "name")


def is_personal(action: str, payload: dict[str, object] | None = None) -> bool:
    if action in PERSONAL_ACTIONS:
        return True
    erased, why = _WITH_ITS_DISCUSSION
    return action == erased and (payload or {}).get("why") == why


def masked(entry: AuditEntry, reader: str) -> AuditEntry:
    """`entry` as `reader` (a user id) may see it."""
    if entry.actor_id in (None, reader) or not is_personal(entry.action, entry.payload):
        return entry
    return entry.model_copy(
        update={
            "actor_id": None,
            "actor_email": None,
            "actor_name": None,
            "actor_withheld": True,
            "payload": {key: value for key, value in entry.payload.items() if key not in _WORDS},
        }
    )


def attributable_to(reader: str) -> ColumnElement[bool]:
    """The rows whose actor `reader` may learn. Every `where` that selects or matches rows BY their actor (a
    filter, a search, a person's page) takes it, or the answer itself says who it was."""
    erased, why = _WITH_ITS_DISCUSSION
    personal = or_(
        AuditLog.action.in_(sorted(PERSONAL_ACTIONS)),
        and_(AuditLog.action == erased, func.coalesce(AuditLog.payload["why"].as_string(), "") == why),
    )
    return or_(func.coalesce(AuditLog.actor_id, "") == reader, ~personal)
