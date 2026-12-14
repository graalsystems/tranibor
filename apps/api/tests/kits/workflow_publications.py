# SPDX-License-Identifier: Apache-2.0
"""What the tests of a workflow's publications share (S95-12, ADR 0295 §14): an accepted step that publishes
an output of a ticket, who the ticket says it belongs to, and what the ticket was told."""

from __future__ import annotations

from typing import Any

from sqlalchemy import update
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_contracts import Publication

from .person_artifacts import _ids, _rows
from .shared_outputs import RUN, Ticket

WORKFLOW = "monthly-report"


async def step(
    ticket: Ticket,
    store: Any,
    *to: Any,
    key: str = "step-1",
    name: str = "report",
    transition: str = "write",
) -> dict[str, Any]:
    """The step `key` was accepted, and its transition publishes `name` to these audiences."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.workflow_publications import Step, publish_output

    async with session_scope(orgs="*") as session:
        return await publish_output(
            session,
            store,
            Step(ticket.id, WORKFLOW, 3, transition, key, RUN),
            name,
            Publication.model_validate({"to": list(to) or ["organisation"]}),
        )


async def responsible(ticket: Ticket, email: str | None, state: str = "accepted") -> None:
    """The ticket's responsible person from now on (ADR 0247)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    holder: dict[str, Any] = dict.fromkeys(
        ("responsible_user_id", "responsible_state", "responsible_since", "responsible_source")
    )
    if email is not None:
        holder = {
            "responsible_user_id": (await _ids(email))[1],
            "responsible_state": state,
            "responsible_since": utcnow(),
            "responsible_source": "claim",
        }
    async with session_scope(orgs="*") as session:
        await session.execute(update(WorkItem).where(WorkItem.id == ticket.id).values(**holder))


async def started_by(ticket: Ticket, initiator: str | None) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(update(WorkItem).where(WorkItem.id == ticket.id).values(initiated_by=initiator))


async def told(ticket: Ticket) -> list[tuple[str, str | None]]:
    """What the ticket was told of its publications, in order: (`published`, why this person) or
    (`not_published`, the reason)."""
    from tranibor_api.db.models import Event

    rows = [row for row in await _rows(Event, work_item_id=ticket.id) if "output_" in row.type]
    return [
        (row.type.rsplit("output_", 1)[1], row.payload.get("reason") or row.payload.get("basis"))
        for row in sorted(rows, key=lambda row: row.ts)
    ]


async def sentences(ticket: Ticket) -> list[tuple[str, str | None]]:
    """(title, detail) of each entry of the ticket's timeline about a publication."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.tickets import timeline

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, ticket.id)
        assert item is not None
        entries = await timeline(session, item)
    return [(entry.title, entry.detail) for entry in entries if "published" in entry.title]


async def grants() -> set[tuple[str, str, str]]:
    """(owner, subject type, subject) of every grant."""
    from tranibor_api.db.models import ArtifactGrant

    return {(row.owner_user_id, row.subject_type, row.subject) for row in await _rows(ArtifactGrant)}


class RefusingStore(FakeObjectStore):
    """A store that takes no more bytes."""

    async def put(self, key: str, data: bytes, media_type: str) -> str:
        from tranibor_adapters.storage import ObjectStoreError

        raise ObjectStoreError("the store does not answer")
