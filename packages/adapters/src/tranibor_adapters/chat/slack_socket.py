# SPDX-License-Identifier: Apache-2.0
"""Slack's Socket Mode: the same events as the door, without a public address (ADR 0271 §6).

The installation opens `apps.connections.open` with the application's app-level token, connects to the
`wss://` address Slack answers and reads envelopes. Each `events_api` or `interactive` envelope is
ACKNOWLEDGED FIRST (`{"envelope_id": ...}`; Slack redelivers an envelope not acknowledged in three seconds)
and only then normalised and handed to the sink, which is the intake the door uses: its deduplication on the
vendor's event id is what makes an event routed once when Slack redelivers it, when a connection is replaced
by another, or when several replicas each hold a connection.

There is no signature to check: what authenticates the envelope is the TLS connection to the address Slack
returned, so that address must be a `wss://` host of `slack.com`, and an envelope for another workspace is
refused like a delivery for one. The loop reconnects with a backoff and never returns but by cancellation.
The tokens are never logged and never reach the sink.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

import httpx
import structlog
from tranibor_contracts import ChatEvent

from ..errors import AdapterError
from . import slack

log = structlog.get_logger(__name__)

OPEN_URL: Final = "https://slack.com/api/apps.connections.open"
#: The envelopes that carry a delivery (Events API and interactivity); `hello` and `disconnect` steer the
#: connection, `slash_commands` is not a delivery of ADR 0245.
DELIVERIES: Final = frozenset({"events_api", "interactive"})
#: What Slack answers that no retry will mend soon: the token is wrong, revoked or the application is gone.
PERMANENT: Final = frozenset(
    {"invalid_auth", "not_authed", "token_revoked", "token_expired", "account_inactive", "missing_scope"}
)
BACKOFF_BASE_S: Final = 1.0
BACKOFF_CAP_S: Final = 60.0
PERMANENT_BACKOFF_S: Final = 600.0
OPEN_TIMEOUT_S: Final = 10.0
#: What a connection that said `hello` and then ended waits before the next one: a floor, spread over
#: this much (`FLOOR + rng() * SPREAD`), so a connection that closes at once is not reopened in a tight loop.
RECONNECT_FLOOR_S: Final = 0.5
RECONNECT_SPREAD_S: Final = 1.0


class SocketClosedError(AdapterError):
    """The connection ended (Slack closed it, the network dropped): the loop reconnects."""


class SocketUnavailableError(AdapterError):
    """`apps.connections.open` did not give an address. `code` is Slack's error code, nothing else of the
    answer; `permanent` when waiting a minute will not change it."""

    def __init__(self, code: str, *, retry_after: float = 0.0) -> None:
        super().__init__(f"slack socket unavailable: {code}")
        self.code = code
        self.permanent = code in PERMANENT
        self.retry_after = retry_after


class SocketConnection(Protocol):
    """One open WebSocket, as the loop needs it. `recv` raises `SocketClosedError` when it ends."""

    async def recv(self) -> str | bytes: ...

    async def send(self, data: str) -> None: ...


class SocketSink(Protocol):
    """What the installation does with what the loop read. A sink that raises does not stop the loop."""

    async def event(self, event: ChatEvent) -> None: ...

    async def ignored(self) -> None: ...

    async def refused(self, reason: str) -> None: ...


Connect = Callable[[str], AbstractAsyncContextManager[SocketConnection]]
Opener = Callable[[str], Awaitable[str]]


def check_address(address: str) -> str:
    """The only address a connection is made to: `wss://` on `slack.com`, nothing else (no user, no port)."""
    parts = urlsplit(address)
    host = parts.hostname or ""
    if (
        parts.scheme != "wss"
        or parts.username
        or parts.password
        or parts.port not in (None, 443)
        or not (host == "slack.com" or host.endswith(".slack.com"))
    ):
        raise SocketUnavailableError("bad_address")
    return address


async def open_address(app_token: str, *, client: httpx.AsyncClient | None = None) -> str:
    """`apps.connections.open`: the one-time `wss://` address of a new connection."""
    owned = client is None
    http = client or httpx.AsyncClient(timeout=OPEN_TIMEOUT_S)
    try:
        answer = await http.post(OPEN_URL, headers={"Authorization": f"Bearer {app_token}"})
    finally:
        if owned:
            await http.aclose()
    try:
        body = answer.json()
    except ValueError:
        body = None
    if answer.status_code == 429:
        raise SocketUnavailableError("ratelimited", retry_after=_seconds(answer.headers.get("Retry-After")))
    if not isinstance(body, dict) or answer.status_code >= 400:
        raise SocketUnavailableError("http_error")
    if body.get("ok") is not True or not isinstance(body.get("url"), str):
        error = body.get("error")
        raise SocketUnavailableError(error[:64] if isinstance(error, str) and error else "unknown")
    return check_address(body["url"])


def _seconds(value: str | None) -> float:
    try:
        return min(max(float(value or 0), 0.0), 300.0)
    except ValueError:
        return 0.0


def delay_after(failures: int, rng: Callable[[], float] = random.random) -> float:
    """Exponential from one second to one minute, spread so that replicas do not reconnect in step. After a
    connection that worked, a short floor with the same spread (never zero)."""
    if failures <= 0:
        return RECONNECT_FLOOR_S + RECONNECT_SPREAD_S * rng()
    return float(min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** min(failures - 1, 16)) * (0.5 + rng() / 2))


async def _read(
    connection: SocketConnection,
    *,
    connector: str,
    instance: str,
    sink: SocketSink,
) -> bool:
    """Reads until the connection ends or Slack asks to reconnect. True when a `hello` was seen, so the
    connection counts as having worked."""
    welcomed = False
    while True:
        try:
            raw = await connection.recv()
            envelope = json.loads(raw)
        except SocketClosedError:
            return welcomed
        except ValueError:
            continue  # not JSON: nothing to acknowledge, nothing to route
        if not isinstance(envelope, dict):
            continue
        kind = envelope.get("type")
        if kind == "hello":
            welcomed = True
        elif kind == "disconnect":
            return welcomed
        elif kind in DELIVERIES:
            await _deliver(connection, envelope, connector=connector, instance=instance, sink=sink)


async def _deliver(
    connection: SocketConnection,
    envelope: dict[str, Any],
    *,
    connector: str,
    instance: str,
    sink: SocketSink,
) -> None:
    envelope_id = envelope.get("envelope_id")
    if not isinstance(envelope_id, str) or not envelope_id:
        return
    # Acknowledged BEFORE anything is processed: processing may take longer than Slack waits, and Slack
    # redelivers what it was not told it got. If the acknowledgement cannot be sent the connection is gone
    # (the error ends it) and the envelope is not processed here: Slack will deliver it again.
    await connection.send(json.dumps({"envelope_id": envelope_id}))
    payload = envelope.get("payload")
    if not isinstance(payload, dict):
        return
    try:
        retry = envelope.get("retry_attempt")
        delivery = slack.normalise(
            payload,
            connector=connector,
            instance=instance,
            retry_num=retry if isinstance(retry, int) and not isinstance(retry, bool) else 0,
        )
        if delivery.event is not None:
            await sink.event(delivery.event)
        else:
            await sink.ignored()
    except slack.SlackRefusedError as refusal:
        await _quietly(sink.refused(refusal.reason), "refused")
    except asyncio.CancelledError:
        raise
    except Exception as failure:
        # The envelope is acknowledged: its loss is logged, with the kind of the failure and nothing of it.
        log.warning("slack.socket.envelope_failed", connector=connector, error=type(failure).__name__)


async def _quietly(work: Awaitable[None], what: str) -> None:
    try:
        await work
    except asyncio.CancelledError:
        raise
    except Exception as failure:
        log.warning("slack.socket.sink_failed", what=what, error=type(failure).__name__)


async def serve(
    *,
    app_token: str,
    connector: str,
    instance: str,
    sink: SocketSink,
    connect: Connect,
    opener: Opener | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: Callable[[], float] = random.random,
) -> None:
    """Holds one connection for `connector`, for ever: opens an address, reads, and when the connection ends
    or cannot be made waits (a backoff that a `hello` resets) and opens another. Returns only by being
    cancelled."""
    slack.team_of(instance)
    open_one = opener or open_address
    failures = 0
    while True:
        wait = 0.0
        try:
            address = await open_one(app_token)
            async with connect(address) as connection:
                if await _read(connection, connector=connector, instance=instance, sink=sink):
                    failures = 0
                else:
                    failures += 1
        except asyncio.CancelledError:
            raise
        except SocketUnavailableError as unavailable:
            failures += 1
            wait = max(unavailable.retry_after, PERMANENT_BACKOFF_S if unavailable.permanent else 0.0)
            log.warning("slack.socket.unavailable", connector=connector, code=unavailable.code)
        except (AdapterError, httpx.HTTPError, OSError) as failure:
            failures += 1
            log.warning("slack.socket.dropped", connector=connector, error=type(failure).__name__)
        await sleep(max(wait, delay_after(failures, rng)))


__all__ = [
    "Connect",
    "SocketClosedError",
    "SocketConnection",
    "SocketSink",
    "SocketUnavailableError",
    "check_address",
    "delay_after",
    "open_address",
    "serve",
]
