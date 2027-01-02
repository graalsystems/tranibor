# SPDX-License-Identifier: Apache-2.0
"""The run's credentials at the egress proxy (ADR 0070).

The per-run proxy (`tranibor-egress`) does not know which run is calling until the run says so: the
runner adds its run id and run token to the proxy URL, as proxy credentials, before it starts
anything that makes a network call. The proxy hands the token back to the API to learn the run's
network. The token is already readable by any process of the pod; this adds no exposure.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from urllib.parse import quote, urlsplit, urlunsplit

from tranibor_contracts import StageInput
from tranibor_core.egress import AllowedRule, EgressPolicy, NetworkBounds, host_port_of, is_ip, normalize_host
from tranibor_core.network import allowed, validate_pattern

PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")
#: `TRANIBOR_EGRESS_AUTH=run` is what the orchestrator sets on the pod when the deployment's proxy
#: wants credentials.
AUTH_VARIABLE = "TRANIBOR_EGRESS_AUTH"


def authenticate_proxy_env(env: Mapping[str, str], run_id: str, token: str) -> dict[str, str]:
    """The proxy variables to set so that the proxy knows this run — and nothing else.

    Empty (nothing to change) unless `TRANIBOR_EGRESS_AUTH=run`, a token exists, and the variable
    holds a proxy URL without user-info (an operator's own credentials are never overwritten).
    `NO_PROXY` is not touched.
    """
    if env.get(AUTH_VARIABLE) != "run" or not token or not run_id:
        return {}
    changes: dict[str, str] = {}
    for name in PROXY_VARIABLES:
        value = env.get(name, "")
        if not value:
            continue
        parts = urlsplit(value)
        if not parts.hostname or parts.username is not None or parts.password is not None:
            continue
        host = parts.hostname if ":" not in parts.hostname else f"[{parts.hostname}]"
        netloc = f"{quote(run_id, safe='')}:{quote(token, safe='')}@{host}"
        if parts.port is not None:
            netloc += f":{parts.port}"
        changes[name] = urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    return changes


def _spelling(pattern: str) -> str | None:
    """A pattern in the spelling hosts are compared in (lower case, IDNA), or `None`: it names no host."""
    try:
        return validate_pattern(pattern)
    except ValueError:
        pass
    try:
        return validate_pattern(normalize_host(pattern, allow_wildcard=True))
    except ValueError:
        return None


def host_patterns(raw: Iterable[str]) -> list[str]:
    """A step's allowed host patterns in the spelling they are compared in. One that names no host is kept as
    written: it matches nothing, and a list that holds only such entries must not read as no list."""
    return [_spelling(pattern) or pattern.strip().lower() for pattern in raw if pattern.strip()]


def denied_patterns(raw: Iterable[str]) -> list[str]:
    """A step's denied host patterns. An IP address is kept (compared as written); any other entry that names
    no host (`https://example.com`) denies every host, since nobody can tell which one it meant to close."""
    out: list[str] = []
    for pattern in raw:
        if not (text := pattern.strip().lower()):
            continue
        out.append(_spelling(text) or (text.strip("[]") if is_ip(text) else "*"))
    return out


@dataclass(frozen=True, slots=True)
class ListedHost(AllowedRule):
    """A pattern of the step's `allow_domains`: read as every policy's is (`tranibor_core.network`, where
    `example.com` covers its subdomains), not as a rule of the organisation's list, which is exact."""

    def covers(self, host: str, port: int, family: str) -> bool:
        return family in self.used_by and port in self.ports and allowed(host, [self.host])[0]


def step_policy(stage_input: StageInput) -> EgressPolicy:
    """What the runner's own calls of a prompt or hosted step may reach: the MCP servers the step was granted
    and its `allow_domains`, never a host of `deny_domains`. The model gateway is the platform's own
    address, not a call the agent chooses, and does not go through the guarded transport."""
    granted = [hp for ref in stage_input.tools.mcp.values() if (hp := host_port_of(ref.url))]
    rules: list[AllowedRule] = [AllowedRule(host, (port,)) for host, port in granted]
    rules += [ListedHost(host) for host in host_patterns(stage_input.permissions.allow_domains)]
    return EgressPolicy(
        rules=tuple(rules),
        mode="enforce",
        bounds=NetworkBounds(deny=tuple(denied_patterns(stage_input.permissions.deny_domains))),
    )
