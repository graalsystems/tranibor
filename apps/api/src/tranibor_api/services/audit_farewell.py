# SPDX-License-Identifier: Apache-2.0
"""An organisation's audit log outlives it (ADR 0363).

Deleting an organisation deletes its chain (`audit_log.org_id` cascades). Whoever deletes one therefore
calls, in one transaction:

    farewell = await seal_organisation_audit(session, principal, organisation)
    await session.delete(organisation)            # refused without the seal (`db.org_deletion`)
    await session.flush()
    await record_organisation_deletion(session, principal, farewell)

The seal writes the COMPLETE chain to the object store, one JSON line per entry in the SIEM export's format
(ADR 0207), each with its `canonical` text, so a third party verifies it with SHA-256 alone. It reads each
part back and compares. It refuses, with nothing deleted, when the store cannot keep it, unless the caller
asked to delete without an export, which the `org.delete` entry of the platform's chain then says. That
entry keeps the export's digest, the number of entries, the last `seq` and the last `hash`."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Text, cast, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStoreError
from tranibor_core import utcnow

from ..audit import record
from ..audit_chain import PAGE, Link, links_after, timestamp
from ..audit_export.events import SCHEMA, ExportEvent
from ..config import get_settings
from ..db.models import AuditChainHead, AuditLog, Organization
from ..db.org_deletion import mark_sealed
from ..db.session import in_platform_scope
from ..errors import conflict
from ..logging import get_logger
from ..object_store import object_store
from ..rbac import Principal

logger = get_logger(__name__)

#: The entry that opens the farewell, the last one of the chain it exports.
SEAL_ACTION = "org.audit.seal"
#: The entry of the platform's chain that outlives the organisation.
DELETE_ACTION = "org.delete"
#: Where the exports are written, under the object store's prefix: nothing purges it.
PREFIX = "audit-farewell"
#: The most entries one object holds, so that a long chain is not held in memory at once.
PART_ENTRIES = 20_000


@dataclass(frozen=True)
class AuditFarewell:
    """What is left to say of the chain that is about to go."""

    org_id: str
    slug: str
    entries: int
    last_seq: int | None
    last_hash: str | None
    #: `None`, and no part, when the deletion goes without an export.
    sha256: str | None = None
    parts: tuple[str, ...] = ()
    #: Where the first part is.
    url: str | None = None

    @property
    def exported(self) -> bool:
        return self.sha256 is not None

    def as_payload(self) -> dict[str, Any]:
        """The keys the `org.delete` entry carries."""
        return {
            "audit_exported": self.exported,
            "audit_entries": self.entries,
            "audit_last_seq": self.last_seq,
            "audit_last_hash": self.last_hash,
            "audit_sha256": self.sha256,
            "audit_parts": list(self.parts),
            "audit_url": self.url,
        }


async def _unchained(session: AsyncSession, org_id: str) -> AsyncIterator[Link]:
    """The entries outside a chain: all of them on SQLite, which keeps none; on PostgreSQL, those inserted
    with the trigger off, which go away with the rest and so belong in the file."""
    after: tuple[Any, str] | None = None
    while True:
        query = select(
            AuditLog.id,
            AuditLog.org_id,
            AuditLog.seq,
            AuditLog.ts,
            AuditLog.actor_kind,
            AuditLog.actor_id,
            AuditLog.action,
            AuditLog.target_type,
            AuditLog.target_id,
            cast(AuditLog.payload, Text).label("payload"),
            AuditLog.prev_hash,
            AuditLog.hash,
        ).where(AuditLog.org_id == org_id, AuditLog.seq.is_(None))
        if after is not None:
            query = query.where(tuple_(AuditLog.ts, AuditLog.id) > after)
        rows = (await session.execute(query.order_by(AuditLog.ts, AuditLog.id).limit(PAGE))).mappings()
        links = [Link(**row) for row in rows]
        for link in links:
            yield link
        if len(links) < PAGE:
            return
        after = (links[-1].ts, links[-1].id)


def _line(link: Link, slug: str) -> str:
    """One entry as the SIEM export writes it; an entry outside a chain has no place, hash nor canonical."""
    if link.seq is not None and link.prev_hash is not None and link.hash is not None:
        return ExportEvent(link, link.seq, link.prev_hash, link.hash, slug).message()
    body = {
        "schema": SCHEMA,
        "org": slug,
        "org_id": link.org_id,
        "seq": None,
        "prev_hash": None,
        "hash": None,
        "id": link.id,
        "ts": timestamp(link.ts),
        "actor_kind": link.actor_kind,
        "actor_id": link.actor_id,
        "action": link.action,
        "target_type": link.target_type,
        "target_id": link.target_id,
        "payload": json.loads(link.payload),
    }
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


async def _lines(session: AsyncSession, org_id: str, slug: str) -> AsyncIterator[str]:
    async for link in _unchained(session, org_id):
        yield _line(link, slug)
    after = 0
    while links := await links_after(session, org_id, after, PAGE):
        for link in links:
            yield _line(link, slug)
        after = int(links[-1].seq or 0)


async def _write(session: AsyncSession, org_id: str, slug: str) -> tuple[int, str, tuple[str, ...], str]:
    """The chain in the object store: how many entries, the SHA-256 of the parts concatenated in the order of
    their names, their keys and the first one's address. Each part is read back."""
    store = object_store()
    folder = f"{PREFIX}/{org_id}/{utcnow():%Y%m%dT%H%M%S%fZ}"
    digest = hashlib.sha256()
    entries = 0
    keys: list[str] = []
    url = ""
    buffer: list[str] = []

    async def flush_part() -> None:
        nonlocal url
        data = "".join(buffer).encode("utf-8")
        key = f"{folder}/audit-{len(keys) + 1:05d}.ndjson"
        written = await store.put(key, data, "application/x-ndjson")
        if await store.get(key) != data:
            raise ObjectStoreError("the object read back is not the one written")
        digest.update(data)
        keys.append(key)
        url = url or written
        buffer.clear()

    async for line in _lines(session, org_id, slug):
        buffer.append(line + "\n")
        entries += 1
        if len(buffer) >= PART_ENTRIES:
            await flush_part()
    if buffer:
        await flush_part()
    return entries, digest.hexdigest(), tuple(keys), url


def _refused(slug: str, why: str) -> Exception:
    return conflict(
        f"the audit log of `{slug}` could not be taken out before its deletion: {why}. Nothing was deleted. "
        "Configure an object store that keeps what it is given (`TRANIBOR_OBJECT_STORE_*`), or ask for the "
        "deletion without an audit export, which the platform's audit log records.",
        extra={"code": "audit_export_required"},
    )


async def seal_organisation_audit(
    session: AsyncSession,
    principal: Principal | None,
    organisation: Organization,
    *,
    without_export: bool = False,
) -> AuditFarewell:
    """Takes the organisation's chain out of the database and allows its deletion in this transaction.

    The seal is itself an entry, written first: on PostgreSQL it locks the chain's head until the
    transaction ends, so nothing can be added after the export was read and before the rows go. A 409
    (`audit_export_required`) when the export cannot be kept and `without_export` is false."""
    org_id, slug = organisation.id, organisation.slug
    async with in_platform_scope(session):
        await record(
            session,
            principal,
            SEAL_ACTION,
            org_id=org_id,
            target_type="org",
            target_id=org_id,
            without_export=without_export,
        )
        await session.flush()
        head = (
            await session.execute(
                select(AuditChainHead.seq, AuditChainHead.hash).where(AuditChainHead.chain == org_id)
            )
        ).first()
        last_seq, last_hash = (head.seq, head.hash) if head is not None else (None, None)
        if without_export:
            count = (
                await session.execute(
                    select(func.count()).select_from(AuditLog).where(AuditLog.org_id == org_id)
                )
            ).scalar_one()
            farewell = AuditFarewell(org_id, slug, int(count), last_seq, last_hash)
        else:
            settings = get_settings()
            if settings.object_store_url.startswith("memory://") and not settings.fakes:
                raise _refused(slug, "the object store is in memory and forgets at the next restart")
            try:
                entries, sha256, keys, url = await _write(session, org_id, slug)
            except (ObjectStoreError, OSError) as error:
                logger.warning("audit.farewell.failed", org=slug, error=str(error)[:200])
                raise _refused(slug, f"the object store did not keep it ({type(error).__name__})") from None
            farewell = AuditFarewell(org_id, slug, entries, last_seq, last_hash, sha256, keys, url)
    mark_sealed(session, org_id)
    return farewell


async def record_organisation_deletion(
    session: AsyncSession, principal: Principal | None, farewell: AuditFarewell, **detail: Any
) -> None:
    """The platform's entry that outlives the organisation: `org.delete`, with what its audit log was."""
    await record(
        session,
        principal,
        DELETE_ACTION,
        org_id=None,
        target_type="org",
        target_id=farewell.org_id,
        **{"slug": farewell.slug, **detail, **farewell.as_payload()},
    )
