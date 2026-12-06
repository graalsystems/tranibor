# SPDX-License-Identifier: Apache-2.0
"""Leave out the MCP servers that do not answer, before an agent that waits on them starts (#2757).

goose 1.9.0 connects to every extension of its configuration before it answers ACP `initialize`. One
server that is down (connection refused) or hangs (accepts and never answers) makes it wait without
end: the runner's `initialize` times out after 60 s and the run fails, naming nothing. Measured with the
real binary: goose's per-extension `timeout` does NOT bound that connection (it is a tool-call timeout),
so the servers are probed here and the dead one is left out of the configuration, with a journal event.
"""

from __future__ import annotations

import asyncio

import httpx
from tranibor_contracts import StageInput

#: How long a server has to answer at all. Any HTTP answer counts, except a refusal of the credential.
PROBE_TIMEOUT_S = 5.0

#: What the verdict of a server that answered 401 or 403 starts with. goose's MCP client (rmcp) takes a 401
#: for "authorization required" and starts an interactive OAuth flow ("Open the following URL to
#: authorize memory: ...") that waits for a browser: `initialize` never answers (#2821, goose 1.9.0, measured
#: with the real binary). Such a server is as unusable to goose as a dead one, and the run says why.
UNAUTHORIZED = "unauthorized"

_INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 0,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "tranibor-runner-probe", "version": "0"},
    },
}


async def _answers(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], timeout: float
) -> str | None:
    """`None` when the server answers (a 405 is an answer), else why it does not (a 401 or 403 is not)."""
    try:
        async with asyncio.timeout(timeout):
            answer = await client.post(
                url,
                json=_INITIALIZE,
                headers={"Accept": "application/json, text/event-stream", **headers},
            )
    except TimeoutError:
        return f"no answer within {timeout:g} s"
    except httpx.HTTPError as exc:
        return f"{type(exc).__name__}: {exc}"[:200]
    if answer.status_code in (401, 403):
        return f"{UNAUTHORIZED}: HTTP {answer.status_code} with the headers the step declares"
    return None


async def without_unanswering_servers(
    stage_input: StageInput, *, timeout: float = PROBE_TIMEOUT_S
) -> tuple[StageInput, dict[str, str]]:
    """The step without the HTTP MCP servers that do not answer or refuse the step's credential (a verdict
    starting with `UNAUTHORIZED`), and why each was left out.

    A stdio server is the agent's own child and is not probed."""
    http = {name: ref for name, ref in stage_input.tools.mcp.items() if ref.url}
    if not http:
        return stage_input, {}
    async with httpx.AsyncClient(timeout=timeout) as client:
        verdicts = await asyncio.gather(
            *(_answers(client, str(ref.url), dict(ref.env), timeout) for ref in http.values())
        )
    dead = {name: why for name, why in zip(http, verdicts, strict=True) if why is not None}
    if not dead:
        return stage_input, {}
    kept = {name: ref for name, ref in stage_input.tools.mcp.items() if name not in dead}
    return stage_input.model_copy(update={"tools": stage_input.tools.model_copy(update={"mcp": kept})}), dead
