# SPDX-License-Identifier: Apache-2.0
"""An artifact is shared by grant (S95-06, ADR 0295 §7, §9, §10 and §11): sharing, unsharing, publishing.

The owner's three gestures on who reads an artifact, each on a head `person_artifacts.owned_head` handed
over, each asking `artifact_access.owns` again, each leaving one audit row that names the head and never a
content:

- **share** adds one grant to a person, a group, a project or the organisation, as a `viewer` or an `editor`
  (S97-09c, ADR 0314 §3: an editor also writes the shared records of an artifact with data). The first share
  publishes: `published_version` becomes the latest version (or the one asked for), and the artifact is
  kept (§6). A share asked again changes nothing, and tells nobody twice; asked again with another role, it
  changes the grant's role and leaves its own audit row.
- **unshare** removes one grant; the reader is answered 404 at their next request. Removing the last one
  clears `published_version`: nothing is published to nobody, and the next share publishes again.
- **publish** moves `published_version` while someone reads it. A version written after sharing is its
  owner's alone until then.

The organisation decides what may be shared (`artifacts.sharing`, `artifact_policy`), on every share and
every publish: nothing under `off`; never a restricted revision under `not_restricted`; under `all` a
restricted revision only with `confirm_restricted`, the second confirmation, which the refusal (409,
`restricted_confirmation_required`) asks for by naming the version and the restricted sources of its
provenance. A confirmation is for a version the caller NAMES (`version`; 422 without it): a share that
names none publishes the latest, which the owner may never have looked at.

Who may be named: a member of the organisation, by their id or their address; one of the organisation's own
groups (ADR 0160) or a group the owner carries; a project of the organisation the owner reads, neither
archived nor a personal space; the organisation. Anything else is answered the same way whether it does not
exist or the owner may not see it. Who then HOLDS a grant is `artifact_access.subjects`, the rule of
knowledge grants. A group is stored under ONE spelling, its bare name for the organisation
(`group_named`): `tranibor:<org>:<group>` names the same group, and is stored as `<group>`.

Sharing with a person queues one personal notice (`artifact_shared`, ADR 0246): a reference and a link,
never the title or the content. Its reference is the artifact, so sharing it with the same person again
tells them once. A group, a project or the organisation is not told member by member.

An artifact copied from a work item's output (S95-11, §14) follows all of this, and two rules more. Sharing it
and publishing it are asked of the WORK ITEM too, each time: its owner must read it now, by the function that
serves its artifacts (`work_item_access.readable_item`; 403 `source_not_readable` otherwise); unsharing and
erasing never are. And a work item marked by a restricted base since the copy was made makes the copy
restricted: the owner confirms it again, and what is published is the same content as a restricted revision
(`person_artifacts.restated`). The first version is copied after the checks (`refuse_before_copying`), by
`services.shared_outputs`.

What ends elsewhere takes its grants with it, at the platform scope: a group that is deleted or renamed
(`forget_group`), and a membership that ends (`forget_member`: the grants that name a person who left are
removed). What an owner who holds no role in the organisation any more shared is held as it was for seven
days, then handed to one of its readers or unshared (`settle_departures`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from fastapi import status as http
from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import wire
from tranibor_core import utcnow
from tranibor_core.artifact_sharing import ArtifactSharing

from ..audit import record as audit
from ..db.models import (
    ArtifactGrant,
    ArtifactHead,
    ArtifactRecord,
    Membership,
    Organization,
    OrgGroup,
    Project,
    User,
    WorkItem,
)
from ..db.models.artifact_sharing import ROLES, SUBJECT_TYPES, VIEWER
from ..db.session import ALL_ORGS, in_platform_scope, session_scope
from ..errors import ApiError, conflict, not_found, unprocessable
from ..extensions import GestureRequest, check_gesture
from ..logging import get_logger
from ..rbac import Permission, Principal
from ..tenant_host import org_base_url
from . import (
    artifact_access,
    artifact_policy,
    artifact_records,
    output_publications,
    person_artifacts,
    personal_notices,
    work_item_access,
)
from .human_groups import groups_for_org
from .output_publications import ByWorkflow
from .spaces import listed as not_a_personal_space

#: A project that is retired: it is named by no new grant.
ARCHIVED: Final = "archived"

#: How many subjects one artifact is shared with.
MAX_GRANTS: Final = 100
#: The codes of the refusals a share and a publish answer, for a dialog that names the reason.
SHARING_OFF: Final = "sharing_off"
RESTRICTED_NOT_SHARED: Final = "restricted_not_shared"
CONFIRMATION_REQUIRED: Final = "restricted_confirmation_required"
NOT_SHARED: Final = "not_shared"
ALREADY_PUBLISHED: Final = "already_published"
TOO_MANY: Final = "too_many_grants"
NOTHING_TO_SHARE: Final = "nothing_to_share"
VERSION_REQUIRED: Final = "confirmation_names_no_version"
UNKNOWN_SUBJECT: Final = "unknown_subject"
THE_OWNER: Final = "subject_is_owner"
SOURCE_NOT_READABLE: Final = "source_not_readable"
log = get_logger("tranibor.artifact_grants")

#: Why a grant went without its owner's gesture: what the `artifact.unshare` rows of `forget_member`,
#: `forget_group`, `forget_reader` and `forget_project` say.
OWNER_REMOVED: Final = "owner_removed"
MEMBER_REMOVED: Final = "member_removed"
#: The holder of a handed-over artifact is named by no grant of it: they own it now.
BECAME_THE_OWNER: Final = "became_the_owner"
GROUP_REMOVED: Final = "group_removed"
READER_ERASED: Final = "reader_erased"
PROJECT_ERASED: Final = "project_erased"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True, slots=True)
class Shown:
    """A grant as its owner reads it: with the name a person reads for its subject."""

    grant: ArtifactGrant
    display: str


@dataclass(frozen=True, slots=True)
class Candidate:
    """What a share or a publish would let be read: the number the caller knows it by (the artifact's own, or
    the work item's when it is asked from there), whether it is restricted NOW, and the restricted sources
    the second confirmation names."""

    version: int
    restricted: bool
    sources: tuple[str, ...] = ()


def _the_owners(principal: Principal, head: ArtifactHead) -> None:
    """Sharing is the owner's gesture, never a reader's: 404 for anyone else, as if it did not exist."""
    if not artifact_access.owns(principal, head):
        raise not_found("Artifact", head.id)


# -- what the organisation lets be shared -------------------------------------------------------------------


def restricted_sources(revision: ArtifactRecord) -> list[str]:
    """The labels of the restricted sources the revision's provenance names (ADR 0295 §10): what the second
    confirmation shows. Empty when the revision is restricted by a read that flags no source (a work item
    marked by a restricted base)."""
    sources = (revision.provenance or {}).get("sources") or []
    return [
        str(source.get("label") or source.get("kind") or "")
        for source in sources
        if isinstance(source, dict) and source.get("restricted")
    ]


async def source_now(session: AsyncSession, head: ArtifactHead, principal: Principal) -> WorkItem | None:
    """The work item the artifact was copied from, which its owner must read NOW to share or publish it (403,
    `source_not_readable`); `None` for an artifact that is no such copy."""
    if head.source_work_item_id is None:
        return None
    item = await work_item_access.reads_now(session, principal, head.source_work_item_id)
    if item is None:
        raise ApiError(
            http.HTTP_403_FORBIDDEN,
            "Forbidden",
            "this artifact is a copy of a ticket's output, and you no longer read that ticket: those it is "
            "shared with go on reading the published version; you may stop sharing it or erase it",
            extra={"code": SOURCE_NOT_READABLE},
        )
    return item


async def candidate_of(
    session: AsyncSession, revision: ArtifactRecord, item: WorkItem | None, *, version: int | None = None
) -> Candidate:
    """What publishing `revision` would let be read, as it is NOW: a copy of a work item's output is
    restricted once its work item is marked, whenever the copy was made (ADR 0114 §1 and §2), and what its
    owner confirms is then the restricted bases the work item was marked with. `version` is the number to
    name in a refusal, the revision's own by default."""
    marked = item is not None and bool(item.restricted_knowledge)
    bases = await work_item_access.bases_of_the_mark(session, item) if item is not None and marked else []
    return Candidate(
        version=version if version is not None else revision.version,
        restricted=bool(revision.restricted) or marked,
        sources=tuple(bases or restricted_sources(revision)),
    )


def shared_with_nobody() -> ApiError:
    """The refusal of a publish nobody would read (409): sharing is what publishes first."""
    return conflict(
        "this artifact is shared with nobody: share it, and its latest version is published",
        extra={"code": NOT_SHARED},
    )


def _confirms_a_named_version(version: int | None, confirm_restricted: bool) -> None:
    """The second confirmation is for a version the caller names: without one, a share would publish
    whatever is latest and confirm sources its owner may never have seen."""
    if confirm_restricted and version is None:
        raise unprocessable(
            "`confirm_restricted` confirms the version you name: give `version`, the one the refusal named",
            extra={"code": VERSION_REQUIRED},
        )


def _let_by_the_organisation(setting: ArtifactSharing, revision: Candidate) -> None:
    """Refuses what the organisation's setting does not let be shared (403)."""
    if setting == "off":
        raise ApiError(
            http.HTTP_403_FORBIDDEN,
            "Forbidden",
            "your organisation does not let its members share artifacts (`artifacts.sharing` is `off`)",
            extra={"code": SHARING_OFF},
        )
    if not artifact_policy.may_share(setting, revision):
        raise ApiError(
            http.HTTP_403_FORBIDDEN,
            "Forbidden",
            f"version {revision.version} was written after a restricted read, and your organisation does "
            "not let a restricted artifact be shared (`artifacts.sharing` is `not_restricted`)",
            extra={"code": RESTRICTED_NOT_SHARED, "version": revision.version},
        )


def _confirmed(revision: Candidate, confirm_restricted: bool) -> None:
    """Refuses a restricted revision nobody confirmed (409). Asked last, once everything else would pass: a
    person confirms a share that happens, not one that is then refused for its subject."""
    if revision.restricted and not confirm_restricted:
        raise conflict(
            f"version {revision.version} was written after a restricted read: its readers get what it "
            "says, whatever their own rights at the source. Confirm with `confirm_restricted`",
            extra={
                "code": CONFIRMATION_REQUIRED,
                "version": revision.version,
                "restricted_sources": list(revision.sources),
            },
        )


# -- who may be named ---------------------------------------------------------------------------------------


def _unknown(detail: str) -> ApiError:
    """The refusal of a subject (422, `unknown_subject`): one code for what does not exist and for what the
    owner may not see, so that it tells the two apart to nobody."""
    return unprocessable(detail, extra={"code": UNKNOWN_SUBJECT})


async def _member(session: AsyncSession, organisation: Organization, subject: str) -> User | None:
    """The person of the organisation an id or an address names; never a machine account."""
    named = func.lower(User.email) == subject.lower() if "@" in subject else User.id == subject
    return (
        await session.execute(
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.org_id == organisation.id, User.is_service.is_(False), named)
            .limit(1)
        )
    ).scalar_one_or_none()


async def _checked_subject(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    subject_type: str,
    subject: str | None,
) -> tuple[str, str]:
    """The (type, subject) to store (`_known_subject`), once every check an extension declares on the gesture
    `artifact.share` let it: asked of what exists only, so that a refusal tells nothing the 422 hides."""
    kind, named = await _known_subject(session, principal, organisation, subject_type, subject)
    target = {"subject_type": kind, "subject": organisation.slug if kind == "org" else named}
    await check_gesture(session, GestureRequest("artifact.share", organisation.slug, principal, target))
    return kind, named


async def _known_subject(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    subject_type: str,
    subject: str | None,
) -> tuple[str, str]:
    """The (type, subject) to store, or a 422 that says the same of what does not exist and of what the
    owner may not see."""
    org = organisation.slug
    named = (subject or "").strip()
    if subject_type not in SUBJECT_TYPES:
        raise unprocessable(f"unknown subject type `{subject_type}`: one of {', '.join(SUBJECT_TYPES)}")
    if subject_type == "org":
        if named and named not in (organisation.id, organisation.slug):
            raise _unknown(f"unknown organisation: {named}")
        return "org", organisation.id
    if not named:
        raise unprocessable(f"a `{subject_type}` grant names its subject")
    if subject_type == "user":
        if "@" in named and not _EMAIL.match(named):
            raise _unknown(f"`{named}` is not an e-mail address")
        member = (
            await _member(session, organisation, named)
            if principal.can(Permission.MEMBER_READ, org)
            else None
        )
        if member is None:
            raise _unknown(f"unknown member in {org}: {named}")
        if member.id == principal.user_id:
            raise unprocessable(
                "an artifact is not shared with its owner: you already read it", extra={"code": THE_OWNER}
            )
        return "user", member.id
    if subject_type == "project":
        project = (
            await session.execute(
                select(Project.slug).where(
                    Project.org_id == organisation.id,
                    Project.slug == named,
                    Project.status != ARCHIVED,
                    not_a_personal_space(),
                )
            )
        ).scalar_one_or_none()
        if project is None or not principal.can(Permission.PROJECT_READ, org, named):
            raise _unknown(f"unknown project in {org}: {named}")
        return "project", named
    group = group_named(org, named)
    own = (
        (
            await session.execute(
                select(OrgGroup.id).where(OrgGroup.org_id == organisation.id, OrgGroup.slug == group)
            )
        ).first()
        if group is not None
        else None
    )
    if group is None or (own is None and group not in groups_for_org(principal.groups, org)):
        raise _unknown(f"unknown group in {org}: {named}")
    return "group", group


async def refuse_subject(
    session: AsyncSession, principal: Principal, organisation: Organization, subject_type: str, subject: str
) -> None:
    """What a share with this subject is refused for, whatever is shared: asked by whoever names the subject
    before there is anything to share (a workflow that is saved, S95-12)."""
    await _checked_subject(session, principal, organisation, subject_type, subject)


def group_named(org: str, named: str) -> str | None:
    """The ONE spelling a group grant is stored under: the group's bare name for the organisation `org`.
    `tranibor:<org>:<group>` (and the former prefix) names the same group as `<group>`, which is how every
    person who carries it holds it (`groups_for_org`); stored under both, a grant would survive the
    group's deletion under the spelling nobody looked for. `None` for a group namespaced for another
    organisation: it is not this organisation's to name."""
    namespaced = wire.group_org_and_name(named)
    if namespaced is None:
        return named
    return namespaced[1] if namespaced[0] == org else None


def _spellings(org: str, group: str) -> list[str]:
    """Every spelling a grant might hold for the group `group` of `org`: its bare name, which is the only
    one stored since `group_named`, and the namespaced ones, for a row written before it."""
    return sorted({group, *(f"{prefix}{org}:{group}" for prefix in wire.GROUP_PREFIXES)})


# -- reading the grants -------------------------------------------------------------------------------------


async def _grants(session: AsyncSession, head: ArtifactHead) -> list[ArtifactGrant]:
    return list(
        (
            await session.execute(
                select(ArtifactGrant)
                .where(ArtifactGrant.head_id == head.id)
                .order_by(ArtifactGrant.subject_type, ArtifactGrant.subject, ArtifactGrant.id)
            )
        ).scalars()
    )


async def _displays(
    session: AsyncSession, organisation: Organization | None, grants: list[ArtifactGrant]
) -> dict[str, str]:
    """The name a person reads for each grant's subject, by grant id; the subject itself when nothing
    better is known (a group is its name, a person who left is their id)."""
    users = [grant.subject for grant in grants if grant.subject_type == "user"]
    projects = [grant.subject for grant in grants if grant.subject_type == "project"]
    people: dict[str, str] = {}
    if users:
        rows = await session.execute(select(User.id, User.display_name, User.email).where(User.id.in_(users)))
        people = {user_id: (name or email or user_id) for user_id, name, email in rows.tuples()}
    named: dict[str, str] = {}
    if projects and organisation is not None:
        found = await session.execute(
            select(Project.slug, Project.name).where(
                Project.org_id == organisation.id, Project.slug.in_(projects)
            )
        )
        named = {slug: name or slug for slug, name in found.tuples()}
    shown: dict[str, str] = {}
    for grant in grants:
        if grant.subject_type == "user":
            shown[grant.id] = people.get(grant.subject, grant.subject)
        elif grant.subject_type == "project":
            shown[grant.id] = named.get(grant.subject, grant.subject)
        elif grant.subject_type == "org":
            shown[grant.id] = (organisation.name or organisation.slug) if organisation else grant.subject
        else:
            shown[grant.id] = grant.subject
    return shown


async def grants_of(
    session: AsyncSession, head: ArtifactHead, principal: Principal
) -> tuple[ArtifactSharing, list[Shown]]:
    """Who the artifact is shared with, and what the organisation lets be shared now: shown to its owner
    only. A reader never learns who else reads it."""
    _the_owners(principal, head)
    organisation = await session.get(Organization, head.org_id)
    grants = await _grants(session, head)
    displays = await _displays(session, organisation, grants)
    setting = await artifact_policy.sharing(session, head.org_id)
    return setting, [Shown(grant, displays[grant.id]) for grant in grants]


async def refuse_before_copying(
    session: AsyncSession,
    org_id: str,
    principal: Principal,
    candidate: Candidate,
    *,
    subject: tuple[str, str | None] | None,
    names_a_version: bool = True,
    confirm_restricted: bool = False,
) -> None:
    """Everything a share (with its `subject`) or a publish (without) refuses of a version that is not copied
    yet, in the same order and with the same answers, naming the WORK ITEM's version: asked before a byte of
    the copy is written, so that a refusal leaves no object behind. `share` and `publish` ask it all again."""
    _confirms_a_named_version(candidate.version if names_a_version else None, confirm_restricted)
    organisation = await session.get(Organization, org_id)
    if organisation is None:
        raise not_found("Organisation", org_id)
    _let_by_the_organisation(await artifact_policy.sharing(session, org_id), candidate)
    if subject is not None:
        await _checked_subject(session, principal, organisation, *subject)
    _confirmed(candidate, confirm_restricted)


# -- the three gestures -------------------------------------------------------------------------------------


async def _to_publish(session: AsyncSession, head: ArtifactHead, version: int | None) -> ArtifactRecord:
    """The revision a first share publishes: the one asked for (404 for a version the head does not have),
    else the latest. 409 for a head that holds no revision."""
    if version is not None:
        return await person_artifacts.revision_of(session, head, version)
    latest = await person_artifacts.latest_of(session, head)
    if latest is None:
        raise conflict("this artifact has no version to share", extra={"code": NOTHING_TO_SHARE})
    return latest


async def _tell(
    session: AsyncSession, organisation: Organization, head: ArtifactHead, grant: ArtifactGrant
) -> None:
    """One notice for the person a grant names, keyed on the ARTIFACT (ADR 0246: one row per person, kind
    and reference): shared, unshared and shared again, the person is told once while that row stands, and
    again only if it closed `moot` (the share was undone before it left). Never fails the share."""
    base = await org_base_url(organisation.slug)
    await personal_notices.queue(
        session,
        org_id=head.org_id,
        user_id=grant.subject,
        kind=personal_notices.ARTIFACT_SHARED,
        reference=head.id,
        payload=personal_notices.shared_artifact_of(artifact_id=head.id, url=f"{base}/artifacts/{head.id}"),
    )


async def share(  # noqa: PLR0913 - one share is these facts, keyword-only
    session: AsyncSession,
    head: ArtifactHead,
    principal: Principal,
    *,
    subject_type: str,
    subject: str | None = None,
    version: int | None = None,
    confirm_restricted: bool = False,
    by: ByWorkflow | None = None,
    role: str | None = None,
) -> tuple[ArtifactGrant, bool]:
    """The owner shares the artifact with one subject; the grant, and whether this call made it.

    `role` is the grant's (`viewer` or `editor`, S97-09c); a new grant without one is a viewer, and a share
    asked again without one leaves the grant's role as it is. Asked again with another role, it changes it:
    `artifact.share` again, with `role` and the role it replaces (`role_was`), and nobody is told.

    The first share publishes `version`, or the latest, and keeps the artifact. A later one adds a reader of
    the version already published (409 `already_published` for another `version`: publishing is its own
    gesture). What is refused first: not the owner's (404), the organisation's setting (403), the subject
    (422), and last the second confirmation every share of a restricted version takes (409). A share asked
    again answers the grant that exists: no second row, no second audit row, no second notice.

    `by` says that a workflow shares, for the owner `principal` is (S95-12): the same rules, and an audit row
    that names the workflow. Without it, it is the owner's own gesture, which also takes back their withdrawal
    of this subject (`output_publications`)."""
    _the_owners(principal, head)
    _confirms_a_named_version(version, confirm_restricted)
    _a_role(role)
    await person_artifacts.lock_head(session, head)
    item = await source_now(session, head, principal)
    organisation = await session.get(Organization, head.org_id)
    if organisation is None:
        raise not_found("Artifact", head.id)
    setting = await artifact_policy.sharing(session, head.org_id)
    held = await _grants(session, head)
    # Nobody reads it yet: this share publishes. `published_version` is read only while a grant exists.
    first = not held or head.published_version is None
    if first:
        revision = await _to_publish(session, head, version)
    elif version is not None and version != head.published_version:
        raise conflict(
            f"version {head.published_version} is the one published: publish version {version} with "
            f"`POST /artifacts/{head.id}/publish`, then share",
            extra={"code": ALREADY_PUBLISHED, "published_version": head.published_version},
        )
    else:
        revision = await person_artifacts.revision_of(session, head, head.published_version or 0)
    candidate = await candidate_of(session, revision, item)
    _let_by_the_organisation(setting, candidate)
    kind, named = await _checked_subject(session, principal, organisation, subject_type, subject)
    _confirmed(candidate, confirm_restricted)
    if candidate.restricted and not revision.restricted:  # a copy whose work item was marked since
        revision = await person_artifacts.restated(session, head, revision)
        if not first:  # it is already shared: its readers, who read nothing since the mark, read it again
            await _move_to(session, head, principal, revision, item, confirm_restricted=confirm_restricted)
    if by is None:
        await output_publications.shared_again(session, head, (kind, named))
    for grant in held:
        if (grant.subject_type, grant.subject) == (kind, named):
            if role is not None and grant.role != role:
                await _change_role(session, head, principal, grant, role, revision, by)
            return grant, False
    if len(held) >= MAX_GRANTS:
        raise conflict(
            f"this artifact is already shared with {len(held)} subjects, its maximum: share it with a "
            "group, a project or the organisation instead",
            extra={"code": TOO_MANY},
        )
    grant = ArtifactGrant(
        org_id=head.org_id,
        head_id=head.id,
        owner_user_id=head.owner_user_id,
        subject_type=kind,
        subject=named,
        role=role or VIEWER,
        created_by=f"workflow:{by.workflow}" if by is not None else principal.email or principal.user_id,
    )
    try:
        async with session.begin_nested():
            session.add(grant)
            await session.flush()
    except IntegrityError:  # the same share, from a session that does not hold the head's lock (SQLite)
        again = [g for g in await _grants(session, head) if (g.subject_type, g.subject) == (kind, named)]
        if not again:
            raise
        return again[0], False
    if first:
        await person_artifacts.set_published(session, head, revision.version)
    await person_artifacts.keep_head(session, head, principal, why="shared", by=by)
    await audit(
        session,
        None if by is not None else principal,
        "artifact.share",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        grant=grant.id,
        subject_type=kind,
        subject=named,
        role=grant.role,
        version=revision.version,
        published=first,
        restricted=bool(revision.restricted),
        restricted_confirmed=bool(revision.restricted and confirm_restricted),
        **_from_the_work_item(item, revision),
        **(by.said(head.owner_user_id) if by is not None else {}),
    )
    if kind == "user":
        await _tell(session, organisation, head, grant)
    return grant, True


def _a_role(role: str | None) -> None:
    """A grant's role is one of `ROLES`, or not said (422 otherwise): the route's schema says so first."""
    if role is not None and role not in ROLES:
        raise unprocessable(f"a grant's role is one of {', '.join(ROLES)}")


async def _change_role(
    session: AsyncSession,
    head: ArtifactHead,
    principal: Principal,
    grant: ArtifactGrant,
    role: str,
    revision: ArtifactRecord,
    by: ByWorkflow | None,
) -> None:
    """The owner makes a subject an editor, or a viewer again (S97-09c): the grant's role changes, and the
    change leaves an `artifact.share` row naming the role it replaces. What the subject reads does not change;
    which records they write does, at their next request."""
    was = grant.role
    grant.role = role
    await session.flush()
    await audit(
        session,
        None if by is not None else principal,
        "artifact.share",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        grant=grant.id,
        subject_type=grant.subject_type,
        subject=grant.subject,
        role=role,
        role_was=was,
        version=revision.version,
        published=False,
        **(by.said(head.owner_user_id) if by is not None else {}),
    )


async def unshare(session: AsyncSession, head: ArtifactHead, principal: Principal, grant_id: str) -> None:
    """The owner removes one grant: its subject is answered 404 at the next request. 404 for a grant this
    artifact does not have. Removing the last one clears `published_version`. Nobody is told. On a copy of a
    work item's output, no workflow shares it with that subject again until the owner does
    (`output_publications`)."""
    _the_owners(principal, head)
    await person_artifacts.lock_head(session, head)
    held = await _grants(session, head)
    grant = next((g for g in held if g.id == grant_id), None)
    if grant is None:
        raise not_found("Grant", grant_id)
    kind, named = grant.subject_type, grant.subject
    await session.delete(grant)
    await session.flush()
    remaining = len(held) - 1
    if remaining == 0:
        await person_artifacts.set_published(session, head, None)
    await output_publications.withdrew(session, head, [(kind, named)], altogether=remaining == 0)
    await audit(
        session,
        principal,
        "artifact.unshare",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        grant=grant_id,
        subject_type=kind,
        subject=named,
        remaining=remaining,
    )


async def publish(
    session: AsyncSession,
    head: ArtifactHead,
    principal: Principal,
    *,
    version: int,
    confirm_restricted: bool = False,
    by: ByWorkflow | None = None,
) -> bool:
    """The owner moves `published_version` to `version`, which its readers read from the next request;
    whether this call moved it (the version already published changes nothing and leaves no audit row).
    409 `not_shared` for an artifact nobody reads: sharing is what publishes first. The organisation's rule
    and the second confirmation are a share's. `by`: a workflow publishes, for the owner (`share`)."""
    _the_owners(principal, head)
    await person_artifacts.lock_head(session, head)
    if not await _grants(session, head):
        raise shared_with_nobody()
    item = await source_now(session, head, principal)
    revision = await person_artifacts.revision_of(session, head, version)
    candidate = await candidate_of(session, revision, item)
    _let_by_the_organisation(await artifact_policy.sharing(session, head.org_id), candidate)
    _confirmed(candidate, confirm_restricted)
    if candidate.restricted and not revision.restricted:  # a copy whose work item was marked since
        revision = await person_artifacts.restated(session, head, revision)
    if head.published_version == revision.version:
        return False
    await _move_to(session, head, principal, revision, item, confirm_restricted=confirm_restricted, by=by)
    return True


async def _move_to(
    session: AsyncSession,
    head: ArtifactHead,
    principal: Principal,
    revision: ArtifactRecord,
    item: WorkItem | None,
    *,
    confirm_restricted: bool,
    by: ByWorkflow | None = None,
) -> None:
    """Publishes `revision`, once it was let and confirmed, and leaves the audit row of it."""
    previous = head.published_version
    await person_artifacts.set_published(session, head, revision.version)
    await audit(
        session,
        None if by is not None else principal,
        "artifact.publish",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        version=revision.version,
        previous=previous,
        restricted=bool(revision.restricted),
        restricted_confirmed=bool(revision.restricted and confirm_restricted),
        **_from_the_work_item(item, revision),
        **(by.said(head.owner_user_id) if by is not None else {}),
    )


def _from_the_work_item(item: WorkItem | None, revision: ArtifactRecord) -> dict[str, object]:
    """What an audit row says of a copy of a work item's output: which one, and which version of it."""
    if item is None:
        return {}
    return {
        "work_item": item.tracker_key,
        "work_item_id": item.id,
        "source_version": revision.source_version,
    }


# -- what a deletion elsewhere takes with it ----------------------------------------------------------------


async def _forget(
    session: AsyncSession, by: Principal | None, grants: list[ArtifactGrant], *, reason: str
) -> int:
    """Removes `grants` without their owners' gesture, at the platform scope the caller set: one
    `artifact.unshare` row each, which says `reason`, and a head left with no grant publishes nothing any
    more. How many went. The heads are held first, like every other change (`person_artifacts.lock_heads`),
    and a grant its owner removed meanwhile is not removed twice."""
    if not grants:
        return 0
    heads = sorted({grant.head_id for grant in grants})
    await person_artifacts.lock_heads(session, heads)
    still = await session.execute(
        select(ArtifactGrant)
        .where(ArtifactGrant.id.in_([grant.id for grant in grants]))
        .order_by(ArtifactGrant.created_at, ArtifactGrant.id)
    )
    grants = list(still.scalars())
    for grant in grants:
        await session.delete(grant)
    await session.flush()
    counted = await session.execute(
        select(ArtifactGrant.head_id, func.count())
        .where(ArtifactGrant.head_id.in_(heads))
        .group_by(ArtifactGrant.head_id)
    )
    left = {head_id: int(count) for head_id, count in counted.tuples()}
    names = await person_artifacts.unpublish(session, heads, still_shared=left)
    for grant in grants:
        await audit(
            session,
            by,
            "artifact.unshare",
            org_id=grant.org_id,
            target_type="artifact",
            target_id=grant.head_id,
            name=names.get(grant.head_id),
            grant=grant.id,
            subject_type=grant.subject_type,
            subject=grant.subject,
            remaining=left.get(grant.head_id, 0),
            reason=reason,
        )
    return len(grants)


async def forget_group(session: AsyncSession, org_id: str, group: str) -> int:
    """Removes the grants that name a group of the organisation that is being deleted or renamed (ADR
    0160), so that a group that later takes the same name does not inherit its readings; how many went.
    Under every spelling a grant may hold for it. At the platform scope: the grants are their owners', and
    the administrator who deletes the group reads none of them. Each leaves its `artifact.unshare` row
    (`group_removed`), and an artifact left with no grant publishes nothing."""
    async with in_platform_scope(session):
        org = (
            await session.execute(select(Organization.slug).where(Organization.id == org_id))
        ).scalar_one_or_none()
        naming = await session.execute(
            select(ArtifactGrant).where(
                ArtifactGrant.org_id == org_id,
                ArtifactGrant.subject_type == "group",
                ArtifactGrant.subject.in_(_spellings(org, group) if org else [group]),
            )
        )
        return await _forget(session, None, list(naming.scalars()), reason=GROUP_REMOVED)


async def forget_project(session: AsyncSession, by: Principal, org_id: str, slug: str) -> int:
    """Removes the grants that name a project being erased for good (ADR 0313): how many went. Its slug is
    never given again, and a grant that names nothing is still removed. At the platform scope, which the
    caller set: the grants are their owners'. Each leaves its `artifact.unshare` row (`project_erased`), and
    an artifact left with no grant publishes nothing."""
    naming = await session.execute(
        select(ArtifactGrant).where(
            ArtifactGrant.org_id == org_id,
            ArtifactGrant.subject_type == "project",
            ArtifactGrant.subject == slug,
        )
    )
    return await _forget(session, by, list(naming.scalars()), reason=PROJECT_ERASED)


async def forget_reader(
    session: AsyncSession, by: Principal, org_id: str, user_id: str, head_ids: list[str]
) -> int:
    """Removes the grants that name a person who is being erased (S95-08, ADR 0295 §12) on the heads
    `head_ids`, other people's: how many went. The erasure is an assistant installation's, so its caller
    (`person_artifacts.erase_of_person`, at the platform scope) says which heads it reaches:
    that installation's, and the copies of work items' outputs (S95-11).
    Each grant leaves its `artifact.unshare` row (`reader_erased`), and an artifact left with no grant
    publishes nothing."""
    naming = await session.execute(
        select(ArtifactGrant).where(
            ArtifactGrant.org_id == org_id,
            ArtifactGrant.subject_type == "user",
            ArtifactGrant.subject == user_id,
            ArtifactGrant.head_id.in_(head_ids),
        )
    )
    return await _forget(session, by, list(naming.scalars()), reason=READER_ERASED)


async def hand_over_before_erasure(
    session: AsyncSession, by: Principal | None, org_id: str, user_id: str, head_ids: list[str]
) -> int:
    """What the erasure of someone who holds no role in the organisation does first, to `head_ids`: whatever
    is still held for them changes hands now (`person_artifacts.hand_over_shared`), and what the erasure then
    removes is what is theirs alone. Nothing for a person who is still a member. How many changed hands."""
    async with in_platform_scope(session):
        holds_a_role = await session.execute(
            select(Membership.id).where(
                Membership.org_id == org_id,
                Membership.user_id == user_id,
                Membership.project_id.is_(None),
            )
        )
        if holds_a_role.first() is not None:
            return 0
        await person_artifacts.lock_heads(session, head_ids)
        return len((await _hand_over(session, by, org_id, user_id, head_ids)).held)


async def _hand_over(
    session: AsyncSession, by: Principal | None, org_id: str, user_id: str, head_ids: list[str]
) -> person_artifacts.HandedOver:
    """`person_artifacts.hand_over_shared`, then the grant that named each new owner goes."""
    handed = await person_artifacts.hand_over_shared(session, by, org_id, user_id, head_ids)
    for head_id, holder in handed.held:
        own = await session.execute(
            select(ArtifactGrant).where(
                ArtifactGrant.head_id == head_id,
                ArtifactGrant.subject_type == "user",
                ArtifactGrant.subject == holder,
            )
        )
        await _forget(session, by, list(own.scalars()), reason=BECAME_THE_OWNER)
    return handed


async def settle_departures(now: datetime | None = None) -> int:
    """The retention's pass over what people shared before they lost their role in the organisation, once
    `person_artifacts.HELD_FOR_DAYS` have gone by (ADR 0295 §7, amended): each artifact goes to one of its
    readers, or, when none can hold it, stops being shared (`owner_removed`). One whose file cannot be copied
    waits for the next pass, for `person_artifacts.RETRIED_FOR_DAYS`, then stops being shared too. How many
    were settled.

    One transaction per owner: a failure keeps that owner's artifacts as they were for the next pass and
    takes back the files it copied, and the others still go. Two passes at once settle each artifact once:
    the heads are held, then read again."""
    moment = now or utcnow()
    async with session_scope(orgs=ALL_ORGS) as session:
        await person_artifacts.date_the_departures(session, moment)
        owners = await person_artifacts.owners_to_settle(session, moment)
    settled = 0
    for org_id, user_id in owners:
        try:
            async with session_scope(orgs=ALL_ORGS) as session:
                await person_artifacts.copies_held_for_their_owner(session, org_id, user_id)
                due = await person_artifacts.heads_to_settle(session, org_id, user_id, moment)
                await person_artifacts.lock_heads(session, due)
                due = await person_artifacts.heads_to_settle(session, org_id, user_id, moment)
                handed = await _hand_over(session, None, org_id, user_id, due)
                waiting = await person_artifacts.tried_again(session, handed.not_copied, moment)
                done = [head_id for head_id in due if head_id not in waiting]
                left = await session.execute(
                    select(ArtifactGrant).where(
                        ArtifactGrant.head_id.in_(done), ArtifactGrant.owner_user_id == user_id
                    )
                )
                await _forget(session, None, list(left.scalars()), reason=OWNER_REMOVED)
            settled += len(done)
        except Exception as error:
            log.warning("artifacts.departure_not_settled", org=org_id, error=str(error)[:200])
    return settled


async def forget_member(
    session: AsyncSession,
    by: Principal | None,
    org_id: str,
    user_id: str,
    *,
    project_id: str | None = None,
) -> int:
    """What a membership that just ended takes with it, in the same transaction; how many grants went.
    Called by every path that removes a membership (an administrator's gesture, a sign-in whose identity
    provider no longer maps the organisation), after the row is gone.

    - A person who no longer holds a role in the organisation is answered 404 on their own artifacts
      (`person_artifacts.owned_head`). Nothing they shared changes hands or stops being shared yet: it is
      dated (`owner_left_at`), its readers go on reading for `person_artifacts.HELD_FOR_DAYS`, and coming
      back within that time leaves it as it was. Past it, `settle_departures`. What runs in their name (the
      schedules and delegations of their artifacts) stops now.
    - A person who is no longer a member at any level is named by no grant (`member_removed`): added back
      later, they do not find what was shared with whoever they were. Their private records of the
      organisation's artifacts go, and the shared records they wrote last are pseudonymised (S97-09b, ADR 0314
      §9, `artifact_records.forget_member`).

    The person's artifacts stay theirs, kept, until their data is erased (S95-08); a copy of a work item's
    output for thirty days from here (`person_artifacts.purge_left_copies`), in case they come back. `by` is
    who ended the membership, `None` for a sign-in; `project_id` the project whose membership it was, `None`
    for the organisation's. A role in a project that ends later does not start either time again.
    Each grant leaves its `artifact.unshare` row."""
    await session.flush()
    async with in_platform_scope(session):
        levels = list(
            (
                await session.execute(
                    select(Membership.project_id).where(
                        Membership.org_id == org_id, Membership.user_id == user_id
                    )
                )
            ).scalars()
        )
        ended: list[tuple[Any, str]] = []
        if not levels:
            named = and_(ArtifactGrant.subject_type == "user", ArtifactGrant.subject == user_id)
            ended.append((named, MEMBER_REMOVED))
        # Every head of both at once, by id: held one kind after the other, an erasure that meets this one
        # in between would hold what it wants and want what it holds.
        touched = await session.execute(
            select(ArtifactGrant.head_id)
            .where(ArtifactGrant.org_id == org_id, or_(*(naming for naming, _ in ended), false()))
            .distinct()
        )
        theirs: list[str] = []
        if None not in levels:
            await person_artifacts.copies_held_for_their_owner(session, org_id, user_id)  # work items first
            theirs = await person_artifacts.heads_held_by(session, org_id, user_id)
        await person_artifacts.lock_heads(session, [*touched.scalars(), *theirs])
        await person_artifacts.stop_what_runs_as(session, theirs)
        if project_id is None:
            await person_artifacts.owner_left(session, theirs, utcnow())
        gone = 0
        for naming, reason in ended:
            grants = await session.execute(
                select(ArtifactGrant).where(ArtifactGrant.org_id == org_id, naming)
            )
            gone += await _forget(session, by, list(grants.scalars()), reason=reason)
        if not levels:  # ADR 0314 §9: their private records go, and the shared ones they wrote name nobody
            await artifact_records.forget_member(session, org_id, user_id)
    return gone
