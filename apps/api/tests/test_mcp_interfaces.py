# SPDX-License-Identifier: Apache-2.0
"""What a server says of its interfaces, and what an administrator lets them reach (ADR 0353): pure."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from tranibor_api.services.mcp_interfaces import (
    for_the_interface,
    for_the_model,
    has_border,
    interface_of,
    shows_interface,
    sources_of,
)

URI = "ui://orders/card.html"


def _connector(*domains: str, on: bool = True) -> Any:
    return SimpleNamespace(config={"interfaces": on, "interface_domains": list(domains)})


@pytest.mark.parametrize(
    ("meta", "kept"),
    [
        ({"ui": {"resourceUri": URI}}, {"resource_uri": URI}),
        ({"ui/resourceUri": URI}, {"resource_uri": URI}),
        ({"ui": {"resourceUri": URI, "visibility": ["app", "model"]}}, {"resource_uri": URI}),
        ({"ui": {"visibility": ["app"]}}, {"visibility": ["app"]}),
        ({"ui": {"visibility": ["other"]}}, {"visibility": []}),
        ({"ui": {"resourceUri": "https://orders.test/card.html"}}, None),
        ({"ui": {"resourceUri": "ui://" + "x" * 1000}}, None),
        ({"ui": "card"}, None),
        ({"other": 1}, None),
        (None, None),
        ([], None),
    ],
)
def test_what_a_tool_announces_is_read_as_data(meta: Any, kept: Any) -> None:
    assert interface_of(meta) == kept


def test_who_may_call_a_tool() -> None:
    assert for_the_model(None) and for_the_interface(None), "a tool that says nothing is everyone's"
    assert for_the_interface({"visibility": ["app"]}) and not for_the_model({"visibility": ["app"]})
    assert for_the_model({"visibility": ["model"]}) and not for_the_interface({"visibility": ["model"]})
    assert not for_the_model({"visibility": []}) and not for_the_interface({"visibility": []})


def test_an_interface_is_shown_only_once_turned_on() -> None:
    card = SimpleNamespace(interface={"resource_uri": URI})
    assert shows_interface(_connector(), card)
    assert not shows_interface(_connector(on=False), card)
    assert not shows_interface(SimpleNamespace(config={"interfaces": "true"}), card)
    assert not shows_interface(_connector(), SimpleNamespace(interface={"visibility": ["app"]}))


def _asks(**csp: Any) -> dict[str, Any]:
    return {"ui": {"csp": csp}}


def test_a_page_gets_what_it_asks_for_and_was_approved_and_says_the_rest() -> None:
    asked = _asks(
        connectDomains=["https://api.example.com", "wss://live.example.com", "https://tracker.test"],
        resourceDomains=["https://cdn.example.com/", "https://CDN.example.com", "https://fonts.test"],
        frameDomains=["https://embed.example.com"],
    )
    sources = sources_of(asked, _connector("https://*.example.com", "https://unasked.test"))
    assert sources.connect == ("https://api.example.com", "wss://live.example.com")
    assert sources.resource == ("https://cdn.example.com",)
    assert sources.frame == ("https://embed.example.com",)
    assert sources.missing == ("https://tracker.test", "https://fonts.test")


def test_nothing_is_reached_without_an_approval() -> None:
    sources = sources_of(_asks(resourceDomains=["https://cdn.example.com"]), _connector())
    assert (sources.connect, sources.resource, sources.frame) == ((), (), ())
    assert sources.missing == ("https://cdn.example.com",)


@pytest.mark.parametrize(
    ("asked", "approved", "granted"),
    [
        ("https://a.example.com", "https://*.example.com", True),
        ("https://*.eu.example.com", "https://*.example.com", True),
        ("https://*.example.com", "https://*.example.com", True),
        ("https://example.com", "https://*.example.com", False),
        ("https://*.example.com", "https://a.example.com", False),
        ("https://badexample.com", "https://*.example.com", False),
        ("http://a.example.com", "https://*.example.com", False),
        ("https://a.example.com; script-src *", "https://*.example.com", False),
        ("https://*", "https://*.example.com", False),
    ],
)
def test_an_approval_covers_itself_and_what_is_under_its_wildcard(
    asked: str, approved: str, granted: bool
) -> None:
    sources = sources_of(_asks(resourceDomains=[asked]), _connector(approved))
    assert bool(sources.resource) is granted and bool(sources.missing) is not granted


@pytest.mark.parametrize(
    "meta", [None, [], {"ui": 1}, {"ui": {"csp": []}}, _asks(connectDomains="https://a.b")]
)
def test_a_resource_that_declares_nothing_readable_reaches_nothing(meta: Any) -> None:
    sources = sources_of(meta, _connector("https://*.example.com"))
    assert (sources.connect, sources.resource, sources.frame, sources.missing) == ((), (), (), ())


def test_a_border_unless_the_server_says_no() -> None:
    assert has_border(None) and has_border({"ui": {}})
    assert not has_border({"ui": {"prefersBorder": False}})
