# SPDX-License-Identifier: Apache-2.0
"""Notion's webhooks, verified and normalised into a ChatEvent (ADR 0271 §5, §7 and §8).

Notion signs the body it posts: `X-Notion-Signature: sha256=<hex>`, an HMAC-SHA256 of the raw body under
the subscription's verification token, which Notion posts once, unsigned, when the subscription is made
(`{"verification_token": ...}`). Nothing is read from a body before its signature has been checked, with
one exception that is guarded: that first delivery is handed over only when no token is recorded yet, so
an unsigned body can never replace the token of a connector that has one.

A delivery names ids and never content. Who a page or a comment concerns is not in it: the event is
returned with no addressee, the page and the actor named, and the door reads the page by its id after its
commit (ADR 0271 §5) to address it. The event's `actor` is the first person among the authors; a bot
writing is not an event.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from tranibor_contracts import ChatEvent, ChatPerson, ChatWhere

from ..errors import AdapterError, ConfigurationError

SIGNATURE_PREFIX = "sha256="
INSTANCE_PREFIX = "https://api.notion.com/"

NotionRefusedErrorReason = Literal["missing_signature", "bad_signature", "foreign_instance", "malformed"]


class NotionRefusedError(AdapterError):
    """The delivery is not to be trusted or is not for this connector: the door answers 401 and journals
    `refused`. The reason is a code, never a piece of the request."""

    def __init__(self, reason: NotionRefusedErrorReason) -> None:
        super().__init__(f"notion delivery refused: {reason}")
        self.reason: NotionRefusedErrorReason = reason


@dataclass(frozen=True, slots=True)
class NotionDelivery:
    """What the door does next: record the subscription's token, route an event, or acknowledge and drop."""

    kind: Literal["verification", "event", "ignored"]
    #: Only for `verification`: the door records it and shows it to its administrator once.
    verification_token: str | None = None
    event: ChatEvent | None = None


def instance_of(workspace_id: str) -> str:
    return f"{INSTANCE_PREFIX}{workspace_id}"


def workspace_of(instance: str) -> str:
    """The workspace id of a normalised instance (`https://api.notion.com/<workspace_id>`)."""
    if not instance.startswith(INSTANCE_PREFIX) or not instance[len(INSTANCE_PREFIX) :]:
        raise ConfigurationError(
            f"a Notion connector's instance is {INSTANCE_PREFIX}<workspace_id>, not {instance!r}"
        )
    return instance[len(INSTANCE_PREFIX) :]


def _header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


def verify_signature(token: str, body: bytes, headers: Mapping[str, str]) -> None:
    """HMAC-SHA256 of the body under the verification token, compared in constant time.
    Raises `NotionRefusedError`; returns nothing."""
    if not token:
        raise ConfigurationError("a Notion connector without a verification token accepts nothing")
    signature = _header(headers, "X-Notion-Signature")
    if not signature:
        raise NotionRefusedError("missing_signature")
    expected = SIGNATURE_PREFIX + hmac.new(token.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        raise NotionRefusedError("bad_signature")


def receive(
    body: bytes,
    headers: Mapping[str, str],
    *,
    verification_token: str | None,
    connector: str,
    instance: str,
) -> NotionDelivery:
    """Verify, then normalise. A delivery for another workspace is refused like a wrong signature.

    `verification_token` is the one the connector has recorded, or `None` before the subscription's first
    delivery has been seen.

    The unsigned handshake is understood here for ANY unsigned body carrying a `verification_token` while
    none is recorded: this adapter cannot tell Notion from a stranger. The door (S89-64) must therefore pass
    `verification_token=None` only for a connector the administrator has put in an "awaiting handshake"
    state, and refuse a `verification` delivery on any other connector, so that the token is recorded once,
    from the subscription the administrator made (ADR 0271 §5)."""
    workspace = workspace_of(instance)
    if not verification_token:
        # Nothing is trusted yet: only the subscription's own, unsigned, handshake is understood.
        payload = _decode(body, signed=False)
        token = payload.get("verification_token")
        if "verification_token" not in payload:
            raise NotionRefusedError("missing_signature")
        if not isinstance(token, str) or not token:
            raise NotionRefusedError("malformed")
        return NotionDelivery("verification", verification_token=token)
    verify_signature(verification_token, body, headers)
    payload = _decode(body, signed=True)
    if payload.get("workspace_id") != workspace:
        raise NotionRefusedError("foreign_instance")
    event_id = _text(payload.get("id"), 128)
    kind = payload.get("type")
    if event_id is None or not isinstance(kind, str):
        raise NotionRefusedError("malformed")
    event = _event(payload, kind=kind, event_id=event_id, connector=connector, instance=instance)
    return NotionDelivery("event", event=event) if event else NotionDelivery("ignored")


def _decode(body: bytes, *, signed: bool) -> dict[str, Any]:
    try:
        decoded = json.loads(body)
    except ValueError:
        raise NotionRefusedError("malformed" if signed else "missing_signature") from None
    if not isinstance(decoded, dict):
        raise NotionRefusedError("malformed" if signed else "missing_signature")
    return decoded


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any, limit: int = 256) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def _when(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return datetime.fromtimestamp(time.time(), UTC)


def _event(
    payload: dict[str, Any], *, kind: str, event_id: str, connector: str, instance: str
) -> ChatEvent | None:
    data = _obj(payload.get("data"))
    entity = _obj(payload.get("entity"))
    parent = _obj(data.get("parent"))
    if kind == "comment.created":
        event_kind: Literal["comment_mention", "assigned"] = "comment_mention"
        page = _text(data.get("page_id"), 64)
        database = None
    elif kind == "page.properties_updated" and data.get("updated_properties"):
        event_kind = "assigned"
        page = _text(entity.get("id"), 64)
        database = _text(parent.get("id"), 64) if parent.get("type") in ("database", "data_source") else None
    else:
        return None
    authors = payload.get("authors")
    author = next(
        (
            _text(a.get("id"), 64)
            for a in (authors if isinstance(authors, list) else [])
            if isinstance(a, dict) and a.get("type") == "person"
        ),
        None,
    )
    if author is None:
        return None
    return ChatEvent(
        source="notion",
        connector=connector,
        instance=instance,
        event_id=event_id,
        kind=event_kind,
        actor=ChatPerson(id=author, instance=instance),
        addressed=[],
        where=ChatWhere(page=page, database=database),
        ts=_when(payload.get("timestamp")),
    )
