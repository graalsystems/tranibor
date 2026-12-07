# SPDX-License-Identifier: Apache-2.0
"""Teams' activities, verified and normalised into a ChatEvent (ADR 0273 §5, §7 and §8).

The Bot Framework signs every activity it posts with a JWT (RS256, its published keys, issuer
`https://api.botframework.com`, audience the bot's application id). The `serviceurl` claim must equal
the activity's own `serviceUrl`: a token minted for one service URL must not authorise an activity that
makes the bot reply somewhere else. The check is ported from the desk plugin's `botauth.py` (Apache-2.0
to Apache-2.0); here it takes the published keys as an argument so that the verifier does no network I/O.

Nothing is read from the body before the token has been checked, and the result carries neither the
token nor any header: a `ChatEvent` has no field for them.

Who an id belongs to (ADR 0273 §2 and §8): a person is the Entra object id (`aadObjectId`), the same
`external_id` a `microsoft` link holds, within the tenant `https://login.microsoftonline.com/<tid>`.
The Teams id (`29:...`) is a per-bot handle that no link holds, so it never identifies anybody; a mention
that does not carry an object id addresses nobody.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
import jwt
from tranibor_contracts import ChatAddressee, ChatEvent, ChatPerson, ChatWhere
from tranibor_contracts.chat_event import CHAT_TEXT_MAX

from ..errors import AdapterError, ConfigurationError

ISSUER = "https://api.botframework.com"
OPENID_METADATA_URL = "https://login.botframework.com/v1/.well-known/openidconfiguration"
KEYS_HOST = "login.botframework.com"
INSTANCE_PREFIX = "https://login.microsoftonline.com/"
#: Clock skew accepted on `exp` and `nbf`, in seconds (the Bot Framework's own).
LEEWAY_S = 300

TeamsRefusedErrorReason = Literal[
    "missing_token",
    "bad_token",
    "expired",
    "wrong_issuer",
    "wrong_audience",
    "wrong_service_url",
    "foreign_instance",
    "malformed",
]


class TeamsRefusedError(AdapterError):
    """The activity is not to be trusted or is not for this connector: the door answers 401 and journals
    `refused`. The reason is a code, never a piece of the request."""

    def __init__(self, reason: TeamsRefusedErrorReason) -> None:
        super().__init__(f"teams activity refused: {reason}")
        self.reason: TeamsRefusedErrorReason = reason


@dataclass(frozen=True, slots=True)
class TeamsDelivery:
    """What the door does next: route an event, or acknowledge and drop."""

    kind: Literal["event", "ignored"]
    event: ChatEvent | None = None


def instance_of(tenant_id: str) -> str:
    return f"{INSTANCE_PREFIX}{tenant_id}"


def tenant_of(instance: str) -> str:
    """The tenant id of a normalised instance (`https://login.microsoftonline.com/<tid>`)."""
    if not instance.startswith(INSTANCE_PREFIX) or not instance[len(INSTANCE_PREFIX) :]:
        raise ConfigurationError(
            f"a Teams connector's instance is {INSTANCE_PREFIX}<tenant id>, not {instance!r}"
        )
    return instance[len(INSTANCE_PREFIX) :]


async def fetch_keys(client: httpx.AsyncClient) -> dict[str, Any]:
    """The Bot Framework's published signing keys (a JWKS document), through the organisation's egress.

    The door caches the result; nothing here keeps it."""
    metadata = await client.get(OPENID_METADATA_URL)
    metadata.raise_for_status()
    uri = metadata.json().get("jwks_uri")
    where = urlsplit(uri) if isinstance(uri, str) else None
    if where is None or where.scheme != "https" or where.hostname != KEYS_HOST:
        raise ConfigurationError(f"the Bot Framework's metadata names keys outside {KEYS_HOST}")
    published = await client.get(uri)
    published.raise_for_status()
    document = published.json()
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list) or not document["keys"]:
        raise ConfigurationError("the Bot Framework published no signing key")
    return document


def _header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


def _same_service(a: object, b: object) -> bool:
    return isinstance(a, str) and isinstance(b, str) and a.rstrip("/").lower() == b.rstrip("/").lower() != ""


def verify_token(
    headers: Mapping[str, str],
    *,
    app_id: str,
    keys: Mapping[str, Any],
    channel: str = "msteams",
    now: float | None = None,
) -> dict[str, Any]:
    """The claims of the activity's token once its signature, issuer, audience and times are right.

    The `serviceurl` claim is compared with the activity's by `receive`, which has read the body by then.
    Raises `TeamsRefusedError`."""
    if not app_id:
        raise ConfigurationError("a Teams connector without an application id accepts nothing")
    published = keys.get("keys") if isinstance(keys, Mapping) else None
    if not isinstance(published, list) or not published:
        raise ConfigurationError("a Teams connector without the Bot Framework's keys accepts nothing")
    authorization = _header(headers, "Authorization") or ""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise TeamsRefusedError("missing_token")
    token = token.strip()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256":
            raise TeamsRefusedError("bad_token")
        jwk = next((k for k in published if isinstance(k, dict) and k.get("kid") == header.get("kid")), None)
        if jwk is None:
            raise TeamsRefusedError("bad_token")
        endorsements = jwk.get("endorsements")
        if isinstance(endorsements, list) and endorsements and channel not in endorsements:
            # A key endorsed for other channels signs for them only (the Bot Framework's own rule).
            raise TeamsRefusedError("bad_token")
        claims = jwt.decode(
            token,
            jwt.PyJWK(jwk),
            algorithms=["RS256"],
            options={
                "verify_exp": False,
                "verify_nbf": False,
                "verify_iat": False,
                "verify_aud": False,
                "verify_iss": False,
                "require": ["exp"],
            },
        )
    except (jwt.PyJWTError, ValueError, TypeError):
        raise TeamsRefusedError("bad_token") from None
    moment = time.time() if now is None else now
    exp, nbf = claims.get("exp"), claims.get("nbf", claims.get("exp"))
    if not isinstance(exp, (int, float)) or not isinstance(nbf, (int, float)):
        raise TeamsRefusedError("bad_token")
    if moment > exp + LEEWAY_S or ("nbf" in claims and moment < nbf - LEEWAY_S):
        raise TeamsRefusedError("expired")
    if claims.get("iss") != ISSUER:
        raise TeamsRefusedError("wrong_issuer")
    audience = claims.get("aud")
    if audience != app_id and not (isinstance(audience, list) and app_id in audience):
        raise TeamsRefusedError("wrong_audience")
    return claims


def receive(
    body: bytes,
    headers: Mapping[str, str],
    *,
    app_id: str,
    connector: str,
    instance: str,
    keys: Mapping[str, Any],
    now: float | None = None,
) -> TeamsDelivery:
    """Verify, then normalise. An activity of another tenant is refused like a wrong token."""
    tenant = tenant_of(instance)
    claims = verify_token(headers, app_id=app_id, keys=keys, now=now)
    try:
        activity = json.loads(body)
    except ValueError:
        raise TeamsRefusedError("malformed") from None
    if not isinstance(activity, dict):
        raise TeamsRefusedError("malformed")
    if not _same_service(claims.get("serviceurl", claims.get("serviceUrl")), activity.get("serviceUrl")):
        raise TeamsRefusedError("wrong_service_url")
    if _tenant_of(activity) != tenant:
        raise TeamsRefusedError("foreign_instance")
    if activity.get("type") != "message":
        # Updates of the conversation, typing, reactions and every `invoke` (a card submission, a message
        # extension): ADR 0273 §14 keeps decisions out of a chat, so none of them is an event.
        return TeamsDelivery("ignored")
    event_id = _text(activity.get("id"), 128)
    if event_id is None:
        raise TeamsRefusedError("malformed")
    event = _message(
        activity, app_id=app_id, connector=connector, instance=instance, event_id=event_id, now=now
    )
    return TeamsDelivery("event", event=event) if event else TeamsDelivery("ignored")


# ───────────────────────────── normalising ─────────────────────────────


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any, limit: int = 256) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def _tenant_of(activity: dict[str, Any]) -> str | None:
    """The tenant both places agree on; a delivery that names two, or none, belongs to no tenant."""
    conversation = activity.get("conversation")
    data = activity.get("channelData")
    named = {
        _text(conversation.get("tenantId"), 64) if isinstance(conversation, dict) else None,
        _text((data.get("tenant") or {}).get("id"), 64)
        if isinstance(data, dict) and isinstance(data.get("tenant"), dict)
        else None,
    } - {None}
    return named.pop() if len(named) == 1 else None


def _when(value: Any, now: float | None) -> datetime:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return datetime.fromtimestamp(time.time() if now is None else now, UTC)


def _message(
    activity: dict[str, Any], *, app_id: str, connector: str, instance: str, event_id: str, now: float | None
) -> ChatEvent | None:
    sender = activity.get("from")
    author = _text(sender.get("aadObjectId"), 64) if isinstance(sender, dict) else None
    if author is None:
        # The bot's own echo, and a sender with no Entra identity (another bot, a guest of no tenant).
        return None
    conversation = _obj(activity.get("conversation"))
    personal = conversation.get("conversationType") == "personal"
    text = activity.get("text") if isinstance(activity.get("text"), str) else None
    actor = ChatPerson(id=author, instance=instance)
    if personal:
        kind: Literal["mention", "direct_message"] = "direct_message"
        addressed = [ChatAddressee(id=author, instance=instance, why="author")]
    else:
        bot_ids = {f"28:{app_id}", app_id}
        mentioned: dict[str, None] = {}
        about_the_bot = False
        entities = activity.get("entities")
        for entity in entities if isinstance(entities, list) else []:
            who = (
                entity.get("mentioned")
                if isinstance(entity, dict) and entity.get("type") == "mention"
                else None
            )
            if not isinstance(who, dict):
                continue
            if who.get("id") in bot_ids:
                about_the_bot = True
            elif oid := _text(who.get("aadObjectId"), 64):
                mentioned[oid] = None
        if mentioned:
            addressed = [ChatAddressee(id=m, instance=instance, why="mentioned") for m in mentioned]
        elif about_the_bot:
            addressed = [ChatAddressee(id=author, instance=instance, why="author")]
        else:
            return None
        kind = "mention"
    return ChatEvent(
        source="teams",
        connector=connector,
        instance=instance,
        event_id=event_id,
        kind=kind,
        actor=actor,
        addressed=addressed,
        where=ChatWhere(
            channel=_text(conversation.get("id"), 128),
            thread=_text(activity.get("replyToId"), 128),
        ),
        text=text[:CHAT_TEXT_MAX] if text else None,
        ts=_when(activity.get("timestamp"), now),
    )
