# SPDX-License-Identifier: Apache-2.0
"""Conversation suites of a revision a plugin upgrade published, played after it (S63-165, ADR 0355).

Publishing a revision that an assistant wraps plays the assistant's conversation suites on a real model
before production moves (ADR 0140). Inside a plugin upgrade that meant one transaction holding the
organisation's lock (the house assistant's reconcile, `ask_install`) and the `org_plugins` row for as long as
the models answered: about two minutes and fifty calls per organisation, measured on 2026-12-23, while every
other plugin action of the organisation waited. So the upgrade defers the check:

1. **in the upgrade's transaction** (`defer`, called by `agent_releases.after_publish`), the revision is
   saved, production stays where it is (the state a refusing suite leaves), and a `pending` row of
   `agent_suite_checks` records the check, so that a crash does not lose it;
2. **once it has committed** (`after_commit`), a task plays the suites (`settle`): a short transaction claims
   the check, the suites are read and played in a session that commits before each model call
   (`allow_release_during_calls`, `installed_suites`, `conversation_player`), so no transaction and no lock
   is held while a model answers;
3. **a short transaction applies the verdict**: when the suites pass and the revision is still the one to
   move (nothing newer published, production not moved meanwhile, the agent neither retired nor revoked),
   production moves exactly as `after_publish` moves it (`agent_releases.move_on_publish`: the same release
   row, audit, notifications and approval request); when they refuse it, the revision stays held with the
   same detail as before, audited `plugin.upgrade_held`; otherwise the check is `superseded`.

Idempotent and safe to replay (ADR 0008): a check is played by whoever claims it (a claim older than `LEASE`
can be taken over), the verdict is applied only by the holder of the current claim and only to a `pending`
row, and the start-up resumes every check still pending (`resume_pending`). An administrator's upgrade
(`POST /plugins/{name}/upgrade`) waits for its own checks after its commit (`verdicts`), so its answer still
says which agents are held.
"""

from __future__ import annotations

import asyncio
import uuid
import weakref
from datetime import timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit import record
from ..db.models import Agent, AgentVersion
from ..db.models.agents import AgentSuiteCheck
from ..db.session import ALL_ORGS, after_commit, allow_release_during_calls, session_scope
from ..logging import get_logger
from ..rbac import Principal
from ..schemas import AgentReleaseCheck
from ..schemas.plugins import PluginHeldAgent
from .conversation_gate import CHECK, conversation_check

log = get_logger(__name__)

PENDING, MOVED, HELD, SUPERSEDED = "pending", "moved", "held", "superseded"
#: How long a claim protects a check being played; past it, another process plays it again.
LEASE = timedelta(minutes=15)
#: How often a process waiting for a check another one plays reads its state again.
POLL_SECONDS = 2.0
#: Checks played at once by one process: an upgrade of every organisation at start-up does not call the
#: gateway for all of them together.
CONCURRENCY = 2
#: The checks a session deferred, for its owner to wait for (`verdicts`).
_DEFERRED = "tranibor.suite_checks.deferred"

_tasks: dict[str, asyncio.Task[PluginHeldAgent | None]] = {}
_gates: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = weakref.WeakKeyDictionary()


def _gate() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    gate = _gates.get(loop)
    if gate is None:
        gate = _gates[loop] = asyncio.Semaphore(CONCURRENCY)
    return gate


async def defer(
    session: AsyncSession,
    principal: Principal | None,
    agent: Agent,
    version: int,
    author: str | None,
    plugin: str,
) -> AgentReleaseCheck:
    """In the publishing transaction: production stays, the check is recorded and played after the commit.
    An older pending check of the agent is superseded: only the newest revision can move."""
    now = utcnow()
    await session.execute(
        update(AgentSuiteCheck)
        .where(AgentSuiteCheck.agent_id == agent.id, AgentSuiteCheck.state == PENDING)
        .values(state=SUPERSEDED, detail=f"v{version} was published", done_at=now)
        .execution_options(synchronize_session=False)
    )
    row = AgentSuiteCheck(
        org_id=agent.org_id,
        agent_id=agent.id,
        version=version,
        previous_version=agent.stable_version,
        requested_by=author,
        plugin=plugin,
        state=PENDING,
    )
    session.add(row)
    await session.flush()
    session.info.setdefault(_DEFERRED, []).append(row.id)
    check_id = row.id

    async def start() -> None:
        task_for(check_id, principal)

    after_commit(session, start)
    return AgentReleaseCheck(
        name=CHECK,
        required=True,
        passed=None,
        detail="the conversation suites are played once the upgrade is committed",
    )


def task_for(check_id: str, principal: Principal | None = None) -> asyncio.Task[PluginHeldAgent | None]:
    """The task settling `check_id` in this process: the running one, else a new one."""
    task = _tasks.get(check_id)
    if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
        task = asyncio.get_running_loop().create_task(_settle_logged(check_id, principal))
        _tasks[check_id] = task
        task.add_done_callback(
            lambda done: _tasks.pop(check_id, None) if _tasks.get(check_id) is done else None
        )
    return task


async def _settle_logged(check_id: str, principal: Principal | None) -> PluginHeldAgent | None:
    try:
        return await settle(check_id, principal)
    except Exception:
        # Left pending: the next start-up plays it again (`resume_pending`).
        log.exception("suite_check.failed", check_id=check_id)
        return None


async def verdicts(session: AsyncSession, principal: Principal | None) -> list[PluginHeldAgent]:
    """After `session` committed: waits for the checks it deferred, and says which revisions are held."""
    ids: list[str] = session.info.pop(_DEFERRED, [])
    held: list[PluginHeldAgent] = []
    for check_id in ids:
        verdict = await task_for(check_id, principal)
        if verdict is not None:
            held.append(verdict)
    return held


async def settle(check_id: str, principal: Principal | None = None) -> PluginHeldAgent | None:
    """Plays the suites of a pending check and applies the verdict; the held revision when they refuse it.

    A check another process is playing is waited for (its verdict is read), and taken over once its claim
    is older than `LEASE`. A check already decided gives its verdict without playing anything."""
    token = str(uuid.uuid4())
    loop = asyncio.get_running_loop()
    deadline = loop.time() + LEASE.total_seconds() + POLL_SECONDS
    while True:
        claimed, decided = await _claim(check_id, token)
        if claimed is not None:
            break
        if decided is not None or loop.time() > deadline:
            return decided[1] if decided is not None else None
        await asyncio.sleep(POLL_SECONDS)
    agent_id, version = claimed
    async with _gate(), session_scope(orgs=ALL_ORGS) as session:
        # Commits before each model call (`installed_suites`, `conversation_player`): nothing is held
        # while a suite is played.
        allow_release_during_calls(session)
        agent = await session.get(Agent, agent_id)
        verdict = await conversation_check(session, agent, version) if agent is not None else None
    return await _apply(check_id, token, verdict, principal)


async def _claim(
    check_id: str, token: str
) -> tuple[tuple[str, int] | None, tuple[str, PluginHeldAgent | None] | None]:
    """`((agent, version), None)` when this process now plays the check; `(None, (state, held))` when it is
    decided; `(None, None)` when another process holds a live claim."""
    now = utcnow()
    async with session_scope(orgs=ALL_ORGS) as session:
        taken = await session.execute(
            update(AgentSuiteCheck)
            .where(
                AgentSuiteCheck.id == check_id,
                AgentSuiteCheck.state == PENDING,
                or_(AgentSuiteCheck.claimed_at.is_(None), AgentSuiteCheck.claimed_at < now - LEASE),
            )
            .values(claim=token, claimed_at=now)
            .execution_options(synchronize_session=False)
        )
        row = (
            await session.execute(
                select(AgentSuiteCheck, Agent.slug)
                .join(Agent, Agent.id == AgentSuiteCheck.agent_id)
                .where(AgentSuiteCheck.id == check_id)
            )
        ).one_or_none()
    if row is None:
        return None, (SUPERSEDED, None)  # gone: its transaction rolled back, or its agent was deleted
    check, slug = row
    if taken.rowcount == 1:  # type: ignore[attr-defined]
        return (check.agent_id, check.version), None
    if check.state == PENDING:
        return None, None
    return None, (check.state, _held(check, slug))


def _held(check: AgentSuiteCheck, slug: str) -> PluginHeldAgent | None:
    if check.state != HELD:
        return None
    return PluginHeldAgent(agent=slug, version=check.version, reason=check.detail or CHECK)


async def _moot(session: AsyncSession, check: AgentSuiteCheck, agent: Agent | None) -> str | None:
    """Why the verdict no longer decides anything, if it does not."""
    if agent is None:
        return "the agent is gone"
    if agent.lifecycle == "retired" or agent.status == "revoked":
        return "the agent is retired or revoked"
    latest = (
        await session.execute(select(AgentVersion.version).where(AgentVersion.agent_id == agent.id).order_by(
            AgentVersion.version.desc()).limit(1))
    ).scalar_one_or_none()  # fmt: skip
    if latest != check.version:
        return f"v{latest} was published meanwhile"
    if agent.stable_version != check.previous_version:
        return f"production moved meanwhile (v{agent.stable_version}, not v{check.previous_version})"
    return None


async def _apply(
    check_id: str, token: str, verdict: AgentReleaseCheck | None, principal: Principal | None
) -> PluginHeldAgent | None:
    """The short transaction that applies the verdict, once, by the holder of the current claim."""
    from .agent_releases import move_on_publish, policy_of

    now = utcnow()
    async with session_scope(orgs=ALL_ORGS) as session:
        check = (
            await session.execute(
                select(AgentSuiteCheck).where(AgentSuiteCheck.id == check_id).with_for_update()
            )
        ).scalar_one_or_none()
        if check is None:
            return None
        agent = (
            await session.execute(select(Agent).where(Agent.id == check.agent_id).with_for_update())
        ).scalar_one_or_none()
        if check.state != PENDING or check.claim != token:
            # Another process took it over and decided it: its verdict stands.
            return _held(check, agent.slug) if agent is not None else None
        check.done_at = now
        moot = await _moot(session, check, agent)
        if moot is not None or agent is None:
            check.state, check.detail = SUPERSEDED, moot
            log.info("suite_check.superseded", check_id=check_id, reason=moot)
            return None
        if verdict is not None and not verdict.passed:
            check.state, check.detail = HELD, verdict.detail or verdict.name
            held = PluginHeldAgent(agent=agent.slug, version=check.version, reason=check.detail)
            await record(session, principal, "plugin.upgrade_held", org_id=check.org_id, target_type="plugin",
                         target_id=check.plugin, held=[held.model_dump()])  # fmt: skip
            log.info("suite_check.held", check_id=check_id, agent=agent.slug, version=check.version)
            return held
        target = "stable" if check.version == 1 else policy_of(agent).on_publish
        await move_on_publish(
            session, principal, agent, check.version, check.requested_by, target=target, now=now
        )
        check.state, check.detail = MOVED, verdict.detail if verdict is not None else None
        log.info(
            "suite_check.moved", check_id=check_id, agent=agent.slug, version=check.version, target=target
        )
        return None


async def resume_pending() -> int:
    """At start-up: plays every check a stopped process left pending, and waits for them; how many."""
    async with session_scope(orgs=ALL_ORGS) as session:
        ids = list(
            (
                await session.execute(
                    select(AgentSuiteCheck.id)
                    .where(AgentSuiteCheck.state == PENDING)
                    .order_by(AgentSuiteCheck.created_at)
                )
            ).scalars()
        )
    if ids:
        log.info("suite_check.resumed", checks=len(ids))
        await asyncio.gather(*(task_for(check_id) for check_id in ids), return_exceptions=True)
    return len(ids)


async def drain() -> None:
    """Waits for every check this process plays on the running loop (tests, shutdown)."""
    loop = asyncio.get_running_loop()
    while True:
        running = [task for task in list(_tasks.values()) if task.get_loop() is loop and not task.done()]
        if not running:
            return
        await asyncio.gather(*running, return_exceptions=True)


__all__ = [
    "HELD",
    "LEASE",
    "MOVED",
    "PENDING",
    "SUPERSEDED",
    "defer",
    "drain",
    "resume_pending",
    "settle",
    "task_for",
    "verdicts",
]
