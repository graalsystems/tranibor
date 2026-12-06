# SPDX-License-Identifier: Apache-2.0
"""Slack's Socket Mode: one connection per `slack` chat connector in `socket` mode (S89-65, ADR 0273).

`start` is the deployment's switch (`TRANIBOR_CHAT_SOCKET`): off, it starts nothing. On, a supervisor looks at
the organisations' chat connectors every `chat_socket_scan_s` and keeps one
`tranibor_adapters.chat.slack_socket` loop for each connector in mode `socket` that has an app-level token. It
stops the loop of a connector that was deleted, switched back to `events`, or whose token or team changed.
Every replica does the same; Slack spreads envelopes over the connections, and the intake's deduplication
(`chat_intake.claim`) makes an event routed once whichever connection delivered it and however often.

The envelope is acknowledged before this module sees it. The intake is the door's own, so a refused, ignored
or duplicate envelope is journaled as the door journals it, and the text of an event is kept nowhere.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import select
from tranibor_adapters.chat import slack_socket
from tranibor_adapters.chat.connector import KIND, chat_door, mode_of, source_of_type
from tranibor_adapters.errors import AdapterError
from tranibor_contracts import ChatEvent
from tranibor_core.secrets import SecretNotFound

from ..config import Settings, get_settings
from ..db.models import Organization, OrgConnector
from ..db.session import session_scope
from ..logging import get_logger
from ..secret_store import SecretStoreUnavailable, resolved_configuration
from . import chat_intake

log = get_logger("tranibor.chat_socket")

#: The envelope is already acknowledged when the intake runs: a delivery that fails (too slow, a database
#: error, a pool timeout, a commit that fails) is tried again here, since the intake claims the event id only
#: in a transaction that ends well. Slack will not redeliver it.
ATTEMPTS: Final = 3
#: The pause before the next attempt, times the attempt number.
RETRY_PAUSE_S: Final = 0.5
#: A message of the socket is an event, not a file.
MAX_MESSAGE = 256 * 1024


@dataclass(frozen=True, slots=True)
class Held:
    """What a running connection was started with: a change of any of it replaces the connection."""

    org_id: str
    org_slug: str
    connector: str
    team_instance: str
    fingerprint: str


class Sink:
    """The intake behind one connector's connection."""

    def __init__(self, org_id: str, org_slug: str, connector: str, source: str) -> None:
        self.org_id, self.org_slug, self.connector, self.source = org_id, org_slug, connector, source

    async def event(self, event: ChatEvent) -> None:
        for attempt in range(1, ATTEMPTS + 1):
            try:
                async with session_scope(orgs=[self.org_slug]) as session:
                    await chat_intake.intake(session, self.org_id, event)
                return
            except Exception as failure:  # not CancelledError: a stop is a stop
                log.warning(
                    "chat socket intake failed",
                    connector=self.connector,
                    attempt=attempt,
                    error=type(failure).__name__,
                )
                if attempt < ATTEMPTS:
                    await asyncio.sleep(RETRY_PAUSE_S * attempt)
        log.warning("chat socket event lost", connector=self.connector)
        # The loss is visible in the journal, not only in the log (once a minute per connector, no event id).
        try:
            async with session_scope(orgs=[self.org_slug]) as session:
                await chat_intake.journal_once_a_minute(
                    session, self.org_id, self.connector, self.source, "refused", "intake_failed"
                )
        except Exception as failure:
            log.warning(
                "chat socket loss not journaled", connector=self.connector, error=type(failure).__name__
            )

    async def ignored(self) -> None:
        async with session_scope(orgs=[self.org_slug]) as session:
            await chat_intake.journal_once_a_minute(
                session, self.org_id, self.connector, self.source, "ignored"
            )

    async def refused(self, reason: str) -> None:
        async with session_scope(orgs=[self.org_slug]) as session:
            await chat_intake.journal_refusal(session, self.org_id, self.connector, self.source, reason)


@asynccontextmanager
async def websocket(address: str) -> AsyncIterator[slack_socket.SocketConnection]:
    """The real connection: `websockets`, to the address `open_address` vetted."""
    import websockets

    async with websockets.connect(address, max_size=MAX_MESSAGE, open_timeout=10) as raw:

        class Connection:
            async def recv(self) -> str | bytes:
                try:
                    return await raw.recv()
                except websockets.ConnectionClosed as closed:
                    raise slack_socket.SocketClosedError("closed") from closed

            async def send(self, data: str) -> None:
                try:
                    await raw.send(data)
                except websockets.ConnectionClosed as closed:
                    raise slack_socket.SocketClosedError("closed") from closed

        yield Connection()


async def wanted(session: Any) -> dict[tuple[str, str], tuple[Held, str, str]]:
    """The connections that should be open: (org id, connector) -> what they start with, the app-level token
    and the instance. A connector without a readable token is left out, and said so."""
    rows = (
        await session.execute(
            select(OrgConnector, Organization.slug)
            .join(Organization, Organization.id == OrgConnector.org_id)
            .where(OrgConnector.kind == KIND)
        )
    ).all()
    found: dict[tuple[str, str], tuple[Held, str, str]] = {}
    for row, slug in rows:
        source = source_of_type(row.type)
        if source is None or mode_of(row.config or {}) != "socket":
            continue
        try:
            resolved = await resolved_configuration(
                session, row.org_id, row.kind, row.type, row.config, row.secret_refs
            )
            token = str(resolved.get("app_token") or "")
            door = chat_door(source, resolved)
        except (SecretNotFound, SecretStoreUnavailable, AdapterError) as failure:
            log.warning("chat socket connector unusable", connector=row.name, reason=type(failure).__name__)
            continue
        if not token:
            log.warning("chat socket connector has no app token", connector=row.name)
            continue
        print_ = hashlib.sha256(token.encode()).hexdigest()[:16]
        held = Held(row.org_id, slug, row.name, door.instance, print_)
        found[(row.org_id, row.name)] = (held, token, source)
    return found


async def supervise(
    settings: Settings,
    *,
    connect: slack_socket.Connect = websocket,
    opener: slack_socket.Opener | None = None,
) -> None:
    """Keeps the connections in step with the connectors, for the life of the process."""
    running: dict[tuple[str, str], tuple[Held, asyncio.Task[None]]] = {}
    try:
        while True:
            try:
                async with session_scope(orgs="*") as session:
                    target = await wanted(session)
            except asyncio.CancelledError:
                raise
            except Exception as failure:
                log.warning("chat socket scan failed", error=type(failure).__name__)
                target = None
            if target is not None:
                for key in [k for k, (held, _) in running.items() if k not in target or target[k][0] != held]:
                    await _stop(running.pop(key)[1])
                for key, (held, token, source) in target.items():
                    if key not in running:
                        sink = Sink(held.org_id, held.org_slug, held.connector, source)
                        task = asyncio.create_task(
                            slack_socket.serve(
                                app_token=token,
                                connector=held.connector,
                                instance=held.team_instance,
                                sink=sink,
                                connect=connect,
                                opener=opener,
                            )
                        )
                        running[key] = (held, task)
            await asyncio.sleep(settings.chat_socket_scan_s)
    finally:
        for _, task in running.values():
            await _stop(task)


async def _stop(task: asyncio.Task[None]) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def start(settings: Settings | None = None) -> asyncio.Task[None] | None:
    """The deployment's switch: no task unless `TRANIBOR_CHAT_SOCKET` (or the personal posture) says so."""
    settings = settings or get_settings()
    if not settings.chat_socket_on:
        return None
    return asyncio.create_task(supervise(settings))


__all__ = ["Sink", "start", "supervise", "wanted"]
