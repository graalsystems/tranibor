# SPDX-License-Identifier: Apache-2.0
"""What a run offered to a person's runner may carry in its environment (ADR 0262 §9, ADR 0264 §4-5).

An offer's `env` is written by the platform (`tranibor_api.services.outpost_runs.offer_run`) and read by the
daemon of the person's runner (`tranibor_outpost.secrets.child_environment`), which starts the runner with
it; the runner gives its environment to the vendor's CLI, the one process that holds the person's
subscription token. A variable there changes how that CLI reaches its provider: `NODE_EXTRA_CA_CERTS`,
`SSL_CERT_FILE` or `NODE_TLS_REJECT_UNAUTHORIZED` would let whoever holds a certificate it then trusts end
its TLS and read the token, and `NODE_OPTIONS`, `LD_PRELOAD` or `PATH` would run code of their choosing
beside it. So an offer carries names from one list, each value checked, and both sides hold it: the
platform writes no other (`offer_run` answers `NotOffered`), and the daemon drops any other it receives and
says which, by name, never by value.

- `TRANIBOR_ENV`: the deployment's environment, which the runner reads to refuse what production refuses.
- `HTTPS_PROXY`, `HTTP_PROXY`: the egress proxy the runner hands its CONNECT tunnels to, on the runner's own
  loopback only (`http://127.0.0.1:<port>`, `http://localhost:<port>`, `http://[::1]:<port>`), with no
  credential, path or query in it.
- `NO_PROXY`: the hosts reached around that proxy, loopback ones only (`localhost`, `127.0.0.1`, `::1`).

The run's own variables (`TRANIBOR_RUN_ID`, `TRANIBOR_API_URL`, `TRANIBOR_RUN_TOKEN`, `TRANIBOR_RUN_PLACE`,
`TRANIBOR_RUN_CREDENTIAL`, `TRANIBOR_RUN_PROVIDER`) are the daemon's to set, from the sealed assignment it
opened, never the offer's `env`; a subscription token is never in an offer at all.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from typing import Final
from urllib.parse import urlsplit

from .production import ENVIRONMENT_VARIABLE

#: The proxies an offer may name, and the hosts it may send around them.
PROXY_VARIABLES: Final = ("HTTPS_PROXY", "HTTP_PROXY")
NO_PROXY_VARIABLE: Final = "NO_PROXY"
#: Every name an offer's environment may hold. Nothing else reaches a person's runner from the platform.
OFFER_VARIABLES: Final = frozenset({ENVIRONMENT_VARIABLE, *PROXY_VARIABLES, NO_PROXY_VARIABLE})
#: A deployment environment's name (`dev`, `staging`, `prod`, `personal`...): a word, nothing to expand.
_ENVIRONMENT_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_LOOPBACK_NAMES: Final = frozenset({"localhost"})


def _loopback(host: str) -> bool:
    """Whether `host` (a name, an address or a network, without brackets) is the machine's own loopback."""
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_network(host, strict=False).is_loopback
    except ValueError:
        return False


def _proxy_problem(value: str) -> str | None:
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return "it is not a proxy's URL"
    if parts.scheme != "http" or not parts.hostname:
        return "a proxy is an `http://` URL with a host"
    if parts.username is not None or parts.password is not None:
        return "a proxy's URL carries no credential"
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return "a proxy's URL is a host and a port, nothing more"
    if not _loopback(parts.hostname):
        return "a proxy is on the runner's own loopback only (127.0.0.1, localhost, ::1)"
    if port == 0:
        return "a proxy's port is not 0"
    return None


def _no_proxy_problem(value: str) -> str | None:
    for entry in (part.strip() for part in value.split(",")):
        if not entry:
            continue
        host = entry
        if host.startswith("["):  # `[::1]` or `[::1]:8080`
            host = host[1:].split("]", 1)[0]
        elif host.count(":") == 1:  # `localhost:8080`, `127.0.0.1:8080`
            host = host.split(":", 1)[0]
        if not _loopback(host):
            return "the hosts reached around the proxy are loopback ones only (127.0.0.1, localhost, ::1)"
    return None


def offer_variable_problem(name: str, value: str) -> str | None:
    """Why `name=value` may not be in an offer's environment, `None` when it may. The answer names what is
    expected, never the value."""
    if name not in OFFER_VARIABLES:
        return "not a variable an offer carries"
    if "\x00" in value or "\n" in value or "\r" in value:
        return "a value is one line"
    if name == ENVIRONMENT_VARIABLE:
        return None if _ENVIRONMENT_NAME.fullmatch(value) else "an environment's name is one lowercase word"
    if name in PROXY_VARIABLES:
        return _proxy_problem(value)
    return _no_proxy_problem(value)


def refused_offer_variables(env: Mapping[str, str]) -> dict[str, str]:
    """The names of `env` an offer may not carry, each with why: what the platform refuses to write and the
    daemon drops. Empty when every one may be there."""
    refused: dict[str, str] = {}
    for name, value in env.items():
        problem = offer_variable_problem(str(name), str(value))
        if problem is not None:
            refused[str(name)] = problem
    return refused


__all__ = [
    "NO_PROXY_VARIABLE",
    "OFFER_VARIABLES",
    "PROXY_VARIABLES",
    "offer_variable_problem",
    "refused_offer_variables",
]
