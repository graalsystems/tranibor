# SPDX-License-Identifier: Apache-2.0
"""The records an artifact with data keeps (S97-09b, ADR 0314 §5): `GET /artifacts/{id}/records/{collection}`,
and `GET|PUT|DELETE /artifacts/{id}/records/{collection}/{record}`.

Behind the reader's rights on the artifact (ADR 0295 §8): whoever may not read it is answered 404, as for an
artifact that does not exist. Checked against the manifest of the caller's revision of the page, with a
version on each record. A record is written or deleted only where the organisation turned `artifacts.records`
on (403 `records_off` otherwise, S97-09j); it is read and exported whatever the setting. Everything is
decided by `services.artifact_records`; these routes only translate. Only the console calls them for now: a
page reaches them through the console's relay (S97-09d), never by itself.
`GET /artifacts/{id}/record-exports/{collection}` is the console's export of a collection (S97-09g, ADR 0314
§8): a CSV or an xlsx of values, built from the records and never from the page.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from ..deps import Db, Me, Pagination
from ..object_store import object_store
from ..schemas.artifact_records import ArtifactDataRecordDto, ArtifactDataRecords, ArtifactDataRecordWrite
from ..services import artifact_record_exports, artifact_records

router = APIRouter(tags=["agents"])


def _dto(kept: artifact_records.Kept) -> ArtifactDataRecordDto:
    row = kept.row
    return ArtifactDataRecordDto(
        id=row.record_id,
        collection=row.collection,
        scope="shared" if row.scope == "shared" else "private",
        data=dict(row.data),
        version=row.version,
        matches=kept.matches,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get(
    "/artifacts/{id}/records/{collection}",
    response_model=ArtifactDataRecords,
    operation_id="listArtifactRecords",
)
async def list_artifact_records(
    id: str, collection: str, session: Db, principal: Me, page: Pagination
) -> ArtifactDataRecords:
    """One page of a collection's records the caller reads, oldest first, and what they may do with them."""
    listed = await artifact_records.list_records(session, object_store(), principal, id, collection, page)
    return ArtifactDataRecords(
        collection=listed.collection,
        scope="shared" if listed.scope == "shared" else ("private" if listed.scope == "private" else None),
        role="owner" if listed.rights.owner else ("editor" if listed.rights.writes_shared else "viewer"),
        writes_shared=listed.rights.writes_shared,
        items=[_dto(kept) for kept in listed.records],
        meta=listed.meta,
    )


@router.get(
    "/artifacts/{id}/records/{collection}/{record}",
    response_model=ArtifactDataRecordDto,
    operation_id="getArtifactRecord",
)
async def get_artifact_record(
    id: str, collection: str, record: str, session: Db, principal: Me
) -> ArtifactDataRecordDto:
    """One record the caller reads."""
    kept, _ = await artifact_records.get_record(session, object_store(), principal, id, collection, record)
    return _dto(kept)


@router.put(
    "/artifacts/{id}/records/{collection}/{record}",
    response_model=ArtifactDataRecordDto,
    operation_id="putArtifactRecord",
    responses={201: {"model": ArtifactDataRecordDto}},
)
async def put_artifact_record(
    id: str,
    collection: str,
    record: str,
    body: ArtifactDataRecordWrite,
    session: Db,
    principal: Me,
    response: Response,
) -> ArtifactDataRecordDto:
    """Creates the record (201) or replaces it at the version it was read at (200)."""
    kept, created = await artifact_records.put_record(
        session, object_store(), principal, id, collection, record, data=body.data, version=body.version
    )
    if created:
        response.status_code = status.HTTP_201_CREATED
    return _dto(kept)


@router.delete(
    "/artifacts/{id}/records/{collection}/{record}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteArtifactRecord",
)
async def delete_artifact_record(
    id: str,
    collection: str,
    record: str,
    version: Annotated[int, Query(ge=1, description="The version the record was read at.")],
    session: Db,
    principal: Me,
) -> Response:
    """Deletes the record at the version it was read at."""
    await artifact_records.delete_record(
        session, object_store(), principal, id, collection, record, version=version
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/artifacts/{id}/record-exports/{collection}",
    operation_id="exportArtifactRecords",
    response_class=Response,
    responses={
        200: {
            "content": {
                "text/csv": {},
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {},
            }
        }
    },
)
async def export_artifact_records(
    id: str,
    collection: str,
    session: Db,
    principal: Me,
    format: Annotated[
        artifact_record_exports.ExportFormat, Query(description="`csv` (the default) or `xlsx`.")
    ] = "csv",
) -> Response:
    """The collection's records the caller reads as a file of values: the record's id and its properties,
    never a formula and never who wrote it. Always a download."""
    exported = await artifact_record_exports.export(
        session, object_store(), principal, id, collection, format
    )
    return Response(content=exported.data, media_type=exported.media_type, headers=exported.headers)
