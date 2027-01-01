# SPDX-License-Identifier: Apache-2.0
"""The files a person of an app sends before the work item that holds them (S112-26).

A file is judged by its first bytes, never by what it is declared to be; the name it came with is shown back
and reaches no path. It is kept an hour, for its sender's next start in the same installation: anybody else's,
another installation's, one already taken and an expired one are refused in the same words.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import Request
from tranibor_adapters.storage import ObjectStoreError
from tranibor_contracts import artifact_digest
from tranibor_core import utcnow

from ... import audit
from ...app_sessions import AppContext
from ...config import Settings
from ...db.models import AppUpload
from ...db.session import session_scope
from ...errors import ApiError, unprocessable, upstream
from ...knowledge.formats import DocumentRefusedError, accept, safe_filename
from ...logging import get_logger
from ...object_store import object_store
from ..budgets import lock_budget_scopes

log = get_logger("tranibor.apps.uploads")

MAX_BYTES: Final = 10 * 1024 * 1024
#: What the multipart envelope adds to the file.
ENVELOPE: Final = 64 * 1024
#: How many files a person may hold at once.
MOST_LIVE: Final = 20
KEPT: Final = timedelta(hours=1)
_PURGED_AT_ONCE: Final = 200
#: type → (its first bytes, extension, media type)
_TYPES: Final = {
    "png": (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    "jpeg": (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    "pdf": (b"%PDF-", "pdf", "application/pdf"),
}
_GONE: Final = "this file is no longer here: add it again"


def _refused(code: str, detail: str) -> ApiError:
    error = unprocessable(detail, [{"loc": ["body", "file"], "msg": detail}])
    error.extra["code"] = code
    return error


class _InMemory(MultiPartParser):
    """Starlette writes a file of a form to disk past 1 MiB; these stay in memory, under their limit."""

    spool_max_size = MAX_BYTES + ENVELOPE + 1


def _too_large() -> ApiError:
    return _refused("too_large", f"a file holds {MAX_BYTES} bytes at most")


async def read_file(request: Request) -> tuple[bytes, str]:
    """The multipart field `file` and the name it came with, refused as soon as it passes the limit."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES + ENVELOPE:
        raise _too_large()

    async def _bounded() -> AsyncGenerator[bytes, None]:
        read = 0
        async for chunk in request.stream():
            read += len(chunk)
            if read > MAX_BYTES + ENVELOPE:
                raise _too_large()
            yield chunk

    if not request.headers.get("content-type", "").startswith("multipart/form-data"):
        raise _refused("not_a_file", "expected a multipart body with a `file`")
    try:
        form = await _InMemory(request.headers, _bounded(), max_files=1, max_fields=1).parse()
    except MultiPartException as exc:
        raise _refused("not_a_file", exc.message) from None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise _refused("not_a_file", "expected a `file` in the multipart body")
        data = await upload.read(MAX_BYTES + 1)
        name = upload.filename or ""
    finally:
        await form.close()
    if len(data) > MAX_BYTES:
        raise _too_large()
    return data, name


def _type_of(data: bytes) -> str:
    for type_, (magic, _extension, _media) in _TYPES.items():
        if data.startswith(magic):
            if type_ == "pdf":
                try:
                    accept("document.pdf", data)
                except DocumentRefusedError as refusal:
                    raise _refused("not_accepted", str(refusal)) from refusal
            return type_
    raise _refused("not_accepted", "only a PNG, a JPEG or a PDF file is taken")


def media_type_of(row: AppUpload) -> str:
    return _TYPES[row.type][2]


def extension_of(row: AppUpload) -> str:
    return _TYPES[row.type][1]


async def keep(session: AsyncSession, ctx: AppContext, data: bytes, filename: str) -> AppUpload:
    """Checks the file, keeps its bytes and its row for an hour."""
    type_ = _type_of(data)
    org_id, user_id, now = ctx.installation.org_id, ctx.principal.user_id, utcnow()
    # One at a time per person, so that the count holds.
    await lock_budget_scopes(session, [f"app-uploads:{ctx.installation.id}:{user_id}"])
    live = await session.execute(
        select(func.count())
        .select_from(AppUpload)
        .where(
            AppUpload.installation_id == ctx.installation.id,
            AppUpload.user_id == user_id,
            AppUpload.used_by.is_(None),
            AppUpload.expires_at > now,
        )
    )
    if live.scalar_one() >= MOST_LIVE:
        raise ApiError(
            409,
            "Conflict",
            f"{MOST_LIVE} files already wait to be sent: send them or wait an hour",
            extra={"code": "too_many_uploads"},
        )
    identifier = str(uuid4())
    row = AppUpload(
        id=identifier,
        org_id=org_id,
        installation_id=ctx.installation.id,
        user_id=user_id,
        name=safe_filename(filename) or f"file.{_TYPES[type_][1]}",
        type=type_,
        digest=artifact_digest(data),
        bytes=len(data),
        storage_key=f"orgs/{org_id}/app-uploads/{identifier}",
        expires_at=now + KEPT,
    )
    session.add(row)
    await session.flush()
    try:
        await object_store().put(row.storage_key, data, media_type_of(row))
    except ObjectStoreError as failed:
        log.error("apps.upload.not_stored", error=str(failed))
        raise upstream("object-store", "the file could not be stored; nothing was recorded") from failed
    await audit.record(
        session,
        ctx.principal,
        "app.upload",
        org_id=org_id,
        target_type="app_installation",
        target_id=ctx.installation.id,
        bytes=row.bytes,
        digest=row.digest,
    )
    return row


@dataclass(frozen=True, slots=True)
class Taken:
    row: AppUpload
    data: bytes


async def take(session: AsyncSession, ctx: AppContext, ids: Sequence[str]) -> list[Taken]:
    """The caller's live uploads `ids`, in that order, locked until the transaction ends: two starts never
    take one file. The caller sets `used_by` once its work item exists."""
    if len(set(ids)) != len(ids):
        raise unprocessable("a file is named twice", [{"loc": ["body", "uploads"], "msg": "named twice"}])
    if not ids:
        return []
    rows = await session.execute(
        select(AppUpload)
        .where(
            AppUpload.id.in_(ids),
            AppUpload.installation_id == ctx.installation.id,
            AppUpload.user_id == ctx.principal.user_id,
            AppUpload.used_by.is_(None),
            AppUpload.expires_at > utcnow(),
        )
        .order_by(AppUpload.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    found = {row.id: row for row in rows.scalars()}
    if len(found) != len(ids):
        raise _refused("upload_gone", _GONE)
    taken = []
    for upload_id in ids:
        row = found[upload_id]
        try:
            data = await object_store().get(row.storage_key)
        except ObjectStoreError as failed:
            log.error("apps.upload.unreadable", error=str(failed))
            raise upstream("object-store", "a file could not be read; nothing was started") from failed
        if artifact_digest(data) != row.digest:
            log.error("apps.upload.corrupted", upload=row.id)
            raise _refused("upload_gone", _GONE)
        taken.append(Taken(row, data))
    return taken


async def purge(settings: Settings, *, now: datetime) -> int:
    """Delete the uploads whose hour is over, their stored bytes included.

    Called every minute by `passes`, on one replica at a time. It opens its own database
    sessions. Returns how many it deleted. One whose bytes the store does not let go stays for the next round.
    """
    async with session_scope(orgs="*") as session:
        expired = (
            await session.execute(
                select(AppUpload.id, AppUpload.storage_key)
                .where(AppUpload.expires_at <= now)
                .order_by(AppUpload.expires_at)
                .limit(_PURGED_AT_ONCE)
            )
        ).all()
    gone = []
    for upload_id, key in expired:
        try:
            await object_store().delete(key)
        except ObjectStoreError as failed:
            log.warning("apps.upload.not_deleted", error=str(failed))
            continue
        gone.append(upload_id)
    if gone:
        async with session_scope(orgs="*") as session:
            await session.execute(delete(AppUpload).where(AppUpload.id.in_(gone)))
    return len(gone)
