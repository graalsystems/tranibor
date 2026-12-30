# SPDX-License-Identifier: Apache-2.0
"""A work item's output shared with people who do not read the work item (S95-11, ADR 0295 §14).

The one place that decides who may do it, and the one that goes from a work item to the artifacts copied from
it. What is shared is a COPY: the person who shares holds an artifact of their own (`person_artifacts`), whose
revision is the work item's at the version they chose, its bytes under the artifact's own key. Nobody who
reads the copy gains anything on the work item, and the work item's own artifact stays the project's.

**Who.** A person (no machine account) who reads the work item now, by the function that serves its artifacts
(`work_item_access.readable_item`: 404 and 403 are that route's own), with a role in the organisation itself:
an artifact is held by a member of the organisation, and a role in one project is not that. Asked at the
share, and again by `artifact_grants` at every later share and publish of the copy.

**What its readers are told** of where it comes from is written in the copy (`person_artifacts.copy_output`):
"an output of a ticket", by the output's name. Which ticket is its OWNER's to read, while they read it:
`sources_of`, which the routes put in the owner's view and never in a reader's.

**Versions.** The work item's and the copy's are numbered apart (an owner may share version 2, then 5: the
copy's 1 and 2). Every refusal and every answer of this module speaks the work item's.

Everything that is refused is refused before a byte is copied (`artifact_grants.refuse_before_copying`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStore, ObjectStoreError

from ..db.models import ArtifactRecord, Organization, Project, WorkItem
from ..errors import ApiError, conflict, forbidden, not_found, unprocessable, upstream
from ..rbac import Principal
from . import artifact_grants, person_artifacts, work_item_access
from .artifacts import content_or_conflict, revision
from .output_publications import ByWorkflow
from .person_artifacts import ArtifactRefusedError, Listed

#: The codes of the refusals that are this module's, for a dialog that names the reason.
NOT_A_PERSON = "not_a_person"
ORGANISATION_ROLE_REQUIRED = "organisation_role_required"
NOT_FROM_A_WORK_ITEM = "not_from_a_work_item"
VERSIONS_DISAGREE = "versions_disagree"


@dataclass(frozen=True, slots=True)
class Share:
    """What one gesture shares: the subject, the version of the work item's output, the confirmation, and the
    grant's role (S97-09c; `None` for a viewer, or the role a grant that exists holds)."""

    subject_type: str
    subject: str | None = None
    version: int | None = None
    confirm_restricted: bool = False
    role: str | None = None


@dataclass(frozen=True, slots=True)
class Mine:
    """The caller's own share of one output: their artifact, the work item's version its readers read, and
    whether they read nothing because the work item was marked since."""

    artifact_id: str
    published_version: int | None
    suspended: bool


@dataclass(frozen=True, slots=True)
class SourceNow:
    """Where a copy comes from, as its owner is told: the work item itself only while they read it."""

    output: str
    #: The work item's versions: the one the latest copy holds, the one the readers read, the latest.
    version: int | None
    published_version: int | None
    suspended: bool
    readable: bool = False
    work_item_id: str | None = None
    key: str | None = None
    title: str | None = None
    project: str | None = None
    latest_version: int | None = None


def _refused(refusal: ArtifactRefusedError) -> ApiError:
    """A version that no copy is made of, or one more than a person holds: 422, with why."""
    return unprocessable(str(refusal), extra={"code": refusal.code})


async def _organisation_of(session: AsyncSession, principal: Principal, item: WorkItem) -> Organization:
    """The organisation of the work item, for a person who may hold an artifact there. Asked once they are
    known to read the work item: whoever does not is told nothing of this."""
    if principal.kind != "user":
        raise _forbidden("a machine account shares no output: a person does, in their own name", NOT_A_PERSON)
    project = await session.get(Project, item.project_id)
    organisation = await session.get(Organization, project.org_id) if project is not None else None
    if organisation is None:
        raise not_found("Work item", item.id)
    if organisation.slug not in principal.org_roles:
        raise _forbidden(
            "a shared output is held by a member of the organisation, and you only hold a role in a project "
            "of it: ask an administrator for a role in the organisation",
            ORGANISATION_ROLE_REQUIRED,
        )
    return organisation


def _forbidden(detail: str, code: str) -> ApiError:
    refusal = forbidden(detail)
    return ApiError(refusal.status_code, refusal.title, detail, extra={"code": code})


async def _chosen(session: AsyncSession, item: WorkItem, ref: str, version: int | None) -> ArtifactRecord:
    """The revision of the work item `ref` names (`name`, `name@version`), or `name` at `version`: the two
    say the same when both name one (422)."""
    name, _, at = ref.partition("@")
    if version is not None and at and at != str(version):
        raise unprocessable(
            f"`{ref}` and `version: {version}` name two versions", extra={"code": VERSIONS_DISAGREE}
        )
    return await revision(session, item.id, ref if version is None else f"{name}@{version}")


async def _mine(session: AsyncSession, listed: Sequence[Listed]) -> dict[str, Mine]:
    """By artifact id, what the owner's share of each copy is worth now."""
    heads = [each.head for each in listed]
    versions = await person_artifacts.copied_versions(session, heads)
    marked = await work_item_access.marks(
        session, [head.source_work_item_id for head in heads if head.source_work_item_id]
    )
    found: dict[str, Mine] = {}
    for each in listed:
        head = each.head
        source_version, restricted = versions[head.id].get(head.published_version or 0, (None, False))
        published = source_version if each.shared else None
        found[head.id] = Mine(
            artifact_id=head.id,
            published_version=published,
            suspended=published is not None
            and marked.get(head.source_work_item_id or "", True)
            and not restricted,
        )
    return found


async def shares_of(session: AsyncSession, principal: Principal, item_id: str) -> dict[str, Mine]:
    """By output name, the caller's own shares of the outputs of a work item they read. Never that another
    person shares one: its owner alone is told who reads an artifact (ADR 0295 §9)."""
    if principal.kind != "user":
        return {}
    heads = await person_artifacts.copies_of(session, principal, item_id)
    listed = [each for each in await person_artifacts.shown_all(session, heads) if each.shared]
    mine = await _mine(session, listed) if listed else {}
    return {each.head.name: mine[each.head.id] for each in listed}


async def share_output(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    item_id: str,
    ref: str,
    share: Share,
    *,
    by: ByWorkflow | None = None,
) -> tuple[str, bool]:
    """Shares one output of a work item with one subject; the id of the caller's artifact, and whether this
    call made the grant.

    The first share copies the version asked for (the latest without one) and publishes it. While it is
    shared, another share adds a reader of the version already published: 409 `already_published` for
    another one, which `publish_version` publishes. `by`: a workflow shares, for `principal` (S95-12)."""
    item = await work_item_access.readable_item(session, principal, item_id)
    organisation = await _organisation_of(session, principal, item)
    project = await session.get(Project, item.project_id)
    if project is not None and project.app_person_id is not None:
        raise _forbidden("nothing of a person's own app is published beyond it", "personal_app")
    await work_item_access.hold_for_a_copy(session, item.id)
    asked = await _chosen(session, item, ref, share.version)
    held = [
        each
        for each in await person_artifacts.shown_all(
            session, await person_artifacts.copies_of(session, principal, item.id)
        )
        if each.head.name == asked.name and each.shared
    ]
    now = (await _mine(session, held))[held[0].head.id] if held else None
    published = now.published_version if now else None
    names_a_version = share.version is not None or "@" in ref
    if published is not None and names_a_version and asked.version != published:
        raise conflict(
            f"version {published} of this output is the one you published: publish version {asked.version} "
            f"with `POST /artifacts/{held[0].head.id}/publish`, then share",
            extra={
                "code": artifact_grants.ALREADY_PUBLISHED,
                "published_version": published,
                "artifact_id": held[0].head.id,
            },
        )
    if held and published is not None:
        head = held[0].head
        copied = await person_artifacts.revision_of(session, head, head.published_version or 0)
        candidate = await artifact_grants.candidate_of(session, copied, item, version=published)
    else:
        _refuse_what_is_not_shared(asked)
        candidate = await artifact_grants.candidate_of(session, asked, item)
    await artifact_grants.refuse_before_copying(
        session,
        organisation.id,
        principal,
        candidate,
        subject=(share.subject_type, share.subject),
        names_a_version=names_a_version,
        confirm_restricted=share.confirm_restricted,
    )
    fresh: person_artifacts.Copied | None = None
    try:
        async with session.begin_nested():  # the copy and its share, or neither
            if held and published is not None:
                head, version = held[0].head, held[0].head.published_version
                await _put_back(session, store, item, held[0])
            else:
                fresh = await _copy(session, store, principal, item, asked)
                head, version = fresh.head, fresh.revision.version
            _, made = await artifact_grants.share(
                session,
                head,
                principal,
                subject_type=share.subject_type,
                subject=share.subject,
                version=version,
                confirm_restricted=share.confirm_restricted,
                by=by,
                role=share.role,
            )
    except Exception:
        if fresh is not None:
            await person_artifacts.forget_bytes(session, store, fresh)
        raise
    return head.id, made


def _refuse_what_is_not_shared(row: ArtifactRecord) -> None:
    try:
        person_artifacts.refuse_what_is_not_shared(row)
    except ArtifactRefusedError as refusal:
        raise _refused(refusal) from refusal


async def _copy(
    session: AsyncSession, store: ObjectStore, principal: Principal, item: WorkItem, row: ArtifactRecord
) -> person_artifacts.Copied:
    """The copy of a revision of the work item, restricted as the work item is now. Its own mark may be seen
    by nobody else: the caller reads the work item, and confirmed it."""
    try:
        return await person_artifacts.copy_output(
            session,
            store,
            row,
            owner_user_id=principal.user_id,
            work_item_id=item.id,
            restricted=bool(item.restricted_knowledge),
        )
    except ArtifactRefusedError as refusal:
        raise _refused(refusal) from refusal
    except ObjectStoreError as error:
        raise upstream("object-store", "the copy could not be written; nothing was shared") from error


async def _revision_or_none(session: AsyncSession, item_id: str, ref: str) -> ArtifactRecord | None:
    try:
        return await revision(session, item_id, ref)
    except ApiError:
        return None


async def _put_back(session: AsyncSession, store: ObjectStore, item: WorkItem, listed: Listed) -> None:
    """Writes the file of the published copy again when the store no longer has it, from the version of the
    work item it copies: one more reader is not given an artifact that cannot be read."""
    head, version = listed.head, listed.head.published_version
    await person_artifacts.lock_head(session, head)  # which reads it again
    copied = await person_artifacts.revision_of(session, head, version or 0)
    try:
        if not await person_artifacts.misses_its_file(store, copied):
            return
        # Its ticket may have lost that version to a retention, and given the number to another content.
        source = await _revision_or_none(session, item.id, f"{head.name}@{copied.source_version}")
        if source is None or source.digest != copied.digest:
            raise conflict(
                f"the file of version {copied.source_version} is no longer in the object store, and the "
                "ticket does not hold that version any more: publish another one"
            )
        await person_artifacts.put_back(store, copied, await content_or_conflict(store, source))
    except ObjectStoreError as error:
        raise upstream("object-store", "the copy could not be written; nothing was shared") from error


async def publish_version(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    artifact_id: str,
    version: int,
    *,
    confirm_restricted: bool = False,
    by: ByWorkflow | None = None,
) -> str:
    """The owner of a copy publishes `version` of the WORK ITEM's output: it is copied as the artifact's next
    revision, and its readers read it from the next request. Their artifact's id, which a door checked.

    422 `not_from_a_work_item` for an artifact an assistant wrote; 409 `not_shared` for one nobody reads;
    403 `source_not_readable` once the owner no longer reads the work item; 404 for a version it does not
    have; then what any publish refuses."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    if head.source_work_item_id is None:
        raise unprocessable(
            "this artifact is not a copy of a ticket's output: publish one of its own versions (`version`)",
            extra={"code": NOT_FROM_A_WORK_ITEM},
        )
    item = await artifact_grants.source_now(session, head, principal)
    if item is None:
        raise not_found("Artifact", artifact_id)
    await _organisation_of(session, principal, item)
    if not (await person_artifacts.shown(session, head)).shared:
        raise artifact_grants.shared_with_nobody()
    await work_item_access.hold_for_a_copy(session, item.id)
    row = await revision(session, item.id, f"{head.name}@{version}")
    _refuse_what_is_not_shared(row)
    await artifact_grants.refuse_before_copying(
        session,
        head.org_id,
        principal,
        await artifact_grants.candidate_of(session, row, item),
        subject=None,
        confirm_restricted=confirm_restricted,
    )
    copied: person_artifacts.Copied | None = None
    try:
        async with session.begin_nested():  # the copy and its publication, or neither
            copied = await _copy(session, store, principal, item, row)
            await artifact_grants.publish(
                session,
                copied.head,
                principal,
                version=copied.revision.version,
                confirm_restricted=confirm_restricted,
                by=by,
            )
    except Exception:
        if copied is not None:
            await person_artifacts.forget_bytes(session, store, copied)
        raise
    return copied.head.id


async def sources_of(
    session: AsyncSession, principal: Principal, listed: Sequence[Listed]
) -> dict[str, SourceNow]:
    """By artifact id, where each copy among these artifacts of the CALLER comes from; nothing for one an
    assistant wrote. The work item is named while the caller reads it, asked now, once per work item: an
    owner who lost the project keeps their copy and its versions' numbers, and is told no more of it."""
    copies = [each for each in listed if each.head.source_work_item_id is not None]
    if not copies:
        return {}
    items: dict[str, WorkItem] = {}
    for item_id in sorted({each.head.source_work_item_id or "" for each in copies}):
        item = await work_item_access.reads_now(session, principal, item_id)
        if item is not None:
            items[item_id] = item
    latest = await _latest_versions(session, list(items))
    projects = await _project_slugs(session, {item.project_id for item in items.values()})
    mine = await _mine(session, copies)
    versions = await person_artifacts.copied_versions(session, [each.head for each in copies])
    found: dict[str, SourceNow] = {}
    for each in copies:
        head, of_it = each.head, mine[each.head.id]
        held = versions[head.id].get(each.version or 0, (None, False))[0]
        item = items.get(head.source_work_item_id or "")
        found[head.id] = SourceNow(
            output=head.name,
            version=held,
            published_version=of_it.published_version,
            suspended=of_it.suspended,
            readable=item is not None,
            work_item_id=item.id if item else None,
            key=item.tracker_key if item else None,
            title=item.title if item else None,
            project=projects.get(item.project_id) if item else None,
            latest_version=latest.get((item.id, head.name)) if item else None,
        )
    return found


async def _latest_versions(session: AsyncSession, item_ids: list[str]) -> dict[tuple[str, str], int]:
    """The latest version of each output of these work items, which the caller reads."""
    if not item_ids:
        return {}
    rows = await session.execute(
        select(ArtifactRecord.work_item_id, ArtifactRecord.name, func.max(ArtifactRecord.version))
        .where(ArtifactRecord.work_item_id.in_(item_ids))
        .group_by(ArtifactRecord.work_item_id, ArtifactRecord.name)
    )
    return {(item_id or "", name): int(version) for item_id, name, version in rows.tuples()}


async def _project_slugs(session: AsyncSession, project_ids: set[str]) -> dict[str, str]:
    if not project_ids:
        return {}
    rows = await session.execute(select(Project.id, Project.slug).where(Project.id.in_(sorted(project_ids))))
    return {project_id: slug for project_id, slug in rows.tuples()}  # noqa: C416 - a result has `keys()`
