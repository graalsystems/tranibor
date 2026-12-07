# SPDX-License-Identifier: Apache-2.0
"""`tranibor-relay agent pair | run | status | forget`: the installation's relay agent, as the bundle's
`relay-agent` service and `tranibor local relay` drive it (ADR 0244 §6, ADR 0243).

The configuration is the environment, `TRANIBOR_RELAY_AGENT_*`:

- `URL` (required to `pair`): the relay's own host, its `https://` origin. There is no default here: the
  hosted instance's address is not decided (S89-43 gaps), and a self-hosted relay is its peer;
- `TARGET` (`edge:8443`): the one place a phone's bytes are spliced to, `host:port`, the edge's relay
  listener. A relay's order cannot name another;
- `STATE_DIR` (`/var/lib/tranibor-relay-agent`): `agent_state.AgentState`'s directory;
- `CA_FILE`: extra certificate authority for the relay's own host (a relay of a test or of a company's
  own authority); the system's roots otherwise.

What the commands write on stdout is machine-readable, one JSON object per line, for the command that
runs them (`tranibor local relay enable` reads them from `docker compose run`):

- `pair`: `{"event": "code", "user_code", "verification_uri", "expires_at"}` once, then
  `{"event": "paired", "id", "hostname", "relay"}` when the owner has entered the code; or, with exit 1,
  `{"event": "refused", "reason"}`. The key and the enrollment are in the state directory.
- `status`: `{"enrolled": bool, "id", "hostname", "relay", "connected": bool}`; exit 0 when connected
  (the bundle's healthcheck), 1 otherwise.

Stderr carries the agent's own sentences, never a phone's address or a byte of a stream.
"""

from __future__ import annotations

import asyncio
import json
import os
import ssl
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from tranibor_contracts.relay import PAIRING_INTERVAL_S, RelayPairingStatus

from .agent import BACKOFF_S, AgentStoppedError, RelayAgent, RelayRefusedError
from .agent_state import HEARTBEAT_EVERY_S, AgentState, AgentStateError, Enrollment

PREFIX: Final = "TRANIBOR_RELAY_AGENT_"
DEFAULT_TARGET: Final = "edge:8443"
DEFAULT_STATE_DIR: Final = "/var/lib/tranibor-relay-agent"
#: The agent could not do what it was asked, and says why.
FAILED: Final = 1
#: The configuration is refused.
REFUSED: Final = 2
_MAX_PAIRING_FAILURES: Final = 5


def _say(text: str) -> None:
    print(f"tranibor-relay agent: {text}", file=sys.stderr, flush=True)


def _emit(document: dict[str, Any]) -> None:
    print(json.dumps(document), flush=True)


class AgentConfigError(Exception):
    """The configuration is refused."""


def target(environ: Mapping[str, str]) -> tuple[str, int]:
    raw = environ.get(PREFIX + "TARGET", "").strip() or DEFAULT_TARGET
    host, separator, port = raw.rpartition(":")
    if not separator or not host or not port.isascii() or not port.isdigit() or not 0 < int(port) < 65_536:
        raise AgentConfigError(f"{PREFIX}TARGET={raw!r}: host:port")
    return host, int(port)


def state(environ: Mapping[str, str]) -> AgentState:
    return AgentState(Path(environ.get(PREFIX + "STATE_DIR", "").strip() or DEFAULT_STATE_DIR))


def tls(environ: Mapping[str, str]) -> ssl.SSLContext:
    context = ssl.create_default_context()
    extra = environ.get(PREFIX + "CA_FILE", "").strip()
    if extra:
        try:
            context.load_verify_locations(cafile=extra)
        except (OSError, ssl.SSLError) as unreadable:
            raise AgentConfigError(f"{PREFIX}CA_FILE={extra!r} does not load: {unreadable}") from unreadable
    return context


def relay_url(environ: Mapping[str, str], enrolled: Enrollment | None) -> str:
    url = environ.get(PREFIX + "URL", "").strip() or (enrolled.relay if enrolled else "")
    if not url:
        raise AgentConfigError(
            f"{PREFIX}URL is required: the relay's own host, https://<host>. A relay is named, never assumed"
        )
    return url


def _agent(environ: Mapping[str, str], saved: AgentState, url: str, **options: Any) -> RelayAgent:
    try:
        return RelayAgent(
            relay=url, target=target(environ), key=saved.key(), ssl_context=tls(environ), **options
        )
    except ValueError as refused:
        raise AgentConfigError(f"{PREFIX}URL={url!r}: {refused}") from refused


async def pair(
    environ: Mapping[str, str], *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
) -> int:
    """Asks the relay for a device code, shows it, waits for the owner to enter it, keeps the id."""
    saved = state(environ)
    url = relay_url(environ, None)
    if saved.enrollment() is not None:
        _emit({"event": "refused", "reason": "already paired: `forget` first"})
        return FAILED
    agent = _agent(environ, saved, url)
    try:
        pending = await agent.pair()
        _emit(
            {
                "event": "code",
                "user_code": pending.user_code,
                "verification_uri": pending.verification_uri,
                "expires_at": pending.expires_at.isoformat() if pending.expires_at else None,
            }
        )
        failures = 0
        interval = float(pending.interval_s or PAIRING_INTERVAL_S)
        assert pending.device_code is not None
        while True:
            await sleep(interval)
            try:
                answer = await agent.poll(pending.device_code)
            except RelayRefusedError as refused:
                if refused.problem.code != "rate_limited":
                    raise
                interval += PAIRING_INTERVAL_S
                continue
            except OSError:
                failures += 1
                if failures >= _MAX_PAIRING_FAILURES:
                    raise
                continue
            failures = 0
            if answer.status is RelayPairingStatus.APPROVED:
                assert answer.id is not None and answer.hostname is not None
                saved.enroll(Enrollment(relay=agent.relay, id=answer.id, hostname=answer.hostname))
                _emit({"event": "paired", "id": answer.id, "hostname": answer.hostname, "relay": agent.relay})
                return 0
            if answer.status is not RelayPairingStatus.PENDING:
                _emit({"event": "refused", "reason": f"the pairing is {answer.status.value}"})
                return FAILED
    except RelayRefusedError as refused:
        _emit({"event": "refused", "reason": f"the relay answered {refused.problem.code}"})
        return FAILED
    except OSError as unreachable:
        _emit({"event": "refused", "reason": f"the relay is not reachable: {type(unreachable).__name__}"})
        return FAILED


async def run(environ: Mapping[str, str], *, backoff: tuple[float, ...] = BACKOFF_S) -> int:
    """Holds the control session for as long as the relay answers."""
    saved = state(environ)
    enrolled = saved.enrollment()
    if enrolled is None:
        _say("not paired: run `tranibor local relay enable`")
        return FAILED
    agent = _agent(environ, saved, relay_url(environ, enrolled), on_connected=saved.beat)
    _say(f"connecting {enrolled.hostname} to {agent.relay}, splicing to {agent.target[0]}:{agent.target[1]}")
    try:
        await agent.serve_forever(enrolled.id, backoff=backoff, beat_every_s=HEARTBEAT_EVERY_S, said=_say)
    except AgentStoppedError as stopped:
        _say(f"stopped by the relay: {stopped}")
        return FAILED
    finally:
        saved.stopped()
    return 0


def status(environ: Mapping[str, str]) -> int:
    saved = state(environ)
    enrolled = saved.enrollment()
    connected = enrolled is not None and saved.connected(now=time.time())
    _emit(
        {
            "enrolled": enrolled is not None,
            "id": enrolled.id if enrolled else None,
            "hostname": enrolled.hostname if enrolled else None,
            "relay": enrolled.relay if enrolled else None,
            "connected": connected,
        }
    )
    return 0 if connected else FAILED


def forget(environ: Mapping[str, str]) -> int:
    state(environ).forget()
    _emit({"event": "forgotten"})
    return 0


def command(arguments: Sequence[str], environ: Mapping[str, str] | None = None) -> int:
    """Runs `pair`, `run`, `status` or `forget`; its exit code."""
    environ = os.environ if environ is None else environ
    name = arguments[0] if arguments else ""
    try:
        if name == "pair":
            return asyncio.run(pair(environ))
        if name == "run":
            return asyncio.run(run(environ))
        if name == "status":
            return status(environ)
        if name == "forget":
            return forget(environ)
    except (AgentConfigError, AgentStateError) as refused:
        _say(f"refused: {refused}")
        return REFUSED
    except KeyboardInterrupt:
        return 0
    _say("usage: tranibor-relay agent pair | run | status | forget")
    return REFUSED
