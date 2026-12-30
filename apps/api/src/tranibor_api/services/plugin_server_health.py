# SPDX-License-Identifier: Apache-2.0
"""Why a plugin's server did not answer, when the reason is a step left to do (S100-21, #3977).

The platform runs a plugin's server itself, so it knows more than its HTTP client does. Asked for its tools
just after an install, a server without its settings runs no replica, and one just deployed is still
starting: both read "All connection attempts failed" and the connector was marked in error.
`what_it_waits_for` gives those two their own state and words. Any other failure is one, and keeps the
words it came with."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.errors import UpstreamError
from tranibor_adapters.mcp import McpError

from ..config import get_settings
from ..db.models import OrgConnector
from ..logging import get_logger
from . import plugin_servers

log = get_logger(__name__)

STARTING = "the server is starting: it is not ready to answer yet"
#: What a proxy in front of a Service without a ready pod answers in the server's place.
_NOBODY_BEHIND = frozenset({502, 503, 504})


def _not_reached(failure: Exception) -> bool:
    return isinstance(failure, httpx.TransportError) or (
        isinstance(failure, McpError) and failure.code in _NOBODY_BEHIND
    )


async def what_it_waits_for(
    session: AsyncSession, instance: OrgConnector, failure: Exception
) -> tuple[str, str] | None:
    """The status and the words of a server that could not be reached because its configuration is
    incomplete (`unconfigured`) or because it is still starting (`deployed`); `None` for any other failure,
    for a server that answered, and for a connector that is no plugin's server."""
    server = instance.plugin_server
    if (
        server is None
        or server.get("in_process")
        or not _not_reached(failure)
        or plugin_servers.bound_fake(instance) is not None
    ):
        return None
    problems = await plugin_servers.what_it_lacks(session, instance)
    if problems:
        return plugin_servers.UNCONFIGURED, plugin_servers.incomplete(problems)
    runtime = plugin_servers.runtime(get_settings())
    if runtime is None:
        return None
    try:
        starting = await runtime.is_starting(str(server["object"]))
    except (UpstreamError, httpx.HTTPError) as unknown:  # the cluster does not say: the failure stands
        log.info("plugin_server.rollout_unknown", connector=instance.name, error=type(unknown).__name__)
        return None
    return (plugin_servers.DEPLOYED, STARTING) if starting else None
