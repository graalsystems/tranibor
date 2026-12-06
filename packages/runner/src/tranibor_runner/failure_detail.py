# SPDX-License-Identifier: Apache-2.0
"""What a journal says about an exception that was caught and not re-raised (#2821).

`str(exc)` is empty for several httpx exceptions (a timeout, a protocol error), so a journaled
`"error": ""` told nobody why the memory server could not be reached. This names the type, never
leaves the description empty, adds the type of the cause chain and the `host:port` that was tried.
Never a header, a token or a path: the URL is reduced to its authority.
"""

from __future__ import annotations

from tranibor_core.egress import host_port_of

#: The bound of the description, in characters.
DETAIL_LIMIT = 500


def describe_failure(exc: BaseException, url: str | None = None, *, limit: int = DETAIL_LIMIT) -> str:
    text = str(exc).strip() or repr(exc)
    parts = [f"{type(exc).__name__}: {text}"]
    cause = exc.__cause__ or exc.__context__
    seen = {id(exc)}
    chain: list[str] = []
    while cause is not None and id(cause) not in seen and len(chain) < 3:
        seen.add(id(cause))
        chain.append(type(cause).__name__)
        cause = cause.__cause__ or cause.__context__
    if chain:
        parts.append("cause: " + " <- ".join(chain))
    if url:
        hp = host_port_of(url)
        if hp is not None:
            parts.append(f"url: {hp[0]}:{hp[1]}")
    return " | ".join(parts)[:limit]
