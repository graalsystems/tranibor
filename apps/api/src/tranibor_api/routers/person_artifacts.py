# SPDX-License-Identifier: Apache-2.0
"""The artifacts a person holds (S95-02, ADR 0295): `GET /me/artifacts`, `GET|DELETE /artifacts/{id}`,
`PUT|DELETE /artifacts/{id}/keep` (S95-04), `GET /artifacts/{id}/versions/{version}`, its `/content` and its
`/export` (S95-03).

A person's artifact is its owner's alone: another member, and an administrator whatever their role, is
answered 404 on every one of these, as if it did not exist. No route here selects a head or a revision: each
gets its head from `person_artifacts.readable_head` or `list_heads`, which ask `artifact_access.readable`
(ADR 0295 §8). No revision is written here: one is written by the assistant's tools (S95-03,
`services.conversation_documents`), and an export is rendered, never stored (`services.artifact_exports`).
Keeping is the one gesture a person makes on a head here, besides erasing it.
"""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Response, status
from tranibor_contracts import Artifact

from ..deps import Db, Me, Pagination
from ..documents.errors import DocumentError
from ..errors import unprocessable
from ..object_store import object_store
from ..schemas.person_artifacts import ArtifactHeadDetail, ArtifactHeadDto, ArtifactHeadPage
from ..schemas.tickets import ArtifactPage
from ..services import artifact_exports, person_artifacts
from ..services.artifacts import content_headers, content_or_conflict, to_contract

router = APIRouter(tags=["agents"])


def _dto(listed: person_artifacts.Listed) -> ArtifactHeadDto:
    head = listed.head
    return ArtifactHeadDto(
        id=head.id,
        name=head.name,
        title=head.title,
        layout=head.layout if head.layout in person_artifacts.LAYOUTS else None,
        origin=head.origin,
        origin_exists=listed.origin_exists,
        kept=head.kept_at is not None,
        kept_at=head.kept_at,
        version=listed.version,
        type=listed.type,
        media_type=listed.media_type,
        size=listed.size,
        restricted=listed.restricted,
        created_at=head.created_at,
        updated_at=head.updated_at,
    )


@router.get("/me/artifacts", response_model=ArtifactHeadPage, operation_id="listMyArtifacts")
async def list_my_artifacts(
    session: Db,
    principal: Me,
    page: Pagination,
    conversation: Annotated[
        str | None, Query(max_length=64, description="only those this discussion wrote")
    ] = None,
    kept: Annotated[
        bool | None, Query(description="only those the caller kept (true) or did not (false)")
    ] = None,
) -> ArtifactHeadPage:
    """The caller's own artifacts, the last written first, one page at a time (ADR 0206)."""
    listed, meta = await person_artifacts.list_heads(
        session, principal, page, conversation=conversation, kept=kept
    )
    return ArtifactHeadPage(items=[_dto(item) for item in listed], meta=meta)


@router.get("/artifacts/{id}", response_model=ArtifactHeadDetail, operation_id="getArtifact")
async def get_artifact(id: str, session: Db, principal: Me, page: Pagination) -> ArtifactHeadDetail:
    """A head and its revisions, the newest first: the cursor pages the revisions."""
    head = await person_artifacts.readable_head(session, principal, id)
    rows, meta = await person_artifacts.versions_of(session, head, page)
    listed = await person_artifacts.shown(session, head)
    return ArtifactHeadDetail(
        **_dto(listed).model_dump(),
        versions=ArtifactPage(items=[to_contract(row) for row in rows], meta=meta),
    )


@router.delete("/artifacts/{id}", status_code=status.HTTP_204_NO_CONTENT, operation_id="deleteArtifact")
async def delete_artifact(id: str, session: Db, principal: Me) -> Response:
    """The owner erases the artifact: its bytes first, then its revisions and its head; one audit row."""
    head = await person_artifacts.readable_head(session, principal, id)
    await person_artifacts.erase_head(session, object_store(), head, principal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/artifacts/{id}/keep", response_model=ArtifactHeadDto, operation_id="keepArtifact")
async def keep_artifact(id: str, session: Db, principal: Me) -> ArtifactHeadDto:
    """The owner keeps the artifact (ADR 0295 §6): it outlives its discussion. Asked again, nothing changes:
    the first date stays, and no second audit row is written."""
    head = await person_artifacts.readable_head(session, principal, id)
    await person_artifacts.keep_head(session, head, principal)
    return _dto(await person_artifacts.shown(session, head))


@router.delete("/artifacts/{id}/keep", response_model=ArtifactHeadDto, operation_id="unkeepArtifact")
async def unkeep_artifact(id: str, session: Db, principal: Me) -> ArtifactHeadDto:
    """The owner stops keeping the artifact: it is erased with its discussion again. 409 once that discussion
    no longer exists: the artifact would belong to nothing, so it is erased instead."""
    head = await person_artifacts.readable_head(session, principal, id)
    await person_artifacts.unkeep_head(session, head, principal)
    return _dto(await person_artifacts.shown(session, head))


@router.get("/artifacts/{id}/versions/{version}", response_model=Artifact, operation_id="getArtifactVersion")
async def get_artifact_version(id: str, version: int, session: Db, principal: Me) -> Artifact:
    """One revision, without its content: what it is, who produced it, what it was made from and whether it
    is restricted (ADR 0295 §10)."""
    head = await person_artifacts.readable_head(session, principal, id)
    return to_contract(await person_artifacts.revision_of(session, head, version))


@router.get("/artifacts/{id}/versions/{version}/content", operation_id="getArtifactVersionContent")
async def get_artifact_version_content(
    id: str,
    version: int,
    session: Db,
    principal: Me,
    download: Annotated[bool, Query(description="attachment rather than inline")] = False,
) -> Response:
    """The bytes of a revision, served with its media type once their digest is checked again: content
    altered behind the platform is refused (409), never served."""
    head = await person_artifacts.readable_head(session, principal, id)
    row = await person_artifacts.revision_of(session, head, version)
    data = await content_or_conflict(object_store(), row)
    return Response(content=data, media_type=row.media_type, headers=content_headers(row, download=download))


@router.get(
    "/artifacts/{id}/versions/{version}/export",
    operation_id="exportArtifactVersion",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}, "text/markdown": {}}}},
)
async def export_artifact_version(
    id: str,
    version: int,
    session: Db,
    principal: Me,
    format: Annotated[
        Literal["pptx", "docx", "xlsx", "md"] | None,
        Query(description="the file to lay out; by default the layout's own (slides: pptx, sheet: xlsx)"),
    ] = None,
) -> Response:
    """A Markdown revision as a file (ADR 0295 §4): a pptx, a docx or an xlsx laid out from it, or `md`, the
    source itself. Always a download. Rendered on demand and kept in this process's memory for a short while,
    never stored: who reads the head is decided before the cache is looked at."""
    head = await person_artifacts.readable_head(session, principal, id)
    row = await person_artifacts.revision_of(session, head, version)
    if row.type != "markdown":
        raise unprocessable(
            f"only a `markdown` revision is exported; this one is `{row.type}`: download its content"
        )
    markdown = (await content_or_conflict(object_store(), row)).decode("utf-8")
    chosen = artifact_exports.format_for(head.layout, format)
    title = head.title or head.name
    try:
        data = await artifact_exports.export(
            markdown,
            row.digest,
            chosen,
            title=title,
            accent=await artifact_exports.accent_of(session, head.org_id),
        )
    except DocumentError as refusal:
        raise unprocessable(f"this version cannot be exported to {chosen}: {refusal}") from refusal
    sandboxed = content_headers(row, download=True)
    return Response(
        content=data,
        media_type=artifact_exports.media_type_of(chosen),
        headers={
            # Never a page of this origin: an export is saved, or read by the console's own viewers.
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{title}.{chosen}', safe='')}",
            "X-Content-Type-Options": sandboxed["X-Content-Type-Options"],
            "Content-Security-Policy": sandboxed["Content-Security-Policy"],
        },
    )
