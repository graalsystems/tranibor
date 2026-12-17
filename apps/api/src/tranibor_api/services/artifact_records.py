# SPDX-License-Identifier: Apache-2.0
"""The records an artifact with data keeps (S97-09b, ADR 0314 §2, §3, §5 and §9): read, written and erased.

**Whose.** A record belongs to the artifact's head, not to a revision: a new revision of the page runs on the
same records. Every function here takes the head from `person_artifacts.readable_head`, the door every read
of a person's artifact goes through (ADR 0295 §8): whoever may not read the artifact is answered 404 as for
one that does not exist, before anything of its records is looked at. A collection is `shared`, one set of
records every reader reads, or `private`, each reader's own: nobody, the owner included, reads another
reader's private ones.

**Who writes** (`rights_of`, ADR 0314 §3). A viewer reads the shared records and reads and writes its own
private ones; an editor writes the shared ones too; the owner is an editor. A write the caller's role does
not allow is refused here (403 `read_only`), whatever the page asked, and on PostgreSQL by the table's
policies as well.

**Against which manifest** (`manifest_of`). The one the caller's revision of the page declares: the published
version for a reader, who reads nothing else (ADR 0295 §9), and the latest for the owner. A write is checked
against its collection there (`tranibor_core.artifact_records.record_problem`); a record written under an
earlier schema is kept and answered with `matches: false`, never dropped. A collection the manifest no longer
declares is answered to the owner alone, every record of it not matching, and only the owner deletes from it;
nobody writes to it.

**A version on each record.** A record is created at version 1; a write names the version it read (none, to
create one), and one that names another is stale and refused (409 `stale_version`, with the current version),
so that two writers never overwrite each other silently. There is no stream of changes: a page lists again.

**Limits** (ADR 0314 §2 and §5), each refused with a sentence that says which: `MAX_RECORDS` a collection (a
private collection counts each reader's own), `MAX_RECORD_BYTES` a record, as canonical JSON, and
`WRITES_PER_MINUTE` writes and deletes per reader and artifact, on each replica and in memory as the
platform's other limits are (`rate_limit.py`).

**Written only where records are on** (S97-09j). `put_record` and `delete_record` refuse with 403
`records_off` while the organisation's `artifacts.records` is not `on`, whoever calls them: the console's
relay, a person's own client, `write_records`. Reading and the export do not ask, so that what was kept stays
readable, and can be taken away, once the setting is turned off.

**Audited.** `artifact.record.write` and `artifact.record.delete`: who (the audit row's actor), which head,
collection, scope and record, and its version; never the data.

**The channel of a page** (S97-09d, ADR 0314 §4, `channel_for`). When the console asks for the address of a
page that runs, it is also told whether to answer the page's request for a channel (`open`, or `none` for a
revision that declares no records), the collections of THAT revision, the only ones it relays, and the
caller's rights, which the page reads as `can('write')`. The console relays the page's four messages to the
routes below, as the reader; everything is checked here again.

**Erased** (ADR 0314 §9). A record goes with its head (a foreign key: every erasure of a head takes its
records). When a person's membership of the organisation ends at every level, their private records there go
with it and the `updated_by` of the shared records they wrote last is pseudonymised (`forget_member`). The
erasure by user does the same on the artifacts of the installation it is asked of (`forget_reader`, S97-09g).
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from fastapi import status as http
from sqlalchemy import Select, delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStore
from tranibor_core import utcnow
from tranibor_core.artifact_records import (
    Collection,
    Manifest,
    ManifestError,
    manifest_in_page,
    record_problem,
)
from tranibor_core.artifact_records_setting import records_enabled_of

from ..audit import record as audit
from ..config import get_settings
from ..db.models import ArtifactDataRecord, ArtifactPageOpening, ArtifactRecord, Organization
from ..db.models.artifact_records import PRIVATE, SHARED
from ..errors import ApiError, conflict, not_found, unprocessable
from ..keyset import keyset_page
from ..rate_limit import RateLimiter
from ..rbac import Principal
from ..schemas import PageMeta
from . import person_artifacts
from .artifacts import content_or_conflict

if TYPE_CHECKING:  # `deps` imports the services
    from ..deps import Page

#: How many records one collection holds (ADR 0314 §2); a private collection counts each reader's own.
MAX_RECORDS: Final = 5_000
#: How large one record is, as canonical JSON (ADR 0314 §2).
MAX_RECORD_BYTES: Final = 16 * 1024
#: How many writes and deletes one reader makes on one artifact in a minute (ADR 0314 §5).
WRITES_PER_MINUTE: Final = 60
WRITES = RateLimiter(WRITES_PER_MINUTE)
#: The id a page gives a record: what its route names.
RECORD_ID: Final = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
#: What `updated_by` becomes once its writer's membership ended: one token per erasure, linked to nobody.
FORMER_READER: Final = "former-reader"

#: The codes of the refusals, for a relay and a console that name the reason.
UNKNOWN_COLLECTION: Final = "unknown_collection"
MANIFEST_UNREADABLE: Final = "manifest_unreadable"
READ_ONLY: Final = "read_only"
RECORD_ID_REFUSED: Final = "record_id"
RECORD_INVALID: Final = "record_invalid"
RECORD_TOO_LARGE: Final = "record_too_large"
TOO_MANY_RECORDS: Final = "too_many_records"
TOO_MANY_WRITES: Final = "too_many_writes"
STALE_VERSION: Final = "stale_version"
RECORDS_OFF: Final = "records_off"

#: A manifest by the digest of the revision it was read from: a revision never changes (ADR 0049 §6), so
# neither : does what it declares. Bounded; the least recently read goes first.
_MANIFESTS: OrderedDict[str, Manifest | None] = OrderedDict()
_MANIFESTS_KEPT: Final = 256


@dataclass(frozen=True, slots=True)
class Rights:
    """What the caller may do with the records of one artifact (ADR 0314 §3)."""

    #: The head's owner: an editor, who also reads what an earlier manifest left.
    owner: bool
    #: Whether they write the shared records: the owner and an editor. Everyone who reads writes their own
    #: private ones.
    writes_shared: bool

    @property
    def role(self) -> str:
        return "owner" if self.owner else ("editor" if self.writes_shared else "viewer")

    def writes(self, scope: str) -> bool:
        return scope == PRIVATE or self.writes_shared


@dataclass(frozen=True, slots=True)
class Kept:
    """A record as its caller is answered it: the row, and whether it matches its collection's schema now."""

    row: ArtifactDataRecord
    matches: bool


@dataclass(frozen=True, slots=True)
class Listed:
    """One page of a collection's records, and what the caller may do with them."""

    collection: str
    #: The scope the manifest declares; `None` for a collection it no longer declares (the owner's view).
    scope: str | None
    rights: Rights
    records: list[Kept]
    meta: PageMeta


@dataclass(frozen=True, slots=True)
class _Asked:
    """The head a door handed over, the caller's rights on it, and the collection its manifest declares."""

    opened: person_artifacts.Opened
    rights: Rights
    declared: Collection | None


def rights_of(opened: person_artifacts.Opened) -> Rights:
    """What the caller is to the records: the owner is an editor; a reader is an editor when a grant of role
    `editor` names them (S97-09c, `artifact_access.edits`), a viewer otherwise."""
    return Rights(owner=opened.is_owner, writes_shared=opened.writes_shared)


# -- the manifest of the caller's revision ------------------------------------------------------------------


async def manifest_of(
    session: AsyncSession, store: ObjectStore, opened: person_artifacts.Opened
) -> Manifest | None:
    """What the caller's revision of the page declares: the published one for a reader, the latest for the
    owner; `None` for one that is no page, or a page that declares no records. 409 `manifest_unreadable` for a
    page whose manifest cannot be read (one written before S97-09a checked it)."""
    revision: ArtifactRecord | None = (
        await person_artifacts.latest_of(session, opened.head) if opened.is_owner else opened.published
    )
    return await _declared_by(store, revision)


async def _declared_by(store: ObjectStore, revision: ArtifactRecord | None) -> Manifest | None:
    """What one revision of the page declares; `None` for no page or no records, 409 `manifest_unreadable`
    for a manifest that cannot be read."""
    if revision is None or revision.type != "html":
        return None
    if revision.digest in _MANIFESTS:
        _MANIFESTS.move_to_end(revision.digest)
        return _MANIFESTS[revision.digest]
    raw = await content_or_conflict(store, revision)
    try:
        manifest = manifest_in_page(raw.decode("utf-8", errors="replace"))
    except ManifestError as error:
        raise conflict(
            f"version {revision.version} of this page declares records the platform cannot read: {error}",
            extra={"code": MANIFEST_UNREADABLE},
        ) from error
    _MANIFESTS[revision.digest] = manifest
    while len(_MANIFESTS) > _MANIFESTS_KEPT:
        _MANIFESTS.popitem(last=False)
    return manifest


# -- the channel of a page the console frames (S97-09d, ADR 0314 §4) ----------------------------------------

#: The console opens a channel for the page, and relays its four messages.
CHANNEL_OPEN: Final = "open"
#: The revision declares no records: nothing is offered.
CHANNEL_NONE: Final = "none"
#: The organisation's `artifacts.records` is off (S97-09e, ADR 0314 §6).
CHANNEL_OFF: Final = "off"
#: The caller is not the owner, and the owner never opened this revision (S97-09e, ADR 0314 §6).
CHANNEL_OWNER_NOT_OPENED: Final = "owner_not_opened"


@dataclass(frozen=True, slots=True)
class Channel:
    """What the console's relay is told when it frames one revision of a page: whether it answers the page's
    request for a channel, the collections that revision declares (the only ones it relays), and what the
    reader may write, which the page reads as `can('write')`."""

    state: str
    collections: tuple[Collection, ...]
    rights: Rights


async def channel_for(
    session: AsyncSession, store: ObjectStore, opened: person_artifacts.Opened, revision: ArtifactRecord
) -> Channel:
    """The channel of `revision`, a version the door let the caller run (`artifact_pages.ask` said yes, so
    it is neither restricted nor tainted: ADR 0301 §2 holds for a page with records as for any other).

    The collections are the ones THAT revision declares, the one in the frame: the relay refuses a message
    on any other before the API is asked, and the API checks each request again against the caller's own
    revision (`manifest_of`). A manifest that cannot be read opens nothing.

    Then, in this order (S97-09e, ADR 0314 §6): the owner's opening of a revision that declares records is
    recorded, whatever the setting, since they saw it run; the organisation's `artifacts.records` must be
    `on` (`off`); and anyone but the owner waits until the owner opened THIS revision (`owner_not_opened`),
    so that no new code reaches existing records before the person who owns them has seen it."""
    rights = rights_of(opened)
    try:
        manifest = await _declared_by(store, revision)
    except ApiError:
        manifest = None
    if manifest is None or not manifest.collections:
        return Channel(CHANNEL_NONE, (), rights)
    if opened.is_owner:
        await _note_the_owners_opening(session, opened, revision)
    organisation = await session.get(Organization, opened.head.org_id)
    if not records_enabled_of(organisation.settings if organisation is not None else None):
        return Channel(CHANNEL_OFF, (), rights)
    if not opened.is_owner and not await opened_by_its_owner(session, revision):
        return Channel(CHANNEL_OWNER_NOT_OPENED, (), rights)
    return Channel(CHANNEL_OPEN, manifest.collections, rights)


async def opened_by_its_owner(session: AsyncSession, revision: ArtifactRecord) -> bool:
    """Whether the owner of the artifact opened this revision as a page once (S97-09e)."""
    found = await session.execute(
        select(ArtifactPageOpening.id).where(ArtifactPageOpening.revision_id == revision.id)
    )
    return found.first() is not None


async def _note_the_owners_opening(
    session: AsyncSession, opened: person_artifacts.Opened, revision: ArtifactRecord
) -> None:
    """Records the owner's first opening of `revision`, of the head the door handed over; a second one, or two
    at once, change nothing."""
    head = opened.head
    if await opened_by_its_owner(session, revision):
        return
    try:
        async with session.begin_nested():
            session.add(
                ArtifactPageOpening(
                    org_id=head.org_id, head_id=head.id, revision_id=revision.id, opened_at=utcnow()
                )
            )
            await session.flush()
    except IntegrityError:  # opened in another request meanwhile
        return


def _unknown(collection: str) -> ApiError:
    return ApiError(
        http.HTTP_404_NOT_FOUND,
        "Collection not found",
        f"this artifact's page declares no collection `{collection}`",
        extra={"code": UNKNOWN_COLLECTION},
    )


async def _asked(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    head_id: str,
    collection: str,
    *,
    declared_only: bool,
) -> _Asked:
    """The door, then the collection: 404 for an artifact the caller does not read, 404 `unknown_collection`
    for a collection its manifest does not declare, unless the owner asks and `declared_only` is false."""
    opened = await person_artifacts.readable_head(session, principal, head_id)
    rights = rights_of(opened)
    manifest = await manifest_of(session, store, opened)
    declared = manifest.collection(collection) if manifest is not None else None
    if declared is None and (declared_only or not rights.owner):
        raise _unknown(collection)
    return _Asked(opened, rights, declared)


def _visible(asked: _Asked, principal: Principal, collection: str) -> Select[ArtifactDataRecord]:
    """The records of the collection the caller reads: the shared ones and their own private ones; for anyone
    but the owner, only those of the scope the manifest declares."""
    query = select(ArtifactDataRecord).where(
        ArtifactDataRecord.head_id == asked.opened.head.id,
        ArtifactDataRecord.collection == collection,
        or_(ArtifactDataRecord.scope == SHARED, ArtifactDataRecord.owner_user_id == principal.user_id),
    )
    if asked.declared is not None and not asked.rights.owner:
        query = query.where(ArtifactDataRecord.scope == asked.declared.scope)
    return query


def _kept(asked: _Asked, row: ArtifactDataRecord) -> Kept:
    declared = asked.declared
    matches = (
        declared is not None and row.scope == declared.scope and record_problem(declared, row.data) is None
    )
    return Kept(row, matches)


# -- reading ------------------------------------------------------------------------------------------------


async def list_records(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    head_id: str,
    collection: str,
    page: Page,
) -> Listed:
    """One page of the collection's records the caller reads, oldest first."""
    asked = await _asked(session, store, principal, head_id, collection, declared_only=False)
    rows, meta = await keyset_page(
        session,
        _visible(asked, principal, collection),
        sort=ArtifactDataRecord.created_at,
        tiebreak=ArtifactDataRecord.id,
        page=page,
        descending=False,
    )
    scope = asked.declared.scope if asked.declared is not None else None
    return Listed(collection, scope, asked.rights, [_kept(asked, row) for row in rows], meta)


async def _one(
    session: AsyncSession, asked: _Asked, principal: Principal, collection: str, record_id: str
) -> Any:
    found = await session.execute(
        _visible(asked, principal, collection)
        .where(ArtifactDataRecord.record_id == record_id)
        .order_by(ArtifactDataRecord.scope)
    )
    return found.scalars().first()


async def get_record(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    head_id: str,
    collection: str,
    record_id: str,
) -> tuple[Kept, Rights]:
    """One record the caller reads; 404 otherwise."""
    asked = await _asked(session, store, principal, head_id, collection, declared_only=False)
    row = await _one(session, asked, principal, collection, record_id)
    if row is None:
        raise not_found("Record", record_id)
    return _kept(asked, row), asked.rights


async def every_record(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    head_id: str,
    collection: str,
) -> tuple[str, Collection | None, list[ArtifactDataRecord]]:
    """Every record of the collection the caller reads, oldest first, for the console's export (S97-09g, ADR
    0314 §8): the title the caller is shown, the collection the caller's manifest declares (`None` for one it
    no longer declares, which only the owner is answered), and the rows. The same door and the same records as
    `list_records`, unpaginated: a collection holds 5,000 records at most."""
    asked = await _asked(session, store, principal, head_id, collection, declared_only=False)
    found = await session.execute(
        _visible(asked, principal, collection).order_by(ArtifactDataRecord.created_at, ArtifactDataRecord.id)
    )
    return asked.opened.title, asked.declared, list(found.scalars())


# -- writing ------------------------------------------------------------------------------------------------


def _admitted(principal: Principal, head_id: str) -> None:
    """60 writes and deletes a minute per reader and artifact (429 `too_many_writes`)."""
    admitted, retry_after = WRITES.admits(f"{principal.user_id}:{head_id}")
    if not admitted:
        raise ApiError(
            http.HTTP_429_TOO_MANY_REQUESTS,
            "Too many writes",
            f"you wrote this artifact's records {WRITES_PER_MINUTE} times in the last minute, its limit: "
            f"try again in {retry_after} seconds",
            retry_after=retry_after,
            extra={"code": TOO_MANY_WRITES},
        )


async def _records_on(session: AsyncSession, asked: _Asked) -> None:
    """A write while the organisation's `artifacts.records` is off is refused (403 `records_off`, S97-09j):
    the channel is closed then, and a person's own client, which reaches these routes without a page, is
    refused the same. Reading and the export stay open, so that what was kept can still be read and taken
    away once the setting is off."""
    organisation = await session.get(Organization, asked.opened.head.org_id)
    if not records_enabled_of(organisation.settings if organisation is not None else None):
        raise ApiError(
            http.HTTP_403_FORBIDDEN,
            "Records are off",
            "this organisation has not turned an artifact's records on, so they are read and exported but "
            "not written: its administrator turns them on in the console's artifact settings",
            extra={"code": RECORDS_OFF},
        )


def _may_write(asked: _Asked, scope: str) -> None:
    if not asked.rights.writes(scope):
        raise ApiError(
            http.HTTP_403_FORBIDDEN,
            "Forbidden",
            "you read this artifact's shared records and do not write them: its owner may make you an editor",
            extra={"code": READ_ONLY},
        )


def _stale(current: int | None) -> ApiError:
    said = (
        f"this record is at version {current} now: list it again, then write"
        if current is not None
        else "this record does not exist any more, or exists already: list again, then write"
    )
    return conflict(said, extra={"code": STALE_VERSION, "current_version": current})


def _checked_id(record_id: str) -> None:
    if not RECORD_ID.fullmatch(record_id):
        raise unprocessable(
            "a record's id is 1 to 64 letters, digits, `-` and `_`", extra={"code": RECORD_ID_REFUSED}
        )


def _checked_data(declared: Collection, data: Any) -> None:
    problem = record_problem(declared, data)
    if problem is not None:
        raise unprocessable(f"the record is refused: {problem}", extra={"code": RECORD_INVALID})
    size = len(json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    if size > MAX_RECORD_BYTES:
        raise ApiError(
            http.HTTP_413_CONTENT_TOO_LARGE,
            "Record too large",
            f"a record is at most {MAX_RECORD_BYTES // 1024} KiB, and this one is {size} bytes",
            extra={"code": RECORD_TOO_LARGE},
        )


async def _hold_collection(session: AsyncSession, head_id: str, collection: str, owner: str | None) -> None:
    """Two first writes of a collection's 5,000th record wait for each other (PostgreSQL); SQLite writes one
    transaction at a time."""
    if not get_settings().is_sqlite:
        held = f"artifact-records:{head_id}:{collection}:{owner or ''}".encode()
        number = int.from_bytes(hashlib.sha256(held).digest()[:8], "big", signed=True)
        await session.execute(text("SELECT pg_advisory_xact_lock(:n)"), {"n": number})


async def _counted(
    session: AsyncSession, head_id: str, collection: str, scope: str, owner: str | None
) -> int:
    query = (
        select(func.count())
        .select_from(ArtifactDataRecord)
        .where(
            ArtifactDataRecord.head_id == head_id,
            ArtifactDataRecord.collection == collection,
            ArtifactDataRecord.scope == scope,
        )
    )
    if owner is not None:
        query = query.where(ArtifactDataRecord.owner_user_id == owner)
    return int((await session.execute(query)).scalar_one())


async def put_record(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    head_id: str,
    collection: str,
    record_id: str,
    *,
    data: Any,
    version: int | None,
) -> tuple[Kept, bool]:
    """Writes one record of a collection the caller's revision declares: creates it when `version` is none (or
    0), or replaces the one at `version`. The record, and whether this call created it.

    Refused, in this order: 404 (the artifact, then the collection), 422 `record_id`, 403 `records_off`
    (the organisation's `artifacts.records` is not `on`), 403 `read_only`, 429 `too_many_writes`, 422
    `record_invalid`, 413 `record_too_large`, 409 `stale_version`, 409 `too_many_records`."""
    _checked_id(record_id)
    asked = await _asked(session, store, principal, head_id, collection, declared_only=True)
    declared = asked.declared
    assert declared is not None  # declared_only
    await _records_on(session, asked)
    _may_write(asked, declared.scope)
    _admitted(principal, head_id)
    _checked_data(declared, data)
    owner = principal.user_id if declared.scope == PRIVATE else None
    head = asked.opened.head
    await _hold_collection(session, head.id, collection, owner)
    found = await session.execute(
        select(ArtifactDataRecord).where(
            ArtifactDataRecord.head_id == head.id,
            ArtifactDataRecord.collection == collection,
            ArtifactDataRecord.scope == declared.scope,
            ArtifactDataRecord.owner_user_id == owner
            if owner is not None
            else ArtifactDataRecord.owner_user_id.is_(None),
            ArtifactDataRecord.record_id == record_id,
        )
    )
    row = found.scalar_one_or_none()
    now = utcnow()
    if row is None:
        if version:
            raise _stale(None)
        if await _counted(session, head.id, collection, declared.scope, owner) >= MAX_RECORDS:
            raise conflict(
                f'the collection "{collection}" holds {MAX_RECORDS} records, its limit: delete one first',
                extra={"code": TOO_MANY_RECORDS},
            )
        row = ArtifactDataRecord(
            org_id=head.org_id,
            head_id=head.id,
            collection=collection,
            scope=declared.scope,
            owner_user_id=owner,
            record_id=record_id,
            data=data,
            version=1,
            updated_by=principal.user_id,
            created_at=now,
            updated_at=now,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError as error:  # the same record, created meanwhile
            raise _stale(None) from error
        created = True
    else:
        if version != row.version:
            raise _stale(row.version)
        moved = await session.execute(
            update(ArtifactDataRecord)
            .where(ArtifactDataRecord.id == row.id, ArtifactDataRecord.version == row.version)
            .values(data=data, version=row.version + 1, updated_by=principal.user_id, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        if not moved.rowcount:  # type: ignore[attr-defined]
            raise _stale(None)
        await session.refresh(row)
        created = False
    await audit(
        session,
        principal,
        "artifact.record.write",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        collection=collection,
        scope=declared.scope,
        record=record_id,
        version=row.version,
        created=created,
    )
    return Kept(row, True), created


async def delete_record(
    session: AsyncSession,
    store: ObjectStore,
    principal: Principal,
    head_id: str,
    collection: str,
    record_id: str,
    *,
    version: int,
) -> None:
    """Deletes one record the caller reads and may write, at the `version` they read (409 `stale_version`
    otherwise). The owner also deletes from a collection the manifest no longer declares. Refused with 403
    `records_off` while the organisation's `artifacts.records` is not `on`, as a write is."""
    _checked_id(record_id)
    asked = await _asked(session, store, principal, head_id, collection, declared_only=False)
    await _records_on(session, asked)
    row = await _one(session, asked, principal, collection, record_id)
    if row is None:
        raise not_found("Record", record_id)
    _may_write(asked, row.scope)
    _admitted(principal, head_id)
    if version != row.version:
        raise _stale(row.version)
    gone = await session.execute(
        delete(ArtifactDataRecord)
        .where(ArtifactDataRecord.id == row.id, ArtifactDataRecord.version == version)
        .execution_options(synchronize_session=False)
    )
    if not gone.rowcount:  # type: ignore[attr-defined]
        raise _stale(None)
    head = asked.opened.head
    await audit(
        session,
        principal,
        "artifact.record.delete",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        collection=collection,
        scope=row.scope,
        record=record_id,
        version=version,
    )


# -- erasure (ADR 0314 §9) ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Forgotten:
    """What a membership that ended took of the records, in numbers."""

    private: int = 0
    pseudonymised: int = 0


async def _forget(session: AsyncSession, user_id: str, *where: Any) -> Forgotten:
    """The person's private records among those `where` selects go, and the shared ones they wrote last name
    nobody (`former-reader:<random>`, one token for this erasure, which nothing links back)."""
    private = await session.execute(
        delete(ArtifactDataRecord)
        .where(*where, ArtifactDataRecord.scope == PRIVATE, ArtifactDataRecord.owner_user_id == user_id)
        .execution_options(synchronize_session=False)
    )
    token = f"{FORMER_READER}:{secrets.token_hex(8)}"
    shared = await session.execute(
        update(ArtifactDataRecord)
        .where(*where, ArtifactDataRecord.updated_by == user_id)
        .values(updated_by=token)
        .execution_options(synchronize_session=False)
    )
    return Forgotten(
        private=int(private.rowcount or 0),  # type: ignore[attr-defined]
        pseudonymised=int(shared.rowcount or 0),  # type: ignore[attr-defined]
    )


async def forget_member(session: AsyncSession, org_id: str, user_id: str) -> Forgotten:
    """A person who is no longer a member of the organisation at any level: their private records there go,
    and the shared records they wrote last name nobody. Called at the platform scope, by
    `artifact_grants.forget_member`."""
    return await _forget(session, user_id, ArtifactDataRecord.org_id == org_id)


async def forget_reader(session: AsyncSession, org_id: str, user_id: str, heads: Any) -> Forgotten:
    """The erasure by user's part (S97-09g, ADR 0314 §9, ADR 0133 §6): on the heads `heads` selects (their
    ids: the installation's, which `person_artifacts.erase_of_person` says), the person's private records go
    and the shared records they wrote last name nobody, as when their membership ends; their own heads took
    their records with them. Called at the platform scope: these are other people's artifacts."""
    return await _forget(
        session, user_id, ArtifactDataRecord.org_id == org_id, ArtifactDataRecord.head_id.in_(heads)
    )
