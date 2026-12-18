# SPDX-License-Identifier: Apache-2.0
"""The health of an organisation's connector right after it is saved (#626).

A project connector is tested when it is saved (`connector_health.check_connector`); an organisation's
stayed `unknown` until somebody pressed *Discover*. The save now schedules the connector's own discovery
(the same path as the button and the schedule: the egress scope, the route, the identity) once the
transaction has COMMITTED, in the background: the request never waits for a server that may be slow, and
a failure is recorded on the connector, never raised. Replaying it does no harm: a discovery is idempotent
and takes the same cross-replica lock as the schedule.
"""

from __future__ import annotations

import asyncio
from functools import partial

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db.models import OrgConnector
from ..db.session import after_commit
from ..logging import get_logger
from .connector_discovery import discover_one

log = get_logger("tranibor.org_connector_health")

#: The tasks in flight: held so that the loop does not drop one before it ends.
_TASKS: set[asyncio.Task[None]] = set()


def check_after_commit(session: AsyncSession, instance: OrgConnector) -> None:
    """Check `instance` in the background once this transaction has committed; never if it rolls back.

    A plugin's server connector is left alone: its status is its server's lifecycle (`unconfigured`,
    `deployed`, then `ok` or `error` from the server's own check), which `plugin_servers` owns."""
    if instance.plugin_server is not None:
        return
    after_commit(session, partial(_spawn, instance.id))


async def _spawn(connector_id: str) -> None:
    task = asyncio.get_running_loop().create_task(_check(connector_id))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


async def _check(connector_id: str) -> None:
    try:
        await discover_one(connector_id, get_settings(), check=True)
    except Exception as error:  # a check that fails is a log line: the save it follows is committed
        log.warning("org_connector.check_failed", connector=connector_id, error=type(error).__name__)


async def drain() -> None:
    """Wait for the checks in flight (tests, shutdown)."""
    while _TASKS:
        await asyncio.gather(*list(_TASKS), return_exceptions=True)
