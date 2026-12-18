# SPDX-License-Identifier: Apache-2.0
"""The tool bridge of a job step offered scripts: a recipe's script in the `make` job (ADR 0334 §2).

The make job's script runs with `python -I`, an environment that names no token and no address, in a pod
with an empty network (ADR 0309 §5). A recipe that names tools keeps all of that: the runner serves the same
`Bridge` an agent's script reaches (ADR 0122), on a **Unix socket** under the run directory instead of a
port, and gives the job's command its path in one variable (`TRANIBOR_TOOLS_SOCKET`). The runner holds the
run token and relays each call to the API, which governs it (`callRunTool`); the socket carries no
credential.
What the runner lays down, before the command starts:

- the socket, `.tranibor/bridge/tools.sock` (its directory 0700); a workspace whose path is too long for a
  socket's name gets one in a directory of its own under the temporary directory, said in the journal;
- the generated client (`tool_scripts.write_client`, from the very list the bridge hands back) in
  `.tranibor/tools/`: the client package and `INDEX.md`, which `tranibor-make` copies beside the script;
- a bridge told the listed names (`only`): a call to any other is refused before it leaves the runner.

A run without `tools.scripts` gets none of it: its job runs as before.
"""

from __future__ import annotations

import contextlib
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tranibor_core.make import TOOLS_CLIENT_DIR, TOOLS_SOCKET_VARIABLE

from . import run_dir, tool_scripts
from .local_tools import serve_bridge_on_socket
from .local_tools import stop as stop_server

if TYPE_CHECKING:
    from tranibor_contracts import StageInput

    from .client import InternalClient

#: The socket, under the run directory.
SOCKET = Path("bridge") / "tools.sock"
#: The longest path a Unix socket's name may have, less a margin (`sun_path` is 108 bytes on Linux).
MAX_SOCKET_PATH = 100
#: The journal's line.
EVENT = "tools.bridge"


@dataclass(frozen=True)
class JobTools:
    """The bridge a job's command reaches: what `local_tools.stop` stops, and what its environment gains."""

    handle: Any
    env: dict[str, str]
    socket: Path


def socket_path(workspace: Path) -> Path:
    """Where the bridge listens: under the run directory, unless that path is too long for a socket."""
    preferred = workspace / run_dir.path(str(SOCKET))
    if len(str(preferred).encode()) <= MAX_SOCKET_PATH:
        return preferred
    return Path(tempfile.mkdtemp(prefix="tranibor-bridge-")) / SOCKET.name


async def serve(
    client: InternalClient,
    journal: Any,
    stage_input: StageInput,
    workspace: Path,
    *,
    secrets: tuple[str, ...] = (),
) -> JobTools | None:
    """The bridge of a job step offered scripts, served on its socket with its client written; `None` for any
    other job, or when it could not be served (the journal says why, and the job runs without it)."""
    scripts = stage_input.tools.scripts
    if scripts is None:
        return None
    from tranibor_tools_mcp.bridge import Bridge  # the server's own imports, only when it serves

    try:
        relayed = await client.relay_tools()
        tools, error = tool_scripts.tool_list(relayed.status_code, relayed.content)
    except Exception as exc:  # no list, no tool: the bridge refuses every name
        tools, error = [], f"the run's tool list could not be read: {str(exc)[:300]}"
    names = frozenset(str(entry["name"]) for entry in tools)
    path = socket_path(workspace)
    try:
        directory = workspace / run_dir.path(TOOLS_CLIENT_DIR)
        tool_scripts.write_client(directory, tools, bridge=f"unix:{path}", run_id=stage_input.run_id)
        bridge = Bridge(client, scripts, journal, secrets=secrets, only=names)
        handle = await serve_bridge_on_socket(path, bridge)
    except OSError as exc:
        await journal.record(EVENT, {"served": False, "error": str(exc)[:300]})
        return None
    if handle is None:
        await journal.record(EVENT, {"served": False, "error": "the bridge did not answer on its socket"})
        return None
    await journal.record(
        EVENT,
        {
            "served": True,
            "transport": "unix",
            "tools": sorted(names),
            "in_run_directory": path.is_relative_to(workspace),
            **({"error": error} if error else {}),
        },
    )
    return JobTools(handle, {TOOLS_SOCKET_VARIABLE: str(path)}, path)


async def stop(served: JobTools) -> None:
    """Stops the bridge once the job's command ended, and takes its socket away."""
    await stop_server(served.handle)
    with contextlib.suppress(OSError):
        served.socket.unlink()


__all__ = ["EVENT", "MAX_SOCKET_PATH", "SOCKET", "JobTools", "serve", "socket_path", "stop"]
