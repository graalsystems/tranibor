# SPDX-License-Identifier: Apache-2.0
"""Where a document's original bytes are kept and read (ADR 0365): the row, or the object store.

`keep` and `read` are the only writers and readers of `KnowledgeDocument.content`, `object_key` and
`content_sha256`. The setting `knowledge_originals_in_object_store` decides where a NEW original goes; a
read looks in both places whatever the setting says. No URL of the store ever leaves the platform: bytes
are served by the routes that checked the caller.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import Any
from uuid import uuid4

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStoreError
from tranibor_core import utcnow

from ..config import get_settings
from ..db.models import KnowledgeDocument
from ..db.models.object_deletions import ObjectDeletion
from ..db.session import after_end, session_scope, wrote_in_transaction
from ..errors import ApiError
from ..logging import get_logger
from ..object_store import object_store

logger = get_logger("tranibor.originals")

#: How long after a put its object may stay unnamed: far longer than any transaction that puts one.
GRACE = timedelta(hours=24)


class OriginalUnavailableError(ApiError):
    """The object store does not give back the bytes the row names: a 502 for a request."""

    def __init__(self, why: str) -> None:
        super().__init__(status.HTTP_502_BAD_GATEWAY, "Object store", why)


def columns() -> tuple[Any, ...]:
    """The columns `read` takes, in its order: what a reader selects with what it already checks."""
    d = KnowledgeDocument
    return (d.org_id, d.content, d.object_key, d.content_sha256)


def key_for(org_id: str) -> str:
    """A new key, never reused: under its organisation's id, which no rename changes."""
    return f"knowledge/{org_id}/{uuid4().hex}"


async def keep(session: AsyncSession, document: KnowledgeDocument, data: bytes) -> None:
    """Set `data` as the original of `document` (its `org_id` and `mime` already set); no flush.

    What it replaces in the store is deleted by the sweeper, once the change has committed."""
    if not get_settings().knowledge_originals_in_object_store:
        document.content, document.object_key, document.content_sha256 = data, None, None
        return
    key = key_for(document.org_id)
    await put(session, key, data, document.mime)
    document.content, document.object_key = None, key
    document.content_sha256 = hashlib.sha256(data).hexdigest()


async def put(session: AsyncSession, key: str, data: bytes, mime: str) -> None:
    """Write the object, after having written down that it goes if no row ever names it."""
    await _expect(session, key)
    try:
        await object_store().put(key, data, mime)
    except ObjectStoreError as error:
        logger.warning("originals.put_failed", key=key, error=str(error)[:300])
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Object store",
            "the object store did not take the file: try again later",
        ) from error


async def _expect(session: AsyncSession, key: str) -> None:
    async def write() -> None:
        async with session_scope(orgs="*") as other:
            other.add(ObjectDeletion(key=key, not_before=utcnow() + GRACE))

    # SQLite has one writer: a second connection would wait for the transaction its own caller holds.
    if get_settings().is_sqlite and wrote_in_transaction(session):
        after_end(session, write)
    else:
        await write()


async def read(
    org_id: str, content: bytes | None, object_key: str | None, sha256: str | None
) -> bytes | None:
    """The original of a row, from the columns its caller selected under its own rights; `None`: none kept.

    `content` wins: a replica from before ADR 0365 replaces it and leaves a key that is then stale."""
    if content is not None:
        return bytes(content)
    if object_key is None:
        return None
    if not object_key.startswith(f"knowledge/{org_id}/"):
        raise OriginalUnavailableError("the file's key is not one of its organisation")
    try:
        data = await object_store().get(object_key)
    except ObjectStoreError as error:
        logger.warning("originals.get_failed", key=object_key, error=str(error)[:300])
        raise OriginalUnavailableError("the file could not be read from the object store") from error
    if hashlib.sha256(data).hexdigest() != sha256:
        logger.error("originals.digest_mismatch", key=object_key)
        raise OriginalUnavailableError("the object store returned other bytes than the ones kept")
    return data
