# SPDX-License-Identifier: Apache-2.0
"""#1150: an organisation-typed address is judged by the address its name resolves to, at each request,
and the request goes to the address that was judged (DNS rebinding)."""

from __future__ import annotations

import httpx
import pytest
from tranibor_adapters.http.pinned import PinnedPublicTransport, PrivateAddressRefusedError, is_inside


class Answers:
    """A resolver whose answer changes between lookups, as a rebinding record does."""

    def __init__(self, *answers: list[str]) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.asked.append(host)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def _client(resolver: Answers, seen: list[httpx.Request]) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="ok")

    inner = httpx.MockTransport(answer)
    return httpx.AsyncClient(transport=PinnedPublicTransport(inner, resolver=resolver))


async def test_a_public_name_is_reached_at_the_address_that_was_checked() -> None:
    seen: list[httpx.Request] = []
    async with _client(Answers(["93.184.215.14"]), seen) as client:
        done = await client.get("https://gw.example.org:8443/github/mcp")
    assert done.status_code == 200
    (sent,) = seen
    assert sent.url.host == "93.184.215.14" and sent.url.port == 8443 and sent.url.path == "/github/mcp"
    assert sent.headers["host"] == "gw.example.org:8443", "the name is still the one the server sees"
    assert sent.extensions["sni_hostname"] == "gw.example.org", "and the one TLS verifies"


#: Private, loopback, metadata, carrier-grade, IPv6 loopback and unique-local, IPv4-mapped, unspecified.
INSIDE = [
    "10.0.0.7",
    "127.0.0.1",
    "169.254.169.254",
    "100.64.3.4",
    "::1",
    "fd00::5",
    "::ffff:10.1.2.3",
    "0.0.0.0",
]


@pytest.mark.parametrize("inside", INSIDE)
async def test_a_public_name_that_resolves_inside_is_refused(inside: str) -> None:
    seen: list[httpx.Request] = []
    async with _client(Answers(["93.184.215.14", inside]), seen) as client:
        with pytest.raises(PrivateAddressRefusedError, match="an address inside"):
            await client.get("https://gw.example.org/mcp")
    assert seen == [], "nothing was sent"


async def test_a_record_that_changes_after_the_check_is_refused_at_the_next_request() -> None:
    seen: list[httpx.Request] = []
    resolver = Answers(["93.184.215.14"], ["10.0.0.7"])
    async with _client(resolver, seen) as client:
        assert (await client.get("https://gw.example.org/mcp")).status_code == 200
        with pytest.raises(PrivateAddressRefusedError):
            await client.get("https://gw.example.org/mcp")
    assert resolver.asked == ["gw.example.org", "gw.example.org"], "each request looks the name up"
    assert len(seen) == 1


async def test_an_ip_literal_is_judged_without_a_lookup() -> None:
    seen: list[httpx.Request] = []
    resolver = Answers(["93.184.215.14"])
    async with _client(resolver, seen) as client:
        with pytest.raises(PrivateAddressRefusedError):
            await client.get("https://127.0.0.1/mcp")
        assert (await client.get("https://8.8.8.8/mcp")).status_code == 200
    assert resolver.asked == []


async def test_a_name_that_does_not_resolve_is_refused() -> None:
    async def lost(host: str) -> list[str]:
        raise OSError("no such host")

    transport = PinnedPublicTransport(httpx.MockTransport(lambda r: httpx.Response(200)), resolver=lost)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(PrivateAddressRefusedError, match="does not resolve"):
            await client.get("https://gw.example.org/mcp")


def test_public_addresses_are_not_inside() -> None:
    assert not is_inside("8.8.8.10")
    assert not is_inside("2606:4700:4700::1111")
