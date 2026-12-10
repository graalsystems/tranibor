# SPDX-License-Identifier: Apache-2.0
"""What a server lists for the person Ask speaks to (S63-130, ADR 0285).

Some MCP servers answer `tools/list` by person: they hide the tools a person may not use (ada hides its
DAR tools from whoever is not in DAR). The platform discovers a connector once, as the administrator who
asked for it, so the operations it holds are the administrator's view, and Ask offered every member that
whole view. The service refused what the member could not do at the call (ADR 0282), but the model had
been told to try it.

A connector that declares `config.lists_per_person` is listed again as the person, and Ask offers only the
operations in force whose NAME that listing contains. The listing never brings a definition in: the
operations are the discovered ones, pinned as ADR 0254 says. A tool the person's listing names that was
never discovered is not offered, and is counted (log and `tranibor_ask_listing_undiscovered_total`) so an
administrator discovers the connector again.

How a listing ends. None of it is a security boundary: the service decides at the call (ADR 0282), so a
listing that cannot be had fails open, as the table says.

| the listing | Ask offers |
|---|---|
| the names the server lists | those, within the operations in force |
| an empty list | nothing of that connector |
| 401 or 403 with the person's valid token | nothing of that connector: every call would be refused |
| no sign-in, no consent | the full set: the first call gives the link to connect |
| timeout, 5xx, network, no route | the last good listing of this person if under 24 h, else the full set |

The tokens are drawn one after another (they write the secret store, on the session), then the listings run
in parallel, each bounded by `ask_person_listing_timeout_s`. What a server listed is kept in this process
under `(org, connector, person, connector.discovered_at, connector.updated_at)` for
`ask_person_listing_ttl_s`: a discovery or an edit of the connector is a new key on every replica, with no
message between them. A failure is kept 60 s. Only names are kept, never a definition nor a token.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db.models import AgentSessionRecord, ConnectorOperation, OrgConnector, User
from ..db.session import outside_the_transaction
from ..logging import get_logger
from .connected_accounts import AccountNotConnected
from .identity_exchange import USER_CONSENT, USER_EXCHANGE, Acting, SignInAgain

logger = get_logger("tranibor.ask.person_listing")

#: A failed listing is not asked again for this long.
FAILURE_TTL_S = 60.0
#: The last good listing of a person stands in for a listing that cannot be had for this long.
LAST_GOOD_MAX_AGE_S = 24 * 3600.0
#: Entries kept in this process, least recently used out first.
MAX_ENTRIES = 4096
#: The tools named in one log line.
NAMED_IN_LOG = 20

Key = tuple[str, str, str, Any, Any]


@dataclass(frozen=True)
class _Entry:
    names: frozenset[str] | None
    expires: float


_CACHE: OrderedDict[Key, _Entry] = OrderedDict()
#: (org, connector, person) -> (what was listed, when): the stand-in for a listing that fails.
_LAST_GOOD: OrderedDict[tuple[str, str, str], tuple[frozenset[str], float]] = OrderedDict()


def now() -> float:
    """The clock the entries age by; a test replaces it."""
    return time.monotonic()


def forget_all() -> None:
    """Empties what this process kept (a test; nothing else needs it: a discovery makes a new key)."""
    _CACHE.clear()
    _LAST_GOOD.clear()


def declares(connector: OrgConnector) -> bool:
    """Whether the connector says its `tools/list` differs by person (`config.lists_per_person`)."""
    return (connector.config or {}).get("lists_per_person") is True


def _key(connector: OrgConnector, user_id: str) -> Key:
    return (connector.org_id, connector.id, user_id, connector.discovered_at, connector.updated_at)


def _remember(key: Key, names: frozenset[str] | None, ttl: float) -> None:
    _CACHE[key] = _Entry(names, now() + ttl)
    _CACHE.move_to_end(key)
    while len(_CACHE) > MAX_ENTRIES:
        _CACHE.popitem(last=False)


def _remember_good(connector: OrgConnector, user_id: str, names: frozenset[str]) -> None:
    key = (connector.org_id, connector.id, user_id)
    _LAST_GOOD[key] = (names, now())
    _LAST_GOOD.move_to_end(key)
    while len(_LAST_GOOD) > MAX_ENTRIES:
        _LAST_GOOD.popitem(last=False)


def _stand_in(connector: OrgConnector, user_id: str) -> frozenset[str] | None:
    """The last good listing of this person at this connector when it is under 24 h old, else None (the full
    set is offered)."""
    found = _LAST_GOOD.get((connector.org_id, connector.id, user_id))
    if found is not None and now() - found[1] < LAST_GOOD_MAX_AGE_S:
        return found[0]
    return None


def _cached(key: Key) -> _Entry | None:
    entry = _CACHE.get(key)
    if entry is None:
        return None
    if entry.expires <= now():
        del _CACHE[key]
        return None
    _CACHE.move_to_end(key)
    return entry


async def _acting(
    session: AsyncSession, record: AgentSessionRecord, connector: OrgConnector
) -> Acting | None:
    from .ask_sources import reach_identity

    mode = reach_identity(connector)
    if mode not in (USER_EXCHANGE, USER_CONSENT):
        return None
    user = await session.get(User, record.user_id) if record.user_id else None
    return Acting(
        USER_CONSENT if mode == USER_CONSENT else USER_EXCHANGE,
        user_id=record.user_id or "",
        subject=(user.oidc_sub if user is not None else None) or record.user_id or "",
        org_id=record.org_id,
        actor=f"assistant:{record.agent_slug}",
    )


def _refused_for_the_person(failure: BaseException) -> bool:
    """The server answered 401 or 403 to a token that was valid for it: whatever the person calls there
    would be refused too."""
    from tranibor_adapters.mcp import McpError

    return isinstance(failure, McpError) and failure.code in (401, 403)


async def listed(
    session: AsyncSession, record: AgentSessionRecord, connectors: Sequence[OrgConnector]
) -> dict[str, frozenset[str] | None]:
    """connector name -> the names its server lists for the person of `record`, for the connectors that
    declare `lists_per_person`; `None` is the full set (nothing could be said). A connector that does not
    declare it has no entry: nothing is listed for it, nothing is asked."""
    from .broker import begin_list_as

    settings = get_settings()
    user_id = record.user_id or ""
    result: dict[str, frozenset[str] | None] = {}
    started: dict[str, tuple[Key, OrgConnector, asyncio.Task[list[str]]]] = {}
    try:
        for connector in connectors:
            if not declares(connector):
                continue
            key = _key(connector, user_id)
            entry = _cached(key)
            if entry is not None:
                result[connector.name] = entry.names
                continue
            acting = await _acting(session, record, connector)
            if acting is None:
                continue
            try:
                task = await begin_list_as(
                    session, connector, acting, timeout_s=settings.ask_person_listing_timeout_s
                )
            except (AccountNotConnected, SignInAgain):
                # No sign-in, no consent: the first call gives the link to connect. Not kept, so connecting
                # is seen at the next turn.
                result[connector.name] = None
                continue
            except Exception as failure:
                _failed(result, connector, key, user_id, failure)
                continue
            started[connector.name] = (key, connector, task)
        if started:
            async with outside_the_transaction(session):
                outcomes = await asyncio.gather(*(t for _, _, t in started.values()), return_exceptions=True)
            for (name, (key, connector, _task)), outcome in zip(started.items(), outcomes, strict=True):
                if isinstance(outcome, BaseException):
                    _failed(result, connector, key, user_id, outcome)
                    continue
                names = frozenset(outcome)
                _remember(key, names, settings.ask_person_listing_ttl_s)
                _remember_good(connector, user_id, names)
                result[name] = names
    finally:
        for _, _, task in started.values():
            if not task.done():
                task.cancel()
    return result


def _failed(
    result: dict[str, frozenset[str] | None],
    connector: OrgConnector,
    key: Key,
    user_id: str,
    failure: BaseException,
) -> None:
    """What a listing that failed stands for (the module's table), kept for `FAILURE_TTL_S`."""
    if isinstance(failure, asyncio.CancelledError):
        raise failure
    if _refused_for_the_person(failure):
        shown: frozenset[str] | None = frozenset()
        outcome = "refused"
    else:
        shown = _stand_in(connector, user_id)
        outcome = "last_good" if shown is not None else "full_set"
    _remember(key, shown, FAILURE_TTL_S)
    result[connector.name] = shown
    logger.warning(
        "ask_person_listing_failed",
        connector=connector.name,
        org_id=connector.org_id,
        error=type(failure).__name__,
        offered=outcome,
    )


async def count_undiscovered(
    session: AsyncSession, connectors: Sequence[OrgConnector], listings: dict[str, frozenset[str] | None]
) -> int:
    """The tools the people's listings named that the connector never discovered: they are not offered (the
    operations are the discovered ones). Counted in a log line and the metric, so an administrator discovers
    the connector again. Returns the count."""
    by_id = {c.id: c for c in connectors if listings.get(c.name)}
    if not by_id:
        return 0
    known: dict[str, set[str]] = {c.name: set() for c in by_id.values()}
    rows = await session.execute(
        select(ConnectorOperation.connector_id, ConnectorOperation.name).where(
            ConnectorOperation.connector_id.in_(list(by_id))
        )
    )
    for connector_id, name in rows:
        known[by_id[connector_id].name].add(name)
    total = 0
    for connector in by_id.values():
        missing = sorted((listings[connector.name] or frozenset()) - known[connector.name])
        if not missing:
            continue
        total += len(missing)
        logger.info(
            "ask_person_listing_undiscovered",
            connector=connector.name,
            org_id=connector.org_id,
            count=len(missing),
            tools=missing[:NAMED_IN_LOG],
        )
    if total:
        from ..metrics import ask_listing_undiscovered

        ask_listing_undiscovered.inc(total)
    return total
