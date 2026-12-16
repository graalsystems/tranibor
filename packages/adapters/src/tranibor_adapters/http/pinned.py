# SPDX-License-Identifier: Apache-2.0
"""A transport that judges the address a name resolves to, not the name, and connects to that address.

An address an organisation types (its MCP gateway's endpoint, its token endpoint) is checked by name when
it is saved: no IP literal, no private suffix, https. A public name whose DNS record points inside the
cluster passes that check, and so does a record changed after it (DNS rebinding, finding #1150).
`PinnedPublicTransport` resolves the host of EACH request, refuses it when one of its addresses is
private, loopback, link-local, carrier-grade, reserved or multicast, and sends the request to the
address it checked: the URL carries the address, the `Host` header and the TLS server name carry the
name (the certificate is still verified against the name), so a second lookup cannot answer otherwise.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable

import httpx

from ..errors import AdapterError

Resolver = Callable[[str], Awaitable[list[str]]]

#: Carrier-grade NAT, which Python does not count as private, and which some clusters draw pods from.
_SHARED = ipaddress.ip_network("100.64.0.0/10")


async def system_resolver(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def is_inside(address: str) -> bool:
    """Whether `address` is one no organisation-typed endpoint may reach (an IPv4-mapped IPv6 address is
    judged as the IPv4 one it carries)."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv4Address) and ip in _SHARED)
    )


class PrivateAddressRefusedError(AdapterError, httpx.ConnectError):
    """A host that resolves inside. An `httpx.ConnectError`, so callers report it like an unreachable
    host, with a message that names the cause."""

    def __init__(self, host: str, reason: str) -> None:
        AdapterError.__init__(self, f"`{host}` is refused: {reason}")
        self.host = host
        # `httpx.RequestError.__init__` is skipped on purpose: `request` stays unset.
        self._request = None


class PinnedPublicTransport(httpx.AsyncBaseTransport):
    def __init__(
        self, inner: httpx.AsyncBaseTransport | None = None, *, resolver: Resolver | None = None
    ) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()
        self._resolve = resolver or system_resolver

    async def _address(self, host: str) -> str:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            try:
                addresses = await self._resolve(host)
            except OSError as lost:
                raise PrivateAddressRefusedError(host, f"it does not resolve ({lost})") from None
        else:
            addresses = [host]
        if not addresses:
            raise PrivateAddressRefusedError(host, "it does not resolve")
        inside = [a for a in addresses if is_inside(a)]
        if inside:
            raise PrivateAddressRefusedError(
                host, f"it resolves to {inside[0]}, an address inside: an operator lists such a host"
            )
        return addresses[0]

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        address = await self._address(host)
        if address != host:
            if "host" not in request.headers:
                request.headers["Host"] = request.url.netloc.decode("ascii")
            if request.url.scheme == "https":
                request.extensions = {**request.extensions, "sni_hostname": host}
            request.url = request.url.copy_with(host=address)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


__all__ = ["PinnedPublicTransport", "PrivateAddressRefusedError", "is_inside", "system_resolver"]
