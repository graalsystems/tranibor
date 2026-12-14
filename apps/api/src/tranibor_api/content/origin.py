# SPDX-License-Identifier: Apache-2.0
"""What a content origin may be (`TRANIBOR_CONTENT_ORIGIN`, ADR 0296 point 3).

The value is written as is in two `Content-Security-Policy` headers (the shell's and the console's) and is
the second wall between a page and the session, so it is checked as narrowly as those uses need:

- an origin and nothing else: a scheme, a host, an optional port; no path (not even `/`), user or query;
- a host a policy can name: a DNS name (an IDN in its `xn--` form) or `127.0.0.1`, the one address the
  policy's grammar matches. An IPv6 literal or another address is refused;
- `https`, or `http` on this machine only (`localhost`, `127.0.0.1`);
- a HOST of its own. A cookie ignores the port: `https://app.example.com:8443` receives the cookies of
  `https://app.example.com`, so hosts are compared, never origins.

No import from the rest of the API: `config.py` calls this module.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlsplit

SETTING = "TRANIBOR_CONTENT_ORIGIN"
#: The hosts of this machine, where plain http leaves nothing in clear on a network.
LOOPBACK = frozenset({"localhost", "127.0.0.1"})
MAX_HOST_CHARS = 253

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_ORIGIN = re.compile(rf"(https?)://((?:{_LABEL}\.)*{_LABEL})(?::([0-9]{{1,5}}))?")
_DEFAULT_PORT = {"https": 443, "http": 80}


@dataclass(frozen=True, slots=True)
class ContentOrigin:
    """A declared content origin: `value` is what a policy and an address are written with."""

    value: str
    host: str


@lru_cache(maxsize=64)
def parse(declared: str) -> ContentOrigin | None:
    """The origin `declared` says, in lower case and without a default port; `None` when it is empty.

    Raises `ValueError`, saying what is wrong, for anything else than an origin a page may be served from.
    """
    if not declared:
        return None
    found = _ORIGIN.fullmatch(declared.lower())
    if found is None or len(found.group(2)) > MAX_HOST_CHARS:
        raise ValueError(
            f"`{declared}` is not an origin a page can be served from: a scheme, a DNS name (an IDN as "
            "`xn--…`) or 127.0.0.1, an optional port, and nothing after it (`https://content.example.com`)"
        )
    scheme, host, digits = found.groups()
    # A last label made of digits is an IPv4 address to a browser, whatever the rest (`10.1`).
    if host.rpartition(".")[2].isdigit() and host not in LOOPBACK:
        raise ValueError(f"`{declared}`: {host} is an address, and a policy names a DNS name or 127.0.0.1")
    if scheme == "http" and host not in LOOPBACK:
        raise ValueError(f"`{declared}`: plain http is for localhost and 127.0.0.1 only, use https")
    port = int(digits) if digits else _DEFAULT_PORT[scheme]
    if not 1 <= port <= 65535:
        raise ValueError(f"`{declared}`: {digits} is not a port")
    suffix = "" if port == _DEFAULT_PORT[scheme] else f":{port}"
    return ContentOrigin(value=f"{scheme}://{host}{suffix}", host=host)


def _host_of(address: str) -> str:
    """The host an entry of the settings names: a URL's, or the entry itself for a bare hostname."""
    entry = address.strip().lower()
    return ((urlsplit(entry).hostname or "") if "://" in entry else entry).rstrip(".")


def _covers(name: str, host: str) -> bool:
    """`name` is `host`, or a wildcard (`*.example.com`) above it."""
    return name == host or (name.startswith("*.") and host.endswith(name[1:]))


def check_a_host_of_its_own(origin: ContentOrigin, taken: Iterable[tuple[str, str]]) -> None:
    """Refuse a content origin whose host another setting names. `taken`: `(setting, URL or hostname)`."""
    for setting, address in taken:
        if _covers(_host_of(address), origin.host):
            raise ValueError(
                f"{origin.value} shares its host with {setting} ({address.strip()}): a page written by a "
                "model is served from a host that holds no session, so the content host is a name of its "
                "own, whatever the port (ADR 0296 point 3)"
            )
