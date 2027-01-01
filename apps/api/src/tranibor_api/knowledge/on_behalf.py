# SPDX-License-Identifier: Apache-2.0
"""On whose behalf a run reads a restricted knowledge base (ADR 0097, S42-11e).

A run acts for the person who started its work item (`initiated_by`, ADR 0077 §2). A fan-out child
(`work_item:<key>`) acts for its parent's initiator, followed a few levels within the project, through the
parent its own documents record (`documents.parent`, written when the child is opened) and never through the
key alone, which an item an action of another project filed also carries: that one acts for nobody. A run a
person's standing subscription or own rule started (`subscriber:<email>`, ADR 0273 §12, S89-59) acts for that
person only while the standing delegation its work item names (`documents.task.delegation_id`, ADR 0137) is
that person's, for that task, and `assistant_delegations.check` accepts it at this read; otherwise it acts
for nobody. Every other kind names no person, and a run with no person behind it is never served a restricted
base.

Once a person has accepted the work item (ADR 0247 §2) and may still hold it (§3), the run acts for them, not
for the initiator (ADR 0248 §1, S89-81): the subject is `responsible:<user_id>`; an offer names nobody, and a
standing task's own subject (`delegation:<id>`) is never replaced by an acceptance. A run started under a
subject keeps it as a snapshot (`runs.on_behalf_of`) and, at every read, is refused when the work item's
subject is no longer that one (ADR 0248 §2): a hand-over ends the previous holder's reads at once.

The person's roles are rebuilt from the database, in the run's organisation only, without touching
the session's row-level-security scope (`deps._principal_from_user` widens it; this does not).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core.domain import PARENT

from ..db.models import (
    Delegation,
    KnowledgeGrant,
    Membership,
    Organization,
    Project,
    Run,
    User,
    WorkItem,
)
from ..rbac import Principal
from ..services import confidential
from ..services.org_groups import groups_of
from ..services.spaces import held_by, owner_of
from .access import served_to_project, visible_to
from .principals import Reader

#: The initiator kinds whose subject is a person's e-mail.
PERSON_KINDS = frozenset({"person", "mcp", "trial"})
#: The initiator kind of a person's standing subscription or own rule: it names the person only under a
#: valid standing delegation of the run's task (ADR 0273 §12).
SUBSCRIBER = "subscriber"
#: How many fan-out parents are followed before giving up.
MAX_PARENTS = 5


@dataclass(frozen=True, slots=True)
class ActsFor:
    """Who a run acts for: `email`, or nobody. When nobody because a standing run's delegation does not back
    it, `subscriber` names that run's person and `why` says what is missing. `ref` is the subject that names
    the person with what made them so (ADR 0248 §1): `responsible:<user_id>`, `initiator:<user_id>` or
    `delegation:<id>`; None when nobody, or when the address has no account."""

    email: str | None = None
    subscriber: str | None = None
    why: str | None = None
    ref: str | None = None


def _task_of(documents: Any) -> dict[str, Any]:
    task = documents.get("task") if isinstance(documents, dict) else None
    return task if isinstance(task, dict) else {}


def _parent_of(documents: Any) -> str | None:
    """The id of the work item a fan-out child records as its parent, or None: only `spawn_children` writes
    it, so an item another door opened has none."""
    parent = documents.get(PARENT) if isinstance(documents, dict) else None
    found = parent.get("work_item_id") if isinstance(parent, dict) else None
    return found if isinstance(found, str) and found else None


async def _unbacked(session: AsyncSession, org_id: str, subscriber: str, documents: Any) -> str | None:
    """Why the standing delegation the work item names does not back `subscriber`'s run now, or None. The
    delegation must be in the run's organisation, of the task the work item runs, of that same person, and
    hold at this read (`assistant_delegations.check`: revoked, expired, out of the audience, changed
    needs)."""
    # Here, not at import: `assistant_delegations` reaches `assistant_knowledge_bindings`, which imports this
    # module's `principal_in_org`.
    from ..services import assistant_delegations

    task = _task_of(documents)
    delegation_id = task.get("delegation_id")
    if not isinstance(delegation_id, str) or not delegation_id:
        return "its work item names none"
    delegation = await session.get(Delegation, delegation_id)
    if (
        delegation is None
        or delegation.org_id != org_id
        or delegation.task != task.get("task")
        or delegation.installation_id != task.get("installation_id")
    ):
        return "the delegation its work item names is not this task's"
    owner = await session.get(User, delegation.user_id)
    if owner is None or owner.email.lower() != subscriber.lower():
        return "the delegation its work item names is not this person's"
    return await assistant_delegations.check(session, delegation)


async def _initiator_ref(session: AsyncSession, email: str) -> str | None:
    """`initiator:<user_id>` for an initiator with an account, else None."""
    if not email:
        return None
    user_id = (
        await session.execute(select(User.id).where(func.lower(User.email) == email.lower()))
    ).scalar_one_or_none()
    return f"initiator:{user_id}" if user_id else None


async def acts_for(
    session: AsyncSession,
    org_id: str,
    project_id: str,
    initiated_by: str | None,
    documents: Any = None,
) -> ActsFor:
    """The person a run acts for by its initiator, following fan-out parents (each with its own `documents`).
    The responsible person is not read here: see `acts_for_item`."""
    for _ in range(MAX_PARENTS + 1):
        kind, _, subject = (initiated_by or "").partition(":")
        if kind in PERSON_KINDS:
            return ActsFor(email=subject or None, ref=await _initiator_ref(session, subject))
        if kind == SUBSCRIBER and subject:
            why = await _unbacked(session, org_id, subject, documents)
            if why is not None:
                return ActsFor(subscriber=subject, why=why)
            return ActsFor(email=subject, ref=f"delegation:{_task_of(documents)['delegation_id']}")
        if kind != "work_item" or not subject:
            return ActsFor()
        parent_id = _parent_of(documents)
        if parent_id is None:
            return ActsFor()
        parent = (
            await session.execute(
                select(WorkItem.initiated_by, WorkItem.documents).where(
                    WorkItem.id == parent_id,
                    WorkItem.project_id == project_id,
                    WorkItem.tracker_key == subject,
                )
            )
        ).one_or_none()
        if parent is None:
            return ActsFor()
        initiated_by, documents = parent
    return ActsFor()


async def accepted_holder(session: AsyncSession, project: Project, item: WorkItem) -> User | None:
    """The person who accepted the work item themself and may still hold it (ADR 0247 §2, §3), else None: an
    offer is not consent, an acceptance through an agreement made in advance lends neither their rights nor
    their machine (ADR 0404 §4, `standing_acceptances.who_carries`), and a holder who lost `item:control`,
    membership or the right to read the item counts as nobody until the item is released or reassigned."""
    from ..services.responsibility import why_not_hold  # reads the memberships; imports this package

    if item.responsible_user_id is None or item.responsible_state != "accepted":
        return None
    if item.responsible_agreement_id is not None:
        return None
    if await why_not_hold(session, project, item, item.responsible_user_id) is not None:
        return None
    return await session.get(User, item.responsible_user_id)


#: "Not read yet": a caller that read the holder once passes it (possibly None) to every question it asks.
UNREAD: Any = object()


async def work_owner_of(
    session: AsyncSession, project: Project, item: WorkItem, holder: User | None = UNREAD
) -> str | None:
    """Whose run this is (ADR 0248 §1): the owner of a personal space; in any other project the item's
    accepted responsible person; otherwise nobody. `holder` is `accepted_holder` when already read, so that
    a run's owner and its subject are one snapshot."""
    owner = owner_of(project)
    if owner is not None:
        return owner
    if holder is UNREAD:
        holder = await accepted_holder(session, project, item)
    return str(holder.id) if holder is not None else None


async def acts_for_item(
    session: AsyncSession, org_id: str, item: WorkItem, holder: User | None = UNREAD
) -> ActsFor:
    """The person a run of `item` acts for now (ADR 0248 §1): a standing task's own subject
    (`delegation:<id>`, or nobody) whatever its holder; else the accepted responsible person, who must still
    be able to hold it, so a fan-out child's holder is its own, never its parent's; else the person its
    initiator names. `holder` is `accepted_holder` when the caller already read it."""
    kind, _, _ = (item.initiated_by or "").partition(":")
    if kind != SUBSCRIBER:
        if holder is UNREAD:
            project = await session.get(Project, item.project_id)
            holder = await accepted_holder(session, project, item) if project is not None else None
        if holder is not None:
            return ActsFor(email=holder.email, ref=f"responsible:{holder.id}")
    return await acts_for(session, org_id, item.project_id, item.initiated_by, item.documents)


async def _named(session: AsyncSession, ref: str | None) -> str:
    """How a subject is said in a refusal: the person's address, else the subject itself."""
    kind, _, key = (ref or "").partition(":")
    user_id: str | None = key
    if kind == "delegation":
        found = await session.execute(select(Delegation.user_id).where(Delegation.id == key))
        user_id = found.scalar()
    email = (
        (await session.execute(select(User.email).where(User.id == user_id))).scalar() if user_id else None
    )
    return str(email or ref or "nobody")


async def principal_in_org(session: AsyncSession, org_id: str, email: str) -> Principal | None:
    """The person's roles and groups in one organisation, or None when they have no account."""
    user = (
        await session.execute(select(User).where(func.lower(User.email) == email.lower()))
    ).scalar_one_or_none()
    return await _principal_of(session, org_id, user) if user is not None else None


async def principal_of_member(session: AsyncSession, org_id: str, user_id: str) -> Principal | None:
    """`principal_in_org` for a caller that already holds the person's id: the same roles and groups, found
    by the primary key instead of by `lower(email)`, which no index serves (#4018). None when there is no
    such account."""
    user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    return await _principal_of(session, org_id, user) if user is not None else None


async def _principal_of(session: AsyncSession, org_id: str, user: User) -> Principal:
    rows = (
        await session.execute(
            select(Membership.role, Organization.slug, Project.slug)
            .join(Organization, Membership.org_id == Organization.id)
            .outerjoin(Project, Membership.project_id == Project.id)
            .where(Membership.user_id == user.id, Membership.org_id == org_id)
        )
    ).all()
    org_roles: dict[str, Role] = {}
    project_roles: dict[str, Role] = {}
    member_of: dict[str, str] = {}
    for role, org_slug, project_slug in rows:
        member_of[org_id] = org_slug
        if project_slug:
            project_roles[f"{org_slug}/{project_slug}"] = Role(role)
        else:
            org_roles[org_slug] = Role(role)
    return Principal(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        kind="user",
        org_roles=org_roles,
        project_roles=project_roles,
        spaces=await held_by(session, user, member_of),
        confidential=await confidential.marked(session, member_of),
        groups=await groups_of(session, user),
    )


async def _grants(session: AsyncSession, base_id: str) -> list[KnowledgeGrant]:
    return list(
        (
            await session.execute(select(KnowledgeGrant).where(KnowledgeGrant.knowledge_base_id == base_id))
        ).scalars()
    )


class OnBehalf:
    """Answers "is this base served to this run" for one run, resolving its person once.

    Built from a work item (`for_item`, a stage start: its subject now) or from a run (`for_run`, a read: the
    subject the run started with, compared with the item's now). Built from an initiator alone, it acts for
    that initiator's person as before (ADR 0097)."""

    def __init__(
        self,
        session: AsyncSession,
        org_id: str,
        project_id: str,
        initiated_by: str | None,
        *,
        documents: Any = None,
        item: WorkItem | None = None,
        started_as: str | None = None,
        snapshot: bool = False,
    ):
        self._session, self._org_id, self._project_id = session, org_id, project_id
        self._initiated_by = initiated_by
        #: The work item's documents: a standing run's delegation is named there (`documents.task`).
        self._documents = documents
        #: The work item: with it, its accepted responsible person is the subject (ADR 0248 §1).
        self._item = item
        #: The subject the run started with (`runs.on_behalf_of`), when `snapshot`: a run placed since S89-18.
        self._started_as, self._snapshot = started_as, snapshot
        self._resolved = False
        self.email: str | None = None
        #: The subject that names the person this acts for (`responsible:<id>`, `initiator:<id>`,
        #: `delegation:<id>`), None for nobody; known once a restricted base was asked for.
        self.subject: str | None = None
        self._acts = ActsFor()
        #: Who the run started for and who its item acts for now, when they differ (ADR 0248 §2).
        self._moved: tuple[str, str] | None = None
        self._principal: Principal | None = None
        self._org_slug = ""
        #: The restricted bases this run was served: they mark its work item (ADR 0114).
        self.restricted_served: set[str] = set()

    @classmethod
    def for_item(cls, session: AsyncSession, org_id: str, item: WorkItem) -> OnBehalf:
        """For a stage start of `item`: the person its accepted holder, else its initiator, and the standing
        delegation its task names, are now."""
        return cls(session, org_id, item.project_id, item.initiated_by, documents=item.documents, item=item)

    @classmethod
    def for_run(cls, session: AsyncSession, org_id: str, run: Run, item: WorkItem) -> OnBehalf:
        """For a read of `run`: acts for the subject the run started with, and only while the item's subject
        now is still that one (ADR 0248 §2). A run placed before S89-18 has no snapshot and acts for the
        item's subject now, as it did."""
        return cls(
            session,
            org_id,
            item.project_id,
            item.initiated_by,
            documents=item.documents,
            item=item,
            started_as=run.on_behalf_of,
            snapshot=run.executed_at is not None,
        )

    async def _resolve(self) -> None:
        if self._resolved:
            return
        self._resolved = True
        if self._item is not None:
            self._acts = await acts_for_item(self._session, self._org_id, self._item)
        else:
            self._acts = await acts_for(
                self._session, self._org_id, self._project_id, self._initiated_by, self._documents
            )
        # A standing run without its delegation keeps its own refusal, which says what is missing.
        if self._snapshot and self._acts.subscriber is None and self._acts.ref != self._started_as:
            self._moved = (
                await _named(self._session, self._started_as),
                self._acts.email or "nobody",
            )
            self._acts = ActsFor()
        self.email = self._acts.email
        self.subject = self._acts.ref
        if self.email:
            self._principal = await principal_in_org(self._session, self._org_id, self.email)
        organisation = await self._session.get(Organization, self._org_id)
        self._org_slug = organisation.slug if organisation is not None else ""

    async def refusal(self, base: Any, project_slug: str) -> str | None:
        """None when the run is served the base, otherwise the sentence that says why not."""
        if not served_to_project(base, project_slug):
            return (
                f"the knowledge base `{base.slug}` is not served to the project `{project_slug}` "
                f"(scope `{base.scope}`, status `{base.status}`)"
            )
        external = getattr(base, "index_backend", "builtin") == "external"
        if not getattr(base, "restricted", False) and not external:
            return None
        # An external base's index decides per document what a person sees (ADR 0291): the person is always
        # resolved for it, restricted or not, and a run with nobody behind it is served only what carries no
        # restriction. A built-in base is unchanged.
        await self._resolve()
        if not getattr(base, "restricted", False):
            return None
        if self._moved is not None:
            before, now = self._moved
            return (
                f"the knowledge base `{base.slug}` is restricted and the run started for `{before}`, but "
                f"its work item now acts for `{now}` (handed over, released or accepted by someone else "
                "since): the run reads nothing restricted; rerun the stage"
            )
        if self.email is None and self._acts.subscriber is not None:
            return (
                f"the knowledge base `{base.slug}` is restricted and the run acts for nobody: it was "
                f"started by a standing task or rule of `{self._acts.subscriber}` without a valid standing "
                f"delegation ({self._acts.why}); agree to the task's delegation (POST /me/delegations) or "
                "run it on demand"
            )
        if self.email is None:
            return (
                f"the knowledge base `{base.slug}` is restricted and the run acts for nobody "
                f"(started by `{self._initiated_by or 'unknown'}`); start the work item as a person "
                "who reads the base"
            )
        grants: Iterable[Any] = await _grants(self._session, base.id)
        if self._principal is None or not visible_to(self._principal, self._org_slug, base, grants):
            return f"the knowledge base `{base.slug}` is restricted and `{self.email}` may not read it"
        self.restricted_served.add(base.slug)
        return None

    async def reader(self) -> Reader:
        """Whom a read of an external base is for: the person this run acts for, or nobody (fail closed)."""
        await self._resolve()
        user = await self._session.get(User, self._principal.user_id) if self._principal is not None else None
        return Reader(org_id=self._org_id, user=user)
