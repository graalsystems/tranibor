# SPDX-License-Identifier: Apache-2.0
"""A forge assignee with a proven link is offered the work item (ADR 0247 §8, S89-78).

A tracker's assignee is a proposal, never an acceptance. The tracker adapters carry the assignees' stable
ids beside their logins (`WorkItemData.assignee_ids`, `assignee_forge`; the webhook parsers put the same in
an issue event's payload): GitHub's and GitLab's numeric user ids, a Forgejo tracker plugin's. An id that a
VERIFIED linked account of the same provider and instance names (ADR 0161 §1 and §3) offers the item to that
member, source `tracker`: the first such assignee, in the tracker's order, who may hold it (ADR 0247 §3). A
login is never compared (ADR 0161 §2), and a link an administrator declared (ADR 0161 §5) offers nothing
until its member proves it. Nothing is ever accepted on someone's behalf, nor written back to the tracker.

After birth, only an event that says the assignees changed is followed (GitHub's `assigned` and `unassigned`,
GitLab's `changes.assignees`), and only while the item is held by an offer the tracker made, or by nobody:
the tracker moves or withdraws its own offer. Once anyone has accepted, or an offer came from elsewhere (an
assignment, a hand-over, a door), the change is not applied, and the caller journals it in the project's
received events (`responsible_not_applied`). Every change it does apply leaves a history row (`via: system`),
an audit row `workitem.responsible.<gesture>` and a `tranibor.workitem.responsible_changed` event, as the
gestures of ADR 0247 §5 do. Jira and Azure Boards are not mapped: they have no linked provider.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.errors import AdapterError
from tranibor_adapters.forge_accounts import normalise_base_url
from tranibor_adapters.tracker.assignees import CHANGED, FORGE, IDS, MAX_IDS
from tranibor_contracts import EventType
from tranibor_core import utcnow
from tranibor_core.domain import FORGE_PROVIDERS, WorkItemData

from ..audit import record
from ..db.models import (
    RESPONSIBILITY_AUDIT_ACTIONS,
    LinkedAccount,
    Organization,
    Project,
    User,
    WorkItem,
    WorkItemResponsibility,
)
from ..knowledge.marked import readable
from ..rbac import Permission
from .events import persist_event
from .offered_by_default import only_by_default
from .spaces import capabilities

log = structlog.get_logger(__name__)

#: The source an offer the tracker made carries (`RESPONSIBLE_SOURCES`).
SOURCE: Final = "tracker"
#: The credential of a change no person made (ADR 0247 §5).
VIA: Final = "system"
#: The history's reason for an offer the tracker made, and for one it withdrew.
OFFERED_REASON: Final = "tracker_assignee"
WITHDRAWN_REASON: Final = "tracker_unassigned"
_HOLDER_COLUMNS: Final = (
    "responsible_user_id",
    "responsible_state",
    "responsible_since",
    "responsible_source",
    "responsible_agreement_id",
    "responsible_by_token",
)


class Followed(StrEnum):
    """What a tracker's change of assignee did to the work item's holder."""

    APPLIED = "applied"
    #: Nothing to do: no change of assignee, or the tracker names the holder already.
    UNCHANGED = "unchanged"
    #: Someone accepted it, or the offer came from elsewhere: journaled by the caller, not applied.
    NOT_APPLIED = "not_applied"


@dataclass(frozen=True, slots=True)
class ForgeAssignees:
    """A tracker item's assignees as the platform may match them: their ids on one forge instance."""

    provider: str
    base_url: str
    ids: tuple[str, ...]
    #: Whether the forge says this event changed them; a birth reads them whatever it says.
    changed: bool = False

    @classmethod
    def of(cls, forge: Any, ids: Any, *, changed: bool = False) -> ForgeAssignees | None:
        """`None` when the forge is not one a member links (ADR 0161 §1) or its address is not one."""
        if not isinstance(forge, Mapping) or forge.get("provider") not in FORGE_PROVIDERS:
            return None
        try:
            base_url = normalise_base_url(str(forge.get("base_url") or ""))
        except AdapterError:
            return None
        kept = tuple(
            dict.fromkeys(str(i) for i in ids if isinstance(i, str | int) and not isinstance(i, bool))
        )
        return cls(str(forge["provider"]), base_url, kept[:MAX_IDS], changed=changed)

    @classmethod
    def of_item(cls, data: WorkItemData) -> ForgeAssignees | None:
        """What a tracker adapter read of the item (`fetch_item`): the sync's birth, a plugin's webhook."""
        forge = data.assignee_forge.model_dump() if data.assignee_forge is not None else None
        return cls.of(forge, data.assignee_ids)

    @classmethod
    def of_payload(cls, payload: Mapping[str, Any]) -> ForgeAssignees | None:
        """What an issue event's payload says (the webhook parsers, `tranibor_adapters.tracker.assignees`)."""
        ids = payload.get(IDS)
        return cls.of(
            payload.get(FORGE), ids if isinstance(ids, list) else [], changed=payload.get(CHANGED) is True
        )


async def offer_tracker_assignee(
    session: AsyncSession, project: Project, item: WorkItem, assignees: ForgeAssignees | None
) -> str | None:
    """At the work item's birth from a tracker (webhook or sync, ADR 0247 §7): the first proven assignee who
    may hold it is offered it. Returns who, or `None` when nobody is (no forge, no proven link)."""
    if assignees is None or item.responsible_user_id is not None:
        return None
    target = await _first_holder(session, project, item, assignees)
    if target is None:
        return None
    return target if await _change(session, project, item, target, "birth") else None


async def follow_tracker_assignees(
    session: AsyncSession, project: Project, item: WorkItem, assignees: ForgeAssignees | None
) -> Followed:
    """A later change of assignee (ADR 0247 §8): followed while the item is held by the tracker's own
    offer, by the project's rule alone (ADR 0403) or by nobody; otherwise `NOT_APPLIED`, for the caller to
    journal. A closed item keeps its holder (§4)."""
    if assignees is None or not assignees.changed or item.closed_at is not None:
        return Followed.UNCHANGED
    target = await _first_holder(session, project, item, assignees)
    if target == item.responsible_user_id or (target is None and only_by_default(item)):
        return Followed.UNCHANGED
    if item.responsible_user_id is not None and not _the_tracker_s_offer(item) and not only_by_default(item):
        log.info(
            "tracker assignee not applied: the work item is held",
            project=project.slug,
            work_item=item.id,
            state=item.responsible_state,
            source=item.responsible_source,
        )
        return Followed.NOT_APPLIED
    applied = await _change(session, project, item, target, "assign" if target is not None else "release")
    if applied and target is None:
        from .default_responsible import GIVEN, give_by_default

        await give_by_default(session, project, item, gesture=GIVEN)
    return Followed.APPLIED if applied else Followed.NOT_APPLIED


def _the_tracker_s_offer(item: WorkItem) -> bool:
    return item.responsible_state == "offered" and item.responsible_source == SOURCE


async def _first_holder(
    session: AsyncSession, project: Project, item: WorkItem, assignees: ForgeAssignees
) -> str | None:
    """The member a verified link of the same provider and instance names, for the first assignee in the
    tracker's order who may hold the item and has not refused it (a refusal stands, ADR 0247 §8). In a
    personal space, nobody: only its owner's own gesture names a holder there (ADR 0247 §7)."""
    if not assignees.ids or not capabilities(project).members:
        return None
    linked = dict(
        (
            await session.execute(
                select(LinkedAccount.external_id, LinkedAccount.user_id).where(
                    LinkedAccount.org_id == project.org_id,
                    LinkedAccount.provider == assignees.provider,
                    LinkedAccount.base_url == assignees.base_url,
                    LinkedAccount.external_id.in_(assignees.ids),
                    LinkedAccount.verified.is_(True),
                )
            )
        )
        .tuples()
        .all()
    )
    organisation = await session.get(Organization, project.org_id)
    if organisation is None:
        return None
    refused = set(
        (
            await session.execute(
                select(WorkItemResponsibility.from_user_id).where(
                    WorkItemResponsibility.work_item_id == item.id,
                    WorkItemResponsibility.gesture == "refuse",
                )
            )
        ).scalars()
    )
    for external_id in assignees.ids:
        user_id = linked.get(external_id)
        if (
            user_id is not None
            and user_id not in refused
            and await _may_hold(session, project, organisation.slug, item, user_id)
        ):
            return user_id
    return None


async def _may_hold(
    session: AsyncSession, project: Project, org_slug: str, item: WorkItem, user_id: str
) -> bool:
    """ADR 0247 §3, read as the bases are now: a person (never a machine account), a member who holds
    `item:control` in the item's project, and who reads the item (a marked one, ADR 0114 §2)."""
    from ..deps import principal_for_user  # `deps` imports this package: read on use

    user = await session.get(User, user_id)
    if user is None or user.is_service:
        return False
    principal = await principal_for_user(session, user, narrow=False)
    if not principal.can(Permission.ITEM_CONTROL, org_slug, project.slug):
        return False
    return await readable(session, principal, item, project.org_id)


def _holder(item: WorkItem) -> dict[str, Any] | None:
    if item.responsible_user_id is None:
        return None
    return {
        "user_id": item.responsible_user_id,
        "state": item.responsible_state,
        "source": item.responsible_source,
    }


async def _change(
    session: AsyncSession, project: Project, item: WorkItem, to: str | None, gesture: str
) -> bool:
    """Offer the item to `to` (or withdraw the tracker's offer), as a compare-and-set on the whole holding the
    caller read: holder, state, source and date (ADR 0247 §4: an assignment of the same person between the
    read and the write is someone else's gesture, and wins): the gesture that came first wins, and this one
    writes nothing."""
    before = _holder(item)
    same_holder = (
        WorkItem.responsible_user_id.is_(None)
        if item.responsible_user_id is None
        else WorkItem.responsible_user_id == item.responsible_user_id
    )
    same_state = (
        WorkItem.responsible_state.is_(None)
        if item.responsible_state is None
        else WorkItem.responsible_state == item.responsible_state
    )
    same_source = (
        WorkItem.responsible_source.is_(None)
        if item.responsible_source is None
        else WorkItem.responsible_source == item.responsible_source
    )
    same_since = (
        WorkItem.responsible_since.is_(None)
        if item.responsible_since is None
        else WorkItem.responsible_since == item.responsible_since
    )
    now = utcnow()
    moved = await session.execute(
        update(WorkItem)
        .where(
            WorkItem.id == item.id,
            same_holder,
            same_state,
            same_source,
            same_since,
        )
        .values(
            responsible_user_id=to,
            responsible_state="offered" if to is not None else None,
            responsible_since=now if to is not None else None,
            responsible_source=SOURCE if to is not None else None,
            responsible_agreement_id=None,
            responsible_by_token=False,
        )
        .execution_options(synchronize_session=False)
    )
    await session.refresh(item, list(_HOLDER_COLUMNS))
    if moved.rowcount != 1:  # type: ignore[attr-defined]
        log.info("tracker assignee not applied: the holder changed meanwhile", work_item=item.id)
        return False
    reason = OFFERED_REASON if to is not None else WITHDRAWN_REASON
    session.add(
        WorkItemResponsibility(
            work_item_id=item.id,
            project_id=project.id,
            from_user_id=before["user_id"] if before is not None else None,
            to_user_id=to,
            state="offered" if to is not None else None,
            gesture=gesture,
            source=SOURCE if to is not None else None,
            reason=reason,
            by_user_id=None,
            via=VIA,
            at=now,
        )
    )
    await record(
        session,
        None,
        RESPONSIBILITY_AUDIT_ACTIONS[gesture],
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        before=before,
        after=_holder(item),
        reason=reason,
        via=VIA,
    )
    # The states and the people's ids, never the reason (ADR 0247 §5).
    await persist_event(
        session,
        EventType.WORKITEM_RESPONSIBLE_CHANGED,
        project_id=project.id,
        project_slug=project.slug,
        work_item_id=item.id,
        subject=item.tracker_key,
        gesture=gesture,
        from_user_id=before["user_id"] if before is not None else None,
        from_state=before["state"] if before is not None else None,
        to_user_id=to,
        state="offered" if to is not None else None,
        responsible_source=SOURCE if to is not None else None,
    )
    if to is not None:
        from .standing_acceptances import accept_if_agreed

        await accept_if_agreed(
            session, project, item, let_go_by=before["user_id"] if before is not None else None
        )
    return True
