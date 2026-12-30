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
`list_shared`, `search_heads`, `heads_of_conversation`, `read_again`; `reads_now` answers whether one would
be), which ask `artifact_access.readable`; the other reads take the head they returned. No route and no
other service selects a head or a head's revisions (`tests/architecture/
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
What a make writes is kept as it is written (S63-154, `keep_made`): the make is a request its owner
confirmed on its card, and the file it was asked for is listed with the rest of their artifacts. Its owner
may still unkeep it, as any other.

A head may also be a COPY of a work item's output (S95-11, §14; `services.shared_outputs` decides who makes
one): `source_work_item_id` names the work item, each revision the `source_version` it copies and, as
`restricted`, the work item's mark when it was copied. It follows every rule above, and one more: nobody but
its owner reads it once the work item is marked after the published copy was made, until the owner confirms
it again (`restated`). It does not outlive its work item: `erase_copies`.

What a reader is shown of the head is what it was when its version was published (`published_title`,
`published_layout`, set by `set_published`): a later write moves `title` and `layout`, the owner's.

A head may also be WRITTEN BY A TASK SUBSCRIPTION (S103-01, ADR 0335): `source_subscription_id` names the
subscription, `origin` is `task:<subscription id>`, `installation_id` the task's installation, and each
revision is a copy of one successful run's output (`write_task_revision`, produced by `work-item:<id>`). It is
created kept, and is never unkept: no discussion holds it. It outlives its runs' work items and its
subscription.

It is erased with its owner (S95-08, §12). The erasures of ADR 0133 §6 are an installation's, so a head
remembers the installation whose discussion first wrote it (`installation_id`, read from the discussion when
the head is created): `erase_of_person` erases every head a person owns that the installation's discussions
wrote, kept or not, shared or not, then what names that person on other people's artifacts of the
installation (the grants, their first-read marks); `erase_of_subject` erases the revisions written in a
discussion once it had read about a subject, and what is left of their heads says what a reader then gets.
A COPY of a work item's output belongs to no installation: the erasure by user takes every copy the person
holds in the organisation, whichever assistant it is asked of, and the erasure by subject the copies of the
work items whose reads were about the subject, whoever holds them.
`purge_orphans` is the retention's: a head nobody kept whose discussion is gone belongs to nothing, and goes;
so is `purge_left_copies`: a copy whose owner left the organisation thirty days ago. `purge_kept` is the
organisation's: what people kept goes after the time an extension says, and never without one (S95-17).
Every erasure deletes the bytes first and the rows after, and deletes nothing when the object store refuses.
"""

from __future__ import annotations

import inspect
import re
import secrets
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    ColumnElement,
    Select,
    String,
    and_,
    cast,
    delete,
    exists,
    func,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
from tranibor_adapters.storage import ObjectNotFoundError, ObjectStore, ObjectStoreError
from tranibor_contracts import (
    ARTIFACT_NAME_PATTERN,
    ARTIFACT_TYPES,
    CHECKED_TYPES,
    DIFF_ARTIFACT,
    RESERVED_ARTIFACT_NAMES,
    Role,
    artifact_digest,
    inline_bytes,
)
from tranibor_core import utcnow
from tranibor_core.artifact_records import ManifestError, manifest_in_page
from tranibor_core.artifact_sharing import artifact_sharing_of
from tranibor_core.domain import aware

from ..audit import record as audit
from ..config import get_settings
from ..db.models import (
    AgentSessionRecord,
    ArtifactGrant,
    ArtifactHead,
    ArtifactPageOpening,
    ArtifactRead,
    ArtifactRecord,
    ArtifactSchedule,
    AssistantInstallation,
    Membership,
    Organization,
    OutputPublication,
    Project,
    ToolOffer,
    User,
    WorkItem,
)
from ..db.session import ALL_ORGS, after_end, in_platform_scope, name_the_subjects, session_scope
from ..errors import ApiError, conflict, not_found, upstream
from ..extensions import kept_artifact_retention
from ..keyset import keyset_page
from ..logging import get_logger
from ..rbac import Principal
from ..schemas import PageMeta
from . import artifact_access, output_publications, work_item_access
from .artifact_access import Access, Shared
from .artifacts import (
    SAVED_BY_ASSISTANT,
    content_or_conflict,
    is_same_revision,
    read_content,
    record_for_head,
    sent_by_caller,
)
from .confidential import ALL_PROJECTS
from .human_groups import groups_for_org
from .org_groups import groups_carried_in
from .output_publications import ByWorkflow
from .row_transfer import Tally, transfer
from .spaces import owner_of

if TYPE_CHECKING:  # `deps` imports the services
    from ..deps import Page

log = get_logger("tranibor.person_artifacts")

#: How many outputs one discussion holds, and the size of one revision in bytes (ADR 0295 §6).
MAX_HEADS = 50
MAX_REVISION_BYTES = 10 * 1024 * 1024
#: A page is one self-contained document, smaller than another file (ADR 0301 point 1).
MAX_PAGE_BYTES = 2 * 1024 * 1024
#: How an output is laid out: a fact of display, not a type (ADR 0295 §4). `page` is an `html` revision and
#: `diagram` a `mermaid` one (ADR 0301 point 10); the three others are Markdown.
LAYOUTS = ("document", "slides", "sheet", "page", "diagram")
TITLE_CHARS = 300
#: How many of the heads shared with a person that match the words a search reads (`search_heads`).
SEARCH_SCAN = 200
#: How long after its last write the retention erases a head nobody kept whose discussion is gone, and how
#: long after its owner left the organisation it erases a copy: the retention of a discussion that names none
#: (`conversation_turns.DEFAULT_RETENTION_DAYS`).
ORPHAN_AFTER_DAYS = 30
#: The shortest time an extension may say an organisation keeps what people kept (`purge_kept`).
KEPT_AT_LEAST_DAYS = 30
#: How many such heads one pass of the retention erases.
ORPHAN_BATCH = 500
#: How long after its owner lost their role in the organisation a shared artifact stays as it was: readers
#: read it, and an owner who comes back finds it unchanged. Then it is handed over, or its sharing stops
#: (`artifact_grants.settle_departures`, ADR 0295 §7).
HELD_FOR_DAYS = 7
#: How much longer than that readers may still read while the retention pass, which runs daily, has not yet
#: settled the artifact: no gap for them, and an end should no pass ever run.
SETTLED_WITHIN_DAYS = 1
#: How long after `HELD_FOR_DAYS` a hand-over is tried again when the file could not be copied: an outage of
#: the object store ends, and an unsharing does not. Nobody reads meanwhile, past `SETTLED_WITHIN_DAYS`.
RETRIED_FOR_DAYS = 7
#: Why an erasure by subject erased: its audit rows name no artifact.
BY_SUBJECT = "erasure by subject"
#: Types that say what a ticket's value is, or that the platform measures: never a person's output.
_NOT_A_PERSONS = CHECKED_TYPES | {DIFF_ARTIFACT}
_NAME = re.compile(ARTIFACT_NAME_PATTERN)
#: The codes of the two refusals of `unkeep_head` (409), for a page that says which one it is.
STILL_SHARED = "shared"
DISCUSSION_GONE = "discussion_gone"
#: ... and of a copy of a work item's output, which no discussion wrote.
FROM_A_WORK_ITEM = "from_a_work_item"
#: ... and of the head a task subscription writes (S103-01, ADR 0335), which no discussion wrote either.
FROM_A_TASK = "from_a_task"

#: The `origin` and the producer of a copy of a work item's output (S95-11): `work-item:<id>`, its owner's to
#: read. A reader is told the prefix's kind alone (`routers/person_artifacts.py`).
COPIED_FROM_ITEM = "work-item:"
#: The `origin` of the head a task subscription writes (S103-01, ADR 0335): `task:<subscription id>`. Each of
#: its revisions is a copy of one run's output, produced by `work-item:<id>` as any copy.
WRITTEN_BY_TASK = "task:"


class ArtifactRefusedError(ValueError):
    """A write that is not recorded, and why: `code` is `name`, `type`, `layout`, `content`, `too_large`,
    `too_many` or `records` (a page's manifest of records that is refused, S97-09a), the message is a sentence
    for whoever asked (a tool's answer, a route's 4xx)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Source:
    """The version of a work item's output a revision copies."""

    work_item_id: str
    version: int


@dataclass(frozen=True, slots=True)
class TaskSource:
    """The task subscription a head is written by (S103-01, ADR 0335), and its installation."""

    subscription_id: str
    installation_id: str


@dataclass(frozen=True, slots=True)
class TaskWritten:
    """What a run of a task wrote to its subscription's head: the head, its revision for this run (the latest
    one when the content did not change), whether this call made it, and whether a grant names anyone."""

    head: ArtifactHead
    revision: ArtifactRecord
    made: bool
    shared: bool


@dataclass(frozen=True, slots=True)
class Copied:
    """A copy of a work item's output: its head, the revision that copies the version asked for, and the key
    of the object written for it when no other revision of the head named it (`forget_bytes`, which reads
    `head_id`: a head whose transaction went back holds no id any more)."""

    head: ArtifactHead
    revision: ArtifactRecord
    head_id: str
    stored: str | None = None


class BytesNotErasedError(ApiError):
    """The object store would not delete a file: nothing was erased, the caller asks again (502)."""

    def __init__(self) -> None:
        problem = upstream(
            "object-store", "the files of the artifacts could not be deleted; nothing was erased"
        )
        super().__init__(problem.status_code, problem.title, problem.detail, type_=problem.type)


@dataclass(frozen=True, slots=True)
class Erased:
    """What an erasure removed, in numbers: never a name, never a content."""

    heads: int = 0
    revisions: int = 0
    #: The objects deleted from the object store: the bytes of the file revisions.
    files: int = 0
    #: The grants that went with the heads.
    grants: int = 0

    def __add__(self, other: Erased) -> Erased:
        return Erased(
            heads=self.heads + other.heads,
            revisions=self.revisions + other.revisions,
            files=self.files + other.files,
            grants=self.grants + other.grants,
        )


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
    one revision they read (without its inline content), the owner's name when they have one, and whether a
    grant of role `editor` names them (`editor`, S97-09c)."""

    head: ArtifactHead
    access: Access
    published: ArtifactRecord | None = None
    owner_name: str | None = None
    editor: bool = False

    @property
    def is_owner(self) -> bool:
        return self.access is Access.OWNER

    @property
    def writes_shared(self) -> bool:
        """Whether the caller writes the artifact's shared records (`artifact_access.edits`): the owner is an
        editor."""
        return self.is_owner or self.editor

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


def page_of(revision: ArtifactRecord) -> str | None:
    """The console's page of a revision a make wrote, with its version (S63-152): where its notice links to
    for the person who made it; the page asks this module's doors before it shows anything. `None` for a
    revision of no head."""
    return f"/artifacts/{revision.head_id}?version={revision.version}" if revision.head_id else None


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
    most = MAX_PAGE_BYTES if type_ == "html" else MAX_REVISION_BYTES
    if len(raw) > most:
        what = "page" if type_ == "html" else "revision"
        raise ArtifactRefusedError(
            "too_large", f"a {what} is at most {most // 1048576} MiB: this one is {len(raw)} bytes"
        )
    if type_ == "html":
        # A page may declare its records (S97-09a, ADR 0314 §1): a manifest the platform cannot read is
        # refused here, with what is wrong and where, and never becomes a version.
        try:
            manifest_in_page(raw.decode("utf-8", errors="replace"))
        except ManifestError as error:
            raise ArtifactRefusedError("records", f"the page's records are refused: {error}") from error
    return raw


async def _named(
    session: AsyncSession, owner_user_id: str, origin: str, name: str, *, lock: bool = False
) -> ArtifactHead | None:
    """The head a write adds a revision to, held against an erasure until the write commits: an erasure
    under way is waited for, and then there is no such head any more (the write makes a new one), so that no
    bytes are put under a head that is going (S95-08).

    `lock` holds it whole, as `lock_head` does, in the statement that finds it: a copy is published in the
    transaction that writes it, and two transactions that both held the weaker lock first would each wait
    for the other."""
    query = select(ArtifactHead).where(
        ArtifactHead.owner_user_id == owner_user_id,
        ArtifactHead.origin == origin,
        ArtifactHead.name == name,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    else:
        query = query.with_for_update(read=True, key_share=True)
    return (await session.execute(query)).scalar_one_or_none()


async def _installation_of(session: AsyncSession, owner_user_id: str, origin: str) -> str | None:
    """The installation of the discussion `origin`, when it is a discussion of this person: what the head
    it writes remembers (ADR 0295 §12), since the erasures by user and by subject are an installation's and
    the head may outlive the discussion. `None` for a write outside a discussion."""
    return (
        await session.execute(
            select(AgentSessionRecord.installation_id).where(
                AgentSessionRecord.id == origin,
                AgentSessionRecord.user_id == owner_user_id,
                AgentSessionRecord.kind == "conversation",
            )
        )
    ).scalar_one_or_none()


async def _head_for_write(  # noqa: PLR0913 - where a head comes from, keyword-only
    session: AsyncSession,
    *,
    org_id: str,
    owner_user_id: str,
    origin: str,
    name: str,
    layout: str | None,
    title: str | None,
    source_work_item_id: str | None = None,
    task: TaskSource | None = None,
) -> ArtifactHead:
    """The head of this name in this discussion, or copied from this work item, or written by this task
    subscription (`task`), created on the first write. Two first writes that race keep one: the unique
    constraint decides. A copy's head is returned held (`_named`), by the lookup and after a lost race alike:
    a copy is published in the same transaction. A task's head is created kept, and remembers the task's
    installation (ADR 0335 points 1 and 6)."""
    lock = source_work_item_id is not None or task is not None
    head = await _named(session, owner_user_id, origin, name, lock=lock)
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
            "too_many",
            f"you already hold a copy of {held} outputs of this work item, the maximum: erase one first"
            if source_work_item_id is not None
            else f"this task already writes {held} artifacts, its maximum"
            if task is not None
            else f"this discussion already holds {held} artifacts, its maximum: write to one of them",
        )
    head = ArtifactHead(
        org_id=org_id,
        owner_user_id=owner_user_id,
        origin=origin,
        installation_id=(
            task.installation_id
            if task is not None
            else await _installation_of(session, owner_user_id, origin)
        ),
        name=name,
        layout=layout,
        title=title[:TITLE_CHARS] if title is not None else None,
        source_work_item_id=source_work_item_id,
        source_subscription_id=task.subscription_id if task is not None else None,
        kept_at=utcnow() if task is not None else None,
    )
    try:
        async with session.begin_nested():
            session.add(head)
            await session.flush()
    except IntegrityError:
        raced = await _named(session, owner_user_id, origin, name, lock=lock)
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
    source: Source | None = None,
    new_version: bool = False,
) -> tuple[ArtifactHead, ArtifactRecord]:
    """Writes one revision of the output `name` of the discussion `origin`, for its owner; the head is created
    on the first write. An inline type (`markdown`, `json`) takes `content`, a file type takes `data`.

    The same content, of the same type, as the head's latest revision makes no new version and answers that
    revision, unless `new_version` (a make whose recipe changed: its next version, ADR 0334 §6); a different
    one makes the next. `layout` and `title` are the head's: given, they replace what it
    had.
    `provenance` and `restricted` are what the new revision records of where it comes from (S95-05, ADR 0295
    §10; `artifact_provenance.snapshot` for a discussion's): data the caller gives, none for a write outside
    a discussion. They are kept on a new row only: a content written again answers the revision it already
    is, with the snapshot taken when that one was written. `source` is the version of a work item's output
    the revision copies (`copy_output`).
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
            source_work_item_id=source.work_item_id if source else None,
        )
        previous = await latest_of(session, head)
        copied = source.version if source else None
        if (
            not new_version
            and previous is not None
            and previous.type == type_
            and is_same_revision(previous, digest, copied, restricted)
        ):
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
            producer=origin if source else f"{SAVED_BY_ASSISTANT}{origin}",
            content=content if entry.inline else None,
            key=key,
            url=url,
            provenance=provenance,
            restricted=restricted,
            source_version=copied,
            new_version=new_version,
        )
        head.updated_at = utcnow()  # what the listing sorts on: the last write
        await session.flush()
    return head, row


# -- a copy of a work item's output -------------------------------------------------------------------------


#: What a copy says it was made from, to its readers as to its owner: an output of a work item, by the
#: output's name. Never the work item's key, title, project or id: those are the project's. Its owner reads
#: which one from `services.shared_outputs.sources_of`, which asks whether they still read it.
COPY_LABEL = "an output of a ticket"
COPY_LABEL_KEY = "shell.artifacts.from.ticketOutput"


def _made_from_an_output(name: str, restricted: bool) -> dict[str, Any]:
    source = {
        "kind": "platform",
        "ref": {"type": "artifact", "name": name},
        "label": f"{COPY_LABEL}: {name}",
        "label_key": COPY_LABEL_KEY,
        "label_params": {"name": name},
        "restricted": restricted,
    }
    return {"sources": [source], "truncated": False, "tainted": False}


def refuse_what_is_not_shared(row: ArtifactRecord) -> None:
    """Refuses, before anything is read or written, a revision of a work item that no copy is made of
    (`ArtifactRefusedError`): a file a caller handed to the work item, which is no output of it; a value the
    work item is judged by or the branch's diff, whose types a person's artifact does not have; and more
    than `MAX_REVISION_BYTES`."""
    if sent_by_caller(row):
        raise ArtifactRefusedError(
            "handed", f"`{row.name}` was handed to the work item: it is an input, not one of its outputs"
        )
    if row.type not in ARTIFACT_TYPES or row.type in _NOT_A_PERSONS:
        raise ArtifactRefusedError("type", f"a `{row.type}` output is read on its work item, and not shared")
    if row.size > MAX_REVISION_BYTES:
        limit = MAX_REVISION_BYTES // 1048576
        raise ArtifactRefusedError(
            "too_large", f"an output of at most {limit} MiB is shared: this one is {row.size} bytes"
        )


async def _keys_of(session: AsyncSession, head: ArtifactHead) -> set[str]:
    """The objects the head's revisions name."""
    rows = await session.execute(
        select(ArtifactRecord.storage_key).where(
            ArtifactRecord.head_id == head.id, ArtifactRecord.storage_key.is_not(None)
        )
    )
    return {key for key in rows.scalars() if key}


async def copy_output(
    session: AsyncSession,
    store: ObjectStore,
    row: ArtifactRecord,
    *,
    owner_user_id: str,
    work_item_id: str,
    restricted: bool,
) -> Copied:
    """Copies one version of a work item's output to the head `owner_user_id` has for it, created on the
    first copy: the same content, type and digest, its bytes under the head's own key. `restricted` is the
    work item's mark now. A version already copied under the same mark is answered as it is, its file written
    again when the store no longer has it. The head is held until the transaction ends.

    The source's digest is checked again first (409 as its own content route): what was altered behind the
    platform is not copied. Who may share it was decided by the caller (`services.shared_outputs`)."""
    refuse_what_is_not_shared(row)
    data = await content_or_conflict(store, row)
    inline = ARTIFACT_TYPES[row.type].inline
    # An assistant's note is Markdown kept in the object store: its copy is a value, like any Markdown.
    try:
        value = row.content if row.storage_key is None or not inline else data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ArtifactRefusedError("content", f"`{row.name}` is not text: it is not shared") from error
    origin = f"{COPIED_FROM_ITEM}{work_item_id}"
    async with session.begin_nested():  # a head made for a copy that is not written goes with it
        head = await _head_for_write(
            session,
            org_id=row.org_id,
            owner_user_id=owner_user_id,
            origin=origin,
            name=row.name,
            layout=None,
            title=None,
            source_work_item_id=work_item_id,
        )
        # Read once the head is held: what another request was writing is committed or gone.
        before = await _keys_of(session, head)
        held = await _copy_of(session, head, row.version, row.digest, restricted)
        if held is not None:
            if await misses_its_file(store, held):
                await put_back(store, held, data)
            return Copied(head, held, head.id)
        _, copy = await write_revision(
            session,
            store,
            org_id=row.org_id,
            owner_user_id=owner_user_id,
            origin=origin,
            name=row.name,
            type_=row.type,
            content=value if inline else None,
            data=None if inline else data,
            provenance=_made_from_an_output(row.name, restricted),
            restricted=restricted,
            source=Source(work_item_id, row.version),
        )
    fresh = copy.storage_key is not None and copy.storage_key not in before
    return Copied(head, copy, head.id, copy.storage_key if fresh else None)


async def write_task_revision(
    session: AsyncSession,
    store: ObjectStore,
    row: ArtifactRecord,
    *,
    owner_user_id: str,
    task: TaskSource,
    title: str | None,
    restricted: bool,
) -> TaskWritten:
    """Copies the output `row` of a task's run to the head its subscription has for that output (S103-01,
    ADR 0335 points 1 and 2), created kept on the first run, titled `title` then: the same content, type and
    digest, its bytes under the head's own key, `source_version` the run's version, produced by
    `work-item:<id>`. `restricted` is the run's work item's mark now. Nothing is published (point 3).

    The same content as the head's latest revision, under the same mark, makes no revision and answers that
    one: what a run that changed nothing would make is not a new version. The head is held until the
    transaction ends. The source's digest is checked again first (409): what was altered behind the platform
    is not copied. That the run ended in success and that the subscription still holds was decided by the
    caller (`services.task_outputs`). The session is the platform's."""
    refuse_what_is_not_shared(row)
    data = await content_or_conflict(store, row)
    inline = ARTIFACT_TYPES[row.type].inline
    try:
        value = row.content if row.storage_key is None or not inline else data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ArtifactRefusedError("content", f"`{row.name}` is not text: it is not kept") from error
    if row.work_item_id is None:
        raise ArtifactRefusedError("handed", f"`{row.name}` is no output of a run")
    async with session.begin_nested():  # a head made for a revision that is not written goes with it
        head = await _head_for_write(
            session,
            org_id=row.org_id,
            owner_user_id=owner_user_id,
            origin=f"{WRITTEN_BY_TASK}{task.subscription_id}",
            name=row.name,
            layout=None,
            title=title,
            task=task,
        )
        previous = await latest_of(session, head)
        same = (
            previous is not None
            and previous.type == row.type
            and previous.digest == row.digest
            and bool(previous.restricted) == restricted
        )
        if previous is not None and same:
            await session.flush()
            return TaskWritten(head, previous, False, (await shown(session, head)).shared)
        key = url = None
        if not inline:
            key = storage_key(row.org_id, owner_user_id, head.id, row.digest)
            url = await store.put(key, data, row.media_type)
        revision = await record_for_head(
            session,
            org_id=row.org_id,
            head_id=head.id,
            name=row.name,
            type_=row.type,
            digest=row.digest,
            size=row.size,
            producer=f"{COPIED_FROM_ITEM}{row.work_item_id}",
            content=value if inline else None,
            key=key,
            url=url,
            provenance=_made_from_an_output(row.name, restricted),
            restricted=restricted,
            source_version=row.version,
        )
        head.updated_at = utcnow()
        await session.flush()
    return TaskWritten(head, revision, True, (await shown(session, head)).shared)


async def misses_its_file(store: ObjectStore, copy: ArtifactRecord) -> bool:
    """Whether the store no longer has the object a revision names: there is a row, and nothing to read. An
    object that is there and was altered is not one that is missing: its readers are refused (409)."""
    if copy.storage_key is None:
        return False
    try:
        await store.get(copy.storage_key)
    except ObjectNotFoundError:
        return True
    return False


async def put_back(store: ObjectStore, copy: ArtifactRecord, data: bytes) -> None:
    """Writes again the object a copy names, from the bytes of the version it copies: the same digest, which
    the caller has just checked (`content_or_conflict`)."""
    if copy.storage_key is not None:
        await store.put(copy.storage_key, data, copy.media_type)


async def _copy_of(
    session: AsyncSession, head: ArtifactHead, source_version: int | None, digest: str, restricted: bool
) -> ArtifactRecord | None:
    """The head's revision that copies this version under this mark, if it holds one."""
    return (
        await session.execute(
            select(ArtifactRecord)
            .where(
                ArtifactRecord.head_id == head.id,
                ArtifactRecord.source_version == source_version,
                ArtifactRecord.digest == digest,
                ArtifactRecord.restricted.is_(restricted),
            )
            .order_by(ArtifactRecord.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def restated(session: AsyncSession, head: ArtifactHead, revision: ArtifactRecord) -> ArtifactRecord:
    """The copy `revision`, once its work item is marked: the same content as a RESTRICTED revision, the one
    that exists or the head's next. A row never changes, and this one was made before the mark: what its
    owner confirms is published as what it now is. Called by `artifact_grants` once it was confirmed."""
    if revision.restricted:
        return revision
    held = await _copy_of(session, head, revision.source_version, revision.digest, True)
    if held is not None:
        return held
    row = await record_for_head(
        session,
        org_id=head.org_id,
        head_id=head.id,
        name=revision.name,
        type_=revision.type,
        digest=revision.digest,
        size=revision.size,
        producer=revision.run_id,
        content=revision.content,
        key=revision.storage_key,
        url=revision.storage_url,
        provenance=_made_from_an_output(revision.name, True),
        restricted=True,
        source_version=revision.source_version,
    )
    head.updated_at = utcnow()
    await session.flush()
    return row


async def forget_bytes(session: AsyncSession, store: ObjectStore, copied: Copied) -> None:
    """Deletes the object a copy wrote, when what it was written for is refused after all and the rows of it
    are gone, unless a revision names it. Two versions of one output that say the same thing are ONE object,
    and the rollback gave the head back: another request may have published those bytes since. So the head is
    held again, and whoever comes to write them waits until they are deleted. A head that went back too was
    nobody else's, and nor is its key. Never hides the refusal; in doubt, the object stays."""
    if copied.stored is None:
        return
    try:
        await session.execute(
            select(ArtifactHead.id).where(ArtifactHead.id == copied.head_id).with_for_update()
        )
        named = await session.execute(
            select(ArtifactRecord.id)
            .where(ArtifactRecord.head_id == copied.head_id, ArtifactRecord.storage_key == copied.stored)
            .limit(1)
        )
        if named.first() is None:
            await store.delete(copied.stored)
    except (ObjectStoreError, SQLAlchemyError) as error:
        log.warning("person_artifacts.copy_not_forgotten", error=str(error)[:200])


async def copies_of(session: AsyncSession, principal: Principal, work_item_id: str) -> list[ArtifactHead]:
    """The heads `principal` owns that copy an output of this work item: at most one per output name. Their
    own only: nothing says that another person shares the same output."""
    heads = (
        await session.execute(
            select(ArtifactHead)
            .where(
                ArtifactHead.source_work_item_id == work_item_id,
                ArtifactHead.owner_user_id == principal.user_id,
            )
            .order_by(ArtifactHead.name)
        )
    ).scalars()
    return [head for head in heads if artifact_access.readable(principal, head) is Access.OWNER]


async def copied_versions(
    session: AsyncSession, heads: Sequence[ArtifactHead]
) -> dict[str, dict[int, tuple[int | None, bool]]]:
    """For each of these heads, its revisions by number: the version of the work item's output it copies, and
    whether it is restricted. Numbers only, of heads a door returned to their owner."""
    ids = [head.id for head in heads]
    found: dict[str, dict[int, tuple[int | None, bool]]] = {head_id: {} for head_id in ids}
    if not ids:
        return found
    rows = await session.execute(
        select(
            ArtifactRecord.head_id,
            ArtifactRecord.version,
            ArtifactRecord.source_version,
            ArtifactRecord.restricted,
        ).where(ArtifactRecord.head_id.in_(ids))
    )
    for head_id, version, source_version, restricted in rows.tuples():
        if head_id is not None:
            found[head_id][version] = (source_version, bool(restricted))
    return found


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


def owner_stands(holds_a_role: bool, left_at: datetime | None, now: datetime) -> bool:
    """Whether an artifact's readers may still read it, as far as its owner goes (ADR 0295 §7): they hold a
    role in the organisation, or lost it recently enough that the artifact is not settled yet. The one place
    that says so. An owner who is gone and says no date is not one who left recently."""
    since = aware(left_at)
    return holds_a_role or (
        since is not None and now < since + timedelta(days=HELD_FOR_DAYS + SETTLED_WITHIN_DAYS)
    )


async def _shared(
    session: AsyncSession, principal: Principal, heads: list[ArtifactHead], organisations: dict[str, str]
) -> dict[str, Shared]:
    """What `artifact_access.readable` is told of each head that is not the caller's own: its
    organisation's slug and setting, the grants that name the caller, its published revision (columns
    only, never its inline content), whether its owner stands (`owner_stands`), and for a copy
    whether its work item is marked now. A fixed number of queries, however many heads."""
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
    # A copy of a work item's output is read while the work item is not marked since (S95-11, ADR 0114).
    marked = await work_item_access.marks(
        session, {head.source_work_item_id for head in heads if head.source_work_item_id}
    )
    now = utcnow()
    return {
        head.id: Shared(
            org=slugs[head.org_id],
            sharing=artifact_sharing_of(settings.get(head.org_id)),
            grants=grants.get(head.id, ()),
            published=published.get(head.id),
            owner_stands=owner_stands((head.owner_user_id, head.org_id) in members, head.owner_left_at, now),
            source_marked=marked.get(head.source_work_item_id or ""),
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
    editor = artifact_access.edits(principal, head, shared)
    return Opened(head, access, shared.published if shared else None, editor=editor)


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
    owner = names.get(opened.head.owner_user_id)
    return Opened(opened.head, opened.access, opened.published, owner, editor=opened.editor)


async def reads_now(session: AsyncSession, principal: Principal, head_id: str) -> bool:
    """Whether `principal` would be handed the head now, as its owner or as a reader: the question of
    whatever tells a person about an artifact after the fact (a notice at its delivery, ADR 0246). It hands
    no head over and notes no read."""
    return await _asked(session, principal, head_id) is not None


async def waiting_version(
    session: AsyncSession, principal: Principal, head_id: str, version: int
) -> Listed | None:
    """The head `principal` OWNS, as listed, while `version` is its latest and not the one its readers read
    (ADR 0335 point 4, ADR 0356 §6); `None` otherwise. Whether it has to be read by someone is its caller's
    rule (`shared`). The question of the notice that told them of the version, at its delivery; it hands no
    content over and notes nothing."""
    opened = await _asked(session, principal, head_id)
    if opened is None or not opened.is_owner:
        return None
    latest = await latest_of(session, opened.head)
    if latest is None or latest.version != version:
        return None
    listed = await shown(session, opened.head)
    published = opened.head.published_version
    if listed.shared and published is not None and published >= version:
        return None
    return listed


async def read_again(session: AsyncSession, principal: Principal, head_id: str) -> Opened | None:
    """The head `principal` may read NOW, for an address they were given a moment ago (ADR 0301 point 6);
    `None` when they may not any more. `readable_head` noted the read when the address was asked for: this
    notes nothing, and answers without the owner's name."""
    return await _asked(session, principal, head_id)


async def copied_from(session: AsyncSession, opened: Opened) -> WorkItem | None:
    """The work item whose output the head a door handed over is a copy of (S95-11); `None` for what an
    assistant wrote. For the rules that ask the work item itself: a reader is never told of it."""
    held = opened.head.source_work_item_id
    return await session.get(WorkItem, held) if held else None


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


async def owned_titles(session: AsyncSession, principal: Principal, ids: Sequence[str]) -> dict[str, str]:
    """The title (else the name) of each head among `ids` that `principal` owns, in an organisation they
    still belong to: what the list of what runs in their name shows of a recipe (ADR 0348 §8, S105-07). A
    head they do not own, or no longer read, is left out."""
    if not ids:
        return {}
    query = _own_heads(principal).where(ArtifactHead.id.in_(sorted(set(ids))))
    heads = (await session.execute(query)).scalars().all()
    return {
        head.id: head.title or head.name
        for head in heads
        if artifact_access.readable(principal, head) is Access.OWNER
    }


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
    scheduled: bool | None = None,
) -> tuple[list[Listed], PageMeta]:
    """One page of the heads `principal` reads, the last written first (ADR 0206); `conversation` keeps those
    one discussion wrote, `kept` those the person kept (`True`) or did not (`False`), `scheduled` those with
    a schedule in any state (`True`) or without one (`False`, ADR 0356 §5). Each comes with what its latest
    revision is."""
    query = _own_heads(principal, kept=kept)
    if conversation is not None:
        query = query.where(ArtifactHead.origin == conversation)
    if scheduled is not None:
        has_one = exists().where(ArtifactSchedule.artifact_id == ArtifactHead.id)
        query = query.where(has_one if scheduled else ~has_one)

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
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    needle: str,
    limit: int,
    *,
    kept: bool | None = True,
) -> list[Found]:
    """The heads of `organisation` whose title holds `needle` (S95-16, ADR 0266), the latest first: at most
    `limit`. Found only where the console's Artifacts page lists them: the caller's own that they KEPT, by
    the title they have now, dated by their last write; and those shared with them, by the title they were
    PUBLISHED under, dated by their publication. A title written since is compared with nothing a reader
    typed, so that finding nothing says nothing of it. `kept=None` finds every one of their own, kept or not:
    what `@` may name (ADR 0362).

    Each is asked of `artifact_access.readable`, like a head read by its id. Finding is not reading: no read
    is noted. A fixed number of queries, whatever is found; at most `SEARCH_SCAN` shared heads that match are
    read to find those the caller reads."""
    matching = ArtifactHead.org_id == organisation.id
    own = await session.execute(
        _own_heads(principal, kept=kept)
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


async def tools_of_conversation(
    session: AsyncSession, owner_user_id: str, conversation_id: str
) -> list[ArtifactHead]:
    """The heads a script made in a discussion, of the discussion's own person: what a make proposed there
    revises (ADR 0341 §3). Asks nobody: the caller hands the discussion's owner, and only their heads are
    read."""
    heads = (
        await session.execute(
            select(ArtifactHead)
            .where(ArtifactHead.origin == conversation_id, ArtifactHead.owner_user_id == owner_user_id)
            .order_by(ArtifactHead.created_at, ArtifactHead.id)
        )
    ).scalars()
    return [head for head in heads if await made_revision(session, head) is not None]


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


async def shown_all(session: AsyncSession, heads: Sequence[ArtifactHead]) -> list[Listed]:
    """Several heads a door returned, as a listing shows them, in the order given."""
    return await _listed(session, list(heads))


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


async def made_revision(session: AsyncSession, head: ArtifactHead) -> ArtifactRecord | None:
    """The newest revision of the head a door returned that a make wrote, with its recipe (S97-11, ADR 0309
    §5): what running it again starts from. `None` when no make ever wrote one."""
    # A JSON column tells SQL's null from JSON's `null` by dialect: the recipe is read here, newest first.
    rows = await session.execute(
        select(ArtifactRecord)
        .options(defer(ArtifactRecord.content))
        .where(ArtifactRecord.head_id == head.id)
        .order_by(ArtifactRecord.version.desc())
    )
    return next((row for row in rows.scalars() if row.recipe), None)


def recipe_params_of(head: ArtifactHead, script_digest: str) -> dict[str, Any] | None:
    """The values its owner set for the parameters of the head's recipe (S102-05, ADR 0334 §5), while its
    script is the one they were set for; `None` otherwise (a new script is a recipe confirmed anew: its own
    values)."""
    kept = head.recipe_params
    if not isinstance(kept, dict) or kept.get("script_digest") != script_digest:
        return None
    values = kept.get("params")
    return dict(values) if isinstance(values, dict) else None


async def keep_recipe_params(
    session: AsyncSession,
    head: ArtifactHead,
    principal: Principal,
    script_digest: str,
    values: dict[str, Any],
) -> None:
    """The owner sets the values the next run of the head's recipe takes (S102-05), for the script whose
    digest is `script_digest`; 404 for anyone else. Nothing else of the head and no revision changes."""
    _the_owners(principal, head)
    head.recipe_params = {"script_digest": script_digest, "params": dict(values)}
    await session.flush()


async def carry_recipe_params(
    session: AsyncSession,
    revision: ArtifactRecord,
    keeps: Callable[[dict[str, Any], dict[str, Any]], bool],
) -> None:
    """A revision made by a new script keeps the values its owner set for the previous one (S102-07, ADR 0334
    §6) when `keeps(the previous recipe, those values)` says so: they become the values of its own script.
    Otherwise nothing changes, and the new script's values are the ones it was confirmed with."""
    if revision.head_id is None or not revision.recipe:
        return
    head = await session.get(ArtifactHead, revision.head_id)
    before = await revision_before(session, revision)
    previous = before.recipe if before is not None else None
    if head is None or not previous:
        return
    kept = recipe_params_of(head, str(previous.get("script_digest") or ""))
    if kept is not None and keeps(previous, kept):
        head.recipe_params = {"script_digest": revision.recipe["script_digest"], "params": kept}


async def made_revision_at(session: AsyncSession, head: ArtifactHead, version: int) -> ArtifactRecord | None:
    """Revision `version` of the head a door returned, when a make wrote it (it has a recipe), without its
    content: the revision of a recipe its owner names to run or to schedule (S102-06, ADR 0334 §6)."""
    row = (
        await session.execute(
            select(ArtifactRecord)
            .options(defer(ArtifactRecord.content))
            .where(ArtifactRecord.head_id == head.id, ArtifactRecord.version == version)
        )
    ).scalar_one_or_none()
    return row if row is not None and row.recipe else None


async def made_revisions(
    session: AsyncSession, head: ArtifactHead, *, limit: int = 500
) -> list[ArtifactRecord]:
    """The revisions of the head a door returned that a make wrote, oldest first, at most the newest `limit`,
    without their content: the revisions of its recipe (S102-06, ADR 0334 §6)."""
    rows = await session.execute(
        select(ArtifactRecord)
        .options(defer(ArtifactRecord.content))
        .where(ArtifactRecord.head_id == head.id)
        .order_by(ArtifactRecord.version.desc())
        .limit(limit)
    )
    return [row for row in reversed(list(rows.scalars())) if row.recipe]


async def scheduled_revisions(
    session: AsyncSession, wanted: Sequence[tuple[ArtifactHead, int | None]]
) -> dict[str, ArtifactRecord]:
    """The revision each schedule runs, by head id, of heads a door returned to their owner, without their
    content, in one query (S108-04): the version named, else the newest a make wrote."""
    # A revision no make wrote holds SQL's null or JSON's `null`.
    made = and_(ArtifactRecord.recipe.is_not(None), cast(ArtifactRecord.recipe, String) != "null")
    newest = (
        select(ArtifactRecord.head_id, func.max(ArtifactRecord.version).label("version"))
        .where(ArtifactRecord.head_id.in_([head.id for head, version in wanted if version is None]), made)
        .group_by(ArtifactRecord.head_id)
        .subquery()
    )
    following = select(ArtifactRecord.id).join(
        newest,
        and_(newest.c.head_id == ArtifactRecord.head_id, newest.c.version == ArtifactRecord.version),
    )
    pinned = [
        and_(ArtifactRecord.head_id == head.id, ArtifactRecord.version == version)
        for head, version in wanted
        if version is not None
    ]
    rows = await session.execute(
        select(ArtifactRecord)
        .options(defer(ArtifactRecord.content))
        .where(or_(ArtifactRecord.id.in_(following), *pinned))
    )
    return {str(row.head_id): row for row in rows.scalars()}


# -- a tool taken from an offer (S102-11, ADR 0338 §1) -------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TakenCopy:
    """A member's copy of an offered tool, as its offer's owner may know of it: whose, which offer it follows
    and since when. Never its title, its revisions, its runs or its values."""

    artifact_id: str
    owner_user_id: str
    offer_id: str
    taken_at: datetime


def taken_offer_of(head: ArtifactHead) -> str | None:
    """The offer the head a door returned was taken from and follows (`tool_offers.id`), or `None`."""
    return head.taken_offer_id


async def write_taken_revision(  # noqa: PLR0913 - what a taken copy is, keyword-only
    session: AsyncSession,
    store: ObjectStore,
    *,
    org_id: str,
    owner_user_id: str,
    origin: str,
    name: str,
    title: str,
    content: str,
    offer_id: str,
    recipe: dict[str, Any],
) -> tuple[ArtifactHead, ArtifactRecord]:
    """The first revision of a member's copy of an offered tool, in the discussion `origin` that holds it: a
    Markdown note the platform writes (never the offer owner's output), the offered recipe beside it, and the
    head marked as following the offer. Refused (`ArtifactRefusedError`) as any write."""
    head, row = await write_revision(
        session,
        store,
        org_id=org_id,
        owner_user_id=owner_user_id,
        origin=origin,
        name=name,
        type_="markdown",
        content=content,
        title=title,
    )
    row.recipe = dict(recipe)
    head.taken_offer_id = offer_id
    await session.flush()
    return head, row


async def follow_offer(
    session: AsyncSession, store: ObjectStore, head: ArtifactHead, offer_id: str, recipe: dict[str, Any]
) -> ArtifactRecord:
    """The copy (the head its owner's door returned) moves to a newer offer of the same tool: its next version
    is its latest content again, with the newer offer's recipe beside it, and the head follows that offer."""
    latest = await latest_of(session, head)
    if latest is None:
        raise conflict("this copy has no version to carry to the newer revision")
    inline = ARTIFACT_TYPES[latest.type].inline
    data = None if inline else await content_or_conflict(store, latest)
    _, row = await write_revision(
        session,
        store,
        org_id=head.org_id,
        owner_user_id=head.owner_user_id,
        origin=head.origin,
        name=head.name,
        type_=latest.type,
        content=latest.content if inline else None,
        data=data,
        layout=head.layout,
        new_version=True,
    )
    row.recipe = dict(recipe)
    head.taken_offer_id = offer_id
    await session.flush()
    return row


async def copies_taken(session: AsyncSession, offer_ids: Collection[str]) -> list[TakenCopy]:
    """The copies members took that follow one of these offers, oldest first: ids, owners and dates only."""
    if not offer_ids:
        return []
    rows = await session.execute(
        select(
            ArtifactHead.id, ArtifactHead.owner_user_id, ArtifactHead.taken_offer_id, ArtifactHead.created_at
        )
        .where(ArtifactHead.taken_offer_id.in_(sorted(offer_ids)))
        .order_by(ArtifactHead.created_at, ArtifactHead.id)
    )
    return [
        TakenCopy(str(copy_id), str(owner), str(offer), aware(created) or utcnow())
        for copy_id, owner, offer, created in rows.tuples()
    ]


async def taken_by(session: AsyncSession, principal: Principal, offer_ids: Collection[str]) -> dict[str, str]:
    """`{offer id: head id}` of the copies `principal` OWNS that follow one of these offers: theirs only."""
    if not offer_ids:
        return {}
    heads = (
        await session.execute(
            select(ArtifactHead).where(
                ArtifactHead.taken_offer_id.in_(sorted(offer_ids)),
                ArtifactHead.owner_user_id == principal.user_id,
            )
        )
    ).scalars()
    return {
        str(head.taken_offer_id): head.id
        for head in heads
        if artifact_access.readable(principal, head) is Access.OWNER
    }


async def holds_a_taken_tool(session: AsyncSession, discussion_id: str) -> bool:
    """Whether the discussion holds a copy of an offered tool: no make is proposed or started in it, since
    the copy's script is its offer's owner's (ADR 0338 §1)."""
    found = await session.execute(
        select(ArtifactHead.id)
        .where(ArtifactHead.origin == discussion_id, ArtifactHead.taken_offer_id.is_not(None))
        .limit(1)
    )
    return found.first() is not None


# -- back to a tool's discussion (S102-19, ADR 0341 §4-5) --------------------------------------------------


async def move_to_discussion(
    session: AsyncSession, head: ArtifactHead, principal: Principal, discussion: AgentSessionRecord
) -> None:
    """The owner carries the head a door returned to a new discussion of theirs, when the one that wrote it
    was erased or is no longer theirs (ADR 0341 §4): `origin` names that discussion from now on, so that a
    make there writes the head's next version (a make writes to the head of its name in its discussion), and
    a run again reads its files there. 404 for anyone but the owner. Its versions, grants, schedule and values
    are unchanged."""
    _the_owners(principal, head)
    if discussion.user_id != head.owner_user_id or discussion.org_id != head.org_id:
        raise not_found("Discussion", discussion.id)
    before = head.origin
    head.origin = discussion.id
    head.installation_id = discussion.installation_id
    await session.flush()
    await audit(
        session,
        principal,
        "artifact.moved_to_discussion",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        origin=discussion.id,
        before=before,
    )


async def recipes_of_offered(
    session: AsyncSession, head_id: str, *, after: int | None, upto: int
) -> list[tuple[int, dict[str, Any]]]:
    """`(version, recipe)` of each revision a make wrote of the offered tool `head_id`, after version `after`
    (all when None) up to `upto`, oldest first, at the platform scope: an offer's approval card says what each
    revision since the last approved one changed (ADR 0341 §5). Recipes only, never a content."""
    query = (
        select(ArtifactRecord.version, ArtifactRecord.recipe)
        .where(ArtifactRecord.head_id == head_id, ArtifactRecord.version <= upto)
        .order_by(ArtifactRecord.version)
    )
    if after is not None:
        query = query.where(ArtifactRecord.version > after)
    async with in_platform_scope(session):
        rows = (await session.execute(query)).tuples().all()
    return [(int(version), dict(recipe)) for version, recipe in rows if isinstance(recipe, dict) and recipe]


# -- the render check (S97-04) ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Checked:
    """A revision a render check opens, with what of its head the check reads (ADR 0309 §6): the layout says
    whether a Markdown revision is drawn as an Office file, the title names that file."""

    revision: ArtifactRecord
    layout: str | None
    title: str
    #: The version its readers read (ADR 0295 §9), or `None` while nobody but its owner reads it: what the
    #: notice of a make run again tells its owner (S97-11).
    published_version: int | None = None


async def checked_revision(session: AsyncSession, revision_id: str, *, lock: bool = False) -> Checked | None:
    """A person's revision by its id, for the render check that opens it: its id is the one the check's pod's
    run token names, and the platform's own write is the only other caller, so no person reads through it.
    None for a work item's revision, or none at all. `lock` holds the row while what it showed is written."""
    row = await session.get(ArtifactRecord, revision_id, with_for_update=lock or None, populate_existing=lock)
    if row is None or row.head_id is None:
        return None
    head = await session.get(ArtifactHead, row.head_id)
    if head is None:
        return None
    return Checked(
        revision=row,
        layout=head.layout,
        title=head.title or head.name,
        published_version=head.published_version,
    )


async def revision_before(session: AsyncSession, row: ArtifactRecord) -> ArtifactRecord | None:
    """The revision of the same head just before the one it is handed: what its render check said counts the
    rewrites already asked in the same response."""
    if row.head_id is None or row.version <= 1:
        return None
    return (
        await session.execute(
            select(ArtifactRecord).where(
                ArtifactRecord.head_id == row.head_id, ArtifactRecord.version == row.version - 1
            )
        )
    ).scalar_one_or_none()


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
    session: AsyncSession,
    head: ArtifactHead,
    principal: Principal,
    *,
    why: str | None = None,
    by: ByWorkflow | None = None,
) -> bool:
    """The owner keeps the artifact (ADR 0295 §6): it then outlives its discussion, until its owner erases
    it. Whether this call kept it: a second call changes nothing, keeps the first date and leaves no audit
    row. One audit row for a real change: who, which head and name, never the content; `why` says when the
    keeping was not the person's own gesture (`shared`: sharing keeps), `by` that a workflow shared it."""
    _the_owners(principal, head)
    if not await _set_kept(session, head, kept=True):
        return False
    more: dict[str, Any] = {"why": why} if why else {}
    if by is not None:
        more |= by.said(head.owner_user_id)
    await audit(
        session,
        None if by is not None else principal,
        "artifact.keep",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        origin=head.origin,
        **more,
    )
    return True


async def keep_made(session: AsyncSession, head: ArtifactHead) -> bool:
    """A make's delivery keeps the head it just wrote for its owner (S63-154, ADR 0295 §6 as amended): the
    make is a request the owner confirmed, so the file it made is theirs to find on their Artifacts page, not
    a draft their discussion's retention erases. Whether this call kept it; one audit row `artifact.keep`
    with `why: made` for a real change, by the platform."""
    if not await _set_kept(session, head, kept=True):
        return False
    await audit(
        session,
        None,
        "artifact.keep",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        origin=head.origin,
        why="made",
    )
    return True


# -- publishing ---------------------------------------------------------------------------------------------


async def lock_head(session: AsyncSession, head: ArtifactHead) -> None:
    """Holds the head until the transaction ends, and reads it again: sharing, unsharing and publishing one
    artifact happen one after the other, so that a share and the removal of the last grant cannot leave a
    grant with nothing published. 404 for one that was erased meanwhile. A copy's work item is held first,
    against its erasure (`work_item_access.hold_for_a_copy`). SQLite has one writer already."""
    if head.source_work_item_id is not None:
        await work_item_access.hold_for_a_copy(session, head.source_work_item_id)
    held = await session.execute(
        select(ArtifactHead)
        .where(ArtifactHead.id == head.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if held.scalar_one_or_none() is None:
        raise not_found("Artifact", head.id)


async def lock_heads(session: AsyncSession, head_ids: Sequence[str]) -> None:
    """Holds several heads until the transaction ends. Whatever changes a person's artifacts takes its locks
    in ONE order, so that two of them wait for each other and never both: the heads first, all of them in
    one statement and by their id, then what hangs from them (grants, revisions, marks), then the
    discussion."""
    if head_ids:
        await session.execute(
            select(ArtifactHead.id)
            .where(ArtifactHead.id.in_(sorted(set(head_ids))))
            .order_by(ArtifactHead.id)
            .with_for_update()
        )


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
    belong to nothing, and nothing would ever erase it. Its owner erases it instead. Refused for the same
    reason (409, `from_a_work_item`) for a copy of a work item's output."""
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
    if head.source_work_item_id is not None:
        raise conflict(
            "this artifact is a copy of a ticket's output, which no discussion wrote: it stays kept "
            f"until you erase it (`DELETE /artifacts/{head.id}`)",
            extra={"code": FROM_A_WORK_ITEM},
        )
    if head.source_subscription_id is not None:
        raise conflict(
            "this artifact is what one of your tasks writes, which no discussion holds: it stays kept until "
            f"you erase it (`DELETE /artifacts/{head.id}`)",
            extra={"code": FROM_A_TASK},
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


async def _delete_bytes(store: ObjectStore, keys: set[str]) -> int:
    """Deletes each object, in a fixed order; how many. `BytesNotErasedError` at the first the store will
    not delete: the caller has deleted no row yet, and deletes none (an object already gone is not an
    error: the erasure is asked again)."""
    for key in sorted(keys):
        try:
            await store.delete(key)
        except ObjectStoreError as error:
            log.warning("person_artifacts.bytes_not_deleted", error=str(error)[:200])
            raise BytesNotErasedError from error
    return len(keys)


async def _erase(
    session: AsyncSession,
    store: ObjectStore,
    heads: list[ArtifactHead],
    principal: Principal | None,
    why: str,
) -> Erased:
    """The bytes first, then the rows, all or nothing: one object the store will not delete fails the call
    before any row goes (bytes already gone are not an error: the caller asks again). The grants go with
    their head, and so do the first-read marks (the foreign key's cascade: a mark is its reader's own row).
    One audit row per head: who, which head and name, never the content. The name is left out of an erasure
    by subject: it may be what names them, and an audit row is never rewritten. What went, in numbers.

    The heads are held before their revisions are read: a revision being written is waited for and its bytes
    go with the others; a write that comes later waits in its turn and finds no head (`_named`)."""
    if not heads:
        return Erased()
    ids = [head.id for head in heads]
    await lock_heads(session, ids)
    revisions = (
        await session.execute(
            select(ArtifactRecord.head_id, ArtifactRecord.storage_key).where(ArtifactRecord.head_id.in_(ids))
        )
    ).all()
    # A key is one head's (a hand-over gives the holder a key of their own, and moves the others together): no
    # revision of another head, and none of a work item, names it.
    files = await _delete_bytes(store, {key for _, key in revisions if key})
    for head in heads:
        named = {} if why == BY_SUBJECT else {"name": head.name}
        await audit(
            session,
            principal,
            "artifact.erase",
            org_id=head.org_id,
            target_type="artifact",
            target_id=head.id,
            origin=head.origin,
            versions=sum(1 for head_id, _ in revisions if head_id == head.id),
            why=why,
            **named,
        )
    # An automation's delegation goes with it, its sealed offline token first (S102-12, ADR 0338 §2).
    from .assistant_delegations import end_for_artifacts  # it reaches the assistants, which reach this module

    await end_for_artifacts(session, ids)
    grants = await session.execute(delete(ArtifactGrant).where(ArtifactGrant.head_id.in_(ids)))
    await session.execute(delete(ArtifactRecord).where(ArtifactRecord.head_id.in_(ids)))
    await session.execute(delete(ArtifactHead).where(ArtifactHead.id.in_(ids)))
    for head in heads:
        if head in session:
            session.expunge(head)
    await session.flush()
    return Erased(
        heads=len(heads),
        revisions=len(revisions),
        files=files,
        grants=int(grants.rowcount or 0),  # type: ignore[attr-defined]
    )


async def _withdraw(session: AsyncSession, head: ArtifactHead) -> None:
    """Remembers that its owner takes a copy of a work item's output back from everybody, and from each of
    those who read it: no workflow makes it again. Nothing for what an assistant wrote."""
    if head.source_work_item_id is None:
        return
    grants = await session.execute(
        select(ArtifactGrant.subject_type, ArtifactGrant.subject).where(ArtifactGrant.head_id == head.id)
    )
    subjects = [(kind, subject) for kind, subject in grants.tuples()]
    await output_publications.withdrew(session, head, subjects, altogether=True)


async def erase_head(
    session: AsyncSession,
    store: ObjectStore,
    head: ArtifactHead,
    principal: Principal | None = None,
    *,
    why: str = "deleted",
) -> None:
    """Erases one head with its revisions and their bytes; `BytesNotErasedError` (502) when the store
    refuses, and then nothing was erased. A copy of a work item's output that its owner erases is withdrawn:
    no workflow makes it again (`output_publications`)."""
    if principal is not None:
        await _withdraw(session, head)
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
    must not go without them.

    The heads are read and held by ONE statement: one its owner is keeping (or sharing, which keeps) at this
    moment is waited for, and PostgreSQL then reads `kept_at` again before it answers the row. Read first
    and held after, an artifact kept in between would go all the same."""
    heads = list(
        (
            await session.execute(
                select(ArtifactHead)
                .where(
                    ArtifactHead.org_id == conversation.org_id,
                    ArtifactHead.origin == conversation.id,
                    ArtifactHead.kept_at.is_(None),
                )
                .order_by(ArtifactHead.id)  # the one order of the locks (`lock_heads`)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    return (await _erase(session, store, heads, principal, why)).heads


# -- erased with its owner (S95-08, ADR 0295 §12) -----------------------------------------------------------


def _written_by(installation: AssistantInstallation) -> Any:
    """The heads the installation's discussions wrote, in SQL: every statement of an erasure by subject
    names it."""
    return and_(ArtifactHead.org_id == installation.org_id, ArtifactHead.installation_id == installation.id)


def _reached_by_user(installation: AssistantInstallation) -> Any:
    """The heads an erasure by user asked of the installation reaches, in SQL: what its discussions wrote,
    and every copy of a work item's output in its organisation (S95-11). A copy was written by no discussion
    and belongs to no installation; a person with several assistants asks any one of them, and their copies
    go with the first erasure. Left to "the right one", they would be left by all."""
    return and_(
        ArtifactHead.org_id == installation.org_id,
        or_(ArtifactHead.installation_id == installation.id, ArtifactHead.source_work_item_id.is_not(None)),
    )


async def _hold_for_erasure(
    session: AsyncSession,
    installation: AssistantInstallation,
    principal: Principal,
    work_items: Collection[str],
) -> list[str]:
    """Holds everything the erasure of `principal` changes, in the one order: the work items whose artifacts
    it erases, then, at once (`lock_heads`), every head: theirs, the copies of those work items, and other
    people's that a grant names them on, whose ids it answers. Two people who share with each other and are
    erased at the same moment then go one after the other. At the platform scope, which the caller set."""
    await work_item_access.hold_for_erasure(session, work_items)
    mine = await session.execute(
        select(ArtifactHead.id).where(
            or_(
                and_(_reached_by_user(installation), ArtifactHead.owner_user_id == principal.user_id),
                ArtifactHead.source_work_item_id.in_(sorted(set(work_items))),
            )
        )
    )
    named = await session.execute(
        select(ArtifactGrant.head_id)
        .join(ArtifactHead, ArtifactHead.id == ArtifactGrant.head_id)
        .where(
            _reached_by_user(installation),
            ArtifactGrant.org_id == installation.org_id,
            ArtifactGrant.subject_type == "user",
            ArtifactGrant.subject == principal.user_id,
        )
        .distinct()
    )
    theirs = sorted(named.scalars())
    await lock_heads(session, [*mine.scalars(), *theirs])
    return theirs


async def erase_of_person(
    session: AsyncSession,
    store: ObjectStore,
    installation: AssistantInstallation,
    principal: Principal,
    *,
    work_items: Collection[str] = (),
) -> dict[str, int]:
    """The erasure by user's part (ADR 0133 §6, ADR 0295 §12 and §14): everything `principal` holds as
    artifacts in the installation, every copy of a work item's output they hold in its organisation
    (`_reached_by_user` says why), and what it removed, in numbers.

    1. Every head they own that the installation's discussions wrote, kept or not, shared or not, and every
       copy they own: the bytes of every revision first, then the grants, the revisions and the heads (their
       readers' first-read marks go with the head). Their readers are answered 404 at the next request.
    2. The grants that name them in person on other people's artifacts of the installation and on other
       people's copies, and their own first-read marks: the other person's artifact stays whole.
    3. Their private records on other people's artifacts of the installation, and their name on the shared
       records they wrote last there, which becomes `former-reader:<random>` (S97-09g, ADR 0314 §9,
       `artifact_records.forget_reader`), as when their membership ends.

    `artifacts` counts the heads the installation's discussions wrote and `artifact_copies` the copies, which
    are the organisation's and not this assistant's; the other numbers count both.

    `work_items` are the ones whose artifacts the same erasure deletes next (`task_erasure`): they are held
    before any head is, as whoever copies from a work item holds it first.

    `BytesNotErasedError` (502) when the store refuses one object: no row was deleted, and the caller's
    transaction takes the rest of the erasure back with it; asked again, it finishes (an object already
    gone is not an error). An export is never stored (ADR 0295 §4): there is none to erase.

    A copy it erases is withdrawn, as one its owner erases by hand (`_withdraw`): the workflow that published
    it would otherwise make it again at its next step. So what stays of them here is which output of which
    work item they no longer publish (`output_publications`), and no content.

    What it does not reach: a head no discussion of this installation wrote (another installation's, which
    has its own erasure, or one written outside a discussion), and a grant that names a group, a project
    or the organisation, which names no person."""
    from . import artifact_grants, artifact_records  # which import this module

    async with in_platform_scope(session):
        shared_with_them = await _hold_for_erasure(session, installation, principal, work_items)
        # Erased before their artifacts were settled: what they shared changes hands first.
        theirs = await session.execute(
            select(ArtifactHead.id).where(
                _reached_by_user(installation), ArtifactHead.owner_user_id == principal.user_id
            )
        )
        await artifact_grants.hand_over_before_erasure(
            session, principal, installation.org_id, principal.user_id, list(theirs.scalars())
        )
    heads = list(
        (
            await session.execute(
                select(ArtifactHead)
                .where(_reached_by_user(installation), ArtifactHead.owner_user_id == principal.user_id)
                .order_by(ArtifactHead.created_at, ArtifactHead.id)
            )
        ).scalars()
    )
    copies = sum(head.source_work_item_id is not None for head in heads)
    for head in heads:
        await _withdraw(session, head)
    gone = await _erase(session, store, heads, principal, "erasure by user")
    # Other people's rows: the person's own session neither selects nor deletes a grant its owner made.
    async with in_platform_scope(session):
        received = await artifact_grants.forget_reader(
            session, principal, installation.org_id, principal.user_id, shared_with_them
        )
        marks = await session.execute(
            delete(ArtifactRead).where(
                ArtifactRead.org_id == installation.org_id,
                ArtifactRead.reader_user_id == principal.user_id,
                ArtifactRead.head_id.in_(select(ArtifactHead.id).where(_reached_by_user(installation))),
            )
        )
        records = await artifact_records.forget_reader(
            session,
            installation.org_id,
            principal.user_id,
            select(ArtifactHead.id).where(_reached_by_user(installation)),
        )
    return {
        "artifacts": gone.heads - copies,
        "artifact_copies": copies,
        "artifact_revisions": gone.revisions,
        "artifact_files": gone.files,
        "artifact_grants": gone.grants,
        "artifact_grants_received": received,
        "artifact_reads": int(marks.rowcount or 0),  # type: ignore[attr-defined]
        "artifact_records": records.private,
        "artifact_records_pseudonymised": records.pseudonymised,
    }


# -- erased with a frozen space (S105-09, ADR 0348 §10) ------------------------------------------------------


async def erase_of_space(session: AsyncSession, store: ObjectStore, org_id: str, user_id: str) -> Erased:
    """Every head the person owns in the organisation, whatever wrote it (a discussion, a make, a task, a copy
    of a work item's output), when their frozen space is erased past the organisation's window: the bytes of
    every revision first, then the grants, the revisions and the heads, all or nothing
    (`BytesNotErasedError`). A copy is withdrawn first, as `erase_of_person` withdraws it. At the platform
    scope, which the retention set; what went, in numbers. The grants that named them on other people's
    artifacts went with their membership (`artifact_grants.forget_member`)."""
    from . import artifact_grants  # which imports this module

    # A space erased before its owner's artifacts were settled: what they shared changes hands first.
    await artifact_grants.hand_over_before_erasure(
        session, None, org_id, user_id, await heads_held_by(session, org_id, user_id)
    )
    heads = list(
        (
            await session.execute(
                select(ArtifactHead)
                .where(ArtifactHead.org_id == org_id, ArtifactHead.owner_user_id == user_id)
                .order_by(ArtifactHead.created_at, ArtifactHead.id)
            )
        ).scalars()
    )
    for head in heads:
        await _withdraw(session, head)
    return await _erase(session, store, heads, None, "space erased")


# -- erased with a subject (S95-08, ADR 0295 §12) -----------------------------------------------------------


async def _forget_titles(session: AsyncSession, head: ArtifactHead) -> None:
    """Clears what a head's later writes said of it: its title and its layout, and the ones its readers are
    shown. A revision records neither, so nothing says which of them an earlier revision had: a title or a
    layout given before the subject was read goes too, and the artifact is called by its `name` until it is
    written again (for its readers: until another version is published). `updated_at` is handed back as it
    was: this is no write."""
    await session.execute(
        update(ArtifactHead)
        .where(ArtifactHead.id == head.id)
        .values(
            title=None,
            layout=None,
            published_title=None,
            published_layout=None,
            updated_at=ArtifactHead.updated_at,
        )
        .execution_options(synchronize_session=False)
    )
    await session.refresh(head)


def _since(written: datetime | None, moment: datetime | None) -> bool:
    """Whether something written then may hold what was read at `moment`: yes when either is not known."""
    written = aware(written)
    return moment is None or written is None or written >= moment


async def _written_since(
    session: AsyncSession,
    installation: AssistantInstallation,
    since: dict[str, datetime | None],
    *,
    lock: bool = False,
) -> list[tuple[ArtifactHead, list[ArtifactRecord], list[ArtifactRecord]]]:
    """For each head a discussion of `since` wrote in the installation: the head, its revisions written
    at or after that discussion's moment (every one of them when the moment is `None`), and those written
    before, which stay. A head last written before that moment is left out; one written since with no
    revision of it is not: the same content again, under another title, makes no revision and changes the
    head (`write_revision`). Columns only, never a content. `lock` is an erasure's: the heads are held
    first, so that a revision being written, or a version being published, is waited for and seen."""
    if not since:
        return []
    query = (
        select(ArtifactHead)
        .where(_written_by(installation), ArtifactHead.origin.in_(sorted(since)))
        .order_by(ArtifactHead.id)  # the one order of the locks (`lock_heads`)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    heads = list((await session.execute(query)).scalars())
    if not heads:
        return []
    held: dict[str | None, list[ArtifactRecord]] = {}
    rows = await session.execute(
        select(ArtifactRecord)
        .options(defer(ArtifactRecord.content))
        .where(ArtifactRecord.head_id.in_([head.id for head in heads]))
        .order_by(ArtifactRecord.head_id, ArtifactRecord.version)
    )
    for row in rows.scalars():
        held.setdefault(row.head_id, []).append(row)
    found: list[tuple[ArtifactHead, list[ArtifactRecord], list[ArtifactRecord]]] = []
    for head in heads:
        moment = aware(since[head.origin])
        revisions = held.get(head.id, [])
        doomed = [row for row in revisions if _since(row.created_at, moment)]
        if doomed or (revisions and _since(head.updated_at, moment)):
            found.append((head, doomed, [row for row in revisions if row not in doomed]))
    return found


def _producers(work_items: Collection[str]) -> list[str]:
    """What the revisions a task copied from these runs name as their producer (`write_task_revision`)."""
    return sorted({f"{COPIED_FROM_ITEM}{item}" for item in work_items})


async def _copied_by_tasks(
    session: AsyncSession, work_items: Collection[str], *, lock: bool = False
) -> list[tuple[ArtifactHead, list[ArtifactRecord], list[ArtifactRecord]]]:
    """For each head a task subscription writes that holds a revision copied from one of these runs (ADR 0335
    point 6): the head, those revisions, and the others, which stay. Columns only, never a content. `lock` is
    an erasure's, as `_written_since`'s."""
    producers = _producers(work_items)
    if not producers:
        return []
    query = (
        select(ArtifactHead)
        .where(
            ArtifactHead.source_subscription_id.is_not(None),
            ArtifactHead.id.in_(select(ArtifactRecord.head_id).where(ArtifactRecord.run_id.in_(producers))),
        )
        .order_by(ArtifactHead.id)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    heads = list((await session.execute(query)).scalars())
    if not heads:
        return []
    held: dict[str | None, list[ArtifactRecord]] = {}
    rows = await session.execute(
        select(ArtifactRecord)
        .options(defer(ArtifactRecord.content))
        .where(ArtifactRecord.head_id.in_([head.id for head in heads]))
        .order_by(ArtifactRecord.head_id, ArtifactRecord.version)
    )
    for row in rows.scalars():
        held.setdefault(row.head_id, []).append(row)
    found = []
    for head in heads:
        revisions = held.get(head.id, [])
        doomed = [row for row in revisions if row.run_id in producers]
        found.append((head, doomed, [row for row in revisions if row not in doomed]))
    return found


async def count_of_subject(
    session: AsyncSession,
    installation: AssistantInstallation,
    since: dict[str, datetime | None],
    work_items: Collection[str] = (),
) -> int:
    """How many revisions `erase_of_subject` would erase, the copies of `work_items` included: what an
    export by subject says of people's artifacts. A number and nothing else: an artifact is its owner's alone
    (ADR 0295 §3), and an auditor who erases what was written about a subject does not thereby read it."""
    written = sum(len(doomed) for _, doomed, _ in await _written_since(session, installation, since))
    written += sum(len(doomed) for _, doomed, _ in await _copied_by_tasks(session, work_items))
    copied = await session.execute(
        select(func.count())
        .select_from(ArtifactRecord)
        .join(ArtifactHead, ArtifactHead.id == ArtifactRecord.head_id)
        .where(ArtifactHead.source_work_item_id.in_(sorted(set(work_items))))
    )
    return written + int(copied.scalar_one())


async def erase_of_subject(
    session: AsyncSession,
    store: ObjectStore,
    installation: AssistantInstallation,
    since: dict[str, datetime | None],
    principal: Principal | None = None,
    *,
    work_items: Collection[str] = (),
) -> Erased:
    """The erasure by subject's part (ADR 0133 §6, ADR 0295 §12 and §14): erases the revisions of people's
    artifacts that the installation's discussions wrote once they had read about a subject, whoever owns
    them, kept or not, every copy of the outputs of `work_items`, and the revisions a task subscription's head
    copied from them (ADR 0335 point 6, `_copied_by_tasks`); what went, in numbers.

    `work_items` are the task runs whose reads were about the subject, whose own artifacts the caller
    deletes next (`task_erasure`): what they wrote holds what they read, and so does a copy of it, whoever
    shared it. They are held first, then every head this call erases from, at once and by id: an erasure by
    user, which holds its heads the same way, waits or is waited for.

    `since` is the caller's (`assistant_erasure`, which reads the journal): for each discussion that read
    about the subject, the moment of its first such read, or `None` when the discussion resolved the
    subject and the journal holds no line of it. A revision written at or after that moment may hold what
    was read and goes; one written before it cannot, and stays.

    What is left of a head:
    - no revision: the head goes, with its grants and its readers' marks;
    - its published revision went: nothing is published any more, and its readers are answered 404 until
      the owner publishes a version that stays. No other version is published in its place: the owner
      chose that one, and nobody chose another. Its grants stay;
    - otherwise it keeps its earlier revisions, and what it publishes.
    Whatever stays of it, its title and its layout go, the published ones too (`_forget_titles`): a write
    made after the read may have named the subject there. Its `name` stays, and cannot hold what was read:
    it is given once, by the write that makes version 1, and a head that keeps any revision keeps that one,
    written before the read. A head named after the read loses every revision, and goes.

    The bytes first, the rows after: `BytesNotErasedError` (502) when the store refuses one object, and
    then no row was deleted. An object a revision that stays still names is kept (the same content under
    two versions). One audit row per head: which head, how many versions, never the subject, never a name,
    never a content. The caller is at the platform scope: these are other people's rows."""
    await work_item_access.hold_for_erasure(session, work_items)
    reached = await session.execute(
        select(ArtifactHead.id).where(
            or_(
                and_(_written_by(installation), ArtifactHead.origin.in_(sorted(since))),
                ArtifactHead.source_work_item_id.in_(sorted(set(work_items))),
                and_(
                    ArtifactHead.source_subscription_id.is_not(None),
                    ArtifactHead.id.in_(
                        select(ArtifactRecord.head_id).where(
                            ArtifactRecord.run_id.in_(_producers(work_items))
                        )
                    ),
                ),
            )
        )
    )
    await lock_heads(session, list(reached.scalars()))
    copies = await erase_copies(session, store, principal, work_items=work_items, why=BY_SUBJECT)
    found = await _written_since(session, installation, since, lock=True)
    found += await _copied_by_tasks(session, work_items, lock=True)
    if not found:
        return copies
    keys = {row.storage_key for _, doomed, _ in found for row in doomed if row.storage_key}
    kept = {row.storage_key for _, _, stays in found for row in stays if row.storage_key}
    files = await _delete_bytes(store, keys - kept)
    whole = [head for head, _, stays in found if not stays]
    gone = await _erase(session, store, whole, principal, BY_SUBJECT)
    revisions = gone.revisions
    for head, doomed, stays in found:
        said = (head.title, head.layout, head.published_title, head.published_layout)
        if not stays or not (doomed or any(said)):
            continue
        versions = [row.version for row in doomed]
        unpublished = head.published_version in versions
        await session.execute(delete(ArtifactRecord).where(ArtifactRecord.id.in_([r.id for r in doomed])))
        await session.execute(
            delete(ArtifactRead).where(ArtifactRead.head_id == head.id, ArtifactRead.version.in_(versions))
        )
        if unpublished:
            await set_published(session, head, None)
        await _forget_titles(session, head)
        await audit(
            session,
            principal,
            "artifact.erase",
            org_id=head.org_id,
            target_type="artifact",
            target_id=head.id,
            origin=head.origin,
            versions=len(doomed),
            remaining=len(stays),
            unpublished=unpublished,
            why=BY_SUBJECT,
        )
        revisions += len(doomed)
    await session.flush()
    return copies + Erased(heads=gone.heads, revisions=revisions, files=files, grants=gone.grants)


# -- erased by the retention when it belongs to nothing (S95-08) --------------------------------------------


async def _purge(session: AsyncSession, store: ObjectStore, heads: list[ArtifactHead]) -> int:
    """Erases each head on its own; how many went. One whose bytes the store will not delete stays whole for
    the next pass, and the others still go."""
    erased = 0
    for head in heads:
        try:
            async with session.begin_nested():
                await _erase(session, store, [head], None, "retention")
        except BytesNotErasedError:
            log.warning("person_artifacts.orphan_kept", artifact=head.id)
            continue
        erased += 1
    return erased


def discussion_held_by_a_schedule() -> ColumnElement[bool]:
    """For the retention's query on `AgentSessionRecord` (ADR 0356 §7 as amended): whether a schedule that is
    on, or that its owner paused, makes an artifact of that discussion again, since each run reads the
    discussion's files (`make_again.prepared`). Suspended or not: an administrator may resume it.

    A paused one is off without having stopped by itself (`stopped`), and its owner may resume it only while
    they are a member: a departure turns their schedules off in the same way (`spaces.freeze`), and what they
    leave is not kept longer for it. A condition, no head."""
    paused = and_(
        ArtifactSchedule.stopped.is_(None),
        exists().where(
            Membership.org_id == ArtifactSchedule.org_id,
            Membership.user_id == ArtifactSchedule.owner_user_id,
        ),
    )
    return exists().where(
        ArtifactSchedule.artifact_id == ArtifactHead.id,
        or_(ArtifactSchedule.enabled.is_(True), paused),
        ArtifactHead.origin == AgentSessionRecord.id,
        ArtifactHead.org_id == AgentSessionRecord.org_id,
        ArtifactHead.owner_user_id == AgentSessionRecord.user_id,
    )


async def purge_orphans(
    session: AsyncSession, store_of: Callable[[], ObjectStore], now: datetime, *, batch: int = ORPHAN_BATCH
) -> int:
    """Erases the heads that nobody kept and whose discussion is gone, `ORPHAN_AFTER_DAYS` after their
    last write; how many went. The retention loop's, at the platform scope. `store_of` gives the object
    store, asked for only when there is something to erase: a pass with nothing to do builds no client.

    Such a head belongs to nothing: it should have gone with its discussion (`erase_of_conversation`), and
    is left when its owner stops keeping it at the very moment the discussion is deleted (no row is
    locked between the two, S95-04), or when it was written outside a discussion. Its owner still lists
    and erases it meanwhile. A head whose bytes the store will not delete stays whole for the next pass,
    and the others still go. A head somebody is changing (its owner keeps it, another replica's pass erases
    it) is left for the next pass, which sees what it became.

    Never a copy of a work item's output (S95-11): no discussion wrote it, so its having none says nothing;
    it belongs to its work item, and goes with it, with its owner or by their hand."""
    alive = exists().where(
        AgentSessionRecord.id == ArtifactHead.origin,
        AgentSessionRecord.user_id == ArtifactHead.owner_user_id,
        AgentSessionRecord.kind == "conversation",
    )
    heads = list(
        (
            await session.execute(
                select(ArtifactHead)
                .where(
                    ArtifactHead.source_work_item_id.is_(None),
                    ArtifactHead.kept_at.is_(None),
                    ArtifactHead.updated_at < now - timedelta(days=ORPHAN_AFTER_DAYS),
                    ~alive,
                )
                .order_by(ArtifactHead.updated_at, ArtifactHead.id)
                .limit(batch)
                .with_for_update(skip_locked=True)
            )
        ).scalars()
    )
    return await _purge(session, store_of(), heads) if heads else 0


async def purge_kept(
    session: AsyncSession, store_of: Callable[[], ObjectStore], now: datetime, *, batch: int = ORPHAN_BATCH
) -> int:
    """Erases what people kept and nobody touched for the time their organisation keeps it; how many went.
    The retention loop's, at the platform scope (S95-17, ADR 0295 §15).

    The core keeps such an artifact until its owner erases it: without a provider
    (`extensions.declare_kept_artifact_retention`), or where it answers nothing, this does nothing. The time
    runs from the last write, publication or keeping, whichever came last, so keeping it again starts it
    anew. It is a retention: an artifact that is shared goes too, and its readers with it. An answer that is
    not a number of days, or is under `KEPT_AT_LEAST_DAYS`, erases nothing, and neither does a provider that
    fails: what cannot be read deletes nothing."""
    provider = kept_artifact_retention()
    if provider is None:
        return 0
    organisations = await session.execute(
        select(Organization.id, Organization.slug)
        .where(exists().where(ArtifactHead.org_id == Organization.id, ArtifactHead.kept_at.is_not(None)))
        .order_by(Organization.slug)
    )
    erased = 0
    for org_id, slug in organisations.tuples().all():
        days = await _days_kept(provider, session, slug)
        if days is None:
            continue
        before = now - timedelta(days=days)
        found = await session.execute(
            select(ArtifactHead)
            .where(
                ArtifactHead.org_id == org_id,
                ArtifactHead.kept_at < before,
                ArtifactHead.updated_at < before,
                or_(ArtifactHead.published_at.is_(None), ArtifactHead.published_at < before),
            )
            .order_by(ArtifactHead.updated_at, ArtifactHead.id)
            .limit(batch)
            .with_for_update(skip_locked=True)
        )
        heads = list(found.scalars())
        erased += await _purge(session, store_of(), heads) if heads else 0
    return erased


async def _days_kept(provider: Any, session: AsyncSession, org: str) -> int | None:
    """The days this organisation keeps what people kept, or None: for ever."""
    try:
        async with session.begin_nested():
            days = provider(session, org)
            if inspect.isawaitable(days):
                days = await days
    except Exception as failure:
        log.error("person_artifacts.retention_not_provided", org=org, error=str(failure)[:200])
        return None
    if days is None:
        return None
    if isinstance(days, bool) or not isinstance(days, int) or days < KEPT_AT_LEAST_DAYS:
        log.error("person_artifacts.retention_refused", org=org, days=str(days)[:40])
        return None
    return days


async def copies_held_for_their_owner(session: AsyncSession, org_id: str, user_id: str) -> list[str]:
    """The ids of the copies the person holds in the organisation, their work items held first: the end of a
    membership writes a copy twice (`unpublish`, `owner_left`), and the second write asks for its work item
    again (`work_item_access.hold_for_a_copy`). At the platform scope, which the caller set."""
    rows = await session.execute(
        select(ArtifactHead.id, ArtifactHead.source_work_item_id).where(
            ArtifactHead.org_id == org_id,
            ArtifactHead.owner_user_id == user_id,
            ArtifactHead.source_work_item_id.is_not(None),
        )
    )
    copies = list(rows.tuples())
    await work_item_access.hold_for_copies(session, [item for _, item in copies if item])
    return [head_id for head_id, _ in copies]


async def owner_left(session: AsyncSession, head_ids: Sequence[str], moment: datetime | None) -> None:
    """Writes on these artifacts when their owner lost their role in the organisation: what the hold of a
    shared one (`owner_stands`) and `purge_left_copies` count from; `None` once they hold one again.
    `updated_at`, when the artifact was last WRITTEN, is handed back as it was: it says nothing of the owner,
    and an old copy would look long left."""
    if head_ids:
        await session.execute(
            update(ArtifactHead)
            .where(ArtifactHead.id.in_(sorted(set(head_ids))))
            .values(owner_left_at=moment, updated_at=ArtifactHead.updated_at)
            .execution_options(synchronize_session=False)
        )


async def purge_left_copies(
    session: AsyncSession, store_of: Callable[[], ObjectStore], now: datetime, *, batch: int = ORPHAN_BATCH
) -> int:
    """Erases the copies of work items' outputs whose owner has held no role in the organisation for
    `ORPHAN_AFTER_DAYS`; how many went. The retention loop's, at the platform scope (S95-11, ADR 0295 §14).

    Such a copy is already read by nobody: its grants went with the membership
    (`artifact_grants.forget_member`) and its owner is answered 404 (`owned_head`). Its owner may erase it
    with everything else of theirs (`erase_of_person`), but only through an assistant, and the organisation
    may have none: nobody could then ever delete it. Nothing is lost: the work item keeps the original. An
    artifact a discussion wrote is different, it may be the only one: it waits for its owner's erasure.

    The delay is for a membership that ended by mistake: back within it, the owner finds their copies,
    published to nobody, and shares again. It runs from `owner_left_at`, which the end of the organisation's
    role writes each time, and which nothing else moves. Two cases have no such date, or a wrong one, and
    this pass settles them before it erases: a copy whose owner is gone and that says nothing (a membership
    that ended on a path of its own, a share that committed at that very moment) is dated now, so it waits its
    whole delay from here; one whose owner is back forgets the date it had."""
    still_there = exists().where(
        Membership.org_id == ArtifactHead.org_id,
        Membership.user_id == ArtifactHead.owner_user_id,
        Membership.project_id.is_(None),
    )
    copied = ArtifactHead.source_work_item_id.is_not(None)

    async def some(*wanted: Any) -> list[ArtifactHead]:
        # What somebody is changing is left for the next pass.
        found = await session.execute(
            select(ArtifactHead)
            .where(copied, *wanted)
            .order_by(ArtifactHead.id)
            .limit(batch)
            .with_for_update(skip_locked=True)
        )
        return list(found.scalars())

    back = await some(ArtifactHead.owner_left_at.is_not(None), still_there)
    await owner_left(session, [head.id for head in back], None)
    undated = await some(ArtifactHead.owner_left_at.is_(None), ~still_there)
    await owner_left(session, [head.id for head in undated], now)
    left_for_long = ArtifactHead.owner_left_at < now - timedelta(days=ORPHAN_AFTER_DAYS)
    heads = await some(left_for_long, ~still_there)
    return await _purge(session, store_of(), heads) if heads else 0


# -- artifacts whose owner left the organisation (ADR 0295 §7) ----------------------------------------------


def _owner_holds_a_role() -> ColumnElement[bool]:
    return exists().where(
        Membership.org_id == ArtifactHead.org_id,
        Membership.user_id == ArtifactHead.owner_user_id,
        Membership.project_id.is_(None),
    )


def _shared_with_somebody() -> ColumnElement[bool]:
    return exists().where(ArtifactGrant.head_id == ArtifactHead.id)


async def heads_held_by(session: AsyncSession, org_id: str, user_id: str) -> list[str]:
    """The ids of every artifact the person holds in the organisation. At the platform scope."""
    rows = await session.execute(
        select(ArtifactHead.id).where(ArtifactHead.org_id == org_id, ArtifactHead.owner_user_id == user_id)
    )
    return list(rows.scalars())


async def date_the_departures(session: AsyncSession, now: datetime) -> None:
    """Settles the two cases `purge_left_copies` also meets, before anything is decided on the date: an owner
    who holds a role again forgets the date they had; a shared artifact whose owner is gone and says no date
    (a membership that ended on a path of its own, a share that committed at that very moment) is dated now,
    so it is held for its whole time from here."""
    for wanted, moment in (
        ((ArtifactHead.owner_left_at.is_not(None), _owner_holds_a_role()), None),
        ((ArtifactHead.owner_left_at.is_(None), ~_owner_holds_a_role(), _shared_with_somebody()), now),
    ):
        found = await session.execute(
            select(ArtifactHead.id)
            .where(*wanted)
            .order_by(ArtifactHead.id)
            .limit(ORPHAN_BATCH)
            .with_for_update(skip_locked=True)
        )
        await owner_left(session, list(found.scalars()), moment)


def _to_settle(now: datetime) -> tuple[ColumnElement[bool], ...]:
    return (
        ArtifactHead.owner_left_at < now - timedelta(days=HELD_FOR_DAYS),
        ~_owner_holds_a_role(),
        _shared_with_somebody(),
    )


async def owners_to_settle(session: AsyncSession, now: datetime) -> list[tuple[str, str]]:
    """(organisation, person) for each owner who has held no role there for `HELD_FOR_DAYS` and still shares
    something."""
    rows = await session.execute(
        select(ArtifactHead.org_id, ArtifactHead.owner_user_id)
        .where(*_to_settle(now))
        .distinct()
        .order_by(ArtifactHead.org_id, ArtifactHead.owner_user_id)
    )
    return list(rows.tuples())


async def heads_to_settle(session: AsyncSession, org_id: str, user_id: str, now: datetime) -> list[str]:
    """The ids of what that person still shares and is due. Read it again once the heads are held: another
    pass may have settled them."""
    rows = await session.execute(
        select(ArtifactHead.id).where(
            ArtifactHead.org_id == org_id, ArtifactHead.owner_user_id == user_id, *_to_settle(now)
        )
    )
    return list(rows.scalars())


async def tried_again(session: AsyncSession, head_ids: Sequence[str], now: datetime) -> set[str]:
    """Those of `head_ids`, whose file could not be copied, that the next pass tries again."""
    rows = await session.execute(
        select(ArtifactHead.id).where(
            ArtifactHead.id.in_(head_ids),
            ArtifactHead.owner_left_at >= now - timedelta(days=HELD_FOR_DAYS + RETRIED_FOR_DAYS),
        )
    )
    return set(rows.scalars())


async def stop_what_runs_as(session: AsyncSession, head_ids: list[str]) -> None:
    """The schedules and delegations of these artifacts run in their owner's name: once that owner holds no
    role, neither goes on, and coming back resumes none of them. At the platform scope."""
    from .assistant_delegations import end_for_artifacts  # it reaches the assistants, which reach this

    if not head_ids:
        return
    await session.execute(
        update(ArtifactSchedule)
        .where(ArtifactSchedule.artifact_id.in_(head_ids), ArtifactSchedule.enabled.is_(True))
        .values(enabled=False)
        .execution_options(synchronize_session="fetch")
    )
    await end_for_artifacts(session, head_ids)


# -- erased with the work item a copy was made from (S95-11, ADR 0295 §14) -----------------------------------


async def erase_copies(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal | None = None,
    *,
    work_items: Collection[str] = (),
    revisions: Collection[tuple[str, str, int]] = (),
    why: str,
) -> Erased:
    """Erases what people copied from these work items (every copy of every output), or from these revisions
    of one, each named `(work item id, output name, version)`: bytes first and rows after, whoever owns the
    copies; what went, in numbers. The one function for an erasure that starts from a work
    item (S95-11): what is erased there must not go on being read from a copy.

    A head left with no revision goes whole, with its grants. One that keeps others loses those named, and
    publishes nothing when the published one was among them: its readers read nothing until its owner
    publishes again. At the platform scope: the copies are their owners', and whoever erases reads none of
    them. `BytesNotErasedError` (502) when the store refuses, before any row goes: call it BEFORE the rows of
    the work item are deleted, since deleting the work item itself takes the heads with it. The audit rows
    name the artifact (by its id alone for an erasure by subject) and the work item by its id, never by its
    key or its title.

    The work items are held before the heads are selected (`work_item_access.hold_for_erasure`): whoever
    makes, shares or publishes a copy holds its work item too, so what is under way is waited for and seen,
    and what comes later waits for this transaction and finds what it left. An erasure that also takes heads
    of another kind holds its work items and all of its heads before it calls this (`erase_of_subject`)."""
    async with in_platform_scope(session):
        await work_item_access.hold_for_erasure(session, [*work_items, *(item for item, _, _ in revisions)])
        whole = await _copies(session, ArtifactHead.source_work_item_id.in_(sorted(set(work_items))))
        gone = await _erase(session, store, whole, principal, why)
        wanted = {each for each in revisions if each[0] not in set(work_items)}
        heads = await _copies(
            session, ArtifactHead.source_work_item_id.in_(sorted({item for item, _, _ in wanted}))
        )
        for head in heads:
            versions = {
                v for item, name, v in wanted if (item, name) == (head.source_work_item_id, head.name)
            }
            gone = gone + await _erase_versions(session, store, head, versions, principal, why)
    return gone


async def _copies(session: AsyncSession, named: Any) -> list[ArtifactHead]:
    """Read and held by one statement: a copy its owner is erasing at this moment is waited for, and is then
    not among them, so that it is counted and audited once."""
    found = await session.execute(
        select(ArtifactHead)
        .where(named)
        .order_by(ArtifactHead.id)  # the one order of the locks (`lock_heads`)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return list(found.scalars())


async def _erase_versions(
    session: AsyncSession,
    store: ObjectStore,
    head: ArtifactHead,
    versions: set[int],
    principal: Principal | None,
    why: str,
) -> Erased:
    """The head's revisions that copy these versions of its work item's output; what went. What is left of
    the head needs no new label: a copy has no title and no layout of its own, at any version
    (`copy_output`), and is called by the output's name."""
    rows = list(
        (await session.execute(select(ArtifactRecord).where(ArtifactRecord.head_id == head.id))).scalars()
    )
    gone = [row for row in rows if row.source_version in versions]
    if not gone:
        return Erased()
    if len(gone) == len(rows):
        return await _erase(session, store, [head], principal, why)
    kept = {row.storage_key for row in rows if row not in gone}
    files = await _delete_bytes(store, {row.storage_key for row in gone if row.storage_key} - kept)
    if head.published_version in {row.version for row in gone}:
        await set_published(session, head, None)
    await audit(
        session,
        principal,
        "artifact.erase",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        origin=head.origin,
        versions=len(gone),
        why=why,
        **({} if why == BY_SUBJECT else {"name": head.name}),
    )
    await session.execute(delete(ArtifactRecord).where(ArtifactRecord.id.in_([row.id for row in gone])))
    for row in gone:
        session.expunge(row)
    await session.flush()
    return Erased(revisions=len(gone), files=files)


# -- who holds what a person shared, once they leave -------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Member:
    """A person of the organisation who may be asked to hold an artifact."""

    user_id: str
    role: str
    #: The identity provider's groups, as sent (`User.groups`).
    claimed: tuple[str, ...] = ()


async def _members_but(session: AsyncSession, org_id: str, leaving: str) -> list[_Member]:
    """The people who hold a role on the organisation itself, the oldest first: neither `leaving` nor a
    machine account. A role on a project alone does not open one's own artifacts (`_still_a_member`)."""
    rows = await session.execute(
        select(User.id, Membership.role, User.groups)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.org_id == org_id,
            Membership.project_id.is_(None),
            User.id != leaving,
            User.is_service.is_(False),
        )
        .order_by(Membership.created_at, Membership.id)
    )
    return [
        _Member(user_id, role, tuple(str(group) for group in groups or ()))
        for user_id, role, groups in rows.tuples()
    ]


async def _groups_carried(
    session: AsyncSession,
    organisation: Organization,
    members: list[_Member],
    read: dict[str, dict[str, set[str]]],
) -> dict[str, set[str]]:
    """The groups each member carries in the organisation, read once for a whole hand-over (`read` keeps
    them) and only if a grant names a group: the identity provider's claim and the table's groups
    (`org_groups.groups_of`), as `groups_for_org` reads them, which is how a principal's are read
    (`knowledge.access.subjects_of`)."""
    if organisation.id not in read:
        of_the_table = await groups_carried_in(session, organisation.id)
        read[organisation.id] = {
            member.user_id: groups_for_org(
                [*member.claimed, *of_the_table.get(member.user_id, ())], organisation.slug
            )
            for member in members
        }
    return read[organisation.id]


async def _in_order(
    session: AsyncSession,
    organisation: Organization,
    grants: list[ArtifactGrant],
    members: list[_Member],
    groups: dict[str, dict[str, set[str]]],
) -> list[_Member]:
    """Those of `members` a grant can reach, in the order they are asked: the people a grant names (an
    editor first), the owners then the members of a project it names, the organisation's administrators
    when it is shared with the organisation, then everyone else a grant reaches (the carriers of a group
    it names; everyone when it is shared with the organisation), the oldest first within each.

    Whoever no grant reaches is not asked: `artifact_access.readable` would answer no once their rights were
    resolved, and resolving them costs several queries each, with the heads held. Being reached decides
    nothing: `_holder_of` still asks the one function for each."""
    named = {
        grant.subject: 0 if grant.role == "editor" else 1 for grant in grants if grant.subject_type == "user"
    }
    slugs = [grant.subject for grant in grants if grant.subject_type == "project"]
    of_projects: dict[str, int] = {}
    if slugs:
        rows = await session.execute(
            select(Membership.user_id, Membership.role)
            .join(Project, Project.id == Membership.project_id)
            .where(Project.org_id == organisation.id, Project.slug.in_(slugs))
            .execution_options(**ALL_PROJECTS)
        )
        for user_id, role in rows.tuples():
            rank = 2 if role == str(Role.PROJECT_OWNER) else 3
            of_projects[user_id] = min(rank, of_projects.get(user_id, rank))
    with_the_organisation = any(grant.subject_type == "org" for grant in grants)
    of_groups = {grant.subject for grant in grants if grant.subject_type == "group"}
    carried: dict[str, set[str]] = {}
    if of_groups and not with_the_organisation:
        carried = await _groups_carried(session, organisation, members, groups)

    def rank_of(member: _Member) -> int | None:
        if member.user_id in named:
            return named[member.user_id]
        if member.user_id in of_projects:
            return of_projects[member.user_id]
        if with_the_organisation:
            return 4 if member.role == str(Role.ORG_ADMIN) else 5
        return 5 if of_groups & carried.get(member.user_id, set()) else None

    reached = [(place, member) for member in members if (place := rank_of(member)) is not None]
    return [member for _, member in sorted(reached, key=lambda one: one[0])]  # stable: the oldest first


@dataclass(frozen=True, slots=True)
class _WrittenIn:
    """The project of the discussion that wrote an artifact."""

    slug: str
    #: Kept to its members (ADR 0372).
    confidential: bool
    #: The owner of a space, whose role on it no membership row gives (ADR 0348 §4); `None` for a team's.
    owner: str | None


async def _project_of(session: AsyncSession, head: ArtifactHead) -> _WrittenIn | None:
    """The project of the discussion that wrote the artifact; `None` once that discussion is gone, and for
    what a task writes."""
    found = (
        await session.execute(
            select(Project.slug, Project.confidential, Project.kind, Project.owner_user_id)
            .join(AgentSessionRecord, AgentSessionRecord.project_id == Project.id)
            .where(AgentSessionRecord.id == head.origin, Project.org_id == head.org_id)
            .execution_options(**ALL_PROJECTS)
        )
    ).one_or_none()
    if found is None:
        return None
    return _WrittenIn(found.slug, bool(found.confidential), owner_of(found))


async def _kept_to(session: AsyncSession, org_id: str, project: _WrittenIn | None) -> set[str] | None:
    """Those who hold a role on the confidential project an artifact was written in, as
    `Principal.role_for` gives one there: a membership of the project, or the space being theirs. `None`
    when the project is not confidential, or there is none: anyone may hold it then.

    One query for an artifact, in place of the rights of every member a grant reaches (#4018). It only
    leaves out people `_holder_of` would refuse once their rights were resolved, and it decides nothing:
    whoever is in it is still asked."""
    if project is None or not project.confidential:
        return None
    rows = await session.execute(
        select(Membership.user_id)
        .join(Project, Project.id == Membership.project_id)
        .where(Membership.org_id == org_id, Project.slug == project.slug)
        .execution_options(**ALL_PROJECTS)
    )
    return set(rows.scalars()) | ({project.owner} if project.owner else set())


async def _stays_a_member(session: AsyncSession, org_id: str, user_id: str) -> bool:
    """Holds the person's role until the hand-over commits, so that whoever is leaving at the same moment
    is not chosen: a role being removed or changed is skipped rather than waited for, since two people who
    leave at once would wait for each other. A removal that comes after waits, then hands over in its turn."""
    held = await session.execute(
        select(Membership.id)
        .where(Membership.org_id == org_id, Membership.user_id == user_id, Membership.project_id.is_(None))
        .with_for_update(read=True, skip_locked=True)
    )
    return held.first() is not None


async def _holder_of(
    session: AsyncSession,
    organisation: Organization,
    head: ArtifactHead,
    grants: list[ArtifactGrant],
    published: ArtifactRecord,
    members: list[_Member],
    principals: dict[str, Principal | None],
    groups: dict[str, dict[str, set[str]]],
) -> str | None:
    """The first member a grant reaches, in `_in_order`, who reads the published version NOW by the one
    function every door asks (`artifact_access.readable`), so the organisation's sharing setting, groups and
    confidential projects count as they do for a read. Never someone who does not read it already. For an
    artifact written in a confidential project, only a member of that project (ADR 0372). Someone who
    already holds an artifact of this name from this discussion cannot hold a second.

    What that function answers whoever asks is asked once, before anyone's rights are resolved
    (`artifact_access.read_by_its_readers`): an artifact the organisation lets nobody read has no holder,
    however many members its grants reach (#4018)."""
    from ..knowledge.on_behalf import principal_of_member  # it reaches the knowledge bases, which reach this

    shared = Shared(
        org=organisation.slug,
        sharing=artifact_sharing_of(organisation.settings),
        grants=grants,
        published=published,
        owner_stands=True,  # it is being handed over because they no longer are
    )
    if not artifact_access.read_by_its_readers(head, shared):
        return None
    taken = set(
        (
            await session.execute(
                select(ArtifactHead.owner_user_id).where(
                    ArtifactHead.origin == head.origin, ArtifactHead.name == head.name
                )
            )
        ).scalars()
    )
    project = await _project_of(session, head)
    slug = project.slug if project is not None else None
    kept_to = await _kept_to(session, head.org_id, project)
    for member in await _in_order(session, organisation, grants, members, groups):
        if member.user_id in taken or (kept_to is not None and member.user_id not in kept_to):
            continue
        if member.user_id not in principals:
            principals[member.user_id] = await principal_of_member(session, head.org_id, member.user_id)
        principal = principals[member.user_id]
        if principal is None or principal.user_id != member.user_id:
            continue
        if artifact_access.readable(principal, head, shared) is not Access.READER:
            continue
        key = f"{organisation.slug}/{slug}"
        if key in principal.confidential and principal.role_for(organisation.slug, slug) is None:
            continue
        if await _stays_a_member(session, head.org_id, member.user_id):
            return member.user_id
    return None


async def _drop_if_unheld(store: ObjectStore, key: str) -> None:
    """Takes back a file copied for a new holder when the transaction that wrote its row did not commit:
    nothing else would ever find it. Run once that transaction has ended, whichever way."""
    async with session_scope(orgs=ALL_ORGS) as session:
        held = await session.execute(select(ArtifactRecord.id).where(ArtifactRecord.storage_key == key))
        if held.first() is None:
            await store.delete(key)


async def _split(
    session: AsyncSession,
    store: ObjectStore,
    head: ArtifactHead,
    published: ArtifactRecord,
    holder: str,
) -> ArtifactHead:
    """Gives `holder` the head, with its address and its readers, holding the published version alone, and
    leaves `head.owner_user_id` an artifact of their own with everything they wrote, which is returned.

    No revision row changes but for the head it hangs from. The holder's revision is a new row that says
    what a reader is told and no more: neither the recipe, nor the render check, nor the discussion's id.
    Its bytes are a copy of their own, read and written before any row moves (`ObjectStoreError` leaves
    everything as it was), so that erasing one person's artifact never takes the other's file."""
    key = url = None
    if published.storage_key is not None:
        data = await read_content(store, published)
        # A key of its own for each attempt: taking back one that failed never takes another's file.
        key = f"{storage_key(head.org_id, holder, head.id, published.digest)}-{secrets.token_hex(8)}"
        after_end(session, partial(_drop_if_unheld, store, key))
        url = await store.put(key, data, published.media_type)
    own = ArtifactHead(
        org_id=head.org_id,
        owner_user_id=head.owner_user_id,
        name=head.name,
        title=head.title,
        layout=head.layout,
        origin=head.origin,
        installation_id=head.installation_id,
        kept_at=head.kept_at,
        recipe_params=head.recipe_params,
        source_subscription_id=head.source_subscription_id,
        created_at=head.created_at,
        updated_at=head.updated_at,
    )
    mine = ArtifactRecord(
        org_id=head.org_id,
        head_id=head.id,
        name=published.name,
        version=published.version,
        type=published.type,
        kind=published.kind,
        media_type=published.media_type,
        digest=published.digest,
        size=published.size,
        content=published.content,
        storage_key=key,
        storage_url=url,
        run_id=SAVED_BY_ASSISTANT,
        display=published.display,
        provenance=published.provenance,
        restricted=published.restricted,
        created_at=published.created_at,
    )
    was = published.id
    head.owner_user_id = holder
    head.title, head.layout = head.published_title, head.published_layout
    head.recipe_params = head.source_subscription_id = None
    head.owner_left_at = None
    head.updated_at = head.published_at or published.created_at
    # Kept: the discussion it names is not its new owner's, and retention erases what nobody kept.
    head.kept_at = head.kept_at or utcnow()
    await session.flush()  # first: an owner holds one head of a name per discussion
    session.add(own)
    await session.flush()
    await session.execute(
        update(ArtifactRecord)
        .where(ArtifactRecord.head_id == head.id)
        .values(head_id=own.id, updated_at=ArtifactRecord.updated_at)
        .execution_options(synchronize_session=False)
    )
    session.expire(published)
    session.add(mine)
    await session.flush()
    # The page its readers already run keeps its channel to the records (ADR 0314 §6): the same content,
    # which the holder read, so nothing runs that did not.
    await session.execute(
        update(ArtifactPageOpening)
        .where(ArtifactPageOpening.revision_id == was)
        .values(revision_id=mine.id)
        .execution_options(synchronize_session=False)
    )
    return own


@dataclass(frozen=True, slots=True)
class HandedOver:
    """What `hand_over_shared` did."""

    #: (artifact, new owner) for each that changed hands.
    held: Sequence[tuple[str, str]] = ()
    #: Those a reader could hold, had the store copied their file: as they were.
    not_copied: Sequence[str] = ()


async def hand_over_shared(
    session: AsyncSession, by: Principal | None, org_id: str, leaving: str, head_ids: Sequence[str]
) -> HandedOver:
    """Who holds what a person shared once they have held no role on the organisation for `HELD_FOR_DAYS`,
    or are erased before that (ADR 0295 §7, amended): each of `head_ids` that someone else reads goes to one
    of those readers (`_holder_of`), as they read it NOW, with its grants, its address and the published
    version, so that nobody's reading stops and there is somebody to unshare it. The person keeps an artifact
    of their own, shared with nobody, with everything they wrote (`_split`). The holder is told
    (`artifact_handed_over`). When no reader can hold it, or its file cannot be copied, and for a copy of a
    work item's output or of an offered tool, nothing changes hands: the caller stops the sharing.

    At the platform scope, the heads already held by the caller. The holder's own grant is left to the caller,
    which removes it."""
    from ..object_store import object_store
    from .assistant_delegations import end_for_artifacts  # it reaches the assistants, which reach this

    heads = list(
        (
            await session.execute(
                select(ArtifactHead)
                .where(
                    ArtifactHead.id.in_(head_ids),
                    ArtifactHead.owner_user_id == leaving,
                    ArtifactHead.source_work_item_id.is_(None),
                    ArtifactHead.taken_offer_id.is_(None),
                    ArtifactHead.published_version.is_not(None),
                )
                .order_by(ArtifactHead.id)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    organisation = await session.get(Organization, org_id)
    if not heads or organisation is None:
        return HandedOver()
    members = await _members_but(session, org_id, leaving)
    principals: dict[str, Principal | None] = {}
    groups: dict[str, dict[str, set[str]]] = {}
    handed: list[tuple[str, str]] = []
    not_copied: list[str] = []
    for head in heads:
        grants = list(
            (
                await session.execute(
                    select(ArtifactGrant)
                    .where(ArtifactGrant.head_id == head.id)
                    .order_by(ArtifactGrant.created_at, ArtifactGrant.id)
                )
            ).scalars()
        )
        published = (
            await session.execute(
                select(ArtifactRecord).where(
                    ArtifactRecord.head_id == head.id, ArtifactRecord.version == head.published_version
                )
            )
        ).scalar_one_or_none()
        if not grants or published is None:
            continue
        holder = await _holder_of(session, organisation, head, grants, published, members, principals, groups)
        if holder is None:
            continue
        restricted = bool(published.restricted)
        version = published.version
        try:
            own = await _split(session, object_store(), head, published, holder)
        except (ObjectStoreError, ApiError) as error:  # never holds back the removal of a person's access
            log.warning("person_artifacts.not_handed_over", artifact=head.id, error=str(error)[:200])
            not_copied.append(head.id)
            continue
        # A schedule and its delegation run in the name of the person who left: neither goes on.
        await end_for_artifacts(session, [head.id])
        await session.execute(delete(ArtifactSchedule).where(ArtifactSchedule.artifact_id == head.id))
        # What they offered as a tool is a revision of the artifact they keep.
        await session.execute(
            update(ToolOffer)
            .where(ToolOffer.artifact_id == head.id, ToolOffer.owner_user_id == leaving)
            .values(artifact_id=own.id, updated_at=ToolOffer.updated_at)
        )
        for grant in grants:
            grant.owner_user_id = holder
            grant.created_by = None  # the leaver's address: an erasure would not find it here
        handed.append((head.id, holder))
        await audit(
            session,
            by,
            "artifact.hand_over",
            org_id=org_id,
            target_type="artifact",
            target_id=head.id,
            name=head.name,
            version=version,
            before=leaving,
            after=holder,
            left_with_before=own.id,
        )
        await _tell_the_holder(session, organisation, head, holder, leaving, restricted)
    await session.flush()
    return HandedOver(handed, not_copied)


async def _tell_the_holder(
    session: AsyncSession,
    organisation: Organization,
    head: ArtifactHead,
    holder: str,
    leaving: str,
    restricted: bool,
) -> None:
    """One personal notice (ADR 0246) for the new owner: which artifact, by the title its readers are shown
    (withheld for a restricted one), and why. Never fails the departure."""
    from ..tenant_host import org_base_url
    from . import personal_notices  # it asks this module whether the person still reads

    base = await org_base_url(organisation.slug)
    await personal_notices.queue(
        session,
        org_id=head.org_id,
        user_id=holder,
        kind=personal_notices.ARTIFACT_HANDED_OVER,
        reference=f"{head.id}:{leaving}",
        payload=personal_notices.handed_over_of(
            artifact_id=head.id,
            url=f"{base}/artifacts/{head.id}",
            title=published_title(head),
            restricted=restricted,
        ),
    )


async def hand_over_artifacts(session: AsyncSession, tally: Tally, source: str, target: str) -> None:
    """A person's artifacts when their account is merged into another's (ADR 0325): the heads move with
    their grants, except one whose name the target already holds (it stays with the retired account: `kept`).
    A first-read mark the target already has is dropped (the target's wins); a published output it already
    has leaves the source's where it is. At the platform scope, the merge's."""
    held = {
        (row.origin, row.name)
        for row in (
            await session.execute(select(ArtifactHead).where(ArtifactHead.owner_user_id == target))
        ).scalars()
    }
    moved: list[str] = []
    for head in (
        await session.execute(select(ArtifactHead).where(ArtifactHead.owner_user_id == source))
    ).scalars():
        if (head.origin, head.name) in held:
            tally.add(tally.kept, "artifact_heads")
            continue
        head.owner_user_id = target
        held.add((head.origin, head.name))
        moved.append(head.id)
        tally.add(tally.moved, "artifact_heads")
    if moved:
        grants = (
            await session.execute(select(ArtifactGrant).where(ArtifactGrant.head_id.in_(moved)))
        ).scalars()
        for grant in grants:
            grant.owner_user_id = target
            tally.add(tally.moved, "artifact_grants")
    await session.flush()
    await transfer(
        session, tally, ArtifactRead, "reader_user_id", (source, target), key=("head_id", "version")
    )
    await transfer(
        session,
        tally,
        OutputPublication,
        "owner_user_id",
        (source, target),
        key=("work_item_id", "name"),
        conflict_keeps=True,
    )


#: (person, artifact, when): nothing of an artifact but who did what with one, and on what day.
Gesture = tuple[str, str, datetime]


async def gestures_since(
    session: AsyncSession, org_id: str, since: datetime
) -> tuple[list[Gesture], list[Gesture], list[Gesture]]:
    """For the organisation's totals only (`services.adoption`), read in the platform scope: the artifacts
    made since `since`, those written again on a later day than they were made, and those first read by
    someone other than their owner. Ids and dates: no title, no name, no content, and no caller may give one
    of these rows to a person."""
    made = await session.execute(
        select(ArtifactHead.owner_user_id, ArtifactHead.id, ArtifactHead.created_at).where(
            ArtifactHead.org_id == org_id, ArtifactHead.created_at >= since
        )
    )
    revisions = await session.execute(
        select(
            ArtifactHead.owner_user_id, ArtifactHead.id, ArtifactRecord.created_at, ArtifactHead.created_at
        )
        .join(ArtifactRecord, ArtifactRecord.head_id == ArtifactHead.id)
        .where(ArtifactHead.org_id == org_id, ArtifactRecord.version > 1, ArtifactRecord.created_at >= since)
    )
    reads = await session.execute(
        select(ArtifactRead.reader_user_id, ArtifactRead.head_id, ArtifactRead.created_at)
        .join(ArtifactHead, ArtifactHead.id == ArtifactRead.head_id)
        .where(
            ArtifactRead.org_id == org_id,
            ArtifactRead.created_at >= since,
            ArtifactRead.reader_user_id != ArtifactHead.owner_user_id,
        )
    )
    return (
        [(owner, head, at) for owner, head, at in made.tuples()],
        [(owner, head, at) for owner, head, at, born in revisions.tuples() if at.date() > born.date()],
        [(reader, head, at) for reader, head, at in reads.tuples()],
    )
