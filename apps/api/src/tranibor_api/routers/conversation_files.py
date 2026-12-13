# SPDX-License-Identifier: Apache-2.0
"""The files of a discussion (S63-69, ADR 0237): `POST|GET /me/conversations/{id}/files`, `DELETE
…/{file_id}`.

A discussion is its opener's alone (`mine`): anyone else is answered 404, as on every conversation route.
The upload is multipart (`file`, one or several parts), each file at most 10 MiB, a discussion holds 20 at
most. The bytes are checked, converted in a child process and indexed into the person's private base before
the
answer (see `services.discussion_files`).
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Request, Response, status
from starlette.datastructures import UploadFile

from ..deps import Db, Me
from ..errors import unprocessable
from ..schemas.agent_sessions import ConversationFile, ConversationFileList
from ..services import discussion_files as files
from ..services.my_conversations import mine

router = APIRouter(tags=["agents"])

#: What a multipart envelope adds around the files, at most, before the size cap refuses the request.
ENVELOPE = 64 * 1024


def _dto(file: files.DiscussionFile) -> ConversationFile:
    return ConversationFile(
        id=file.id,
        filename=file.filename,
        size=file.size,
        created_at=file.created_at,
        state="failed" if file.state == "failed" else "ready",
        title=file.title,
        error=file.error,
        kind="image" if file.kind == "image" else "document",
    )


@router.post(
    "/me/conversations/{conversation_id}/files",
    response_model=ConversationFileList,
    status_code=status.HTTP_201_CREATED,
    operation_id="uploadMyConversationFiles",
)
async def upload_conversation_files(
    conversation_id: str, request: Request, session: Db, principal: Me
) -> ConversationFileList:
    """Files for this discussion, multipart (`file`, repeated). Each is checked, converted and indexed; a
    file the converter cannot read comes back `failed` with the reason."""
    record = await mine(session, principal, conversation_id)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > files.MAX_FILES * files.MAX_FILE_BYTES + ENVELOPE:
        raise files.too_large()
    async with request.form(max_files=files.MAX_FILES, max_fields=4) as form:
        uploads = [part for part in form.getlist("file") if isinstance(part, UploadFile)]
        if not uploads:
            raise unprocessable("expected at least one file in the multipart field `file`")
        received = [(u.filename or "", await u.read(files.MAX_FILE_BYTES + 1)) for u in uploads]
    added = [await files.add_file(session, principal, record, name, data) for name, data in received]
    return ConversationFileList(items=[_dto(f) for f in added])


@router.get(
    "/me/conversations/{conversation_id}/files",
    response_model=ConversationFileList,
    operation_id="listMyConversationFiles",
)
async def list_conversation_files(conversation_id: str, session: Db, principal: Me) -> ConversationFileList:
    await mine(session, principal, conversation_id)
    return ConversationFileList(items=[_dto(f) for f in await files.list_files(session, conversation_id)])


@router.delete(
    "/me/conversations/{conversation_id}/files/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteMyConversationFile",
)
async def delete_conversation_file(
    conversation_id: str, file_id: str, session: Db, principal: Me
) -> Response:
    record = await mine(session, principal, conversation_id)
    await files.erase_file(session, principal, record, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/me/conversations/{conversation_id}/files/{file_id}/content",
    operation_id="getMyConversationImage",
    response_class=Response,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "application/octet-stream": {}}}},
)
async def get_conversation_image(conversation_id: str, file_id: str, session: Db, principal: Me) -> Response:
    """A file of the discussion as it is kept: an image re-encoded (S63-93), inline, for its thumbnail; a
    document, given by the person or written by the assistant (ADR 0293), always as a download. Only the
    conversation's owner (404 otherwise)."""
    await mine(session, principal, conversation_id)
    file = await files.content_of(session, conversation_id, file_id)
    return Response(
        content=file.data,
        media_type=file.mime,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            # Never a page of this origin: an HTML document is saved, not opened.
            "Content-Disposition": (
                "inline" if file.is_image else f"attachment; filename*=UTF-8''{quote(file.filename, safe='')}"
            ),
        },
    )
