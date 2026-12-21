# SPDX-License-Identifier: Apache-2.0
"""A workflow publishes an output to an audience when a step is accepted (S95-12, ADR 0295 §14).

It shares by itself what a person would otherwise share by hand, so it does it in a person's name and by their
gestures (`shared_outputs.share_output`, `publish_version`): every refusal is a by-hand share's, asked again
at each step, and nothing is copied that the person could not have shared a moment earlier.

**Who acts.** The copy has an owner, who is a person of the organisation and reads the ticket now. In order:

1. whoever the workflow already publishes this output through, so that its readers keep one address;
2. the ticket's responsible person, once they ACCEPTED it (ADR 0247: an offer is not consent);
3. the person who started the ticket (`knowledge.on_behalf.acts_for`: an address that names a person, or a
   fan-out's parent that does; neither a standing subscription, nor a schedule, a tracker, a machine);
4. nobody: nothing is published, and the ticket says why.

One who no longer qualifies is passed over, and the next one gets a copy of their own.

**What.** The version that was ACCEPTED, and no other: `Step.version`. For an agent's or a job's step, the one
its run produced, which the orchestrator reads when it records the run; for a person's, the one the ticket
held when they approved, which the API reads with their decision (`approved_versions`). Both are kept in the
workflow's history, so a retry publishes the same one whatever was written since. Gone, or restricted, nothing
is published. Readers who already have a newer accepted version keep it; readers whose owner chose another
version by hand keep that one, and the workflow gives it to nobody else.

**What it never does.** Confirm a restricted content: a marked ticket is shared by a person, who reads what
they confirm. Undo the owner: a subject they stopped sharing with, or a copy they erased, stays so until they
share again (`output_publications`). Publish a version nobody accepted. Publish an older version than the one
it last published, or than the one its readers have. Fail the step: a refusal is an event of the ticket, which
its timeline shows.

**Once.** Nothing here counts calls: a version already copied, published and granted is left as it is, with
no second audit row and no event; a refusal is told once per `key`, the step's. An output is one transaction.

`refusals` is the other half, asked when a workflow is saved: the audiences its AUTHOR could not reach.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStore
from tranibor_contracts import EventType, Publication, Workflow
from tranibor_core.dsl.publications import Audience, audiences_of
from tranibor_core.dsl.yamlsource import json_pointer, load_yaml, locate
from tranibor_core.errors import Issue

from ..db.models import ArtifactRecord, Event, Organization, OutputPublication, Project, User, WorkItem
from ..db.session import in_platform_scope, limit_to_organisations
from ..errors import ApiError
from ..knowledge.on_behalf import accepted_holder, acts_for
from ..rbac import Principal
from . import (
    artifact_grants,
    artifact_policy,
    output_publications,
    person_artifacts,
    shared_outputs,
    work_item_access,
)
from .artifacts import revision
from .events import persist_event
from .finding_types import workflow_of
from .output_publications import ByWorkflow
from .spaces import capabilities

#: Why an output was not published, when no by-hand share would say it: what the event carries, and what
#: `tickets` writes as a sentence. The other codes are those of `artifact_grants` and `shared_outputs`.
NOBODY: Final = "nobody"
WITHDRAWN: Final = "withdrawn"
NO_OUTPUT: Final = "no_output"
VERSION_GONE: Final = "version_gone"
CHOSEN_BY_HAND: Final = "chosen_by_hand"
FAILED: Final = "failed"
#: Why a person is the one who acts.
OWNER: Final = "owner"
RESPONSIBLE: Final = "responsible"
INITIATOR: Final = "initiator"
_INITIATOR_REF: Final = "initiator:"


@dataclass(frozen=True, slots=True)
class Step:
    """The accepted step: the workflow, by the definition the ticket runs, and the transition taken. `key`
    names this one acceptance: the same at every attempt of the activity that calls. `version` is the ticket's
    version of the output that was accepted; `None` when there was none."""

    work_item_id: str
    workflow: str
    workflow_version: int | None
    transition: str
    key: str
    run_id: str | None = None
    version: int | None = None


@dataclass(frozen=True, slots=True)
class Acting:
    """The person a workflow acts for, and why them."""

    user: User
    basis: str


async def versions_now(session: AsyncSession, work_item_id: str, names: Iterable[str]) -> dict[str, int]:
    """The latest version of each of these outputs on the ticket, by name; none for an output it has not."""
    rows = await session.execute(
        select(ArtifactRecord.name, func.max(ArtifactRecord.version))
        .where(ArtifactRecord.work_item_id == work_item_id, ArtifactRecord.name.in_(list(names)))
        .group_by(ArtifactRecord.name)
    )
    return {name: int(version) for name, version in rows.tuples()}


async def approved_versions(
    session: AsyncSession, item: WorkItem, transition_id: str | None
) -> dict[str, int]:
    """What a person approves on this transition of the ticket's workflow, read as their decision is recorded:
    the version of each output the transition publishes. Empty where it publishes nothing."""
    workflow = await workflow_of(session, item) if transition_id else None
    for transition in workflow.transitions if workflow is not None else ():
        if transition.key == transition_id and transition.publish:
            return await versions_now(session, item.id, transition.publish)
    return {}


async def _may_act(session: AsyncSession, user: User | None, org: str, item: WorkItem) -> bool:
    """Whether `user` is a person, with a role in the organisation itself, who reads the ticket now: what a
    by-hand share asks of whoever makes it."""
    from ..deps import principal_for_user  # `deps` imports the services

    if user is None:
        return False
    principal = await principal_for_user(session, user, narrow=False)
    return (
        principal.kind == "user"
        and org in principal.org_roles
        and await work_item_access.reads_now(session, principal, item.id) is not None
    )


async def who_acts(
    session: AsyncSession, organisation: Organization, project: Project, item: WorkItem, name: str
) -> Acting | None:
    """The person a workflow publishes the output `name` for, by the rule above; `None` for nobody. At the
    platform scope."""
    org = organisation.slug
    through = await output_publications.published_through(session, item.id, name)
    if through is not None:
        owner = await session.get(User, through.owner_user_id)
        if owner is not None and await _may_act(session, owner, org, item):
            return Acting(owner, OWNER)
    holder = await accepted_holder(session, project, item)
    if holder is not None and await _may_act(session, holder, org, item):
        return Acting(holder, RESPONSIBLE)
    started = await acts_for(session, organisation.id, project.id, item.initiated_by, item.documents)
    if started.ref is not None and started.ref.startswith(_INITIATOR_REF):
        starter = await session.get(User, started.ref.removeprefix(_INITIATOR_REF))
        if starter is not None and await _may_act(session, starter, org, item):
            return Acting(starter, INITIATOR)
    return None


def _subject(audience: Audience, organisation: Organization, project: Project) -> tuple[str, str]:
    """The grant's subject an audience is, as a grant stores it: what the owner took back is compared to it. A
    group another organisation's prefix names stays as it is written, and is refused as any share of it."""
    if audience.kind == "org":
        return "org", organisation.id
    if audience.kind == "project":
        return "project", project.slug
    named = audience.group or ""
    return "group", artifact_grants.group_named(organisation.slug, named) or named


def _code(refusal: ApiError) -> str:
    """Why a by-hand share would be refused. An error that is not a decision (the object store does not
    answer) is raised: the same step is tried again."""
    if refusal.status_code >= 500:
        raise refusal
    return str((refusal.extra or {}).get("code") or FAILED)


async def publish_output(
    session: AsyncSession, store: ObjectStore, step: Step, name: str, publication: Publication
) -> dict[str, Any]:
    """Publishes the accepted version of the output `name` of the step's ticket to the audiences declared;
    what was done, and what was refused and why. The session is the platform's, the caller commits, and what
    is refused is an event of the ticket, never an error."""
    item = (
        await session.execute(
            select(WorkItem)
            .where(WorkItem.id == step.work_item_id)
            .with_for_update(key_share=True)  # two attempts at once: one after the other
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    project = await session.get(Project, item.project_id) if item is not None else None
    organisation = await session.get(Organization, project.org_id) if project is not None else None
    if item is None or project is None or organisation is None:
        return {"published": [], "refused": {}}
    audiences = audiences_of(publication, project.slug)
    told = _Told(session, project, item, step, name)
    if step.version is None:
        return await told.refused({NO_OUTPUT: audiences})
    try:
        accepted = await revision(session, item.id, f"{name}@{step.version}")
        person_artifacts.refuse_what_is_not_shared(accepted)
    except ApiError:  # never the latest in its place: nobody accepted that one
        return await told.refused({VERSION_GONE: audiences})
    except person_artifacts.ArtifactRefusedError as refusal:
        return await told.refused({refusal.code: audiences})
    acting = await who_acts(session, organisation, project, item, name)
    if acting is None:
        return await told.refused({NOBODY: audiences})
    return await _publish(session, store, told, organisation, acting, accepted, audiences)


async def _to_give(
    told: _Told, mine: shared_outputs.Mine | None, accepted: int, before: OutputPublication | None
) -> tuple[int, str | None] | None:
    """The version this step's audiences read, and the owner's copy whose readers move to it, if one does. An
    accepted version, or `None` for nothing: never an older one than they have or than the workflow last
    published, never one the owner went back from, and never one that no step published."""
    if mine is None:
        return accepted, None
    has, last = mine.published_version or 0, (before.version if before is not None else None) or 0
    if accepted > max(has, last):
        return accepted, mine.artifact_id
    given = has in (accepted, last) or has in await told.versions()
    return (has, None) if given else None


async def _publish(
    session: AsyncSession,
    store: ObjectStore,
    told: _Told,
    organisation: Organization,
    acting: Acting,
    accepted: ArtifactRecord,
    audiences: list[Audience],
) -> dict[str, Any]:
    from ..deps import principal_for_user

    item, step, name = told.item, told.step, told.name
    by = ByWorkflow(step.workflow, step.workflow_version, step.transition, acting.basis, step.run_id)
    principal = await principal_for_user(session, acting.user)
    # From here the database shows what it shows this person, in this organisation.
    await limit_to_organisations(session, [organisation.slug])
    for head in await person_artifacts.copies_of(session, principal, item.id):
        if head.name == name:
            await person_artifacts.lock_head(session, head)  # a withdrawal that commits meanwhile is seen
    before = await output_publications.record_of(session, item.id, name, acting.user.id)
    candidate = await artifact_grants.candidate_of(session, accepted, item)
    refused: dict[str, list[Audience]] = {}
    wanted: list[Audience] = []
    for subject, audience in {_subject(each, organisation, told.project): each for each in audiences}.items():
        if output_publications.is_withdrawn(before, subject):
            refused.setdefault(WITHDRAWN, []).append(audience)
            continue
        try:
            await artifact_grants.refuse_before_copying(
                session, organisation.id, principal, candidate, subject=subject
            )
        except ApiError as refusal:
            refused.setdefault(_code(refusal), []).append(audience)
        else:
            wanted.append(audience)
    served = False
    changed: list[Audience] = []
    at = accepted.version
    if wanted:
        mine = (await shared_outputs.shares_of(session, principal, item.id)).get(name)
        given = await _to_give(told, mine, at, before)
        if given is None:
            async with in_platform_scope(session):
                return await told.refused(refused | {CHOSEN_BY_HAND: wanted})
        at, moves = given
        if moves is not None:
            await shared_outputs.publish_version(session, store, principal, moves, at, by=by)
        for audience in wanted:
            share = shared_outputs.Share(*_subject(audience, organisation, told.project), version=at)
            try:
                _, made = await shared_outputs.share_output(
                    session, store, principal, item.id, name, share, by=by
                )
            except ApiError as refusal:  # more subjects, or more copies, than one person's artifacts take
                refused.setdefault(_code(refusal), []).append(audience)
                continue
            served = True
            if made or moves is not None:
                changed.append(audience)
    async with in_platform_scope(session):
        if served:
            await output_publications.publishes_through(
                session,
                org_id=organisation.id,
                work_item_id=item.id,
                name=name,
                owner_user_id=acting.user.id,
                workflow=step.workflow,
                version=accepted.version,
            )
        if changed:
            await told.published(acting, at, changed)
        outcome = await told.refused(refused)
    return outcome | {"published": [_named(each) for each in changed]}


def _named(audience: Audience) -> dict[str, str]:
    """An audience as an event carries it: its kind, and the group's name."""
    return {"type": audience.kind} | ({"group": audience.group} if audience.group else {})


@dataclass(frozen=True, slots=True)
class _Told:
    """What the ticket is told of one output: an event per change, an event per step that was refused."""

    session: AsyncSession
    project: Project
    item: WorkItem
    step: Step
    name: str

    async def _event(self, type_: EventType, **said: Any) -> None:
        await persist_event(
            self.session,
            type_,
            project_id=self.project.id,
            work_item_id=self.item.id,
            project_slug=self.project.slug,
            subject=self.item.tracker_key,
            name=self.name,
            workflow=self.step.workflow,
            workflow_version=self.step.workflow_version,
            transition=self.step.transition,
            run=self.step.run_id,
            key=self.step.key,
            **said,
        )

    async def _said(self) -> list[dict[str, Any]]:
        """What this step already told the ticket of this output: an attempt before this one did."""
        events = await self.session.execute(
            select(Event.payload).where(
                Event.work_item_id == self.item.id,
                Event.type.in_(
                    [EventType.WORKITEM_OUTPUT_PUBLISHED, EventType.WORKITEM_OUTPUT_NOT_PUBLISHED]
                ),
            )
        )
        return [
            payload
            for payload in events.scalars()
            if (payload.get("key"), payload.get("name")) == (self.step.key, self.name)
        ]

    async def versions(self) -> set[int]:
        """The versions of this output the ticket was told a workflow published: each was accepted."""
        events = await self.session.execute(
            select(Event.payload).where(
                Event.work_item_id == self.item.id, Event.type == EventType.WORKITEM_OUTPUT_PUBLISHED
            )
        )
        return {int(said["version"]) for said in events.scalars() if said.get("name") == self.name}

    async def published(self, acting: Acting, version: int, audiences: list[Audience]) -> None:
        await self._event(
            EventType.WORKITEM_OUTPUT_PUBLISHED,
            version=version,
            to=[_named(each) for each in audiences],
            acted_for=acting.user.id,
            acted_for_name=acting.user.display_name or None,
            basis=acting.basis,
        )

    async def refused(self, refused: dict[str, list[Audience]]) -> dict[str, Any]:
        """Tells each reason, once for the step."""
        outcome = {code: [_named(each) for each in audiences] for code, audiences in refused.items()}
        told = {payload.get("reason") for payload in await self._said()} if outcome else set()
        for code, audiences in outcome.items():
            if code not in told:
                await self._event(EventType.WORKITEM_OUTPUT_NOT_PUBLISHED, reason=code, to=audiences)
        return {"published": [], "refused": outcome}

    async def failed(self, audiences: list[Audience], error: str) -> None:
        """Tells that publishing failed for good; nothing when an attempt told something, whose answer was
        lost on the way."""
        if not await self._said():
            await self._event(
                EventType.WORKITEM_OUTPUT_NOT_PUBLISHED,
                reason=FAILED,
                to=[_named(each) for each in audiences],
                error=error[:500],
            )


async def publication_failed(
    session: AsyncSession, step: Step, name: str, publication: Publication, error: str
) -> None:
    """Tells the ticket that publishing the output failed for good, once its attempts are spent."""
    item = await session.get(WorkItem, step.work_item_id)
    project = await session.get(Project, item.project_id) if item is not None else None
    if item is None or project is None:
        return
    await _Told(session, project, item, step, name).failed(audiences_of(publication, project.slug), error)


# -- when a workflow is saved -------------------------------------------------------------------------------


async def refusals(
    session: AsyncSession, author: Principal | None, project: Project, workflow: Workflow, source: str
) -> list[Issue]:
    """The audiences of `workflow` its author could not share with by hand, each where `source`, its YAML,
    names it: empty for a workflow that publishes nothing.

    `artifacts.sharing: off` refuses every audience. The project is refused in a personal space alone:
    whoever writes a project's workflow reaches its members already, who read its tickets. A group and the
    organisation ask what a by-hand share asks, of a person with a role in the organisation: a machine
    account, the platform itself and a template without an author name only the project."""
    declared = [
        (index, name, publication)
        for index, transition in enumerate(workflow.transitions)
        for name, publication in (transition.publish or {}).items()
    ]
    organisation = await session.get(Organization, project.org_id) if declared else None
    if organisation is None:
        return []
    found: list[Issue] = []
    document = load_yaml(source)
    off = await artifact_policy.sharing(session, organisation.id) == "off"
    for index, name, publication in declared:
        for audience in audiences_of(publication, project.slug):
            why = (
                (
                    "publish.sharing_off",
                    "the organisation does not let artifacts be shared (`artifacts.sharing` is `off`)",
                )
                if off
                else await _beyond(session, author, organisation, project, audience)
            )
            if why is not None:
                at: list[str | int] = ["transitions", index, "publish", name]
                said = f"`{name}` is not published to {audience}: {why[1]}"
                found.append(Issue(why[0], said, json_pointer(at), *locate(document, at)))
    return found


async def _beyond(
    session: AsyncSession,
    author: Principal | None,
    organisation: Organization,
    project: Project,
    audience: Audience,
) -> tuple[str, str] | None:
    """Why the author may not name this audience, as (code, reason)."""
    if audience.kind == "project":
        if not capabilities(project).project_grants:
            return "publish.personal_space", "a personal space has no member to share with"
        return None
    if author is None or author.kind != "user" or organisation.slug not in author.org_roles:
        return (
            "publish.author",
            "only a person with a role in the organisation names an audience outside the project",
        )
    try:
        await artifact_grants.refuse_subject(
            session, author, organisation, *_subject(audience, organisation, project)
        )
    except ApiError as refusal:
        known = refusal.status_code != 422  # it exists, and a check an extension declares refuses it
        return "publish.refused" if known else "publish.unknown_group", refusal.detail or "unknown"
    return None
