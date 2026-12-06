# SPDX-License-Identifier: Apache-2.0
"""Slack's deliveries, verified and normalised into a ChatEvent (ADR 0245 §5, §7 and §8).

The door hands over the bytes it received and the request's headers. Nothing is read from the body
before its `v0` signature has been checked, and the result carries neither the signing secret, the
token Slack still puts in the payload, nor any header: a `ChatEvent` has no field for them.

Who an id belongs to (ADR 0245 §2): a Slack user id means something only within its workspace, and in
a channel shared with another workspace (Slack Connect) the same text can name a person of either.
The actor's workspace is read from what Slack says (`user_team`, then the event's `team`); a mentioned
person's is not said by the delivery, so in a shared channel it is left `None` rather than assumed to
be the connector's. A `None` instance matches no link: the event for that person is `unmatched`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import parse_qs

from tranibor_contracts import ChatAddressee, ChatEvent, ChatPerson, ChatWhere
from tranibor_contracts.chat_event import CHAT_TEXT_MAX

from ..errors import AdapterError, ConfigurationError

#: Slack's window for a request's timestamp, in seconds (ADR 0245 §5).
SIGNATURE_WINDOW_S = 300
SIGNATURE_VERSION = "v0"
INSTANCE_PREFIX = "https://slack.com/"

SlackRefusedErrorReason = Literal[
    "missing_signature", "stale", "bad_signature", "foreign_instance", "malformed"
]

#: The message subtypes that are still a person writing; every other (edits, joins, bots) is not an event.
_PERSON_SUBTYPES = frozenset({None, "thread_broadcast", "file_share"})
_SHORTCUTS = frozenset({"shortcut", "message_action"})
_MENTION = re.compile(r"<@([UW][A-Z0-9]+)(?:\|[^>]*)?>")


class SlackRefusedError(AdapterError):
    """The delivery is not to be trusted or is not for this connector: the door answers 401 and journals
    `refused`. The reason is a code, never a piece of the request."""

    def __init__(self, reason: SlackRefusedErrorReason) -> None:
        super().__init__(f"slack delivery refused: {reason}")
        self.reason: SlackRefusedErrorReason = reason


@dataclass(frozen=True, slots=True)
class SlackDelivery:
    """What the door does next: answer a challenge, route an event, or acknowledge and drop."""

    kind: Literal["challenge", "event", "ignored"]
    challenge: str | None = None
    event: ChatEvent | None = None
    #: `X-Slack-Retry-Num`; the door deduplicates on the event id, a retry is only reported.
    retry_num: int = 0


def instance_of(team_id: str) -> str:
    return f"{INSTANCE_PREFIX}{team_id}"


def team_of(instance: str) -> str:
    """The team id of a normalised instance (`https://slack.com/<team_id>`)."""
    if not instance.startswith(INSTANCE_PREFIX) or not instance[len(INSTANCE_PREFIX) :]:
        raise ConfigurationError(
            f"a Slack connector's instance is {INSTANCE_PREFIX}<team_id>, not {instance!r}"
        )
    return instance[len(INSTANCE_PREFIX) :]


def _header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


def verify_signature(
    secret: str,
    body: bytes,
    headers: Mapping[str, str],
    *,
    now: float | None = None,
    window_s: int = SIGNATURE_WINDOW_S,
) -> None:
    """HMAC-SHA256 of `v0:<timestamp>:<body>`, compared in constant time, the timestamp within `window_s`
    seconds of now either way. Raises `SlackRefusedError`; returns nothing."""
    if not secret:
        raise ConfigurationError("a Slack connector without a signing secret accepts nothing")
    stamp = _header(headers, "X-Slack-Request-Timestamp")
    signature = _header(headers, "X-Slack-Signature")
    if not stamp or not signature:
        raise SlackRefusedError("missing_signature")
    try:
        sent_at = int(stamp)
    except ValueError:
        raise SlackRefusedError("stale") from None
    if abs((time.time() if now is None else now) - sent_at) > window_s:
        raise SlackRefusedError("stale")
    expected = hmac.new(
        secret.encode(), f"{SIGNATURE_VERSION}:{stamp}:".encode() + body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(f"{SIGNATURE_VERSION}={expected}".encode(), signature.encode()):
        raise SlackRefusedError("bad_signature")


def receive(
    body: bytes,
    headers: Mapping[str, str],
    *,
    secret: str,
    connector: str,
    instance: str,
    now: float | None = None,
) -> SlackDelivery:
    """Verify, then normalise. A delivery for another workspace is refused like a wrong signature."""
    verify_signature(secret, body, headers, now=now)
    try:
        retry_num = int(_header(headers, "X-Slack-Retry-Num") or 0)
    except ValueError:
        retry_num = 0
    team_of(instance)  # a connector bound to no workspace answers nothing, not even a challenge
    payload = _decode(body)
    if payload.get("type") == "url_verification":
        challenge = payload.get("challenge")
        if not isinstance(challenge, str):
            raise SlackRefusedError("malformed")
        return SlackDelivery("challenge", challenge=challenge, retry_num=retry_num)
    return normalise(payload, connector=connector, instance=instance, now=now, retry_num=retry_num)


def normalise(
    payload: dict[str, Any], *, connector: str, instance: str, now: float | None = None, retry_num: int = 0
) -> SlackDelivery:
    """An already authenticated payload (a signed delivery's, or what Socket Mode's TLS connection to Slack
    carried) into a delivery. A payload of another workspace is refused like a wrong signature."""
    team = team_of(instance)
    kind = payload.get("type")
    if kind == "event_callback":
        event = _event_callback(payload, connector=connector, instance=instance, team=team, now=now)
    elif kind in _SHORTCUTS:
        event = _shortcut(payload, connector=connector, instance=instance, team=team, now=now)
    elif isinstance(kind, str):
        # A button, a modal: ADR 0245 keeps decisions in signed-in surfaces, so a chat shortcut is the only
        # interaction that routes. Another workspace's is still refused, not merely ignored.
        _require_team(_interaction_team(payload), team)
        return SlackDelivery("ignored", retry_num=retry_num)
    else:
        raise SlackRefusedError("malformed")
    if event is None:
        return SlackDelivery("ignored", retry_num=retry_num)
    return SlackDelivery("event", event=event, retry_num=retry_num)


# ───────────────────────────── decoding ─────────────────────────────


def _decode(body: bytes) -> dict[str, Any]:
    """The Events API posts JSON; interactivity (shortcuts) posts a form whose `payload` is JSON."""
    try:
        if body.startswith(b"payload="):
            fields = parse_qs(body.decode(), keep_blank_values=True)
            decoded = json.loads(fields["payload"][0])
        else:
            decoded = json.loads(body)
    except (ValueError, KeyError, IndexError):
        raise SlackRefusedError("malformed") from None
    if not isinstance(decoded, dict):
        raise SlackRefusedError("malformed")
    return decoded


def _text(value: Any, limit: int = 256) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def _interaction_team(payload: dict[str, Any]) -> str | None:
    team = payload.get("team")
    if isinstance(team, dict):
        return _text(team.get("id"))
    return None


def _require_team(delivered: str | None, ours: str) -> None:
    if delivered != ours:
        raise SlackRefusedError("foreign_instance")


def _when(seconds: Any, now: float | None) -> datetime:
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
        return datetime.fromtimestamp(seconds, UTC)
    return datetime.fromtimestamp(time.time() if now is None else now, UTC)


# ───────────────────────────── the Events API ─────────────────────────────


def _event_callback(
    payload: dict[str, Any], *, connector: str, instance: str, team: str, now: float | None
) -> ChatEvent | None:
    _require_team(_text(payload.get("team_id")), team)
    raw = payload.get("event")
    event_id = _text(payload.get("event_id"), 128)
    if not isinstance(raw, dict) or event_id is None:
        raise SlackRefusedError("malformed")
    event_type = raw.get("type")
    if event_type == "app_mention":
        kind: Literal["mention", "direct_message"] = "mention"
        member_mentions = False
    elif event_type == "message" and raw.get("subtype") in _PERSON_SUBTYPES and not raw.get("bot_id"):
        if raw.get("channel_type") == "im":
            kind, member_mentions = "direct_message", False
        else:
            kind, member_mentions = "mention", True
    else:
        return None
    author = _text(raw.get("user"), 64)
    if author is None:
        return None
    # Whose workspace the author is: what Slack says of the person first, then of the event, and the
    # delivery's own workspace only for a channel that is not shared.
    stated_team = _text(raw.get("user_team"), 64) or _text(raw.get("team"), 64)
    shared = bool(payload.get("is_ext_shared_channel") or raw.get("is_ext_shared_channel")) or (
        stated_team is not None and stated_team != team
    )
    actor_team = stated_team or (None if shared else team)
    actor_instance = instance_of(actor_team) if actor_team else None
    text = raw.get("text") if isinstance(raw.get("text"), str) else None
    if member_mentions:
        bots = {
            a["user_id"]
            for a in payload.get("authorizations", [])
            if isinstance(a, dict) and a.get("is_bot") and isinstance(a.get("user_id"), str)
        }
        mentioned = [m for m in dict.fromkeys(_MENTION.findall(text or "")) if m not in bots]
        if not mentioned:
            return None
        # The delivery does not say which workspace a mentioned id is of. In our own channel it is ours;
        # in a shared one it may be a guest's, and an instance that is not known is not the connector's.
        addressed = [
            ChatAddressee(id=m, instance=None if shared else instance, why="mentioned") for m in mentioned
        ]
    else:
        addressed = [ChatAddressee(id=author, instance=actor_instance, why="author")]
    return ChatEvent(
        source="slack",
        connector=connector,
        instance=instance,
        event_id=event_id,
        kind=kind,
        actor=ChatPerson(id=author, instance=actor_instance),
        addressed=addressed,
        where=ChatWhere(channel=_text(raw.get("channel"), 64), thread=_text(raw.get("thread_ts"), 64)),
        text=text[:CHAT_TEXT_MAX] if text else None,
        ts=_when(payload.get("event_time"), now),
    )


# ───────────────────────────── shortcuts ─────────────────────────────


def _shortcut(
    payload: dict[str, Any], *, connector: str, instance: str, team: str, now: float | None
) -> ChatEvent | None:
    _require_team(_interaction_team(payload), team)
    user = payload.get("user")
    trigger = _text(payload.get("trigger_id"), 128)
    if not isinstance(user, dict) or trigger is None or _text(user.get("id"), 64) is None:
        raise SlackRefusedError("malformed")
    author = str(user["id"])[:64]
    channel = payload.get("channel")
    stated_team = _text(user.get("team_id"), 64)
    shared = bool(
        payload.get("is_ext_shared_channel")
        or (isinstance(channel, dict) and channel.get("is_ext_shared_channel"))
    ) or (stated_team is not None and stated_team != team)
    # As for an event: the workspace Slack names, else ours only in a channel that is not shared.
    author_team = stated_team or (None if shared else team)
    author_instance = instance_of(author_team) if author_team else None
    message = payload.get("message")
    text = message.get("text") if isinstance(message, dict) and isinstance(message.get("text"), str) else None
    return ChatEvent(
        source="slack",
        connector=connector,
        instance=instance,
        # An interaction has no event id: its trigger id is unique to it.
        event_id=trigger,
        kind="shortcut",
        actor=ChatPerson(id=author, instance=author_instance),
        addressed=[ChatAddressee(id=author, instance=author_instance, why="author")],
        where=ChatWhere(
            channel=_text(channel.get("id"), 64) if isinstance(channel, dict) else None,
            thread=_text(message.get("ts"), 64) if isinstance(message, dict) else None,
        ),
        text=text[:CHAT_TEXT_MAX] if text else None,
        ts=_when(None, now),
    )
