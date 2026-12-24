# SPDX-License-Identifier: Apache-2.0
"""Documents of a knowledge base: upload, read, delete and convert (ADR 0051)."""

from __future__ import annotations

import hashlib
from typing import Annotated, get_args

from fastapi import Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer
from starlette.datastructures import UploadFile
from tranibor_core import utcnow

from ...audit import record
from ...config import get_settings
from ...db.models import (
    KnowledgeBase,
    KnowledgeDocument,
)
from ...deps import Db, Me, Pagination
from ...errors import ApiError, conflict, not_found, unprocessable
from ...keyset import keyset_page
from ...knowledge import okf
from ...knowledge.access import (
    KnowledgeAction,
)
from ...knowledge.backends import router as backends
from ...knowledge.ceilings import too_large, too_many_documents
from ...knowledge.conflicts import resolve_gone
from ...knowledge.conversion import PENDING, conversions
from ...knowledge.formats import DocumentRefusedError, accept
from ...knowledge.ocr import pages as ocr_pages
from ...schemas.knowledge import (
    DocumentStatus,
    KnowledgeDocumentConvert,
    KnowledgeDocumentDto,
    KnowledgeDocumentPage,
)
from ...services import offered_knowledge
from ._common import _base, _document_dto, _member, _require, ocr_model_refusal
from ._router import Slug, router

#: What a multipart envelope adds around the file, at most, before the size cap refuses it.
ENVELOPE = 64 * 1024


@router.post(
    "/orgs/{org}/knowledge/{slug}/documents",
    response_model=KnowledgeDocumentDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="uploadKnowledgeDocument",
)
async def upload_knowledge_document(
    org: str, slug: Slug, request: Request, response: Response, session: Db, principal: Me
) -> KnowledgeDocumentDto:
    """One file, multipart (`file`). Answered `pending`; the conversion runs in the background.

    The same bytes twice are one document: the second upload answers the first (200).
    """
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    backends.require(base, "uploads")
    settings = get_settings()
    cap = settings.knowledge_max_upload_mib * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap + ENVELOPE:
        raise _too_large(settings.knowledge_max_upload_mib)
    if base.status != "active":
        raise conflict(f"knowledge base `{slug}` is archived")
    async with request.form(max_files=1, max_fields=2) as form:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise unprocessable("expected one file in the multipart field `file`")
        data = await upload.read(cap + 1)
        filename = upload.filename or ""
    if len(data) > cap:
        raise _too_large(settings.knowledge_max_upload_mib)
    try:
        accepted = accept(filename, data)
    except DocumentRefusedError as refusal:
        raise unprocessable(str(refusal)) from refusal
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    existing = (
        await session.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.knowledge_base_id == base.id, KnowledgeDocument.digest == digest
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return _document_dto(existing)
    if base.installation_id is not None:
        # An assistant's base (S63-06): a file of the same name is an edit of that document, by its owners.
        edited = (
            await session.execute(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.knowledge_base_id == base.id,
                    KnowledgeDocument.filename == accepted.filename,
                )
            )
        ).scalar_one_or_none()
        if edited is not None:
            edited.mime, edited.size_bytes, edited.digest, edited.content = (
                accepted.mime,
                len(data),
                digest,
                data,
            )
            edited.status, edited.error, edited.markdown = PENDING, None, None
            edited.origin = "local"
            await session.flush()
            await record(
                session, principal, "knowledge.document.edit", org_id=base.org_id,
                target_type="knowledge_document", target_id=edited.id, knowledge_base=base.slug,
                digest=digest,
            )  # fmt: skip
            dto = _document_dto(edited)
            await session.commit()
            conversions.schedule(org, edited.id)
            return dto
    count = (
        await session.execute(select(func.count()).where(KnowledgeDocument.knowledge_base_id == base.id))
    ).scalar_one()
    if count >= settings.knowledge_max_documents:
        raise conflict(too_many_documents(slug, count, settings.knowledge_max_documents))
    document = KnowledgeDocument(
        org_id=base.org_id,
        knowledge_base_id=base.id,
        source="upload",
        filename=accepted.filename,
        title=accepted.filename,
        mime=accepted.mime,
        size_bytes=len(data),
        digest=digest,
        content=data,
        status=PENDING,
        created_by=principal.email,
    )
    session.add(document)
    await session.flush()
    await record(
        session,
        principal,
        "knowledge.document.upload",
        org_id=base.org_id,
        target_type="knowledge_document",
        target_id=document.id,
        knowledge_base=base.slug,
        digest=digest,
    )
    dto = _document_dto(document)
    # The conversion claims the row: it must be committed before the task can see it.
    await session.commit()
    conversions.schedule(org, document.id)
    return dto


def _too_large(mib: int) -> ApiError:
    return ApiError(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Payload too large", too_large(mib))


async def _document(
    session: AsyncSession, base: KnowledgeBase, document_id: str, *, with_markdown: bool = False
) -> KnowledgeDocument:
    query = select(KnowledgeDocument).where(
        KnowledgeDocument.knowledge_base_id == base.id, KnowledgeDocument.id == document_id
    )
    if with_markdown:
        query = query.options(undefer(KnowledgeDocument.markdown))
    document = (await session.execute(query)).scalar_one_or_none()
    if document is None:
        raise not_found("Knowledge document", document_id)
    return document


@router.get(
    "/orgs/{org}/knowledge/{slug}/documents",
    response_model=KnowledgeDocumentPage,
    operation_id="listKnowledgeDocuments",
)
async def list_knowledge_documents(
    org: str,
    slug: Slug,
    session: Db,
    principal: Me,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=300)] = None,
    states: Annotated[str | None, Query(alias="status", max_length=200)] = None,
) -> KnowledgeDocumentPage:
    """The base's documents, newest first, one page at a time (ADR 0206).

    `q` keeps those whose title or file name holds it (any case); `status` is a comma-separated list
    of states (`pending,converting` is the work still running). Both are applied in SQL before the
    page is cut, so a search reaches every document of the base, not the ones already shown.
    """
    _member(principal, org)
    base = await _base(session, principal, org, slug)
    query = select(KnowledgeDocument, func.substr(KnowledgeDocument.markdown, 1, okf.HEAD_CHARS)).where(
        KnowledgeDocument.knowledge_base_id == base.id
    )
    if q and (needle := q.strip()):
        query = query.where(
            KnowledgeDocument.title.icontains(needle, autoescape=True)
            | KnowledgeDocument.filename.icontains(needle, autoescape=True)
        )
    if states:
        wanted = {part.strip() for part in states.split(",") if part.strip()}
        unknown = sorted(wanted - set(get_args(DocumentStatus)))
        if unknown:
            raise unprocessable(f"unknown document status: {', '.join(unknown)}")
        query = query.where(KnowledgeDocument.status.in_(sorted(wanted)))
    rows, meta = await keyset_page(
        session, query, sort=KnowledgeDocument.created_at, tiebreak=KnowledgeDocument.id, page=page
    )
    return KnowledgeDocumentPage(
        items=[_document_dto(document, head=head) for document, head in rows], meta=meta
    )


@router.get(
    "/orgs/{org}/knowledge/{slug}/documents/{document_id}",
    response_model=KnowledgeDocumentDto,
    operation_id="getKnowledgeDocument",
)
async def get_knowledge_document(
    org: str, slug: Slug, document_id: str, session: Db, principal: Me
) -> KnowledgeDocumentDto:
    """The document and, once converted, its markdown."""
    _member(principal, org)
    base = await _base(session, principal, org, slug)
    return _document_dto(await _document(session, base, document_id, with_markdown=True), with_markdown=True)


@router.delete(
    "/orgs/{org}/knowledge/{slug}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteKnowledgeDocument",
)
async def delete_knowledge_document(
    org: str, slug: Slug, document_id: str, session: Db, principal: Me
) -> None:
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    document = await _document(session, base, document_id)
    await offered_knowledge.remember_deleted(session, base, document, principal.email)
    await session.delete(document)
    await session.flush()
    # An open conflict quoting it is resolved: its sentence left the base (S88-08).
    await resolve_gone(session, base.id, utcnow())
    # Its pages read by OCR leave with it (ADR 0354 §7).
    await ocr_pages.forget_orphans(session, base.id)
    await record(
        session,
        principal,
        "knowledge.document.delete",
        org_id=base.org_id,
        target_type="knowledge_document",
        target_id=document_id,
        knowledge_base=base.slug,
    )


@router.post(
    "/orgs/{org}/knowledge/{slug}/documents/{document_id}/convert",
    response_model=KnowledgeDocumentDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="convertKnowledgeDocument",
)
async def convert_knowledge_document(
    org: str,
    slug: Slug,
    document_id: str,
    session: Db,
    principal: Me,
    body: KnowledgeDocumentConvert | None = None,
) -> KnowledgeDocumentDto:
    """Converts a document again — after a failure, a converter upgrade, or to read its pages without text
    with another OCR model (`ocr_model`, ADR 0354 §3)."""
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    backends.require(base, "uploads")
    document = await _document(session, base, document_id)
    if document.status in {PENDING, "converting"}:
        raise conflict(f"document `{document_id}` is already being converted")
    if body is not None and "ocr_model" in body.model_fields_set:
        if body.ocr_model:
            why = await ocr_model_refusal(session, principal, org, base, body.ocr_model)
            if why:
                raise unprocessable(why)
        kept = {k: v for k, v in (document.ocr or {}).items() if k != "model_override"}
        document.ocr = {**kept, "model_override": body.ocr_model} if body.ocr_model else (kept or None)
        await record(
            session,
            principal,
            "knowledge.document.ocr_model",
            org_id=base.org_id,
            target_type="knowledge_document",
            target_id=document.id,
            knowledge_base=base.slug,
            model=body.ocr_model,
        )
    document.status, document.error = PENDING, None
    await session.flush()
    dto = _document_dto(document)
    await session.commit()
    conversions.schedule(org, document.id)
    return dto
