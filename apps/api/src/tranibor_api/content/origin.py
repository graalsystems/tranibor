# SPDX-License-Identifier: Apache-2.0
"""What a content origin may be (`TRANIBOR_CONTENT_ORIGIN`, ADR 0301 point 3).

The value is written as is in two `Content-Security-Policy` headers (the shell's and the console's) and is
the second wall between a page and the session, so it is checked as narrowly as those uses need:

- an origin and nothing else: a scheme, a host, an optional port; no path (not even `/`), user or query;
- a host a policy can name: a DNS name (an IDN in its `xn--` form) or `127.0.0.1`, the one address the
  policy's grammar matches. An IPv6 literal or another address is refused;
- `https`, or `http` on this machine only (`localhost`, `127.0.0.1`);
- a HOST of its own. A cookie ignores the port: `https://app.example.com:8443` receives the cookies of
  `https://app.example.com`, so hosts are compared, never origins, in the spelling a browser gives them
  (`name_of`).

No import from the rest of the API: `config.py` calls this module.
"""

from __future__ import annotations

import re
import socket
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import unquote, urlsplit

import idna

SETTING = "TRANIBOR_CONTENT_ORIGIN"
#: The hosts of this machine, where plain http leaves nothing in clear on a network.
LOOPBACK = frozenset({"localhost", "127.0.0.1"})
MAX_HOST_CHARS = 253

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_ORIGIN = re.compile(rf"(https?)://((?:{_LABEL}\.)*{_LABEL})(?::([0-9]{{1,5}}))?")
_HOST = re.compile(rf"(?:{_LABEL}\.)*{_LABEL}")
#: A last label that makes a browser read the whole host as an IPv4 address (`127.1`, `0x7f000001`).
_NUMBER = re.compile(r"[0-9]+|0x[0-9a-f]*")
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


def name_of(host: str) -> str:
    """A host in the one spelling names are compared in, a browser's: lower case, no final dot, the `xn--`
    form of an internationalised name, an IPv4 address in four decimal numbers. A leading `*.` is kept.

    Raises `ValueError` for a name that has no `xn--` form (no browser's rule would be certain)."""
    wildcard, name = ("*.", host[2:]) if host.startswith("*.") else ("", host)
    name = unquote(name)
    if not name.isascii():
        try:
            name = idna.encode(name, uts46=True).decode("ascii")
        except idna.IDNAError as error:
            raise ValueError(f"`{host}` is not a host name ({error}); write its `xn--` form") from None
    name = name.lower().rstrip(".")
    if _NUMBER.fullmatch(name.rpartition(".")[2]):
        with suppress(OSError):
            name = socket.inet_ntoa(socket.inet_aton(name))
    return wildcard + name


def _host_of(address: str) -> str:
    """The host an entry of the settings names: a URL's, or the entry's own, with or without a port."""
    entry = address.strip()
    return name_of(urlsplit(entry if "://" in entry else f"//{entry}").hostname or "")


@lru_cache(maxsize=64)
def console_origin(address: str) -> str:
    """The origin of the console at `address`, as a browser writes it and as a policy can name it: what
    `frame-ancestors` says of who may frame a page. The path of `address` is left out.

    Raises `ValueError` for an address no policy can name, which would leave every answer of the content
    host without its policy: an IPv6 literal, an underscore, a final dot, no scheme.
    """
    try:
        parts = urlsplit(address.strip())
        port, host = parts.port, name_of(parts.hostname or "")
    except ValueError:
        parts, port, host = urlsplit(""), None, ""
    named = _HOST.fullmatch(host) and len(host) <= MAX_HOST_CHARS
    if parts.scheme not in _DEFAULT_PORT or not named or (parts.hostname or "").endswith("."):
        raise ValueError(
            f"a content origin is declared, and the console's address TRANIBOR_PUBLIC_URL (`{address}`) "
            "cannot be named in the policy that says who may frame a page: it takes `https://` or `http://`, "
            "then a DNS name (letters, digits and hyphens, no underscore, no final dot) or an IPv4 address, "
            "then an optional port"
        )
    return f"{parts.scheme}://{host}" + ("" if port in {None, _DEFAULT_PORT[parts.scheme]} else f":{port}")


def _covers(name: str, host: str) -> bool:
    """`name` is `host`, or a wildcard (`*.example.com`) above it."""
    return name == host or (name.startswith("*.") and host.endswith(name[1:]))


def check_a_host_of_its_own(origin: ContentOrigin, taken: Iterable[tuple[str, str]]) -> None:
    """Refuse a content origin whose host another setting names. `taken`: `(setting, URL or hostname)`."""
    for setting, address in taken:
        try:
            name = _host_of(address)
        except ValueError as error:
            raise ValueError(f"{setting} ({address.strip()}) cannot be compared with it: {error}") from None
        if _covers(name, origin.host):
            raise ValueError(
                f"{origin.value} shares its host with {setting} ({address.strip()}): a page written by a "
                "model is served from a host that holds no session, so the content host is a name of its "
                "own, whatever the port (ADR 0301 point 3)"
            )
