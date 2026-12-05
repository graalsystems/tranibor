# SPDX-License-Identifier: Apache-2.0
"""The chat door: `POST /webhooks/chat/{org}/{connector}` (S89-64, ADR 0267 §5, §7 and §8).

A vendor (Slack today; Teams and Notion plug in by their verifier) posts a delivery. The connector's
verifier checks the bytes at the installation: a missing, stale or wrong signature, a changed body, or
another workspace is answered 401 and journaled `refused`. A verified delivery is deduplicated, addressed
through verified links only, and journaled by outcome, in one transaction and within three seconds
(`services/chat_intake`). The vendor gets a 2xx whatever the addressing found: a person no link names is
`unmatched`, not an error.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Path, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from tranibor_adapters.chat import slack
from tranibor_adapters.chat.connector import KIND, ChatDoor, chat_door, source_of_type
from tranibor_adapters.errors import AdapterError
from tranibor_core.secrets import SecretNotFound

from ..db.models import OrgConnector
from ..db.org_aliases import organisation_by_slug_or_alias
from ..db.session import limit_to_organisations
from ..deps import PlatformDb
from ..errors import PROBLEM_JSON, ApiError, not_found
from ..logging import get_logger
from ..schemas.assistants import SLUG
from ..schemas.chat_events import ChatChallenge, ChatDoorAck
from ..secret_store import SecretStoreUnavailable, resolved_configuration
from ..services import chat_intake

router = APIRouter(tags=["webhooks"])
logger = get_logger("tranibor.chat_door")

#: What a delivery reads: an event, a shortcut, not a file.
MAX_BODY = 256 * 1024
CONNECTOR = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9_.-]{0,63}$")]


def _problem(code: int, title: str, detail: str) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": code, "detail": detail},
        status_code=code,
        media_type=PROBLEM_JSON,
    )


@router.post(
    "/webhooks/chat/{org}/{connector}",
    response_model=ChatDoorAck | ChatChallenge,
    status_code=status.HTTP_200_OK,
    operation_id="receiveChatEvent",
)
async def receive_chat_event(
    org: Annotated[str, Path(pattern=SLUG)], connector: CONNECTOR, request: Request, session: PlatformDb
) -> Any:
    """A chat vendor's delivery for one member's account.

    404: no such organisation or `chat` connector. 401: a missing, stale or wrong signature, a changed body or
    another workspace (journaled `refused`). 413: a body over 256 KiB. 503: the transaction did not finish in
    time and nothing was kept, so the vendor's retry is processed. 200 otherwise: `accepted`, `duplicate`,
    `ignored`, or the challenge of a signed URL verification. A person no verified link names is `unmatched`,
    still 200."""
    organisation = await organisation_by_slug_or_alias(session, org)
    if organisation is None:
        raise not_found("Chat connector", f"{org}/{connector}")
    # The route has no principal: from here the session sees this organisation only.
    await limit_to_organisations(session, [organisation.slug])
    row = (
        await session.execute(
            select(OrgConnector).where(
                OrgConnector.org_id == organisation.id,
                OrgConnector.name == connector,
                OrgConnector.kind == KIND,
            )
        )
    ).scalar_one_or_none()
    source = source_of_type(row.type) if row is not None else None
    if row is None or source is None:
        raise not_found("Chat connector", f"{org}/{connector}")
    body = await request.body()
    if len(body) > MAX_BODY:
        return _problem(413, "Payload too large", "a chat delivery is at most 256 KiB")
    try:
        resolved = await resolved_configuration(
            session, organisation.id, row.kind, row.type, row.config, row.secret_refs
        )
        door: ChatDoor = chat_door(source, resolved)
    except (SecretNotFound, SecretStoreUnavailable, AdapterError) as failure:
        logger.warning("chat connector unusable", connector=connector, reason=type(failure).__name__)
        await chat_intake.journal_refusal(session, organisation.id, connector, source, "unusable")
        return _problem(503, "Connector unusable", "the connector's signing secret cannot be read")
    try:
        delivery = door.receive(body, dict(request.headers), connector=connector)
    except slack.SlackRefusedError as refusal:
        await chat_intake.journal_refusal(session, organisation.id, connector, source, refusal.reason)
        return _problem(401, "Not authenticated", f"the delivery is refused: {refusal.reason}")
    if delivery.kind == "challenge":
        return ChatChallenge(challenge=str(delivery.challenge))
    if delivery.event is None:
        await chat_intake.journal_once_a_minute(session, organisation.id, connector, source, "ignored")
        return ChatDoorAck(status="ignored")
    try:
        outcome = await chat_intake.intake(session, organisation.id, delivery.event)
    except TimeoutError as slow:
        # The transaction is rolled back with the exception: nothing is claimed, the vendor's retry runs.
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Too slow", "the delivery was not processed; retry"
        ) from slow
    return ChatDoorAck(status="duplicate" if outcome == "duplicate" else "accepted")
