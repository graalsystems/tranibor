# SPDX-License-Identifier: Apache-2.0
"""An artifact is shared by grant (S95-06, ADR 0295 §7, §9, §10 and §11): sharing, unsharing, publishing.

The owner's three gestures on who reads an artifact, each on a head `person_artifacts.owned_head` handed
over, each asking `artifact_access.owns` again, each leaving one audit row that names the head and never a
content:

- **share** adds one grant to a person, a group, a project or the organisation (`viewer`, the only role).
  The first share publishes: `published_version` becomes the latest version (or the one asked for), and
  the artifact is kept (§6). A share asked again changes nothing, and tells nobody twice.
- **unshare** removes one grant; the reader is answered 404 at their next request. Removing the last one
  clears `published_version`: nothing is published to nobody, and the next share publishes again.
- **publish** moves `published_version` while someone reads it. A version written after sharing is its
  owner's alone until then.

The organisation decides what may be shared (`artifacts.sharing`, `artifact_policy`), on every share and
every publish: nothing under `off`; never a restricted revision under `not_restricted`; under `all` a
restricted revision only with `confirm_restricted`, the second confirmation, which the refusal (409,
`restricted_confirmation_required`) asks for by naming the restricted sources of the revision's provenance.

Who may be named: a member of the organisation, by their id or their address; one of the organisation's own
groups (ADR 0160) or a group the owner carries; a project of the organisation the owner reads, never a
personal space; the organisation. Anything else is answered the same way whether it does not exist or the
owner may not see it. Who then HOLDS a grant is `artifact_access.subjects`, the rule of knowledge grants.

Sharing with a person queues one personal notice (`artifact_shared`, ADR 0246): a reference and a link,
never the title or the content. A group, a project or the organisation is not told member by member.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from fastapi import status as http
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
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
)
from ..db.models.artifact_sharing import SUBJECT_TYPES, VIEWER
from ..db.session import in_platform_scope
from ..errors import ApiError, conflict, not_found, unprocessable
from ..rbac import Permission, Principal
from ..tenant_host import org_base_url
from . import artifact_access, artifact_policy, person_artifacts, personal_notices
from .human_groups import groups_for_org
from .personal_spaces import listed as not_a_personal_space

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
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True, slots=True)
class Shown:
    """A grant as its owner reads it: with the name a person reads for its subject."""

    grant: ArtifactGrant
    display: str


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


def _allowed(setting: ArtifactSharing, revision: ArtifactRecord, *, confirmed: bool) -> None:
    """Refuses what the organisation does not let be shared, and a restricted revision nobody confirmed."""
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
    if revision.restricted and not confirmed:
        raise conflict(
            f"version {revision.version} was written after a restricted read: its readers get what it "
            "says, whatever their own rights at the source. Confirm with `confirm_restricted`",
            extra={
                "code": CONFIRMATION_REQUIRED,
                "version": revision.version,
                "restricted_sources": restricted_sources(revision),
            },
        )


# -- who may be named ---------------------------------------------------------------------------------------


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
    """The (type, subject) to store, or a 422 that says the same of what does not exist and of what the
    owner may not see."""
    org = organisation.slug
    named = (subject or "").strip()
    if subject_type not in SUBJECT_TYPES:
        raise unprocessable(f"unknown subject type `{subject_type}`: one of {', '.join(SUBJECT_TYPES)}")
    if subject_type == "org":
        if named and named not in (organisation.id, organisation.slug):
            raise unprocessable(f"unknown organisation: {named}")
        return "org", organisation.id
    if not named:
        raise unprocessable(f"a `{subject_type}` grant names its subject")
    if subject_type == "user":
        if "@" in named and not _EMAIL.match(named):
            raise unprocessable(f"`{named}` is not an e-mail address")
        member = (
            await _member(session, organisation, named)
            if principal.can(Permission.MEMBER_READ, org)
            else None
        )
        if member is None:
            raise unprocessable(f"unknown member in {org}: {named}")
        if member.id == principal.user_id:
            raise unprocessable("an artifact is not shared with its owner: you already read it")
        return "user", member.id
    if subject_type == "project":
        project = (
            await session.execute(
                select(Project.slug).where(
                    Project.org_id == organisation.id, Project.slug == named, not_a_personal_space()
                )
            )
        ).scalar_one_or_none()
        if project is None or not principal.can(Permission.PROJECT_READ, org, named):
            raise unprocessable(f"unknown project in {org}: {named}")
        return "project", named
    own = (
        await session.execute(
            select(OrgGroup.id).where(OrgGroup.org_id == organisation.id, OrgGroup.slug == named)
        )
    ).first()
    if own is None and named not in groups_for_org(principal.groups, org):
        raise unprocessable(f"unknown group in {org}: {named}")
    return "group", named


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
    """One notice for the person a grant names, keyed on the grant (ADR 0246): never fails the share."""
    base = await org_base_url(organisation.slug)
    await personal_notices.queue(
        session,
        org_id=head.org_id,
        user_id=grant.subject,
        kind=personal_notices.ARTIFACT_SHARED,
        reference=grant.id,
        payload=personal_notices.shared_artifact_of(
            artifact_id=head.id, grant_id=grant.id, url=f"{base}/artifacts/{head.id}"
        ),
    )


async def share(
    session: AsyncSession,
    head: ArtifactHead,
    principal: Principal,
    *,
    subject_type: str,
    subject: str | None = None,
    version: int | None = None,
    confirm_restricted: bool = False,
) -> tuple[ArtifactGrant, bool]:
    """The owner shares the artifact with one subject; the grant, and whether this call made it.

    The first share publishes `version`, or the latest, and keeps the artifact. A later one adds a reader
    of the version already published (409 `already_published` for another `version`: publishing is its own
    gesture). Every share of a restricted version takes the second confirmation. A share asked again
    answers the grant that exists: no second row, no second audit row, no second notice."""
    _the_owners(principal, head)
    await person_artifacts.lock_head(session, head)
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
    _allowed(setting, revision, confirmed=confirm_restricted)
    kind, named = await _checked_subject(session, principal, organisation, subject_type, subject)
    for grant in held:
        if (grant.subject_type, grant.subject) == (kind, named):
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
        role=VIEWER,
        created_by=principal.email or principal.user_id,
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
    await person_artifacts.keep_head(session, head, principal, why="shared")
    await audit(
        session,
        principal,
        "artifact.share",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        grant=grant.id,
        subject_type=kind,
        subject=named,
        version=revision.version,
        published=first,
        restricted=bool(revision.restricted),
        restricted_confirmed=bool(revision.restricted and confirm_restricted),
    )
    if kind == "user":
        await _tell(session, organisation, head, grant)
    return grant, True


async def unshare(session: AsyncSession, head: ArtifactHead, principal: Principal, grant_id: str) -> None:
    """The owner removes one grant: its subject is answered 404 at the next request. 404 for a grant this
    artifact does not have. Removing the last one clears `published_version`. Nobody is told."""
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
) -> bool:
    """The owner moves `published_version` to `version`, which its readers read from the next request;
    whether this call moved it (the version already published changes nothing and leaves no audit row).
    409 `not_shared` for an artifact nobody reads: sharing is what publishes first. The organisation's rule
    and the second confirmation are a share's."""
    _the_owners(principal, head)
    await person_artifacts.lock_head(session, head)
    if not await _grants(session, head):
        raise conflict(
            "this artifact is shared with nobody: share it, and its latest version is published",
            extra={"code": NOT_SHARED},
        )
    revision = await person_artifacts.revision_of(session, head, version)
    _allowed(await artifact_policy.sharing(session, head.org_id), revision, confirmed=confirm_restricted)
    previous = head.published_version
    if previous == version:
        return False
    await person_artifacts.set_published(session, head, version)
    await audit(
        session,
        principal,
        "artifact.publish",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        version=version,
        previous=previous,
        restricted=bool(revision.restricted),
        restricted_confirmed=bool(revision.restricted and confirm_restricted),
    )
    return True


# -- what a deletion elsewhere takes with it ----------------------------------------------------------------


async def forget_group(session: AsyncSession, org_id: str, group: str) -> int:
    """Removes the grants that name a group of the organisation that is being deleted (ADR 0160), so that a
    group created later under the same name does not inherit its readings; how many went. At the platform
    scope: the grants are their owners', and the administrator who deletes the group reads none of them."""
    async with in_platform_scope(session):
        gone = await session.execute(
            delete(ArtifactGrant).where(
                ArtifactGrant.org_id == org_id,
                ArtifactGrant.subject_type == "group",
                ArtifactGrant.subject == group,
            )
        )
    return int(gone.rowcount or 0)  # type: ignore[attr-defined]
