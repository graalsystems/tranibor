# SPDX-License-Identifier: Apache-2.0
"""A person's comment on a work item (S63-83): posted through the project's tracker, open or ended.

The one path of `POST /work-items/{id}/comments`, of the MCP door's `comment_work_item` (which calls that
route) and of a confirmed `propose_work_item_comment` of Ask. The caller checked the person's rights
(`item:control`, and that they read the work item).

The tracker's account is the platform's, so the comment says who wrote it: a line before the person's text,
as a filed issue says who filed it (`tickets._file_in_tracker`). The line comes first, so that an unclosed
code fence or HTML comment in the text cannot hide it. The text is the person's and the account is not theirs,
so what a tracker would read as an order given by that account is refused (a line starting `/word`: a
`/tranibor` command, a GitLab quick action, a bot's command), and the platform's own markers are removed (a
pasted status marker would let the next status rewrite take over the comment).

With nothing outside to post to (the internal tracker, a fan-out's child, an imported work item), the
work item's timeline holds the comment.
"""

from __future__ import annotations

import re
from typing import Any, Final

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.errors import AdapterError
from tranibor_contracts import EventType, wire
from tranibor_core.domain import PARENT
from tranibor_core.restricted import is_marked
from tranibor_core.secrets import SecretNotFound

from ..audit import record
from ..db.models import Project, WorkItem
from ..errors import conflict, unprocessable, upstream
from ..rbac import Principal
from ..schemas.tickets import WorkItemComment
from ..secret_store import SecretStoreUnavailable
from ..tenant_host import org_base_url_of_id
from . import tickets
from .events import persist_event

#: The longest comment taken.
COMMENT_MAX: Final = 10_000
#: A line a tracker, or a bot listening to it, reads as a command of the account that wrote it.
_COMMAND_LINE = re.compile(r"^[ \t]*/[A-Za-z][\w-]*(?=\s|$)", re.MULTILINE)
_FAILURES = (AdapterError, SecretNotFound, SecretStoreUnavailable, httpx.HTTPError, KeyError, ValueError)


def refusal_of_text(markdown: str, *, outside: bool) -> str | None:
    """Why this text cannot be posted; `None` when it can."""
    if not wire.ANY_MARKER.sub("", markdown).strip():
        return "the comment is empty"
    if len(markdown) > COMMENT_MAX:
        return f"the comment is longer than {COMMENT_MAX} characters"
    if outside and (found := _COMMAND_LINE.search(markdown)) is not None:
        return (
            f"a line starts with `{found.group().strip()}`, which the tracker may run as a command: put it "
            "in backquotes or start the line with other words"
        )
    return None


async def outside_tracker(session: AsyncSession, project: Project, item: WorkItem) -> tuple[str, Any]:
    """`(type, adapter)` of the tracker that holds this work item outside the platform; the adapter is
    `None` when the platform holds it (`tracker: internal`, a fan-out's child, ADR 0199, or an imported
    work item, which has no issue there, ADR 0216)."""
    row, adapter = await tickets.project_tracker(session, project)
    kept_here = item.imported or bool((item.documents or {}).get(PARENT))
    if adapter is None or kept_here or not getattr(adapter, "owns_items", True):
        return "internal", None
    return (row.type if row is not None else "tracker"), adapter


def restricted_refusal(item: WorkItem) -> str:
    return (
        f"{item.tracker_key} carries restricted content: nothing of it is written to a tracker outside the "
        "platform (ADR 0114)"
    )


async def post_comment(
    session: AsyncSession, principal: Principal, project: Project, item: WorkItem, markdown: str
) -> WorkItemComment:
    """Posts the person's comment, whatever the work item's state; audits it and puts it on the timeline."""
    kind, adapter = await outside_tracker(session, project, item)
    if (why := refusal_of_text(markdown, outside=adapter is not None)) is not None:
        raise unprocessable(why)
    text = wire.ANY_MARKER.sub("", markdown).strip()
    ref = ""
    if adapter is not None:
        if is_marked(item):
            raise conflict(restricted_refusal(item))
        signed = f"{wire.marker('comment')}Comment from Tranibor by {principal.email}:\n\n{text}"
        try:
            ref = str(await adapter.comment(item.tracker_key, signed))
        except _FAILURES as error:
            raise upstream(
                kind, f"the tracker {kind} did not take the comment: {error}. Nothing was recorded."
            ) from error
    event = await persist_event(
        session,
        EventType.WORKITEM_COMMENTED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        by=principal.email,
        tracker=kind,
        ref=ref,
    )
    # On the row only, after the event left: the bus and its listeners never carry what a person wrote.
    event.payload = {**event.payload, "markdown": text}
    await session.flush()
    ref = ref or event.id
    await record(
        session,
        principal,
        "workitem.comment",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        tracker=kind,
        ref=ref,
    )
    base = await org_base_url_of_id(session, project.org_id)
    page = f"{base.rstrip('/')}/p/{project.slug}/items/{item.id}"
    return WorkItemComment(
        ref=ref,
        tracker=kind,
        posted_to_tracker=adapter is not None,
        url=(item.url if adapter is not None and item.url else page),
    )
