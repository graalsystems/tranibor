# SPDX-License-Identifier: Apache-2.0
"""The artifacts a person holds (S95-02, ADR 0295 §2, §3, §6 and §8): heads, their revisions, their keeping
(S95-04) and their erasure.

A person's output has a head (`ArtifactHead`: its name, its layout, the discussion that first wrote it) and
revisions, which are rows of `artifacts` recorded by the rules of any revision (`services.artifacts`, ADR
0049): an inline value in the row, a file's bytes in the object store under
`orgs/<org>/people/<user>/artifacts/<head>/<sha256>`, the plain sha256 recomputed on every read, a version
per distinct content, a row that never changes.

It is its owner's, and once shared (S95-06, §7 to §9) its readers' for the one version that is published.
A head is only ever handed to a caller by the doors (`readable_head`, `owned_head`, `list_heads`,
`list_shared`, `search_heads`, `heads_of_conversation`; `reads_now` answers whether one would be), which ask
`artifact_access.readable`; the other reads take the head they returned. No route and no other service
selects a head or a head's revisions (`tests/architecture/
test_person_artifacts_are_read_through_one_function.py`). On PostgreSQL the database says most of it too: a
head and its revisions are shown to their owner's session and to the platform scope, and to a reader's
session the head and the ONE revision that is published, once that session has said who it is
(`_say_who_reads`, `app.current_subjects`). The session that writes or reads therefore names the owner
(`name_the_user`, as a request's does) or is the platform's. What only the application decides is said in
`docs/security.md`: that the subjects are the caller's, the organisation's setting, and what of a row a
reader is shown.

A reader's door (`readable_head`) notes the FIRST read of a version by a reader (`artifact_reads`, one audit
row `artifact.read`); the owner's own reads are not noted.

It lives as long as the discussion that wrote it: `erase_of_conversation` is called where a discussion is
erased (a person's deletion, the retention loop, the erasures by user and by subject), bytes first and rows
after. A head whose `kept_at` is set is left. Keeping is its owner's gesture (S95-04, §6): `keep_head` sets
`kept_at`, `unkeep_head` clears it while the discussion still exists, and refuses once it is gone, since the
artifact would then belong to nothing and never be erased, and while the artifact is shared, since its
readers would lose it with the discussion and no `artifact.unshare` would say so.

What a reader is shown of the head is what it was when its version was published (`published_title`,
`published_layout`, set by `set_published`): a later write moves `title` and `layout`, the owner's.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Select, and_, delete, func, or_, select, tuple_, update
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
from tranibor_core.artifact_sharing import artifact_sharing_of

from ..audit import record as audit
from ..config import get_settings
from ..db.models import (
    AgentSessionRecord,
    ArtifactGrant,
    ArtifactHead,
    ArtifactRead,
    ArtifactRecord,
    Membership,
    Organization,
    User,
)
from ..db.session import name_the_subjects
from ..errors import ApiError, conflict, not_found, upstream
from ..keyset import keyset_page
from ..logging import get_logger
from ..rbac import Principal
from ..schemas import PageMeta
from . import artifact_access
from .artifact_access import Access, Shared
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
#: How many of the heads shared with a person that match the words a search reads (`search_heads`).
SEARCH_SCAN = 200
#: Types that say what a ticket's value is, or that the platform measures: never a person's output.
_NOT_A_PERSONS = CHECKED_TYPES | {DIFF_ARTIFACT}
_NAME = re.compile(ARTIFACT_NAME_PATTERN)
#: The codes of the two refusals of `unkeep_head` (409), for a page that says which one it is.
STILL_SHARED = "shared"
DISCUSSION_GONE = "discussion_gone"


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
    #: Whether a grant names anyone (S95-06): its published version is then read by others.
    shared: bool = False
    #: The slug of the organisation the artifact belongs to: whose `artifacts.sharing` decides.
    org: str = ""


def published_title(head: ArtifactHead) -> str:
    """The title a READER is shown: the one the head had when its version was published, else its name.
    Never `head.title`, which a write the owner has not published may have changed since."""
    return head.published_title or head.name


def published_layout(head: ArtifactHead) -> str | None:
    """The layout a READER is shown and exports by: the one the head had when its version was published."""
    return head.published_layout if head.published_layout in LAYOUTS else None


@dataclass(frozen=True, slots=True)
class Opened:
    """A head a door handed to a caller, and what the caller is to it. A reader is handed `published`, the
    one revision they read (without its inline content), and the owner's name when they have one."""

    head: ArtifactHead
    access: Access
    published: ArtifactRecord | None = None
    owner_name: str | None = None

    @property
    def is_owner(self) -> bool:
        return self.access is Access.OWNER

    @property
    def title(self) -> str:
        """The title the caller is shown: the head's own for its owner, the published one for a reader."""
        return (self.head.title or self.head.name) if self.is_owner else published_title(self.head)

    @property
    def layout(self) -> str | None:
        """The layout the caller is shown: the head's own for its owner, the published one for a reader."""
        return self.head.layout if self.is_owner else published_layout(self.head)


@dataclass(frozen=True, slots=True)
class SharedListed:
    """A head shared with the caller, as its listing shows it: its published revision, never a content."""

    head: ArtifactHead
    published: ArtifactRecord
    owner_name: str | None = None


@dataclass(frozen=True, slots=True)
class Found:
    """A head the organisation's search found (S95-16), as its caller may know it: the title THEY are shown,
    and its layout for its owner; for a reader, the name of who shared it, or `None` when they have none."""

    id: str
    title: str
    access: Access
    layout: str | None = None
    owner_name: str | None = None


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


async def _organisations_of(session: AsyncSession, principal: Principal) -> dict[str, str]:
    """`{slug: id}` of the organisations `principal` is a member of, at any level."""
    slugs = set(principal.org_roles) | {key.split("/", 1)[0] for key in principal.project_roles}
    if not slugs:
        return {}
    rows = await session.execute(
        select(Organization.slug, Organization.id).where(Organization.slug.in_(sorted(slugs)))
    )
    # Not `dict(rows.tuples())`: a result has `keys()`, and `dict` would read it as a mapping.
    return {slug: org_id for slug, org_id in rows.tuples()}  # noqa: C416


async def _say_who_reads(session: AsyncSession, principal: Principal) -> dict[str, str]:
    """Tells the database which subjects a grant may name that the caller holds (`app.current_subjects`),
    so that its policies show a reader the heads shared with them and the one revision each publishes.
    Answers the caller's organisations. SQLite has no policy to tell."""
    organisations = await _organisations_of(session, principal)
    if not get_settings().is_sqlite:
        await name_the_subjects(session, artifact_access.subject_keys(principal, organisations))
    return organisations


def _naming(principal: Principal, organisations: dict[str, str]) -> Any:
    """The grants that name `principal`, in SQL: per organisation, the subjects they hold there. `None`
    when they hold none anywhere."""
    by_org = [
        and_(
            ArtifactGrant.org_id == org_id,
            tuple_(ArtifactGrant.subject_type, ArtifactGrant.subject).in_(sorted(held)),
        )
        for org, org_id in sorted(organisations.items())
        if (held := artifact_access.subjects(principal, org, org_id))
    ]
    return or_(*by_org) if by_org else None


async def _shared(
    session: AsyncSession, principal: Principal, heads: list[ArtifactHead], organisations: dict[str, str]
) -> dict[str, Shared]:
    """What `artifact_access.readable` is told of each head that is not the caller's own: its
    organisation's slug and setting, the grants that name the caller, its published revision (columns
    only, never its inline content), and whether its owner still holds a role in its organisation. Four
    queries, however many heads."""
    naming = _naming(principal, organisations)
    if not heads or naming is None:
        return {}
    ids = [head.id for head in heads]
    slugs = {org_id: slug for slug, org_id in organisations.items()}
    found = await session.execute(
        select(Organization.id, Organization.settings).where(
            Organization.id.in_(sorted({head.org_id for head in heads}))
        )
    )
    settings: dict[str, Any] = {org_id: chosen or {} for org_id, chosen in found.tuples()}
    grants: dict[str, list[ArtifactGrant]] = {}
    for grant in (
        await session.execute(select(ArtifactGrant).where(ArtifactGrant.head_id.in_(ids), naming))
    ).scalars():
        grants.setdefault(grant.head_id, []).append(grant)
    versions = [
        and_(ArtifactRecord.head_id == head.id, ArtifactRecord.version == head.published_version)
        for head in heads
        if head.published_version is not None
    ]
    published: dict[str | None, ArtifactRecord] = {}
    if versions:
        rows = await session.execute(
            select(ArtifactRecord).options(defer(ArtifactRecord.content)).where(or_(*versions))
        )
        published = {row.head_id: row for row in rows.scalars()}
    # The owner's role in the organisation, as their own door reads it (`_still_a_member`): one query.
    owners = sorted({(head.owner_user_id, head.org_id) for head in heads})
    members = set(
        (
            await session.execute(
                select(Membership.user_id, Membership.org_id).where(
                    Membership.project_id.is_(None),
                    tuple_(Membership.user_id, Membership.org_id).in_(owners),
                )
            )
        ).tuples()
    )
    return {
        head.id: Shared(
            org=slugs[head.org_id],
            sharing=artifact_sharing_of(settings.get(head.org_id)),
            grants=grants.get(head.id, ()),
            published=published.get(head.id),
            owner_is_member=(head.owner_user_id, head.org_id) in members,
        )
        for head in heads
        if head.org_id in slugs and head.org_id in settings
    }


async def _names(session: AsyncSession, heads: list[ArtifactHead]) -> dict[str, str | None]:
    """The name each head's owner is shown by: what a reader is told of who produced it. A name, or
    nothing: never their address, which a reader may have no right to read."""
    owners = sorted({head.owner_user_id for head in heads})
    if not owners:
        return {}
    rows = await session.execute(select(User.id, User.display_name).where(User.id.in_(owners)))
    return {user_id: (name or "").strip() or None for user_id, name in rows.tuples()}


async def _note_the_read(session: AsyncSession, principal: Principal, head: ArtifactHead) -> None:
    """The FIRST read of this version by this reader leaves one audit row (`artifact.read`: who, which head
    and version, never a content; ADR 0295 §11); a later read finds its mark and writes nothing. Two first
    reads at once keep one mark, and so one row: the unique constraint decides."""
    version = head.published_version
    if version is None:
        return
    mark = (
        ArtifactRead.head_id == head.id,
        ArtifactRead.version == version,
        ArtifactRead.reader_user_id == principal.user_id,
    )
    if (await session.execute(select(ArtifactRead.id).where(*mark))).first() is not None:
        return
    try:
        async with session.begin_nested():
            session.add(
                ArtifactRead(
                    org_id=head.org_id, head_id=head.id, version=version, reader_user_id=principal.user_id
                )
            )
            await session.flush()
    except IntegrityError:
        return
    await audit(
        session,
        principal,
        "artifact.read",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        version=version,
    )


def _an_id(head_id: str) -> bool:
    """Whether `head_id` could be a head's id: what is not (a NUL, which PostgreSQL refuses in a text
    parameter, or a text longer than any id) is answered as a head that does not exist, not as an error."""
    return 0 < len(head_id) <= 64 and head_id.isprintable()


async def _asked(session: AsyncSession, principal: Principal, head_id: str) -> Opened | None:
    """What `artifact_access.readable` says `principal` is to the head `head_id`, with the head; `None` for
    a head that does not exist or that they do not read. What the doors by id share: nothing is noted and
    nothing is raised here."""
    if not _an_id(head_id):
        return None
    head = await session.get(ArtifactHead, head_id)
    shared: Shared | None = None
    if head is None or not artifact_access.owns(principal, head):
        # Not the caller's own: a reader's session says who it is before the database shows it the head.
        organisations = await _say_who_reads(session, principal)
        head = head or await session.get(ArtifactHead, head_id)
        if head is not None:
            shared = (await _shared(session, principal, [head], organisations)).get(head.id)
    access = artifact_access.readable(principal, head, shared) if head is not None else None
    if head is None or access is None:
        return None
    if access is Access.OWNER:
        return Opened(head, access) if await _still_a_member(session, principal, head) else None
    return Opened(head, access, shared.published if shared else None)


async def readable_head(session: AsyncSession, principal: Principal, head_id: str) -> Opened:
    """The head `principal` may read, and what they are to it (ADR 0295 §8); 404 otherwise, as if it did
    not exist. The only way a route gets a head to READ by its id.

    Its owner, in an organisation they still belong to. Or a reader (§9): a grant names them now, a version
    is published, the organisation still lets it be shared and its owner is still one of its members; they
    are handed that revision and the owner's name, and their first read of the version is noted."""
    opened = await _asked(session, principal, head_id)
    if opened is None:
        raise not_found("Artifact", head_id)
    if opened.is_owner:
        return opened
    await _note_the_read(session, principal, opened.head)
    names = await _names(session, [opened.head])
    return Opened(opened.head, opened.access, opened.published, names.get(opened.head.owner_user_id))


async def reads_now(session: AsyncSession, principal: Principal, head_id: str) -> bool:
    """Whether `principal` would be handed the head now, as its owner or as a reader: the question of
    whatever tells a person about an artifact after the fact (a notice at its delivery, ADR 0246). It hands
    no head over and notes no read."""
    return await _asked(session, principal, head_id) is not None


async def owned_head(session: AsyncSession, principal: Principal, head_id: str) -> ArtifactHead:
    """The head `principal` OWNS, in an organisation they still belong to; 404 for anyone else, a reader
    included, as if it did not exist. The only way a route gets a head to keep, erase, share or publish:
    a grant never widens these (`artifact_access.owns`)."""
    head = await session.get(ArtifactHead, head_id) if _an_id(head_id) else None
    if (
        head is None
        or artifact_access.readable(principal, head) is not Access.OWNER
        or not artifact_access.owns(principal, head)
        or not await _still_a_member(session, principal, head)
    ):
        raise not_found("Artifact", head_id)
    return head


def _own_heads(principal: Principal, *, kept: bool | None = None) -> Select[ArtifactHead]:
    """The heads `principal` owns in the organisations they still belong to; `kept` keeps those the person
    kept (`True`) or did not (`False`). What their listing and their search select from."""
    organisations = select(Organization.id).where(Organization.slug.in_(sorted(principal.org_roles)))
    query = select(ArtifactHead).where(
        ArtifactHead.owner_user_id == principal.user_id, ArtifactHead.org_id.in_(organisations)
    )
    if kept is None:
        return query
    return query.where(ArtifactHead.kept_at.is_not(None) if kept else ArtifactHead.kept_at.is_(None))


def _heads_shared_with(principal: Principal, naming: Any) -> Select[ArtifactHead]:
    """The published heads a grant of `naming` (`_naming`) names `principal` for, never their own. What the
    listing and the search of what is shared with them select from; `artifact_access.readable` then decides
    each."""
    return select(ArtifactHead).where(
        ArtifactHead.id.in_(select(ArtifactGrant.head_id).where(naming)),
        ArtifactHead.owner_user_id != principal.user_id,
        ArtifactHead.published_version.is_not(None),
        ArtifactHead.published_at.is_not(None),
    )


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
    query = _own_heads(principal, kept=kept)
    if conversation is not None:
        query = query.where(ArtifactHead.origin == conversation)

    async def keep(heads: list[ArtifactHead]) -> list[ArtifactHead]:
        return [head for head in heads if artifact_access.readable(principal, head)]

    heads, meta = await keyset_page(
        session, query, sort=ArtifactHead.updated_at, tiebreak=ArtifactHead.id, page=page, keep=keep
    )
    return await _listed(session, heads), meta


async def list_shared(
    session: AsyncSession, principal: Principal, page: Page
) -> tuple[list[SharedListed], PageMeta]:
    """One page of the heads shared with `principal` (ADR 0295 §7 to §9), the last published first: those a
    grant names them for, in person, through a group, a project or the organisation, never their own. Found
    from the grants that name the caller's subjects, not by reading every head of the organisation; each is
    then asked of `artifact_access.readable`, like a head read by its id. Listing is not reading: no read is
    noted here."""
    organisations = await _say_who_reads(session, principal)
    naming = _naming(principal, organisations)
    if naming is None:
        return [], PageMeta(next_cursor=None, has_more=False)
    query = _heads_shared_with(principal, naming)
    told: dict[str, Shared] = {}

    async def keep(heads: list[ArtifactHead]) -> list[ArtifactHead]:
        told.update(await _shared(session, principal, heads, organisations))
        return [
            head
            for head in heads
            if artifact_access.readable(principal, head, told.get(head.id)) is Access.READER
        ]

    heads, meta = await keyset_page(
        session, query, sort=ArtifactHead.published_at, tiebreak=ArtifactHead.id, page=page, keep=keep
    )
    names = await _names(session, heads)
    listed = [
        SharedListed(head, published, names.get(head.owner_user_id))
        for head in heads
        if (published := told[head.id].published) is not None
    ]
    return listed, meta


def _titled(title: Any, needle: str) -> Any:
    """Whether the title a person is SHOWN holds `needle`, in SQL: `title`, or the head's name without one, as
    `Opened.title` and `published_title` read them. `%` and `_` are the characters typed."""
    return func.coalesce(func.nullif(title, ""), ArtifactHead.name).icontains(needle, autoescape=True)


async def search_heads(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> list[Found]:
    """The heads of `organisation` whose title holds `needle` (S95-16, ADR 0266), the latest first: at most
    `limit`. Found only where the console's Artifacts page lists them: the caller's own that they KEPT, by
    the title they have now, dated by their last write; and those shared with them, by the title they were
    PUBLISHED under, dated by their publication. A title written since is compared with nothing a reader
    typed, so that finding nothing says nothing of it.

    Each is asked of `artifact_access.readable`, like a head read by its id. Finding is not reading: no read
    is noted. A fixed number of queries, whatever is found; at most `SEARCH_SCAN` shared heads that match are
    read to find those the caller reads."""
    matching = ArtifactHead.org_id == organisation.id
    own = await session.execute(
        _own_heads(principal, kept=True)
        .where(matching, _titled(ArtifactHead.title, needle))
        .order_by(ArtifactHead.updated_at.desc(), ArtifactHead.id.desc())
        .limit(limit)
    )
    found = [
        (head.updated_at, head)
        for head in own.scalars()
        if artifact_access.readable(principal, head) is Access.OWNER
    ]
    organisations = await _say_who_reads(session, principal)
    naming = _naming(principal, organisations)
    if naming is not None:
        matched = await session.execute(
            _heads_shared_with(principal, naming)
            .where(matching, _titled(ArtifactHead.published_title, needle))
            .order_by(ArtifactHead.published_at.desc(), ArtifactHead.id.desc())
            .limit(SEARCH_SCAN)
        )
        heads = list(matched.scalars())
        told = await _shared(session, principal, heads, organisations)
        found += [
            (head.published_at, head)
            for head in heads
            if head.published_at is not None
            and artifact_access.readable(principal, head, told.get(head.id)) is Access.READER
        ][:limit]
    found.sort(key=lambda dated: dated[0], reverse=True)
    chosen = [head for _, head in found[:limit]]
    names = await _names(session, [head for head in chosen if not artifact_access.owns(principal, head)])
    return [
        Found(head.id, head.title or head.name, Access.OWNER, head.layout if head.layout in LAYOUTS else None)
        if artifact_access.owns(principal, head)
        else Found(head.id, published_title(head), Access.READER, owner_name=names.get(head.owner_user_id))
        for head in chosen
    ]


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
    granted = set(
        (
            await session.execute(
                select(ArtifactGrant.head_id).where(ArtifactGrant.head_id.in_(ids)).distinct()
            )
        ).scalars()
    )
    slugs = await _slugs_of(session, {head.org_id for head in heads})
    listed: list[Listed] = []
    for head in heads:
        row = latest.get(head.id)
        org = slugs.get(head.org_id, "")
        exists = (head.origin, head.owner_user_id) in alive
        listed.append(
            Listed(head, origin_exists=exists, shared=head.id in granted, org=org)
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
                shared=head.id in granted,
                org=org,
            )
        )
    return listed


async def _slugs_of(session: AsyncSession, org_ids: set[str]) -> dict[str, str]:
    """The slug of each organisation, by its id: one query for a page of heads."""
    rows = await session.execute(
        select(Organization.id, Organization.slug).where(Organization.id.in_(sorted(org_ids)))
    )
    return {org_id: slug for org_id, slug in rows.tuples()}  # noqa: C416 - a result has `keys()`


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


async def revision_for(session: AsyncSession, opened: Opened, version: int) -> ArtifactRecord:
    """The revision `version` of a head a door opened, with its content. A reader reads the published
    version and no other (ADR 0295 §9): any other number is answered as an artifact that does not exist,
    whether the head has that version or not."""
    if not opened.is_owner and version != opened.head.published_version:
        raise not_found("Artifact", opened.head.id)
    return await revision_of(session, opened.head, version)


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


async def keep_head(
    session: AsyncSession, head: ArtifactHead, principal: Principal, *, why: str | None = None
) -> bool:
    """The owner keeps the artifact (ADR 0295 §6): it then outlives its discussion, until its owner erases
    it. Whether this call kept it: a second call changes nothing, keeps the first date and leaves no audit
    row. One audit row for a real change: who, which head and name, never the content; `why` says when the
    keeping was not the person's own gesture (`shared`: sharing keeps)."""
    _the_owners(principal, head)
    if not await _set_kept(session, head, kept=True):
        return False
    more = {"why": why} if why else {}
    await audit(
        session,
        principal,
        "artifact.keep",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        origin=head.origin,
        **more,
    )
    return True


# -- publishing ---------------------------------------------------------------------------------------------


async def lock_head(session: AsyncSession, head: ArtifactHead) -> None:
    """Holds the head until the transaction ends, and reads it again: sharing, unsharing and publishing one
    artifact happen one after the other, so that a share and the removal of the last grant cannot leave a
    grant with nothing published. SQLite has one writer already."""
    await session.execute(select(ArtifactHead.id).where(ArtifactHead.id == head.id).with_for_update())
    await session.refresh(head)


async def set_published(session: AsyncSession, head: ArtifactHead, version: int | None) -> None:
    """Moves `published_version`, the one revision the readers read (ADR 0295 §9), or clears it (`None`).
    With it go `published_title` and `published_layout`: the head's title and layout NOW, which its readers
    are shown until the owner publishes again, whatever is written to the head meanwhile.
    `updated_at` is when the artifact was last WRITTEN: it is handed back as it was, as keeping does. The
    caller has decided that the owner asks and that the organisation lets this version be shared
    (`services.artifact_grants`)."""
    said = version is not None
    await session.execute(
        update(ArtifactHead)
        .where(ArtifactHead.id == head.id)
        .values(
            published_version=version,
            published_at=utcnow() if said else None,
            published_title=head.title if said else None,
            published_layout=head.layout if said else None,
            updated_at=ArtifactHead.updated_at,
        )
        .execution_options(synchronize_session=False)
    )
    await session.refresh(head)


async def unpublish(
    session: AsyncSession, head_ids: Sequence[str], *, still_shared: Collection[str] = ()
) -> dict[str, str]:
    """Clears what the heads `head_ids` publish, those in `still_shared` apart, and answers the name of every
    one of them, for the audit row of whoever removed their grants. Not a person's gesture: called where a
    membership or a group ends (`artifact_grants.forget_member`, `forget_group`), at the platform scope, on
    heads found from their grants. An owner's own gesture is `set_published(session, head, None)`."""
    if not head_ids:
        return {}
    cleared = sorted(set(head_ids) - set(still_shared))
    if cleared:
        await session.execute(
            update(ArtifactHead)
            .where(ArtifactHead.id.in_(cleared))
            .values(
                published_version=None,
                published_at=None,
                published_title=None,
                published_layout=None,
                updated_at=ArtifactHead.updated_at,
            )
            .execution_options(synchronize_session=False)
        )
    rows = await session.execute(
        select(ArtifactHead.id, ArtifactHead.name).where(ArtifactHead.id.in_(sorted(set(head_ids))))
    )
    return {head_id: name for head_id, name in rows.tuples()}  # noqa: C416 - a result has `keys()`


async def unkeep_head(session: AsyncSession, head: ArtifactHead, principal: Principal) -> bool:
    """The owner stops keeping the artifact: it lives as long as its discussion again. Whether this call
    changed it (one audit row then; none for an artifact that was not kept).

    Refused (409, `shared`) while a grant names anyone: sharing keeps, and an artifact that went with its
    discussion would be taken from its readers with no `artifact.unshare` to say so; its owner stops
    sharing it first. Refused (409, `discussion_gone`) once the discussion is gone: the artifact would
    belong to nothing, and nothing would ever erase it. Its owner erases it instead."""
    _the_owners(principal, head)
    await lock_head(session, head)  # a share that commits meanwhile is seen, not missed
    if head.kept_at is None:
        return False
    granted = await session.execute(select(ArtifactGrant.id).where(ArtifactGrant.head_id == head.id).limit(1))
    if granted.first() is not None:
        raise conflict(
            "this artifact is shared, and a shared artifact is kept: stop sharing it first "
            f"(`DELETE /artifacts/{head.id}/grants/{{grant_id}}`)",
            extra={"code": STILL_SHARED},
        )
    if (head.origin, head.owner_user_id) not in await _discussions_that_exist(session, [head]):
        raise conflict(
            "the discussion that wrote this artifact no longer exists: it stays kept until you erase it "
            f"(`DELETE /artifacts/{head.id}`)",
            extra={"code": DISCUSSION_GONE},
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
