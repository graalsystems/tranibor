# SPDX-License-Identifier: Apache-2.0
"""Knowledge bases: list, create, read and patch (ADR 0051, ADR 0081)."""

from __future__ import annotations

import asyncio
from functools import partial
from typing import Annotated, Any

from fastapi import Query, Response, status
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from ...audit import record
from ...db.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeGrant,
)
from ...deps import Db, Me, Pagination, ProjectCtx
from ...errors import conflict, forbidden, unprocessable
from ...keyset import keyset_page
from ...knowledge import okf
from ...knowledge.access import (
    KnowledgeAction,
    can_manage,
    visible_to,
)
from ...knowledge.backends.configure import check_external, config_dict
from ...knowledge.conflicts import open_counts
from ...knowledge.conversion import PENDING, conversions
from ...knowledge.index import is_indexed, refill_language, reindex_base
from ...knowledge.ocr import pages as ocr_pages
from ...knowledge.serving import files_of
from ...knowledge.states import READABLE_STATES
from ...rbac import Permission
from ...schemas.knowledge import (
    KnowledgeBaseCreate,
    KnowledgeBaseDto,
    KnowledgeBasePage,
    KnowledgeBasePatch,
    KnowledgeOcrEstimate,
    ProjectKnowledgeBaseCreate,
)
from ...services import confidential, data_classes
from ...services.organisations import organisation_by_slug
from ._common import (
    SourceSync,
    _base,
    _declared_index,
    _dto,
    _external_needs_admin,
    _grants_of,
    _known_projects,
    _manage,
    _member,
    _require,
    _source_sync,
    ocr_model_refusal,
)
from ._router import Slug, router


@router.get("/orgs/{org}/knowledge", response_model=KnowledgeBasePage, operation_id="listKnowledgeBases")
async def list_knowledge_bases(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=200)] = None,
    scope: Annotated[str | None, Query(pattern="^(org|projects|groups)$")] = None,
) -> KnowledgeBasePage:
    """The bases the caller may read, by slug, by slug, paged (ADR 0206); `q`: slug or name; `scope`: a reach.

    What a caller may read is the reach or a grant (ADR 0081): not a SQL predicate, so the page is filled
    from successive batches of rows, the grants of each batch read in one query.
    """
    _member(principal, org)
    organisation = await organisation_by_slug(session, org)
    query = select(KnowledgeBase).where(KnowledgeBase.org_id == organisation.id)
    if q and q.strip():
        needle = q.strip()
        query = query.where(
            or_(
                KnowledgeBase.slug.icontains(needle, autoescape=True),
                KnowledgeBase.name.icontains(needle, autoescape=True),
            )
        )
    if scope is not None:
        query = query.where(KnowledgeBase.scope == scope)
    grants: dict[str, list[KnowledgeGrant]] = {}

    async def readable(batch: list[KnowledgeBase]) -> list[KnowledgeBase]:
        # One query for the grants of the batch: no per-base lookup (ADR 0081).
        grants.update(await _grants_of(session, [base.id for base in batch]))
        return [base for base in batch if visible_to(principal, org, base, grants[base.id])]

    bases, meta = await keyset_page(
        session,
        query,
        sort=KnowledgeBase.slug,
        tiebreak=KnowledgeBase.id,
        page=page,
        descending=False,
        keep=readable,
    )
    # The sources and the open conflicts of the whole page: one query each, not one per base.
    ids = [base.id for base in bases]
    sync = await _source_sync(session, ids)
    disputed = await open_counts(session, ids)
    return KnowledgeBasePage(
        items=[
            await _dto(
                session,
                principal,
                org,
                base,
                grants=grants[base.id],
                sync=sync.get(base.id, SourceSync()),
                conflicts_open=disputed.get(base.id, 0),
            )
            for base in bases
        ],
        meta=meta,
    )


@router.post(
    "/orgs/{org}/knowledge",
    response_model=KnowledgeBaseDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createKnowledgeBase",
)
async def create_knowledge_base(
    org: str, body: KnowledgeBaseCreate, session: Db, principal: Me
) -> KnowledgeBaseDto:
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    if (
        await session.execute(
            select(KnowledgeBase.id)
            .where(KnowledgeBase.org_id == organisation.id, KnowledgeBase.slug == body.slug)
            .execution_options(**confidential.ALL_PROJECTS)
        )
    ).first():
        raise conflict(f"knowledge base `{body.slug}` already exists")
    await _known_projects(session, organisation, body.projects)
    index_config = await _declared_index(session, organisation.id, body)
    base = KnowledgeBase(
        org_id=organisation.id,
        slug=body.slug,
        name=body.name,
        description=body.description,
        scope=body.scope,
        projects=sorted(set(body.projects)) if body.scope == "projects" else [],
        groups=sorted(set(body.groups)) if body.scope == "groups" else [],
        serving_mode=body.serving_mode,
        index_backend=body.index_backend,
        index_connector=body.index_connector,
        index_config=index_config,
        language=body.language,
        restricted=body.restricted,
        status="active",
        created_by=principal.email,
    )
    session.add(base)
    await session.flush()
    await record(
        session,
        principal,
        "knowledge.create",
        org_id=organisation.id,
        target_type="knowledge_base",
        target_id=base.id,
        scope=base.scope,
    )
    return await _dto(session, principal, org, base, with_documents=True)


@router.post(
    "/projects/{id}/knowledge",
    response_model=KnowledgeBaseDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createProjectKnowledgeBase",
)
async def create_project_knowledge_base(
    ctx: ProjectCtx, body: ProjectKnowledgeBaseCreate, session: Db
) -> KnowledgeBaseDto:
    """A base owned by this project (S39-14): served to its runs only, curated by its owners
    (`project:write`). Its owners, like the administrator, may widen its reach. An `external` base
    (ADR 0291) is the organisation administrator's to declare: its connector holds a key that may read as
    any person."""
    ctx.require(Permission.PROJECT_WRITE)
    _external_needs_admin(ctx.principal, ctx.org_slug, body)
    organisation = await organisation_by_slug(session, ctx.org_slug)
    if (
        await session.execute(
            select(KnowledgeBase.id)
            .where(KnowledgeBase.org_id == organisation.id, KnowledgeBase.slug == body.slug)
            .execution_options(**confidential.ALL_PROJECTS)
        )
    ).first():
        raise conflict(f"knowledge base `{body.slug}` already exists")
    index_config = await _declared_index(session, organisation.id, body)
    base = KnowledgeBase(
        org_id=organisation.id,
        slug=body.slug,
        name=body.name,
        description=body.description,
        scope="projects",
        projects=[ctx.project.slug],
        groups=[],
        owner_project=ctx.project.slug,
        serving_mode=body.serving_mode,
        index_backend=body.index_backend,
        index_connector=body.index_connector,
        index_config=index_config,
        language=body.language,
        status="active",
        created_by=ctx.principal.email,
    )
    session.add(base)
    await session.flush()
    await record(
        session,
        ctx.principal,
        "knowledge.create",
        org_id=organisation.id,
        target_type="knowledge_base",
        target_id=base.id,
        scope=base.scope,
        owner_project=ctx.project.slug,
    )
    return await _dto(session, ctx.principal, ctx.org_slug, base, with_documents=True)


@router.get("/orgs/{org}/knowledge/{slug}", response_model=KnowledgeBaseDto, operation_id="getKnowledgeBase")
async def get_knowledge_base(org: str, slug: Slug, session: Db, principal: Me) -> KnowledgeBaseDto:
    _member(principal, org)
    return await _dto(
        session, principal, org, await _base(session, principal, org, slug), with_documents=True
    )


@router.get(
    "/orgs/{org}/knowledge/{slug}/export",
    operation_id="exportKnowledgeBase",
    response_class=Response,
    responses={200: {"content": {"application/zip": {}}}},
)
async def export_knowledge_base(org: str, slug: Slug, session: Db, principal: Me) -> Response:
    """The base as an Open Knowledge Format bundle (ADR 0174 point 6): what its reading already shows,
    each ready document with the header a run is served, a deprecated one included with its status.
    No right, grant or source credential travels with it."""
    _member(principal, org)
    base = await _base(session, principal, org, slug)
    documents = list(
        (
            await session.execute(
                select(KnowledgeDocument)
                .options(undefer(KnowledgeDocument.markdown))
                .where(
                    KnowledgeDocument.knowledge_base_id == base.id,
                    KnowledgeDocument.status.in_(READABLE_STATES),
                )
            )
        ).scalars()
    )
    files = files_of(documents)
    # Serialising and compressing a corpus is CPU-bound: not on the API's event loop (S39-26).
    content = await asyncio.to_thread(okf.bundle_zip, base.slug, base.name, files)
    await record(
        session,
        principal,
        "knowledge.export",
        org_id=base.org_id,
        target_type="knowledge_base",
        target_id=base.id,
        documents=len(files),
        bytes=len(content),
    )
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{base.slug}.okf.zip"'},
    )


def _change_language(base: KnowledgeBase, language: str | None) -> bool:
    """Sets the base's search language; whether it changed. A new language re-tokenises the chunks already
    indexed (`search_tsv_lang`, PostgreSQL only): one UPDATE for the base, no new cut or embedding."""
    if language is None:
        return False
    if base.index_backend == "external" and language != "simple":
        raise unprocessable(
            "the search language belongs to a built-in knowledge base: the index decides here"
        )
    changed = language != base.language
    base.language = language
    return changed


async def _external_index(
    session: AsyncSession, base: KnowledgeBase, changes: dict[str, Any], reconfigures: bool
) -> tuple[str | None, dict[str, Any] | None]:
    """Where an external base reads from once the patch applies, checked when it changes (ADR 0291)."""
    new_config = base.index_config
    if changes.get("index_config") is not None:
        new_config = config_dict(changes["index_config"])
    new_connector = changes.get("index_connector") or base.index_connector
    if reconfigures or changes.get("serving_mode") is not None:
        await check_external(
            session,
            base.org_id,
            index_backend=base.index_backend,
            serving_mode=changes.get("serving_mode") or base.serving_mode,
            index_connector=new_connector,
            index_config=new_config,
        )
    return new_connector, new_config


async def _apply_fields(session: AsyncSession, base: KnowledgeBase, changes: dict[str, Any]) -> bool:
    """The patch's plain fields on the base; whether it is now indexed and was not (its chunks are to build).

    Indexing follows the flag and the mode (S88-07): chunks are built when a base becomes indexed, and a
    `files` base no longer indexed loses them. Serving never changes with `indexed`."""
    was_indexed = is_indexed(base)
    for field in (
        "name",
        "description",
        "serving_mode",
        "indexed",
        "audit_after_sync",
        "status",
        "restricted",
        "hidden_from_ask",
    ):
        if field in changes and changes[field] is not None:
            setattr(base, field, changes[field])
    if "description" in changes:
        # A description is optional: an explicit null (or a blank one, made null by the schema) removes it.
        base.description = changes["description"]
    if was_indexed and not is_indexed(base):
        await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.knowledge_base_id == base.id))
    return is_indexed(base) and not was_indexed


async def _change_ocr(
    session: AsyncSession, principal: Me, org: str, base: KnowledgeBase, change: dict[str, Any] | None
) -> bool:
    """Sets the base's OCR (ADR 0354 §5); whether its backlog is to be read: OCR now on, or another model."""
    if change is None:
        return False
    _require(principal, org, base, KnowledgeAction.EDIT)
    if base.index_backend != "builtin":
        raise unprocessable("an external knowledge base reads no file: it has no OCR")
    merged = {**(base.ocr or {}), **change}
    why = ocr_pages.check_setting(merged) or await ocr_model_refusal(
        session, principal, org, base, ocr_pages.setting_from(merged).model
    )
    if why:
        raise unprocessable(why)
    before = ocr_pages.setting_of(base)
    base.ocr = merged
    after = ocr_pages.setting_of(base)
    return after.enabled and (not before.enabled or after.model != before.model)


async def _pending_backlog(session: AsyncSession, base: KnowledgeBase) -> list[str]:
    """The documents OCR now has pages to read in, put back to `pending` (ADR 0354 §5)."""
    documents = await ocr_pages.backlog(session, base)
    for document in documents:
        document.status, document.error = PENDING, None
    await session.flush()
    return [document.id for document in documents]


async def _after_update(
    session: AsyncSession,
    org: str,
    base: KnowledgeBase,
    *,
    reindex: bool,
    refill: bool,
    to_read: list[str] | None = None,
) -> None:
    """Now indexed (switched to `index`, or a `files` base indexed, S88-07): its ready documents are cut and
    embedded in the background. A new language of an indexed base: its chunks are re-tokenised in the
    background (no new embedding). OCR turned on: the documents with pages to read are converted again."""
    if to_read:
        await session.commit()
        for document_id in to_read:
            conversions.schedule(org, document_id)
    if reindex:
        await session.commit()
        conversions.spawn("reindex", partial(reindex_base, org, base.id))
    elif refill and is_indexed(base):
        await session.commit()
        conversions.spawn("refill-language", partial(refill_language, org, base.id))


@router.patch(
    "/orgs/{org}/knowledge/{slug}", response_model=KnowledgeBaseDto, operation_id="updateKnowledgeBase"
)
async def update_knowledge_base(
    org: str, slug: Slug, body: KnowledgeBasePatch, session: Db, principal: Me
) -> KnowledgeBaseDto:
    base = await _base(session, principal, org, slug)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("scope") is None:
        # `"scope": null` means "unchanged", like an absent one: a base always has a scope (the column is
        # NOT NULL), and the null used to reach it as a 500.
        changes.pop("scope", None)
    widens = any(field in changes for field in ("scope", "projects", "groups"))
    # Who reads and who is served a base is for the administrator and the owners of its project to
    # decide, nobody else (ADR 0081, amended): `restricted` is part of the reach.
    if widens or changes.get("restricted") is not None:
        _require(principal, org, base, KnowledgeAction.WIDEN)
    if changes.get("hidden_from_ask") is not None and not can_manage(principal, org):
        # What Ask may read is the administrators' decision, not the base owners' (ADR 0238).
        raise forbidden("hiding a knowledge base from Ask needs org_admin")
    if "data_class" in changes and not can_manage(principal, org):
        # What a base holds is classified by the organisation's administrators (ADR 0351 §3).
        raise forbidden("classifying the data a knowledge base holds needs agent:manage")
    reconfigures = any(changes.get(field) is not None for field in ("index_connector", "index_config"))
    if reconfigures:
        # Where an external base reads from, and which principal everyone holds there, is part of its reach.
        _require(principal, org, base, KnowledgeAction.WIDEN)
        if not can_manage(principal, org):
            # A project's owners may widen their base; pointing it at another connector or another part of
            # the index is declaring an external base again, which is the administrator's (ADR 0291).
            raise forbidden(
                "changing where an external knowledge base reads from needs the org_admin role: its "
                "connector holds a key that may read as any person"
            )
    archives = changes.get("status") is not None
    if archives:
        _require(principal, org, base, KnowledgeAction.ARCHIVE)
    # A null description is an edit too: it removes the description.
    edits = ("name", "serving_mode", "indexed", "audit_after_sync")
    if not (widens or archives) or "description" in changes or any(changes.get(f) is not None for f in edits):
        _require(principal, org, base, KnowledgeAction.EDIT)
    scope = changes.get("scope", base.scope)
    # A confidential project the caller was not told of stays in the list: they cannot mean to remove it.
    untold = set(base.projects or []) & confidential.hidden_slugs(principal, org)
    projects = set(changes.get("projects", base.projects) or []) - untold
    groups = changes.get("groups", base.groups) or []
    if scope == "projects" and not projects | untold:
        raise unprocessable("scope `projects` names at least one project")
    if scope == "groups" and not groups:
        raise unprocessable("scope `groups` names at least one group")
    await _known_projects(
        session, await organisation_by_slug(session, org), sorted(projects) if scope == "projects" else []
    )
    read_backlog = await _change_ocr(session, principal, org, base, changes.get("ocr"))
    new_connector, new_config = await _external_index(session, base, changes, reconfigures)
    was_indexed = is_indexed(base)
    refill = _change_language(base, changes.get("language"))
    reindex = await _apply_fields(session, base, changes)
    if "data_class" in changes:
        await data_classes.set_class(
            session, principal, base, changes["data_class"], action="knowledge.data_class",
            org_id=base.org_id, target_type="knowledge_base", slug=base.slug,
        )  # fmt: skip
    base.index_connector, base.index_config = new_connector, new_config
    base.scope = scope
    base.projects = sorted(projects | untold) if scope == "projects" else []
    base.groups = sorted(set(groups)) if scope == "groups" else []
    if widens and can_manage(principal, org):
        # An administrator re-scoped it: it is no longer the owning project's to curate. When the
        # owning project's own owner does it, the base stays theirs (they may narrow it back).
        base.owner_project = None
    await session.flush()
    await record(
        session,
        principal,
        "knowledge.update",
        org_id=base.org_id,
        target_type="knowledge_base",
        target_id=base.id,
        changes=sorted(changes),
    )
    if was_indexed != is_indexed(base):
        await record(
            session,
            principal,
            "knowledge.index.toggle",
            org_id=base.org_id,
            target_type="knowledge_base",
            target_id=base.id,
            indexed=is_indexed(base),
        )
    to_read = await _pending_backlog(session, base) if read_backlog else []
    dto = await _dto(session, principal, org, base, with_documents=True)
    await _after_update(session, org, base, reindex=reindex, refill=refill, to_read=to_read)
    return dto


@router.get(
    "/orgs/{org}/knowledge/{slug}/ocr/estimate",
    response_model=KnowledgeOcrEstimate,
    operation_id="estimateKnowledgeOcr",
)
async def estimate_knowledge_ocr(
    org: str,
    slug: Slug,
    session: Db,
    principal: Me,
    model: Annotated[str | None, Query(max_length=200)] = None,
) -> KnowledgeOcrEstimate:
    """What turning OCR on, or reading with another model, would read and cost (ADR 0354 §5): asked before."""
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    raw = {**(base.ocr or {}), "enabled": True, **({"model": model} if model else {})}
    from ...knowledge.ocr import policy

    chosen = ocr_pages.setting_from(raw).model
    why = ocr_pages.check_setting(raw) or await policy.refusal(session, base, chosen)
    if why:
        raise unprocessable(why)
    return KnowledgeOcrEstimate(**await ocr_pages.estimate(session, base, ocr_pages.setting_from(raw)))
