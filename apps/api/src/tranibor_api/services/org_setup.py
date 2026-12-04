# SPDX-License-Identifier: Apache-2.0
"""What a new organisation gets after its creation is answered (OR-1204-18).

`POST /orgs` installed the deployment's default plugins (ADR 0093 §5) and the house assistant (ADR 0236)
in its own transaction. Each plugin is fetched, gated and installed with its agents, skills and
connectors: in production, twenty-five plugins held the request for almost three minutes, the form
showed nothing meanwhile, and the organisation existed for nobody until the end. The owner concluded
that creating one "does not work".

The organisation is now committed and answered first; its setup runs here, after the commit, in its
own transactions. Best effort, like every `after_commit` callback: a replica that stops before the end
leaves plugins missing, and the start-up reconcile (`plugin_defaults.reconcile_in_background`) installs
them, as it does for every organisation.
"""

from __future__ import annotations

import asyncio

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.session import ALL_ORGS, after_commit, session_scope

log = structlog.get_logger("tranibor.org_setup")

#: The setups this replica runs; a task nobody holds may be collected before its end.
_tasks: set[asyncio.Task[None]] = set()


async def set_up(org_id: str) -> None:
    """The default plugins, then the house assistant: each in its own transaction, never raising."""
    from . import ask_install, plugin_defaults

    try:
        async with session_scope(orgs=ALL_ORGS) as session:
            await plugin_defaults.reconcile_org(session, org_id)
    except Exception:
        log.exception("org.setup.plugins_failed", org_id=org_id)
    try:
        async with session_scope(orgs=ALL_ORGS) as session:
            await ask_install.reconcile_org(session, org_id)
    except Exception:
        log.exception("org.setup.assistant_failed", org_id=org_id)
    log.info("org.setup.done", org_id=org_id)


def schedule(session: AsyncSession, org_id: str) -> None:
    """Starts `set_up` once `session` commits, without waiting for it: the response leaves first."""

    async def start() -> None:
        task = asyncio.get_running_loop().create_task(set_up(org_id))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)

    after_commit(session, start)


async def drain() -> None:
    """Waits for every setup this replica started (tests, shutdown)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


__all__ = ["drain", "schedule", "set_up"]
