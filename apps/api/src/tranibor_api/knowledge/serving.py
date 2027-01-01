# SPDX-License-Identifier: Apache-2.0
"""What a run is served of a knowledge base (ADR 0051, S33-02).

When the run is prepared, `pin()` resolves each base its agent names — it must exist, be served to
the run's project and, when restricted, be readable by the person the run acts for (ADR 0097) — and
pins its ready documents by id, with the digest of the files they make.
The runner then fetches exactly those documents (`GET /internal/runs/{id}/knowledge`), recomputes
the digest, and lays them read-only under `.tranibor/knowledge/<slug>/`, with an `index.md`.

Each file is served with its OKF header (ADR 0174): the folder is an Open Knowledge Format bundle. A
document that declares itself `deprecated` is not pinned.
"""

from __future__ import annotations

import re
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer
from tranibor_contracts import KnowledgeRef, knowledge_digest
from tranibor_core.plugins import PER_PROJECT

from ..db.models import KnowledgeBase, KnowledgeDocument
from . import okf
from .on_behalf import OnBehalf
from .states import READABLE_STATES

_UNSAFE = re.compile(r"[^a-z0-9._-]+")


class KnowledgeRefusedError(RuntimeError):
    """A base the agent names cannot be served to this run; the message says why."""


def project_base_slug(project_slug: str, slug: str) -> str:
    """The slug of the project's own base `slug`: `{project}-<slug>`. A knowledge base's slug begins with a
    letter and holds 63 characters at most: a longer name, or one of a project that begins with a digit, is
    fitted, with a digest of the whole so that two of them stay two."""
    full = f"{project_slug}-{slug}"
    if not full[0].isalpha():
        full = f"p-{full}"
    if len(full) > 63:
        full = f"{full[:54].rstrip('-')}-{sha256(full.encode()).hexdigest()[:8]}"
    return full


def file_name(filename: str, taken: set[str]) -> str:
    """A markdown file name for a document: its own stem, made safe, unique in the base."""
    stem = _UNSAFE.sub("-", PurePosixPath(filename).stem.lower()).strip("-.") or "document"
    name, n = f"{stem[:80]}.md", 2
    while name in taken or name in okf.RESERVED:
        name, n = f"{stem[:80]}-{n}.md", n + 1
    taken.add(name)
    return name


def files_of(documents: list[KnowledgeDocument]) -> list[dict[str, str]]:
    """The files a base lays down, in a stable order (file name, then id)."""
    taken: set[str] = set()
    return [
        {
            "path": file_name(document.filename, taken),
            "title": document.title,
            "filename": document.filename,
            "markdown": okf.served_document(document),
        }
        for document in sorted(documents, key=lambda d: (d.filename, d.id))
    ]


async def _ready(session: AsyncSession, base: KnowledgeBase, ids: list[str] | None = None) -> list[Any]:
    query = (
        select(KnowledgeDocument)
        .options(undefer(KnowledgeDocument.markdown))
        .where(KnowledgeDocument.knowledge_base_id == base.id, KnowledgeDocument.status.in_(READABLE_STATES))
    )
    if ids is not None:
        query = query.where(KnowledgeDocument.id.in_(ids))
    return [d for d in (await session.execute(query)).scalars() if not okf.deprecated(d.markdown or "")]


async def _base(session: AsyncSession, org_id: str, slug: str) -> KnowledgeBase | None:
    return (
        await session.execute(
            select(KnowledgeBase).where(KnowledgeBase.org_id == org_id, KnowledgeBase.slug == slug)
        )
    ).scalar_one_or_none()


async def pin(
    session: AsyncSession, org_id: str, project_slug: str, slugs: list[str], on_behalf: OnBehalf
) -> list[KnowledgeRef]:
    """The knowledge bases an agent names, resolved for one run of one project. `{project}-<slug>` is the
    run's project's own base, and nothing but a base this project owns answers to it."""
    named: dict[str, bool] = {}
    for slug in slugs:
        own = slug.startswith(PER_PROJECT)
        real = project_base_slug(project_slug, slug.removeprefix(PER_PROJECT)) if own else slug
        named[real] = named.get(real, False) or own
    refs: list[KnowledgeRef] = []
    for slug, own in named.items():
        base = await _base(session, org_id, slug)
        if base is None:
            raise KnowledgeRefusedError(f"the knowledge base `{slug}` does not exist")
        if own and base.owner_project != project_slug:
            raise KnowledgeRefusedError(f"the knowledge base `{slug}` is not this project's own")
        refusal = await on_behalf.refusal(base, project_slug)
        if refusal is not None:
            raise KnowledgeRefusedError(refusal)
        if base.serving_mode == "files":
            documents = await _ready(session, base)
            refs.append(
                KnowledgeRef(
                    slug=slug,
                    name=base.name,
                    mode="files",
                    documents=sorted(d.id for d in documents),
                    digest=knowledge_digest(files_of(documents)),
                )
            )
        else:
            refs.append(KnowledgeRef(slug=slug, name=base.name, mode="index"))
    return refs


async def deliver(
    session: AsyncSession, org_id: str, project_slug: str, ref: dict[str, Any], on_behalf: OnBehalf
) -> dict[str, Any]:
    """The pinned documents of one `files` base, as the runner lays them down. Checked again at each
    read: a base no longer served, or a grant revoked since the run was prepared, is refused."""
    base = await _base(session, org_id, str(ref["slug"]))
    if base is None or await on_behalf.refusal(base, project_slug) is not None:
        raise KnowledgeRefusedError(f"the knowledge base `{ref['slug']}` is no longer served to this run")
    files = files_of(await _ready(session, base, list(ref.get("documents") or [])))
    return {"slug": base.slug, "name": base.name, "digest": knowledge_digest(files), "documents": files}
