# SPDX-License-Identifier: Apache-2.0
"""Async SQLAlchemy session, RLS per organisation, schema creation in dev and test."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager, suppress
from typing import Any, Final, Literal, get_args

from sqlalchemy import event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..logging import get_logger
from .base import Base

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None
#: How long this PROCESS waits for a pooled connection, when it is not `db_pool_timeout_s` (#2331).
_pool_timeout_s: int | None = None
logger = get_logger("choregos.db")

#: What waits for the transaction to commit, then what the commit released (ADR 0085).
_PENDING = "choregos.after_commit.pending"
_READY = "choregos.after_commit.ready"


def after_commit(session: AsyncSession, callback: Callable[[], Awaitable[Any]]) -> None:
    """Run `callback` once this session's transaction has COMMITTED, never if it rolls back (ADR 0085).

    What leaves the database for another system (a Temporal workflow) must not leave before the row
    that justifies it is written: a commit that fails would leave the workflow running on nothing.
    The callback is best effort — a crash between the commit and it loses it —, so what it starts
    must also be found again from the database (`services/action_relay.py`). Register it once the
    transaction has begun (after a write): a rollback of no transaction drops nothing."""
    session.info.setdefault(_PENDING, []).append(callback)


async def run_after_commit(session: AsyncSession) -> None:
    """What waited for the transaction's end (`after_end`), then the callbacks the last commits
    released, once each. The end's first: a cancellation while a commit's callback awaits (a workflow
    start) must not drop a trace that is due whatever happens next (ADR 0211). A failure is logged,
    not raised: the transaction is already committed, and the relay starts what the callback could
    not."""
    await _run(session, _ENDED)
    await _run(session, _READY)


#: What waits for the transaction to END, whether it commits or rolls back (#2031).
_ENDING = "choregos.after_end.pending"
#: What the root transaction's end released, for `run_after_end` or `run_after_commit` to run.
_ENDED = "choregos.after_end.ready"
#: Set once the current transaction executed a write: a second writer would wait for its end.
_WROTE = "choregos.wrote"


def after_end(session: AsyncSession, callback: Callable[[], Awaitable[Any]]) -> None:
    """Run `callback` once this session's transaction has ENDED, committed or rolled back (#2031).

    For a trace of something that already happened outside the database (a write in another
    system): it must not roll back with the transaction, and it must not be written from another
    connection while this transaction holds a write lock — on SQLite that second writer waits for a
    lock its own caller holds. Every owner of a session drains it (`run_after_end` after a rollback,
    `run_after_commit` after a commit); best effort, like `after_commit`. Register it once the
    transaction has begun: a session with no transaction neither commits nor rolls back."""
    session.info.setdefault(_ENDING, []).append(callback)


def wrote_in_transaction(session: AsyncSession) -> bool:
    """Whether the session's current transaction has executed a write (a flush or a DML statement)."""
    return bool(session.info.get(_WROTE)) and session.in_transaction()


async def run_after_end(session: AsyncSession) -> None:
    """After a rollback or a cancellation: the callbacks waiting for the transaction's end, once
    each (#2031) — and only those: what waits for a commit dies with the rollback (ADR 0085). A
    failure is logged, not raised: the caller re-raises its own error."""
    await _run(session, _ENDED)


async def _run(session: AsyncSession, key: str) -> None:
    ready: list[Callable[[], Awaitable[Any]]] = session.info.pop(key, [])
    for callback in ready:
        try:
            await callback()
        except Exception as error:
            logger.warning("after_commit.failed", error=f"{type(error).__name__}: {error}"[:300])


#: How long `_PENDING` was when each open SAVEPOINT began: what a savepoint that rolls back drops (#2089).
_MARKS = "choregos.after_commit.marks"
#: How the transaction ending now ended, set by `after_commit` / `after_rollback` just before it closes.
_OUTCOME = "choregos.after_commit.outcome"


@event.listens_for(Session, "after_transaction_create")
def _began(session: Session, transaction: Any) -> None:
    if transaction.nested:
        session.info.setdefault(_MARKS, {})[id(transaction)] = len(session.info.get(_PENDING, ()))


@event.listens_for(Session, "after_commit")
def _committed(session: Session) -> None:
    # Fired for the root's COMMIT and for a SAVEPOINT's RELEASE alike: `_ended` tells them apart.
    session.info[_OUTCOME] = "commit"


@event.listens_for(Session, "after_rollback")
def _rolled_back(session: Session) -> None:
    session.info[_OUTCOME] = "rollback"


@event.listens_for(Session, "after_transaction_end")
def _ended(session: Session, transaction: Any) -> None:
    nested, root = bool(transaction.nested), transaction.parent is None
    if not (nested or root):
        return
    outcome = session.info.pop(_OUTCOME, None)
    pending: list[Callable[[], Awaitable[Any]]] = session.info.get(_PENDING, [])
    if nested:
        # A released SAVEPOINT commits nothing: what it registered waits for the root (#2089). One
        # that rolls back drops what it registered, never what the outer transaction had.
        mark = session.info.get(_MARKS, {}).pop(id(transaction), None)
        if outcome != "commit" and mark is not None:
            del pending[mark:]
        # The ROOT transaction only for what follows: a SAVEPOINT leaves the outer transaction, its
        # write lock and what waits for its end in place (#2031).
        return
    session.info.pop(_MARKS, None)
    session.info.pop(_PENDING, None)
    if outcome == "commit" and pending:
        session.info.setdefault(_READY, []).extend(pending)
    session.info.pop(_WROTE, None)
    session.info.pop(_HELD, None)
    ending = session.info.pop(_ENDING, None)
    if ending:
        session.info.setdefault(_ENDED, []).extend(ending)


@event.listens_for(Session, "after_flush")
def _flushed(session: Session, _context: Any) -> None:
    session.info[_WROTE] = True


@event.listens_for(Session, "do_orm_execute")
def _executed(state: Any) -> None:
    if state.is_insert or state.is_update or state.is_delete:
        state.session.info[_WROTE] = True


# ─────────────────── a session that holds no connection during an external call (#1354) ───────────────────

#: Set by a session's owner that lets `outside_the_transaction` cut its transaction.
_RELEASABLE = "choregos.releasable"
#: The transaction-local settings the session's next transaction starts with (`release_connection`).
_RESUME = "choregos.resume_settings"
#: The settings `release_connection` carries to the next transaction: the RLS scope, the user it names,
#: the outpost it names (ADR 0148 §6), the door it is (`mark_the_door`) and the subjects a reader of shared
#: artifacts said it is (`name_the_subjects`, ADR 0295 §8).
_CARRIED = (
    "app.current_orgs",
    "app.current_user",
    "app.current_outpost",
    "app.current_door",
    "app.current_subjects",
    "app.current_project",
)


def allow_release_during_calls(session: AsyncSession) -> None:
    """The owner of `session` lets each `outside_the_transaction` block commit first (#1354).

    Only the owner knows that what its request wrote before an external call need not be atomic
    with what it writes after: the tool route (`callRunTool`) does, since its place under the cap is
    already committed and its line is booked after the call; so do an agent session's response, its
    pod's tool calls and its voice relay's (#1376). A session nobody marked keeps its transaction
    open across the block, as before."""
    session.info[_RELEASABLE] = True


def release_allowed(session: AsyncSession) -> bool:
    """Whether the owner of `session` called `allow_release_during_calls`: then what an external call
    brings back is booked in a transaction of its own, which the code that books it may commit."""
    return bool(session.info.get(_RELEASABLE))


async def release_connection(session: AsyncSession) -> None:
    """Commit `session` and hand its connection back to the pool; its next transaction starts in the
    same scope.

    `set_config(..., true)` lives for one transaction (`limit_to_organisations`, `name_the_user`):
    the scope and the user in force are read before the commit, and the session's next transaction,
    whenever it begins, sets them again before its first statement (`_resumed`). A session that is
    not in a transaction keeps what it was to resume with. The callbacks the commit released run at
    once, as after any commit of a request (ADR 0085): the rows that justify them are written."""
    carried = await _carried_settings(session) if session.in_transaction() else session.info.get(_RESUME)
    await session.commit()
    if carried:
        session.info[_RESUME] = carried
    await run_after_commit(session)


@asynccontextmanager
async def outside_the_transaction(session: AsyncSession) -> AsyncIterator[None]:
    """For the length of the block, an external call (a connector, a provider, a model, a page, a
    search, a governed write's wait), `session` holds no pooled connection, when its owner allowed it
    (`allow_release_during_calls`).

    The request's transaction commits on entry (`release_connection`); nothing is done on exit. A
    statement made inside the block, or after it, begins a new transaction in the same scope. On
    PostgreSQL a transaction held across the call kept a connection `idle in transaction` for as
    long as the call took: a few calls at once filled a replica's pool (#1354)."""
    if session.info.get(_RELEASABLE) and session.in_transaction():
        await release_connection(session)
    yield


async def _carried_settings(session: AsyncSession) -> dict[str, str]:
    if get_settings().is_sqlite:
        return {}
    read = ", ".join(f"current_setting('{name}', true)" for name in _CARRIED)
    values = (await session.execute(text(f"SELECT {read}"))).one()
    return {name: str(value) for name, value in zip(_CARRIED, values, strict=True) if value is not None}


@event.listens_for(Session, "after_begin")
def _resumed(session: Session, _transaction: Any, connection: Any) -> None:
    """The first thing a transaction that follows `release_connection` does: set its scope again."""
    carried: dict[str, str] | None = session.info.pop(_RESUME, None)
    for name, value in (carried or {}).items():
        connection.execute(text("SELECT set_config(:name, :value, true)"), {"name": name, "value": value})


# ─────────────────────────────── the wall of a session limited to a project ───────────────────────────────

#: In `Session.info`: the settings every transaction of a walled session states (`pin_the_wall`).
_WALL = "tranibor.project_wall"
#: In `Session.info`: true inside a `without_the_project_wall` block, where the project is not stated.
_LIFTED = "tranibor.project_wall.lifted"
#: In `Session.info`: the connection of the current transaction, to restate the wall on after a savepoint.
_HELD = "tranibor.project_wall.connection"
_STATE = text("SELECT set_config(:name, :value, true)")


def pin_the_wall(session: AsyncSession, *, orgs: str, user: str, project: str) -> None:
    """From now on every transaction `session` begins, after a commit or a rollback too, states this
    scope, this user and this project before its first statement. `limit_to_project` calls it; it is called
    by itself only for a session that has made no statement yet (`app_sessions.in_project`)."""
    if not project:
        raise ValueError("a session is limited to a project that is named")
    session.info[_WALL] = {
        "app.current_orgs": orgs,
        "app.current_user": user,
        "app.current_project": project,
    }


def _repin(session: AsyncSession, name: str, value: str) -> None:
    """A walled session whose scope or user is stated anew keeps the new one."""
    pinned: dict[str, str] | None = session.info.get(_WALL)
    if pinned is not None:
        pinned[name] = value


@event.listens_for(Session, "after_begin")
def _walled(session: Session, transaction: Any, connection: Any) -> None:
    """A walled session starts each of its transactions inside its wall. Registered after `_resumed`, so
    what is pinned has the last word."""
    if transaction.nested or connection.dialect.name != "postgresql":
        return
    session.info[_HELD] = connection
    pinned: dict[str, str] | None = session.info.get(_WALL)
    if pinned is None:
        return
    for name, value in pinned.items():
        lifted = name == "app.current_project" and session.info.get(_LIFTED)
        connection.execute(_STATE, {"name": name, "value": "" if lifted else value})


@event.listens_for(Session, "after_soft_rollback")
def _walled_again(session: Session, previous_transaction: Any) -> None:
    """A SAVEPOINT that rolls back takes with it what was set inside it, the project included."""
    pinned: dict[str, str] | None = session.info.get(_WALL)
    # The connection itself: the session takes no statement while its savepoint's block is being left.
    connection = session.info.get(_HELD)
    if pinned is None or not previous_transaction.nested or connection is None or connection.closed:
        return
    project = "" if session.info.get(_LIFTED) else pinned["app.current_project"]
    connection.execute(_STATE, {"name": "app.current_project", "value": project})


def _create_engine(settings: Settings) -> AsyncEngine:
    kwargs: dict[str, Any] = {"echo": settings.db_echo, "future": True}
    if not settings.is_sqlite:
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_max_overflow
        kwargs["pool_timeout"] = _pool_timeout_s or settings.db_pool_timeout_s
        kwargs["pool_recycle"] = settings.db_pool_recycle_s
        kwargs["pool_pre_ping"] = True
    engine = create_async_engine(settings.database_url, **kwargs)
    if settings.is_sqlite:

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


async def wait_for_a_connection_up_to(seconds: int) -> int:
    """This process waits up to `seconds` for a pooled connection, instead of `db_pool_timeout_s` (#2331).

    For a Temporal worker: it runs more activities at once than its pool has connections, so when the
    database slows down they queue for one. An API request should not wait long (10 s by default: a
    person is waiting); an activity should wait rather than fail, be retried from its start and add
    to the load that made it wait. Its own deadline (`start_to_close_timeout`) still bounds it. The pool
    is built with the engine: an engine already built (nothing should have used it yet, at a worker's
    start) is disposed, and the next session builds it again with this wait. Returns the pool's
    capacity (size + overflow; 0 on SQLite, which has no such pool), what the caller compares its
    concurrency with."""
    global _pool_timeout_s
    if seconds < 1:
        raise ValueError("a pool wait is at least one second")
    _pool_timeout_s = seconds
    await dispose_engine()
    settings = get_settings()
    return 0 if settings.is_sqlite else settings.db_pool_size + settings.db_max_overflow


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = _create_engine(get_settings())
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_engine(), expire_on_commit=False, autoflush=False)
    return _sessionmaker


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None


ALL_ORGS = "*"


async def limit_to_organisations(session: AsyncSession, orgs: list[str] | str | None) -> None:
    """Set `app.current_orgs` for PostgreSQL RLS, for THE current transaction only.

    - a list of organisations: the session sees only their projects and what depends on them;
    - `"*"`: the session sees everything, reserved for platform processes (the orchestrator,
      seeds, requests authenticated by a run token);
    - `None` or `[]`: the session sees NOTHING of the tables under RLS. This is the default and it
      is deliberate: the policy used to be `current_org IS NULL OR ...`, open to every session that
      forgot to name itself, and all of them forgot (audit of 2026-09-24).

    Transaction-local (`set_config(..., true)`): nothing survives the commit, so a connection pool
    cannot make the next request inherit an organisation.
    """
    if get_settings().is_sqlite:
        return
    value = ALL_ORGS if orgs == ALL_ORGS else ",".join(sorted(set(orgs))) if orgs else ""
    await session.execute(text("SELECT set_config('app.current_orgs', :orgs, true)"), {"orgs": value})
    _repin(session, "app.current_orgs", value)


async def limit_to_remembered_organisations(session: AsyncSession, orgs: list[str]) -> None:
    """Like `limit_to_organisations`, for slugs that were written down EARLIER (a workflow's payload,
    a signed state, a deployment value): a slug that has since been renamed is replaced by the
    organisation's current slug, because RLS compares current slugs (ADR 0090). The aliases are read under
    the platform scope and the narrow scope is set right after, in the same transaction."""
    from .org_aliases import current_slugs

    if get_settings().is_sqlite or not orgs:
        await limit_to_organisations(session, orgs)
        return
    await limit_to_organisations(session, ALL_ORGS)
    resolved = await current_slugs(session, orgs)
    await limit_to_organisations(session, sorted(set(resolved.values())))


async def name_the_user(session: AsyncSession, user_id: str | None) -> None:
    """Set `app.current_user` for the RLS of `users` and `api_tokens`: callers can always read
    themselves, even without a membership. Transaction-local, like the scope."""
    if get_settings().is_sqlite:
        return
    await session.execute(text("SELECT set_config('app.current_user', :u, true)"), {"u": user_id or ""})
    _repin(session, "app.current_user", user_id or "")


async def name_the_subjects(session: AsyncSession, subjects: Sequence[str]) -> None:
    """Set `app.current_subjects` for the RLS of a person's shared artifacts (ADR 0295 §7 and §8): the
    subjects a grant may name that the session's person holds, each as `<org id>:<type>:<subject>`
    (`services.artifact_access.subject_keys`). Transaction-local, like the scope and the user.

    A JSON array, since a group's name may hold any character. The database trusts it as it trusts
    `app.current_user`: the API states who is speaking, the policies decide what that person reads. A
    session that never calls this reads no grant but those of its own heads."""
    if get_settings().is_sqlite:
        return
    await session.execute(
        text("SELECT set_config('app.current_subjects', :s, true)"),
        {"s": json.dumps(sorted(set(subjects)))},
    )


async def name_the_outpost(session: AsyncSession, outpost_id: str | None) -> None:
    """Set `app.current_outpost` for the RLS of the outposts' tables (ADR 0148 §6), for THE current
    transaction only.

    The rows that belong to one outpost (its instances, its enrolment tokens, its calls) are visible
    and writable only to a session that names that outpost, inside an organisation scope that holds
    it: the second setting narrows the first, it never widens it. `None` names no outpost, which is
    the default and fails closed: none of those rows. There is no "every outpost" value. A path
    names the outpost it works for: the door, the one its caller's signature resolves to; the
    management routes, the one in their URL; the broker, the one its connector routes to
    (`org_connectors.outpost_id`).
    """
    if get_settings().is_sqlite:
        return
    await session.execute(
        text("SELECT set_config('app.current_outpost', :outpost, true)"), {"outpost": outpost_id or ""}
    )


async def limit_to_project(session: AsyncSession, project_id: str) -> None:
    """Set `app.current_project`: from now on the session reads and writes one project's rows only, in this
    transaction and in every one it begins after it, with the scope and the user in force now
    (`pin_the_wall`). The verdict of each table is in `project_wall.py` (ADR 0393). It narrows the
    organisations' scope, never widens it.

    An empty id is refused: to the policies it reads as "no project stated", which is no wall at all."""
    if not project_id:
        raise ValueError("a session is limited to a project that is named")
    if get_settings().is_sqlite:
        return
    await _set_project(session, project_id)
    read = text("SELECT current_setting('app.current_orgs', true), current_setting('app.current_user', true)")
    orgs, user = (await session.execute(read)).one()
    pin_the_wall(session, orgs=orgs or "", user=user or "", project=project_id)


async def _set_project(session: AsyncSession, project_id: str) -> None:
    await session.execute(_STATE, {"name": "app.current_project", "value": project_id})


#: Why the wall is lifted: there are three reads that belong to no project, and no fourth.
WallLift = Literal["who_administers_the_organisation", "the_organisations_models", "the_organisations_spend"]
#: The modules that may call `without_the_project_wall`, each with its read. Relative to `tranibor_api`.
LIFTS_THE_WALL: Final[Mapping[str, WallLift]] = {
    "services/apps/account.py": "who_administers_the_organisation",
    "services/apps/conversations.py": "the_organisations_models",
    "services/apps/organisation_spend.py": "the_organisations_spend",
}


@asynccontextmanager
async def without_the_project_wall(session: AsyncSession, reason: WallLift) -> AsyncIterator[None]:
    """For the length of a block, the session reads the organisation again; the project stated before is
    stated again after it. For a read of what belongs to the organisation and to no project, whose result
    leaves the block as plain values. The callers are the closed list `LIFTS_THE_WALL`.

    What waits to be written is flushed first, so the wall judges it. A row the block loaded leaves the
    session with the block: it is not found again by its key behind the wall."""
    if reason not in get_args(WallLift):
        raise ValueError(f"the wall is not lifted for {reason!r}")
    if get_settings().is_sqlite:
        yield
        return
    await session.flush()
    read = text("SELECT current_setting('app.current_project', true)")
    before = (await session.execute(read)).scalar_one() or ""
    held = set(session.identity_map.keys())
    lifted = session.info.get(_LIFTED, False)
    session.info[_LIFTED] = True
    try:
        await _set_project(session, "")
        yield
    except BaseException:
        session.info[_LIFTED] = lifted
        # A statement that failed leaves a transaction that takes no other, and its settings die with it.
        with suppress(SQLAlchemyError):
            await _set_project(session, before)
        raise
    else:
        session.info[_LIFTED] = lifted
        await _set_project(session, before)
    finally:
        if before:
            for key in list(session.identity_map.keys()):
                loaded = session.identity_map.get(key)
                if key not in held and loaded is not None:
                    session.expunge(loaded)


#: What `app.current_door` holds in a session of the outposts' door (`mark_the_door`).
OUTPOSTS_DOOR = "outposts"


async def mark_the_door(session: AsyncSession) -> None:
    """Set `app.current_door` to `outposts`: the session is the outposts' door's, for THE current
    transaction only (`release_connection` carries it to the next).

    A person's runner is an outpost one person owns (ADR 0262 §1). Its own rows (instances, enrolment
    tokens, calls) are under a restrictive policy, `<table>_personal_owner`: they exist under the platform
    scope, for a session of their owner, and for the door, which works for an instance and never for a
    person. The policy knows the door by this marker, which the door's own code sets in each of its
    sessions (`outposts/door.py`, whether the API serves it or `python -m tranibor_api.outposts` serves
    it alone), and never by the absence of a person: a session that forgot to name its user is not the
    door. The marker widens nothing else: the session still sees one outpost's rows, the one it names,
    inside an organisation scope that holds it."""
    if get_settings().is_sqlite:
        return
    await session.execute(text("SELECT set_config('app.current_door', :door, true)"), {"door": OUTPOSTS_DOOR})


@asynccontextmanager
async def in_outpost_scope(session: AsyncSession, outpost_id: str | None) -> AsyncIterator[None]:
    """For the length of a block, the session names this outpost; what it named before is RESTORED.

    For a request that works on several outposts in turn (the organisation's list), or that goes on
    after it is done with one. What the block wrote must be flushed before it ends: an `INSERT` or an
    `UPDATE` sent later would be judged without the outpost named, and refused. `None` names no
    outpost for the block: what a session that already names one needs to read its organisation's
    registry, which shows one row to a session that names an outpost.
    """
    if get_settings().is_sqlite:
        yield
        return
    before = (await session.execute(text("SELECT current_setting('app.current_outpost', true)"))).scalar_one()
    await name_the_outpost(session, outpost_id)
    try:
        yield
    except BaseException:
        # The block failed, or was cancelled. Where it left the transaction usable (an error caught
        # under a savepoint, an exception that is not the database's), what was named before is named
        # again. Where it did not (a statement that failed, or that a cancellation interrupted in the
        # driver), the naming is transaction-local and dies with that transaction: the statement that
        # names it again would only raise in turn, and its error would replace the block's. A worker
        # stopped while it placed its write saw `PendingRollbackError` instead of its cancellation.
        with suppress(SQLAlchemyError):
            await name_the_outpost(session, before or None)
        raise
    await name_the_outpost(session, before or None)


@asynccontextmanager
async def in_platform_scope(session: AsyncSession) -> AsyncIterator[None]:
    """For the length of a block, the session sees the whole instance; the previous scope is RESTORED.

    For what concerns the entire instance in the middle of a bounded request: counting the
    organisations (who administers the platform?), finding a user by e-mail, unique across the
    instance. Under the identity RLS, a count made from the scope of a single organisation's
    administrator would be 1, and they would pass for the administrator of everything.
    """
    if get_settings().is_sqlite:
        yield
        return
    before = (await session.execute(text("SELECT current_setting('app.current_orgs', true)"))).scalar_one()
    await session.execute(text("SELECT set_config('app.current_orgs', :orgs, true)"), {"orgs": ALL_ORGS})
    restore = text("SELECT set_config('app.current_orgs', :orgs, true)")
    try:
        yield
    except BaseException:
        # As in `in_outpost_scope`: where the block left the transaction usable, the previous scope is
        # restored, and that matters here, since the block's scope is the whole instance. Where it did
        # not (a statement that failed, or that a cancellation interrupted in the driver), the scope is
        # transaction-local and dies with that transaction; restoring it would only raise in turn, and
        # its `PendingRollbackError` would replace the block's error or its cancellation.
        with suppress(SQLAlchemyError):
            await session.execute(restore, {"orgs": before or ""})
        raise
    await session.execute(restore, {"orgs": before or ""})


@asynccontextmanager
async def session_scope(
    org_slug: str | None = None, *, orgs: list[str] | str | None = None
) -> AsyncIterator[AsyncSession]:
    """A transactional session, limited to the given organisations (see `limit_to_organisations`).

    Without `orgs` or `org_slug`, the session sees no table under RLS on PostgreSQL. A platform
    process passes `orgs="*"` and says so.
    """
    async with get_sessionmaker()() as session:
        scope = orgs if orgs is not None else ([org_slug] if org_slug else None)
        if scope is not None:
            if isinstance(scope, list):
                # `orgs=[...]` comes from a payload, a state or a deployment value as often as from a
                # request: an alias is replaced by the current slug (ADR 0090).
                await limit_to_remembered_organisations(session, scope)
            else:
                await limit_to_organisations(session, scope)
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            await run_after_end(session)
            raise
        except BaseException:
            # A cancellation: what waits for the transaction's end is still due (ADR 0211).
            with suppress(Exception):
                await session.rollback()
            await run_after_end(session)
            raise
        await run_after_commit(session)


async def create_all() -> None:
    """Create the schema (dev, tests). In staging and production, Alembic decides."""
    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def drop_all() -> None:
    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
