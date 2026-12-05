# SPDX-License-Identifier: Apache-2.0
"""On whose behalf a run reads a restricted knowledge base (ADR 0097, S42-11e).

A run acts for the person who started its work item (`initiated_by`, ADR 0077 §2). A fan-out child
(`work_item:<key>`) acts for its parent's initiator, followed a few levels within the project. A run a
person's standing subscription or own rule started (`subscriber:<email>`, ADR 0267 §12, S89-59) acts for that
person only while the standing delegation its work item names (`documents.task.delegation_id`, ADR 0137) is
that person's, for that task, and `assistant_delegations.check` accepts it at this read; otherwise it acts
for nobody. Every other kind names no person, and a run with no person behind it is never served a restricted
base.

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

from ..db.models import (
    Delegation,
    KnowledgeGrant,
    Membership,
    Organization,
    Project,
    User,
    WorkItem,
)
from ..rbac import Principal
from ..services.org_groups import groups_of
from .access import served_to_project, visible_to

#: The initiator kinds whose subject is a person's e-mail.
PERSON_KINDS = frozenset({"person", "mcp", "trial"})
#: The initiator kind of a person's standing subscription or own rule: it names the person only under a
#: valid standing delegation of the run's task (ADR 0267 §12).
SUBSCRIBER = "subscriber"
#: How many fan-out parents are followed before giving up.
MAX_PARENTS = 5


@dataclass(frozen=True, slots=True)
class ActsFor:
    """Who a run acts for: `email`, or nobody. When nobody because a standing run's delegation does not back
    it, `subscriber` names that run's person and `why` says what is missing."""

    email: str | None = None
    subscriber: str | None = None
    why: str | None = None


def _task_of(documents: Any) -> dict[str, Any]:
    task = documents.get("task") if isinstance(documents, dict) else None
    return task if isinstance(task, dict) else {}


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


async def acts_for(
    session: AsyncSession,
    org_id: str,
    project_id: str,
    initiated_by: str | None,
    documents: Any = None,
) -> ActsFor:
    """The person a run acts for, following fan-out parents (each with its own `documents`)."""
    for _ in range(MAX_PARENTS + 1):
        kind, _, subject = (initiated_by or "").partition(":")
        if kind in PERSON_KINDS:
            return ActsFor(email=subject or None)
        if kind == SUBSCRIBER and subject:
            why = await _unbacked(session, org_id, subject, documents)
            return ActsFor(email=subject) if why is None else ActsFor(subscriber=subject, why=why)
        if kind != "work_item" or not subject:
            return ActsFor()
        parent = (
            await session.execute(
                select(WorkItem.initiated_by, WorkItem.documents).where(
                    WorkItem.project_id == project_id, WorkItem.tracker_key == subject
                )
            )
        ).one_or_none()
        if parent is None:
            return ActsFor()
        initiated_by, documents = parent
    return ActsFor()


async def person_of(
    session: AsyncSession,
    project_id: str,
    initiated_by: str | None,
    *,
    org_id: str,
    documents: Any = None,
) -> str | None:
    """The e-mail of the person a run acts for, or None when nobody stands behind it. A `subscriber` run
    is judged against the delegation its work item's `documents` name, in the run's organisation `org_id`."""
    return (await acts_for(session, org_id, project_id, initiated_by, documents)).email


async def principal_in_org(session: AsyncSession, org_id: str, email: str) -> Principal | None:
    """The person's roles and groups in one organisation, or None when they have no account."""
    user = (
        await session.execute(select(User).where(func.lower(User.email) == email.lower()))
    ).scalar_one_or_none()
    if user is None:
        return None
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
    for role, org_slug, project_slug in rows:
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
        groups=await groups_of(session, user),
    )


async def _grants(session: AsyncSession, base_id: str) -> list[KnowledgeGrant]:
    return list(
        (
            await session.execute(select(KnowledgeGrant).where(KnowledgeGrant.knowledge_base_id == base_id))
        ).scalars()
    )


class OnBehalf:
    """Answers "is this base served to this run" for one run, resolving its person once."""

    def __init__(
        self,
        session: AsyncSession,
        org_id: str,
        project_id: str,
        initiated_by: str | None,
        *,
        documents: Any = None,
    ):
        self._session, self._org_id, self._project_id = session, org_id, project_id
        self._initiated_by = initiated_by
        #: The work item's documents: a standing run's delegation is named there (`documents.task`).
        self._documents = documents
        self._resolved = False
        self.email: str | None = None
        self._acts = ActsFor()
        self._principal: Principal | None = None
        self._org_slug = ""
        #: The restricted bases this run was served: they mark its work item (ADR 0114).
        self.restricted_served: set[str] = set()

    @classmethod
    def for_item(cls, session: AsyncSession, org_id: str, item: WorkItem) -> OnBehalf:
        """For a run of `item`: its initiator, and the standing delegation its task names."""
        return cls(session, org_id, item.project_id, item.initiated_by, documents=item.documents)

    async def _resolve(self) -> None:
        if self._resolved:
            return
        self._resolved = True
        self._acts = await acts_for(
            self._session, self._org_id, self._project_id, self._initiated_by, self._documents
        )
        self.email = self._acts.email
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
        if not getattr(base, "restricted", False):
            return None
        await self._resolve()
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
