# SPDX-License-Identifier: Apache-2.0
"""The artifacts a person holds (S95-02, ADR 0295 §2, §3, §6 and §8): heads, their revisions, their keeping
(S95-04) and their erasure.

A person's output has a head (`ArtifactHead`: its name, its layout, the discussion that first wrote it) and
revisions, which are rows of `artifacts` recorded by the rules of any revision (`services.artifacts`, ADR
0049): an inline value in the row, a file's bytes in the object store under
`orgs/<org>/people/<user>/artifacts/<head>/<sha256>`, the plain sha256 recomputed on every read, a version
per distinct content, a row that never changes.

It is its owner's alone. A head is only ever handed to a caller by `readable_head`, `list_heads` and
`heads_of_conversation`, which ask `artifact_access.readable`; the other reads take the head they returned.
No route and no other service selects a head or a head's revisions (`tests/architecture/
test_person_artifacts_are_read_through_one_function.py`). On PostgreSQL the database says the same: a
restrictive policy shows a head and its revisions to their owner's session and to the platform scope. The
session that writes or reads therefore names the owner (`name_the_user`, as a request's does) or is the
platform's.

It lives as long as the discussion that wrote it: `erase_of_conversation` is called where a discussion is
erased (a person's deletion, the retention loop, the erasures by user and by subject), bytes first and rows
after. A head whose `kept_at` is set is left. Keeping is its owner's gesture (S95-04, §6): `keep_head` sets
`kept_at`, `unkeep_head` clears it while the discussion still exists, and refuses once it is gone, since the
artifact would then belong to nothing and never be erased.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
from tranibor_adapters.storage import ObjectStore, ObjectStoreError
from tranibor_contracts import (
    ARTIFACT_NAME_PATTERN,
    ARTIFACT_TYPES,
    CHECKED_TYPES,
    DIFF_ARTIFACT,
    RESERVED_ARTIFACT_NAMES,
    artifact_digest,
    inline_bytes,
)
from tranibor_core import utcnow

from ..audit import record as audit
from ..db.models import AgentSessionRecord, ArtifactHead, ArtifactRecord, Organization
from ..errors import ApiError, conflict, not_found, upstream
from ..keyset import keyset_page
from ..logging import get_logger
from ..rbac import Principal
from ..schemas import PageMeta
from . import artifact_access
from .artifacts import SAVED_BY_ASSISTANT, record_for_head

if TYPE_CHECKING:  # `deps` imports the services
    from ..deps import Page

log = get_logger("tranibor.person_artifacts")

#: How many outputs one discussion holds, and the size of one revision in bytes (ADR 0295 §6).
MAX_HEADS = 50
MAX_REVISION_BYTES = 10 * 1024 * 1024
#: How an output is laid out: a fact of display, not a type (ADR 0295 §4).
LAYOUTS = ("document", "slides", "sheet")
TITLE_CHARS = 300
#: Types that say what a ticket's value is, or that the platform measures: never a person's output.
_NOT_A_PERSONS = CHECKED_TYPES | {DIFF_ARTIFACT}
_NAME = re.compile(ARTIFACT_NAME_PATTERN)


class ArtifactRefusedError(ValueError):
    """A write that is not recorded, and why: `code` is `name`, `type`, `layout`, `content`, `too_large` or
    `too_many`, the message is a sentence for whoever asked (a tool's answer, a route's 4xx)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class BytesNotErasedError(ApiError):
    """The object store would not delete a file: nothing was erased, the caller asks again (502)."""

    def __init__(self) -> None:
        problem = upstream(
            "object-store", "the files of the artifacts could not be deleted; nothing was erased"
        )
        super().__init__(problem.status_code, problem.title, problem.detail, type_=problem.type)


@dataclass(frozen=True, slots=True)
class Listed:
    """A head as a listing shows it: with what its latest revision is, never its content."""

    head: ArtifactHead
    version: int | None = None
    type: str | None = None
    media_type: str | None = None
    size: int | None = None
    written_at: datetime | None = None
    #: Whether that latest revision is restricted (ADR 0295 §10); an earlier one may not be.
    restricted: bool = False
    #: Whether the discussion that first wrote it still exists (`origin` outlives it, ADR 0295 §2).
    origin_exists: bool = False


def storage_key(org_id: str, user_id: str, head_id: str, digest: str) -> str:
    """Where the bytes of a person's file output are kept (ADR 0295 §2): content-addressed, like a work
    item's (ADR 0049 §3), under the person and the output's head."""
    return f"orgs/{org_id}/people/{user_id}/artifacts/{head_id}/{digest.removeprefix('sha256:')}"


# -- writing ------------------------------------------------------------------------------------------------


def _checked_bytes(name: str, type_: str, layout: str | None, content: Any, data: bytes | None) -> bytes:
    """The bytes the revision is hashed over and served as, once the write is one a person's output takes."""
    if not _NAME.fullmatch(name) or name in RESERVED_ARTIFACT_NAMES:
        raise ArtifactRefusedError("name", f"artifact name `{name}` refused: {ARTIFACT_NAME_PATTERN}")
    if type_ not in ARTIFACT_TYPES or type_ in _NOT_A_PERSONS:
        offered = ", ".join(sorted(set(ARTIFACT_TYPES) - _NOT_A_PERSONS))
        raise ArtifactRefusedError("type", f"artifact type `{type_}` refused: one of {offered}")
    if layout is not None and layout not in LAYOUTS:
        raise ArtifactRefusedError("layout", f"layout `{layout}` refused: one of {', '.join(LAYOUTS)}")
    if ARTIFACT_TYPES[type_].inline:
        if data is not None or content is None:
            raise ArtifactRefusedError("content", f"a `{type_}` artifact is a value (`content`), not bytes")
        if type_ == "markdown" and not isinstance(content, str):
            raise ArtifactRefusedError("content", "a `markdown` artifact is text")
        try:
            raw = inline_bytes(content)
        except (TypeError, ValueError) as error:
            raise ArtifactRefusedError("content", f"a `{type_}` artifact is JSON: {error}") from error
    else:
        if content is not None or data is None:
            raise ArtifactRefusedError("content", f"a `{type_}` artifact is a file (`data`), not a value")
        raw = bytes(data)
    if not raw:
        raise ArtifactRefusedError("content", "an artifact has a content: this one is empty")
    if len(raw) > MAX_REVISION_BYTES:
        limit = MAX_REVISION_BYTES // 1048576
        raise ArtifactRefusedError(
            "too_large", f"a revision is at most {limit} MiB: this one is {len(raw)} bytes"
        )
    return raw


async def _named(session: AsyncSession, owner_user_id: str, origin: str, name: str) -> ArtifactHead | None:
    return (
        await session.execute(
            select(ArtifactHead).where(
                ArtifactHead.owner_user_id == owner_user_id,
                ArtifactHead.origin == origin,
                ArtifactHead.name == name,
            )
        )
    ).scalar_one_or_none()


async def _head_for_write(
    session: AsyncSession,
    *,
    org_id: str,
    owner_user_id: str,
    origin: str,
    name: str,
    layout: str | None,
    title: str | None,
) -> ArtifactHead:
    """The head of this name in this discussion, created on the first write. Two first writes that race keep
    one: the unique constraint decides."""
    head = await _named(session, owner_user_id, origin, name)
    if head is not None:
        if layout is not None:
            head.layout = layout
        if title is not None:
            head.title = title[:TITLE_CHARS]
        return head
    held = (
        await session.execute(
            select(func.count())
            .select_from(ArtifactHead)
            .where(ArtifactHead.owner_user_id == owner_user_id, ArtifactHead.origin == origin)
        )
    ).scalar_one()
    if held >= MAX_HEADS:
        raise ArtifactRefusedError(
            "too_many", f"this discussion already holds {held} artifacts, its maximum: write to one of them"
        )
    head = ArtifactHead(
        org_id=org_id,
        owner_user_id=owner_user_id,
        origin=origin,
        name=name,
        layout=layout,
        title=title[:TITLE_CHARS] if title is not None else None,
    )
    try:
        async with session.begin_nested():
            session.add(head)
            await session.flush()
    except IntegrityError:
        raced = await _named(session, owner_user_id, origin, name)
        if raced is None:
            raise
        return raced
    return head


async def write_revision(  # noqa: PLR0913 - what a revision is, keyword-only
    session: AsyncSession,
    store: ObjectStore,
    *,
    org_id: str,
    owner_user_id: str,
    origin: str,
    name: str,
    type_: str,
    content: Any = None,
    data: bytes | None = None,
    layout: str | None = None,
    title: str | None = None,
    provenance: dict[str, Any] | None = None,
    restricted: bool = False,
) -> tuple[ArtifactHead, ArtifactRecord]:
    """Writes one revision of the output `name` of the discussion `origin`, for its owner; the head is created
    on the first write. An inline type (`markdown`, `json`) takes `content`, a file type takes `data`.

    The same content as the head's latest revision makes no new version and answers that revision; a
    different one makes the next. `layout` and `title` are the head's: given, they replace what it had.
    `provenance` and `restricted` are what the new revision records of where it comes from (S95-05, ADR 0295
    §10; `artifact_provenance.snapshot` for a discussion's): data the caller gives, none for a write outside
    a discussion. They are kept on a new row only: a content written again answers the revision it already
    is, with the snapshot taken when that one was written.
    Refused (`ArtifactRefusedError`, nothing written): a name, a type or a layout that is not one, a content
    that is not its type, more than `MAX_REVISION_BYTES`, or a 51st output in the discussion. A store that
    refuses the bytes raises `ObjectStoreError` and leaves no head behind.

    The session names the owner or is the platform's (see the module's note on PostgreSQL)."""
    raw = _checked_bytes(name, type_, layout, content, data)
    entry = ARTIFACT_TYPES[type_]
    digest = artifact_digest(raw)
    async with session.begin_nested():  # a store that refuses takes the head it would have created with it
        head = await _head_for_write(
            session,
            org_id=org_id,
            owner_user_id=owner_user_id,
            origin=origin,
            name=name,
            layout=layout,
            title=title,
        )
        previous = await latest_of(session, head)
        if previous is not None and previous.digest == digest:
            await session.flush()
            return head, previous
        key = url = None
        if not entry.inline:
            key = storage_key(org_id, owner_user_id, head.id, digest)
            url = await store.put(key, raw, entry.media_type)
        row = await record_for_head(
            session,
            org_id=org_id,
            head_id=head.id,
            name=name,
            type_=type_,
            digest=digest,
            size=len(raw),
            producer=f"{SAVED_BY_ASSISTANT}{origin}",
            content=content if entry.inline else None,
            key=key,
            url=url,
            provenance=provenance,
            restricted=restricted,
        )
        head.updated_at = utcnow()  # what the listing sorts on: the last write
        await session.flush()
    return head, row


# -- reading ------------------------------------------------------------------------------------------------


async def _still_a_member(session: AsyncSession, principal: Principal, head: ArtifactHead) -> bool:
    organisation = await session.get(Organization, head.org_id)
    return organisation is not None and organisation.slug in principal.org_roles


async def readable_head(session: AsyncSession, principal: Principal, head_id: str) -> ArtifactHead:
    """The head `principal` may read, in an organisation they still belong to; 404 otherwise, as if it did
    not exist. The only way a route gets a head by its id."""
    head = await session.get(ArtifactHead, head_id)
    if (
        head is None
        or not artifact_access.readable(principal, head)
        or not await _still_a_member(session, principal, head)
    ):
        raise not_found("Artifact", head_id)
    return head


async def list_heads(
    session: AsyncSession,
    principal: Principal,
    page: Page,
    *,
    conversation: str | None = None,
    kept: bool | None = None,
) -> tuple[list[Listed], PageMeta]:
    """One page of the heads `principal` reads, the last written first (ADR 0206); `conversation` keeps those
    one discussion wrote, `kept` those the person kept (`True`) or did not (`False`). Each comes with what its
    latest revision is."""
    organisations = select(Organization.id).where(Organization.slug.in_(sorted(principal.org_roles)))
    query = select(ArtifactHead).where(
        ArtifactHead.owner_user_id == principal.user_id, ArtifactHead.org_id.in_(organisations)
    )
    if conversation is not None:
        query = query.where(ArtifactHead.origin == conversation)
    if kept is not None:
        query = query.where(ArtifactHead.kept_at.is_not(None) if kept else ArtifactHead.kept_at.is_(None))

    async def keep(heads: list[ArtifactHead]) -> list[ArtifactHead]:
        return [head for head in heads if artifact_access.readable(principal, head)]

    heads, meta = await keyset_page(
        session, query, sort=ArtifactHead.updated_at, tiebreak=ArtifactHead.id, page=page, keep=keep
    )
    return await _listed(session, heads), meta


async def heads_of_conversation(
    session: AsyncSession, principal: Principal, conversation_id: str
) -> list[ArtifactHead]:
    """Every head the discussion wrote that `principal` reads, the first written first: at most `MAX_HEADS`.
    What the discussion's own tools edit by name (S95-03) and what its answers still show."""
    heads = (
        await session.execute(
            select(ArtifactHead)
            .where(ArtifactHead.origin == conversation_id, ArtifactHead.owner_user_id == principal.user_id)
            .order_by(ArtifactHead.created_at, ArtifactHead.id)
        )
    ).scalars()
    return [head for head in heads if artifact_access.readable(principal, head)]


async def _listed(session: AsyncSession, heads: list[ArtifactHead]) -> list[Listed]:
    """Each head with its latest revision's version, type and size: columns only, never the content."""
    if not heads:
        return []
    ids = [head.id for head in heads]
    newest = (
        select(ArtifactRecord.head_id, func.max(ArtifactRecord.version).label("version"))
        .where(ArtifactRecord.head_id.in_(ids))
        .group_by(ArtifactRecord.head_id)
        .subquery()
    )
    rows = await session.execute(
        select(
            ArtifactRecord.head_id,
            ArtifactRecord.version,
            ArtifactRecord.type,
            ArtifactRecord.media_type,
            ArtifactRecord.size,
            ArtifactRecord.created_at,
            ArtifactRecord.restricted,
        ).join(
            newest,
            (newest.c.head_id == ArtifactRecord.head_id) & (newest.c.version == ArtifactRecord.version),
        )
    )
    latest = {row.head_id: row for row in rows}
    alive = await _discussions_that_exist(session, heads)
    listed: list[Listed] = []
    for head in heads:
        row = latest.get(head.id)
        exists = (head.origin, head.owner_user_id) in alive
        listed.append(
            Listed(head, origin_exists=exists)
            if row is None
            else Listed(
                head,
                row.version,
                row.type,
                row.media_type,
                row.size,
                row.created_at,
                bool(row.restricted),
                origin_exists=exists,
            )
        )
    return listed


async def _discussions_that_exist(session: AsyncSession, heads: list[ArtifactHead]) -> set[tuple[str, str]]:
    """The (discussion, person) pairs among the heads' origins that are still a discussion of that person:
    `origin` is text with no foreign key, and names nothing once its discussion is erased (ADR 0295 §6)."""
    origins = sorted({head.origin for head in heads})
    if not origins:
        return set()
    rows = await session.execute(
        select(AgentSessionRecord.id, AgentSessionRecord.user_id).where(
            AgentSessionRecord.id.in_(origins), AgentSessionRecord.kind == "conversation"
        )
    )
    return {(row.id, row.user_id) for row in rows}


async def shown(session: AsyncSession, head: ArtifactHead) -> Listed:
    """One head as a listing shows it."""
    return (await _listed(session, [head]))[0]


async def latest_of(session: AsyncSession, head: ArtifactHead) -> ArtifactRecord | None:
    """The head's latest revision, or `None` before its first."""
    return (
        await session.execute(
            select(ArtifactRecord)
            .where(ArtifactRecord.head_id == head.id)
            .order_by(ArtifactRecord.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def versions_of(
    session: AsyncSession, head: ArtifactHead, page: Page
) -> tuple[list[ArtifactRecord], PageMeta]:
    """One page of the head's revisions, the newest first (ADR 0206), without their inline content: a page
    of revisions of several megabytes each is not read to show their numbers."""
    revisions = select(ArtifactRecord).options(defer(ArtifactRecord.content))
    return await keyset_page(
        session,
        revisions.where(ArtifactRecord.head_id == head.id),
        sort=ArtifactRecord.version,
        tiebreak=ArtifactRecord.id,
        page=page,
    )


async def revision_of(session: AsyncSession, head: ArtifactHead, version: int) -> ArtifactRecord:
    """One revision of the head, with its content; 404 for a version it does not have."""
    row = (
        await session.execute(
            select(ArtifactRecord).where(ArtifactRecord.head_id == head.id, ArtifactRecord.version == version)
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Artifact", f"{head.id}@{version}")
    return row


# -- keeping ------------------------------------------------------------------------------------------------


async def _set_kept(session: AsyncSession, head: ArtifactHead, *, kept: bool) -> bool:
    """Sets or clears `kept_at` in one statement that names the state it leaves, so that two calls at once
    make one change; whether this call made it. `updated_at` is when the artifact was last WRITTEN (what the
    listing sorts on): it is handed back as it was, or the column's `onupdate` would move it."""
    changed = await session.execute(
        update(ArtifactHead)
        .where(
            ArtifactHead.id == head.id,
            ArtifactHead.kept_at.is_(None) if kept else ArtifactHead.kept_at.is_not(None),
        )
        .values(kept_at=utcnow() if kept else None, updated_at=ArtifactHead.updated_at)
        .execution_options(synchronize_session=False)
    )
    await session.refresh(head)
    return bool(changed.rowcount)  # type: ignore[attr-defined]


def _the_owners(principal: Principal, head: ArtifactHead) -> None:
    """Keeping is the owner's gesture, not a reader's: 404 for anyone else, as if it did not exist."""
    if not artifact_access.owns(principal, head):
        raise not_found("Artifact", head.id)


async def keep_head(session: AsyncSession, head: ArtifactHead, principal: Principal) -> bool:
    """The owner keeps the artifact (ADR 0295 §6): it then outlives its discussion, until its owner erases
    it. Whether this call kept it: a second call changes nothing, keeps the first date and leaves no audit
    row. One audit row for a real change: who, which head and name, never the content."""
    _the_owners(principal, head)
    if not await _set_kept(session, head, kept=True):
        return False
    await audit(
        session,
        principal,
        "artifact.keep",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        origin=head.origin,
    )
    return True


async def unkeep_head(session: AsyncSession, head: ArtifactHead, principal: Principal) -> bool:
    """The owner stops keeping the artifact: it lives as long as its discussion again. Whether this call
    changed it (one audit row then; none for an artifact that was not kept).

    Refused (409) once the discussion is gone: the artifact would belong to nothing, and nothing would ever
    erase it. Its owner erases it instead."""
    _the_owners(principal, head)
    if head.kept_at is None:
        return False
    if (head.origin, head.owner_user_id) not in await _discussions_that_exist(session, [head]):
        raise conflict(
            "the discussion that wrote this artifact no longer exists: it stays kept until you erase it "
            f"(`DELETE /artifacts/{head.id}`)"
        )
    if not await _set_kept(session, head, kept=False):
        return False
    await audit(
        session,
        principal,
        "artifact.unkeep",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        origin=head.origin,
    )
    return True


# -- erasing ------------------------------------------------------------------------------------------------


async def _erase(
    session: AsyncSession,
    store: ObjectStore,
    heads: list[ArtifactHead],
    principal: Principal | None,
    why: str,
) -> int:
    """The bytes first, then the rows, all or nothing: one object the store will not delete fails the call
    before any row goes (bytes already gone are not an error: the caller asks again). One audit row per
    head: who, which head and name, never the content."""
    if not heads:
        return 0
    ids = [head.id for head in heads]
    revisions = (
        await session.execute(
            select(ArtifactRecord.head_id, ArtifactRecord.storage_key).where(ArtifactRecord.head_id.in_(ids))
        )
    ).all()
    # A key holds its head's id: no revision of another head, and none of a work item, names it.
    for key in sorted({key for _, key in revisions if key}):
        try:
            await store.delete(key)
        except ObjectStoreError as error:
            log.warning("person_artifacts.bytes_not_deleted", error=str(error)[:200])
            raise BytesNotErasedError from error
    for head in heads:
        await audit(
            session,
            principal,
            "artifact.erase",
            org_id=head.org_id,
            target_type="artifact",
            target_id=head.id,
            name=head.name,
            origin=head.origin,
            versions=sum(1 for head_id, _ in revisions if head_id == head.id),
            why=why,
        )
    await session.execute(delete(ArtifactRecord).where(ArtifactRecord.head_id.in_(ids)))
    await session.execute(delete(ArtifactHead).where(ArtifactHead.id.in_(ids)))
    for head in heads:
        if head in session:
            session.expunge(head)
    await session.flush()
    return len(heads)


async def erase_head(
    session: AsyncSession,
    store: ObjectStore,
    head: ArtifactHead,
    principal: Principal | None = None,
    *,
    why: str = "deleted",
) -> None:
    """Erases one head with its revisions and their bytes; `BytesNotErasedError` (502) when the store
    refuses, and then nothing was erased."""
    await _erase(session, store, [head], principal, why)


async def erase_of_conversation(
    session: AsyncSession,
    store: ObjectStore,
    conversation: AgentSessionRecord,
    principal: Principal | None = None,
    *,
    why: str,
) -> int:
    """Erases every head the discussion wrote that nobody kept (ADR 0295 §6); how many went. `principal` is
    `None` for the retention loop, whose audit rows are the system's. A head whose `kept_at` is set outlives
    its discussion. `BytesNotErasedError` when the store refuses: nothing was erased, and the discussion
    must not go without them."""
    heads = list(
        (
            await session.execute(
                select(ArtifactHead)
                .where(
                    ArtifactHead.org_id == conversation.org_id,
                    ArtifactHead.origin == conversation.id,
                    ArtifactHead.kept_at.is_(None),
                )
                .order_by(ArtifactHead.created_at, ArtifactHead.id)
            )
        ).scalars()
    )
    return await _erase(session, store, heads, principal, why)
