# SPDX-License-Identifier: Apache-2.0
"""Take charge of a work item, hand it over, accept it, refuse it, release it (ADR 0247 §2-§6, S89-76).

The gestures of ADR 0247 §4, each a compare-and-set on the holder and the state the caller read, so that two
claims make one holder and the other is 409, and a gesture repeated by the person it already describes
answers the current state and writes nothing (ADR 0008). Every change leaves a history row, an audit row
`workitem.responsible.<gesture>` and a `tranibor.workitem.responsible_changed` event with the states and the
people's ids, never the reason (§5). `accepted` is only ever the holder's own gesture, from a person session
with an authentication less than ten minutes old (§2); a token claims, and is only offered.

`release_after_membership` is the other half of §6: a path that ends a membership, or takes `item:control`
away, calls it in the same transaction, and what the person held where they no longer may hold it is
released (`via: system`). A gesture that names a holder locks the holder's memberships (`FOR SHARE`) before it
reads whether they may hold, and a membership change takes the row lock of its own `DELETE` or `UPDATE`:
the two serialise, so a membership change never commits beside a holder it did not release, and a gesture
never names a holder the committed membership no longer allows.

In a shared project an item let go goes to the project's tech lead, offered (ADR 0403,
`default_responsible.py`): nobody holds it only when nobody may.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType
from tranibor_core import utcnow

from ..audit import record
from ..config import get_settings
from ..db.models import (
    RESPONSIBILITY_AUDIT_ACTIONS,
    Membership,
    Organization,
    Project,
    User,
    WorkItem,
    WorkItemResponsibility,
)
from ..db.session import in_platform_scope
from ..decision_session import holds_a_person_session, refusal
from ..errors import ApiError, conflict, forbidden, unprocessable
from ..freshness import require_fresh_authentication
from ..knowledge.marked import readable
from ..rbac import Permission, Principal
from .events import persist_event
from .offered_by_default import SOURCE, only_by_default
from .run_cancel import HANDED_OVER, RELEASED, cancel_previous_holders_runs
from .spaces import capabilities, owner_of

log = structlog.get_logger(__name__)

#: A claim or an acceptance asks for an authentication this recent (ADR 0247 §2).
FRESH_MINUTES: Final = 10
#: The credential of a change no person made: a membership change (ADR 0247 §5).
SYSTEM: Final = "system"
#: The credential of a person's own API token, the MCP door's included (ADR 0405).
API_TOKEN: Final = "api_token"  # noqa: S105 - a credential's kind, not a secret
MEMBERSHIP_REMOVED: Final = "membership_removed"
ROLE_LOWERED: Final = "role_lowered"
_HOLDER_COLUMNS: Final = (
    "responsible_user_id",
    "responsible_state",
    "responsible_since",
    "responsible_source",
    "responsible_agreement_id",
    "responsible_by_token",
)
#: The gestures that take the item from its holder, and the reason their runs are stopped for (ADR 0248 §8).
#: A refusal is the offered person's: they hold nothing yet that runs.
_CANCELS: Final = {
    "handover": HANDED_OVER,
    "assign": HANDED_OVER,
    "release": RELEASED,
}
#: The code of the refusal to release a space's work item: its owner holds it until it ends (ADR 0348 §9).
HELD_UNTIL_IT_ENDS: Final = "held_until_it_ends"
#: The code of the refusal to let go of a work item its tech lead is offered (ADR 0403): they hand it over.
TECH_LEAD_ANSWERS: Final = "tech_lead_answers"
#: How often a release re-reads a work item whose holder changed under it before it gives up.
_RELEASE_ATTEMPTS: Final = 3


def closed(item: WorkItem) -> ApiError:
    return conflict(
        f"work item {item.tracker_key} is closed: it keeps its holder, the record of who carried it",
        extra={"code": "work_item_closed"},
    )


def cannot_hold(condition: str, detail: str) -> ApiError:
    return ApiError(
        422,
        "Unprocessable entity",
        detail,
        errors=[{"error": "cannot_hold", "condition": condition}],
        extra={"code": "cannot_hold"},
    )


def by_hand(item: WorkItem) -> bool:
    """The person accepted the work item themself, in their session: neither through an agreement (ADR 0404)
    nor through a token (ADR 0405). What their rights and their machine are lent on."""
    return (
        item.responsible_state == "accepted"
        and item.responsible_agreement_id is None
        and not item.responsible_by_token
    )


def _holder(item: WorkItem) -> dict[str, Any] | None:
    if item.responsible_user_id is None:
        return None
    return {
        "user_id": item.responsible_user_id,
        "state": item.responsible_state,
        "source": item.responsible_source,
        **({"agreement_id": item.responsible_agreement_id} if item.responsible_agreement_id else {}),
        **({"by_token": True} if item.responsible_by_token else {}),
    }


async def why_not_hold(
    session: AsyncSession, project: Project, item: WorkItem | None, user_id: str
) -> str | None:
    """ADR 0247 §3, as the bases and the memberships are now: `None` when the user may hold the item, else
    the first condition that fails (`not_a_person`, `not_a_member`, `no_item_control`, `not_the_owner`,
    `cannot_read`). A person (never a machine account), a member of the organisation who holds `item:control`
    in the item's project and reads the item (an item not born yet, `None`, is not read); in a personal space,
    its owner and nobody else."""
    from ..deps import principal_for_user  # `deps` imports this package: read on use

    async with in_platform_scope(session):
        user = await session.get(User, user_id)
        organisation = await session.get(Organization, project.org_id)
        if user is None or user.is_service or organisation is None:
            return "not_a_person"
        principal = await principal_for_user(session, user, narrow=False)
        if principal.role_for(organisation.slug, project.slug) is None:
            return "not_a_member"
        if not principal.can(Permission.ITEM_CONTROL, organisation.slug, project.slug):
            return "no_item_control"
        if not capabilities(project).members and owner_of(project) != user.id:
            return "not_the_owner"
        if item is not None and not await readable(session, principal, item, project.org_id):
            return "cannot_read"
    return None


_CONDITIONS = {
    "not_a_person": "a machine account, or nobody, cannot hold a work item",
    "not_a_member": "they are not a member of the organisation",
    "no_item_control": "they do not hold `item:control` in this project",
    "not_the_owner": "a personal space's work items are held by its owner and nobody else",
    "cannot_read": "they cannot read this work item (a restricted knowledge base)",
}


async def require_may_hold(session: AsyncSession, project: Project, item: WorkItem, user_id: str) -> None:
    """422 `cannot_hold` naming the condition that failed. The holder's memberships are locked first, so
    that the answer cannot be overtaken by a membership change that commits meanwhile (module docstring)."""
    await lock_memberships(session, user_id, project.org_id)
    condition = await why_not_hold(session, project, item, user_id)
    if condition is not None:
        raise cannot_hold(condition, f"that person cannot hold this work item: {_CONDITIONS[condition]}")


async def lock_memberships(session: AsyncSession, user_id: str, org_id: str) -> None:
    """`FOR SHARE` on the user's memberships of the organisation (a no-op on SQLite): a concurrent
    `DELETE` or `UPDATE` of one of them waits for this transaction, and this one waits for theirs."""
    async with in_platform_scope(session):
        await session.execute(
            select(Membership.id)
            .where(Membership.user_id == user_id, Membership.org_id == org_id)
            .with_for_update(read=True)
        )


async def person(session: AsyncSession, who: str) -> User | None:
    """A user named by id or by e-mail, as the caller sees them (row-level security of `users`)."""
    return (
        await session.execute(
            select(User).where((User.id == who) | (func.lower(User.email) == who.strip().lower())).limit(1)
        )
    ).scalar_one_or_none()


def _is_admin(principal: Principal, org_slug: str, project: Project) -> bool:
    """A `project_owner` of the project or an `org_admin` (ADR 0247 §4), who manage its members."""
    return principal.can(Permission.MEMBER_MANAGE, org_slug, project.slug)


def _via(principal: Principal) -> str:
    return principal.credential or principal.kind


async def write_holder(  # noqa: PLR0913 - one change of holder, fact by fact
    session: AsyncSession,
    project: Project,
    item: WorkItem,
    *,
    to: str | None,
    state: str | None,
    source: str | None,
    gesture: str,
    reason: str | None,
    actor: Principal | None,
    by: str | None,
    via: str,
    agreement: str | None = None,
) -> bool:
    """Set the holder as a compare-and-set on the holder and the state the caller read; `False` (nothing
    written) when someone changed them first. The history row, the audit row and the event follow. A person
    who is offered the item may have agreed in advance to accept it: it is then accepted for them, by a change
    of its own (`agreement`, ADR 0404)."""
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
    now = utcnow()
    moved = await session.execute(
        update(WorkItem)
        .where(WorkItem.id == item.id, WorkItem.closed_at.is_(None), same_holder, same_state)
        .values(
            responsible_user_id=to,
            responsible_state=state,
            responsible_since=now if to is not None else None,
            responsible_source=source,
            responsible_agreement_id=agreement,
            responsible_by_token=state == "accepted" and via == API_TOKEN,
        )
        .execution_options(synchronize_session=False)
    )
    await session.refresh(item, list(_HOLDER_COLUMNS))
    if moved.rowcount != 1:  # type: ignore[attr-defined]
        return False
    session.add(
        WorkItemResponsibility(
            work_item_id=item.id,
            project_id=project.id,
            from_user_id=before["user_id"] if before is not None else None,
            to_user_id=to,
            state=state,
            gesture=gesture,
            source=source,
            reason=reason,
            by_user_id=by,
            via=via,
            agreement_id=agreement,
            at=now,
        )
    )
    await record(
        session,
        actor,
        RESPONSIBILITY_AUDIT_ACTIONS[gesture],
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        before=before,
        after=_holder(item),
        reason=reason,
        via=via,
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
        state=state,
        responsible_source=source,
    )
    if before is not None and gesture in _CANCELS:
        await cancel_previous_holders_runs(session, actor, item, before["user_id"], reason=_CANCELS[gesture])
    if state == "offered":
        from .standing_acceptances import accept_if_agreed  # it writes through this function: read on use

        # What a person has just let go of (a release, a refusal) is not accepted for them again.
        let_go_by = before["user_id"] if before is not None else None
        await accept_if_agreed(session, project, item, let_go_by=let_go_by)
    return True


def _by(principal: Principal) -> str | None:
    return principal.user_id if principal.kind == "user" else None


async def claim(session: AsyncSession, principal: Principal, project: Project, item: WorkItem) -> None:
    """Take charge of an item nobody holds, or that the project's rule offered and nobody accepted (ADR 0247
    §4, ADR 0403). From a person session with a fresh authentication
    the caller is `accepted`; from a token only `offered` (§2). An item someone holds is 409 `already_held`:
    taking it is that holder's hand-over or an assignment."""
    if item.closed_at is not None:
        raise closed(item)
    # Whoever the project's rule named takes charge like anyone else: from their own session they accept it.
    named_only = only_by_default(item) and holds_a_person_session(principal)
    if item.responsible_user_id == principal.user_id and not named_only:
        return  # repeated by its holder: the current state, nothing written (ADR 0008)
    if item.responsible_user_id is not None and not only_by_default(item):
        raise _already_held()
    await require_may_hold(session, project, item, principal.user_id)
    accepted = holds_a_person_session(principal)
    if accepted:
        require_fresh_authentication(principal, FRESH_MINUTES, gesture="taking charge of a work item")
    written = await write_holder(
        session,
        project,
        item,
        to=principal.user_id,
        state="accepted" if accepted else "offered",
        source="claim",
        gesture="claim",
        reason=None,
        actor=principal,
        by=_by(principal),
        via=_via(principal),
    )
    if not written:
        raise _already_held()


def _tech_lead_answers() -> ApiError:
    return conflict(
        "you are the project's tech lead: a work item nobody else holds is yours to answer for, "
        "so hand it over to someone",
        extra={"code": TECH_LEAD_ANSWERS},
    )


async def _let_go(
    session: AsyncSession, project: Project, item: WorkItem, *, lock: bool = True
) -> Birth | None:
    """Who the item goes to once its holder lets it go: the project's tech lead, offered (ADR 0403); nobody
    when none may hold it."""
    from .default_responsible import tech_lead  # it imports this module: read on use

    lead = await tech_lead(session, project, item, lock=lock)
    return Birth(lead, "offered", SOURCE) if lead is not None else None


def _held_until_it_ends() -> ApiError:
    return conflict(
        "a work item of a space is held by its owner until it ends: stop it instead",
        extra={"code": HELD_UNTIL_IT_ENDS},
    )


def _already_held() -> ApiError:
    return conflict(
        "this work item is held: taking it is its holder's hand-over or a project owner's assignment",
        extra={"code": "already_held"},
    )


async def offer(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    org_slug: str,
    item: WorkItem,
    *,
    to: str,
    reason: str,
) -> None:
    """A hand-over by the accepted holder, or an assignment by a `project_owner` or an `org_admin`, to any
    member who may hold the item: the person becomes the holder, `offered` (ADR 0247 §4). Anyone else
    is 403."""
    if item.closed_at is not None:
        raise closed(item)
    # A holder who no longer may hold the item counts as nobody (§3): they cannot hand it over.
    handing_over = (
        item.responsible_user_id == principal.user_id
        and item.responsible_state == "accepted"
        and await why_not_hold(session, project, item, principal.user_id) is None
    )
    if not handing_over and not _is_admin(principal, org_slug, project):
        raise forbidden("a work item is handed over by its holder, or assigned by a project owner")
    if not reason.strip():
        raise unprocessable("a hand-over or an assignment needs a reason")
    if not capabilities(project).hand_over:
        raise cannot_hold("personal_space", "nothing is handed over or assigned in a personal space")
    target = await person(session, to)
    if target is None:
        raise cannot_hold("not_a_member", f"`{to}` names nobody who may hold this work item")
    if item.responsible_user_id == target.id:
        return  # the holder it already is: the current state, nothing written
    await require_may_hold(session, project, item, target.id)
    gesture = "handover" if handing_over else "assign"
    written = await write_holder(
        session,
        project,
        item,
        to=target.id,
        state="offered",
        source=gesture,
        gesture=gesture,
        reason=reason.strip(),
        actor=principal,
        by=_by(principal),
        via=_via(principal),
    )
    if not written:
        raise conflict("the holder or the state of this work item changed meanwhile: read it again")


def _own_token_accepts(principal: Principal) -> bool:
    """The person's own API token, where the deployment lets one accept (ADR 0405); never a run's."""
    return (
        principal.kind == "user"
        and principal.credential == API_TOKEN
        and get_settings().tokens_may_accept_work_items
    )


async def accept(session: AsyncSession, principal: Principal, project: Project, item: WorkItem) -> None:
    """The person offered the item accepts it (ADR 0247 §2): from their own person session, with an
    authentication less than ten minutes old, or through their own API token where the deployment lets it,
    which lends their subscription only (ADR 0405). Nobody accepts for someone else, an administrator
    included."""
    by_token = _own_token_accepts(principal)
    if not by_token and not holds_a_person_session(principal):
        raise refusal("accepting a work item")
    if item.closed_at is not None:
        raise closed(item)
    if item.responsible_user_id is None:
        raise conflict("this work item is not offered to anyone", extra={"code": "not_offered"})
    if item.responsible_user_id != principal.user_id:
        raise forbidden("only the person a work item is offered to accepts it")
    if item.responsible_state == "accepted" and (by_token or by_hand(item)):
        return  # repeated by its holder: the current state, nothing written
    # Accepted through an agreement or a token: by hand, they now lend it their rights and their machine too
    # (ADR 0404, ADR 0405).
    await require_may_hold(session, project, item, principal.user_id)
    if not by_token:
        require_fresh_authentication(principal, FRESH_MINUTES, gesture="accepting a work item")
    written = await write_holder(
        session,
        project,
        item,
        to=principal.user_id,
        state="accepted",
        source=item.responsible_source,
        gesture="accept",
        reason=None,
        actor=principal,
        by=principal.user_id,
        via=_via(principal),
    )
    if not written:
        raise conflict("the holder or the state of this work item changed meanwhile: read it again")


async def refuse(
    session: AsyncSession, principal: Principal, project: Project, item: WorkItem, reason: str | None
) -> None:
    """The person offered the item refuses it: it is offered to the project's tech lead (ADR 0247 §4, ADR
    0403), who cannot refuse it themself (409 `tech_lead_answers`). In a space, its owner holds it until it
    ends (ADR 0348 §9): 409 `held_until_it_ends`."""
    if item.closed_at is not None:
        raise closed(item)
    if not capabilities(project).members and item.responsible_user_id is not None:
        raise _held_until_it_ends()
    if item.responsible_user_id != principal.user_id:
        if item.responsible_user_id is None:
            raise conflict("this work item is not offered to anyone", extra={"code": "not_offered"})
        raise forbidden("only the person a work item is offered to refuses it")
    if item.responsible_state != "offered":
        raise conflict("an accepted work item is released, not refused", extra={"code": "not_offered"})
    then = await _let_go(session, project, item)
    if then is not None and then.user_id == principal.user_id:
        raise _tech_lead_answers()
    written = await write_holder(
        session,
        project,
        item,
        to=then.user_id if then else None,
        state=then.state if then else None,
        source=then.source if then else None,
        gesture="refuse",
        reason=(reason or "").strip() or None,
        actor=principal,
        by=_by(principal),
        via=_via(principal),
    )
    if not written:
        raise conflict("the holder or the state of this work item changed meanwhile: read it again")


async def release(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    org_slug: str,
    item: WorkItem,
    reason: str | None,
) -> None:
    """The holder, offered or accepted, or a `project_owner` or an `org_admin` (who give a reason) lets go:
    the item is offered to the project's tech lead (ADR 0247 §4, ADR 0403). A tech lead who accepted it is
    then only offered it, and cannot release that (409 `tech_lead_answers`). In a space, its owner holds it
    until it ends (ADR 0348 §9): 409 `held_until_it_ends`, since nobody else could take it."""
    if item.closed_at is not None:
        raise closed(item)
    if not capabilities(project).members and item.responsible_user_id is not None:
        raise _held_until_it_ends()
    own = item.responsible_user_id == principal.user_id
    if not own and not _is_admin(principal, org_slug, project):
        raise forbidden("a work item is released by its holder, or by a project owner")
    if item.responsible_user_id is None:
        return  # held by nobody: the current state, nothing written
    said = (reason or "").strip() or None
    if not own and said is None:
        raise unprocessable("releasing someone else's work item needs a reason")
    then = await _let_go(session, project, item)
    if then is not None and then.user_id == item.responsible_user_id and item.responsible_state == "offered":
        if own:
            raise _tech_lead_answers()
        return  # offered to the tech lead already: the current state, nothing written
    written = await write_holder(
        session,
        project,
        item,
        to=then.user_id if then else None,
        state=then.state if then else None,
        source=then.source if then else None,
        gesture="release",
        reason=said,
        actor=principal,
        by=_by(principal),
        via=_via(principal),
    )
    if not written:
        raise conflict("the holder or the state of this work item changed meanwhile: read it again")


async def release_after_membership(
    session: AsyncSession,
    by: Principal | None,
    org_id: str,
    user_id: str,
    *,
    reason: str,
    project_id: str | None = None,
) -> list[str]:
    """What `user_id` held or was offered, where they no longer may hold it, is released (ADR 0247 §6) and
    offered to the project's tech lead as the memberships now are (ADR 0403): the caller has just removed or
    lowered a membership, in the same transaction. `project_id` limits it to one project (a project role
    changed); without it, every project of the organisation. A closed item keeps its
    holder (§4). The history says `via: system` and `reason`, the audit names `by`, who changed the
    membership. Returns the work items released.

    A work item whose holder changed under the release is read again: a hand-over to someone who still may
    hold it stands, and a release the holder made first needs nothing more."""
    await session.flush()  # the change is read back below, by the statements of `why_not_hold`
    query = (
        select(WorkItem, Project)
        .join(Project, Project.id == WorkItem.project_id)
        .where(
            Project.org_id == org_id,
            WorkItem.responsible_user_id == user_id,
            WorkItem.closed_at.is_(None),
        )
    )
    if project_id is not None:
        query = query.where(Project.id == project_id)
    released: list[str] = []
    async with in_platform_scope(session):
        for item, project in (await session.execute(query)).tuples().all():
            for _ in range(_RELEASE_ATTEMPTS):
                if item.responsible_user_id != user_id:
                    break
                if await why_not_hold(session, project, item, user_id) is None:
                    break
                # No lock on the tech lead's memberships: two people who leave at once would each wait for
                # the other. An offer to someone who just left goes on to the next one once it has waited.
                then = await _let_go(session, project, item, lock=False)
                if await write_holder(
                    session,
                    project,
                    item,
                    to=then.user_id if then else None,
                    state=then.state if then else None,
                    source=then.source if then else None,
                    gesture="release",
                    reason=reason,
                    actor=by,
                    by=None,
                    via=SYSTEM,
                ):
                    released.append(item.id)
                    break
    if released:
        log.info("work items released after a membership change", org=org_id, user=user_id, items=released)
    return released


# ───────────────────────────── at birth (ADR 0247 §7, S89-77) ─────────────────────────────


@dataclass(frozen=True, slots=True)
class Birth:
    """Who holds a work item as it is born, and through which door: `source` is `door`, `launch`, `event`
    or `trigger` (`RESPONSIBLE_SOURCES`)."""

    user_id: str
    state: str
    source: str


def owners_birth(project: Project, source: str, principal: Principal | None) -> Birth | None:
    """In a space, the holder of every work item born there (ADR 0348 §9, amending ADR 0247): its owner,
    whatever started it (their click, a schedule, a poll, an event, a token). Nobody else may hold it, so
    leaving it unheld only hid it from the owner's own work. `accepted` when the owner's own person session
    made it; `offered` to them otherwise, since `accepted` is only ever the holder's own gesture (ADR 0247 §2,
    `ck_work_item_responsibility_accepted_by_self`). `None` for a team's project, whose doors decide."""
    if capabilities(project).members:
        return None
    owner = owner_of(project)
    if owner is None:
        return None
    own = principal is not None and holds_a_person_session(principal) and principal.user_id == owner
    return Birth(owner, "accepted" if own else "offered", source)


def confirming(principal: Principal, source: str, project: Project) -> Birth | None:
    """The person who confirmed a launch or an event proposal carries the work item it started: `accepted`
    from their own person session, `offered` when a token still confirmed (`TRANIBOR_LEGACY_DECISION_ROUTES`).
    Nobody, for a principal that is not a person. In a space, its owner whatever the door (`owners_birth`)."""
    if not capabilities(project).members:
        return owners_birth(project, source, principal)
    if principal.kind != "user" or not principal.user_id:
        return None
    return Birth(principal.user_id, "accepted" if holds_a_person_session(principal) else "offered", source)


async def birth_holder(
    session: AsyncSession, principal: Principal, project: Project, asked: str | None
) -> Birth | None:
    """The holder the console, REST and the MCP door give a work item at birth (ADR 0247 §7).

    `asked` is `me` (the creator: `accepted` from their own person session, `offered` from a token), a
    member's e-mail (`offered` to them) or nothing (nobody named: the project's rule decides, ADR 0403). An
    address that names nobody who may hold the item is 422 `cannot_hold`, before anything is filed. In a
    space, whatever the door, its owner holds the item (`owners_birth`, ADR 0348 §9): a token, a schedule or
    a trigger no longer leaves it unheld, and nobody else is offered anything."""
    target: str | None = None
    if asked is not None:
        if asked.strip().lower() == "me":
            if principal.kind != "user" or not principal.user_id:
                raise cannot_hold(
                    "not_a_person", "only a person is responsible for a work item: `me` names none"
                )
            target = principal.user_id
        else:
            found = await person(session, asked)
            if found is None:
                raise cannot_hold("not_a_member", f"`{asked}` names nobody who may hold this work item")
            target = found.id
    person_session = holds_a_person_session(principal)
    if not capabilities(project).members:
        if target is not None and target != owner_of(project):
            raise cannot_hold("not_the_owner", f"{_CONDITIONS['not_the_owner']}")
        return owners_birth(project, "door", principal)
    if target is None:
        return None
    condition = await why_not_hold(session, project, None, target)
    if condition is not None:
        raise cannot_hold(condition, f"that person cannot hold this work item: {_CONDITIONS[condition]}")
    accepted = target == principal.user_id and person_session
    return Birth(target, "accepted" if accepted else "offered", "door")


async def trigger_holder(session: AsyncSession, project: Project, address: str | None) -> Birth | None:
    """A trigger's pointer: that member, `offered`; `None` when it names nobody who may hold the item, which
    the caller reports as `responsible_not_offered` (never guessed, ADR 0247 §7). In a space, its owner,
    whatever the pointer names (`owners_birth`, ADR 0348 §9)."""
    if not capabilities(project).members:
        return owners_birth(project, "trigger", None)
    if not address:
        return None
    found = await person(session, address)
    if found is None:
        return None
    if await why_not_hold(session, project, None, found.id) is not None:
        return None
    return Birth(found.id, "offered", "trigger")


async def offered_to_member(
    session: AsyncSession, project: Project, user_id: str
) -> tuple[Birth | None, str | None]:
    """A chat trigger's work item, offered to the member a verified event named (ADR 0273 section 15): their
    `Birth` (`offered`, source `trigger`), or the first condition that says they may not hold it (the codes of
    `why_not_hold`). Never `accepted`, and never an item nobody holds: the caller opens nothing otherwise."""
    await lock_memberships(session, user_id, project.org_id)
    condition = await why_not_hold(session, project, None, user_id)
    if condition is not None:
        return None, condition
    return Birth(user_id, "offered", "trigger"), None


async def record_birth(
    session: AsyncSession, principal: Principal | None, project: Project, item: WorkItem, birth: Birth
) -> None:
    """Writes the holder of the work item just created, with its `birth` history row, audit row and event. A
    principal with no credential is the platform starting it for a person (a schedule, a poll, an event in
    their space): the change is the system's, `via: system`."""
    by_platform = principal is None or not principal.credential
    written = await write_holder(
        session,
        project,
        item,
        to=birth.user_id,
        state=birth.state,
        source=birth.source,
        gesture="birth",
        reason=None,
        actor=principal,
        by=_by(principal) if principal is not None else None,
        via=SYSTEM if by_platform or principal is None else _via(principal),
    )
    if not written:  # pragma: no cover - the item was created a moment ago in this transaction
        raise conflict("the work item changed while it was born")
