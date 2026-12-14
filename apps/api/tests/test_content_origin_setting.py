# SPDX-License-Identifier: Apache-2.0
"""`TRANIBOR_CONTENT_ORIGIN` (S95-14, ADR 0296 point 3): what it may be, and the hosts it may not share."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from tranibor_api import tenant_host
from tranibor_api.config import Settings, reset_settings_cache

CONSOLE = "https://app.example.com"
API = "https://api.example.com"
CONTENT = "https://content.example.com"


@pytest.fixture(autouse=True)
def deployed(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", CONSOLE)
    monkeypatch.setenv("TRANIBOR_API_URL", API)
    monkeypatch.setenv("TRANIBOR_CORS_ORIGINS", CONSOLE)
    reset_settings_cache()
    yield
    tenant_host.reset()
    reset_settings_cache()


def _settings(monkeypatch: pytest.MonkeyPatch, value: str, **more: str) -> Settings:
    monkeypatch.setenv("TRANIBOR_CONTENT_ORIGIN", value)
    for name, setting in more.items():
        monkeypatch.setenv(name, setting)
    return Settings()


def test_nothing_is_declared_by_default() -> None:
    settings = Settings()
    assert settings.content_origin == ""
    assert settings.content_origin_declared is None


@pytest.mark.parametrize(
    ("value", "origin", "host"),
    [
        (CONTENT, CONTENT, "content.example.com"),
        ("HTTPS://Content.Example.COM", CONTENT, "content.example.com"),
        (f"{CONTENT}:443", CONTENT, "content.example.com"),
        (f"{CONTENT}:8443", f"{CONTENT}:8443", "content.example.com"),
        ("https://xn--exmple-cua.net", "https://xn--exmple-cua.net", "xn--exmple-cua.net"),
        ("http://127.0.0.1:8000", "http://127.0.0.1:8000", "127.0.0.1"),
        ("http://localhost:8000", "http://localhost:8000", "localhost"),
    ],
)
def test_an_origin_is_read_in_its_one_spelling(
    monkeypatch: pytest.MonkeyPatch, value: str, origin: str, host: str
) -> None:
    declared = _settings(monkeypatch, value).content_origin_declared
    assert declared is not None
    assert (declared.value, declared.host) == (origin, host)


@pytest.mark.parametrize(
    "value",
    [
        "content.example.com",
        "//content.example.com",
        f"{CONTENT}/",
        f"{CONTENT}/pages",
        f"{CONTENT}?x=1",
        f"{CONTENT}#x",
        "https://user@content.example.com",
        f"{CONTENT}; script-src *",
        f"{CONTENT} https://evil.example",
        f" {CONTENT}",
        f"{CONTENT}\n",
        f"{CONTENT}.",
        "https://*.example.com",
        "https://-content.example.com",
        "https://con_tent.example.com",
        "https://contént.example.com",
        "https://",
        "https://:8443",
        f"{CONTENT}:",
        f"{CONTENT}:0",
        f"{CONTENT}:65536",
        f"{CONTENT}:x",
        "https://[::1]:8000",
        "https://192.168.1.4",
        "http://127.0.0.2:8000",
        "https://127.1",
        "ftp://content.example.com",
        "javascript:alert(1)",
        "null",
    ],
)
def test_what_is_not_an_origin_stops_the_start(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    with pytest.raises(ValueError, match="TRANIBOR_CONTENT_ORIGIN"):
        _settings(monkeypatch, value)


@pytest.mark.parametrize("value", ["http://content.example.com", "http://content.example.com:8080"])
def test_plain_http_is_for_this_machine_only(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    with pytest.raises(ValueError, match=r"TRANIBOR_CONTENT_ORIGIN.*plain http is for localhost"):
        _settings(monkeypatch, value)


@pytest.mark.parametrize(
    ("content", "setting", "more"),
    [
        (CONSOLE, "TRANIBOR_PUBLIC_URL", {}),
        ("https://APP.example.com:8443", "TRANIBOR_PUBLIC_URL", {}),
        (API, "TRANIBOR_API_URL", {}),
        (CONTENT, "TRANIBOR_CORS_ORIGINS", {"TRANIBOR_CORS_ORIGINS": f"{CONSOLE}, {CONTENT}:8443"}),
        (CONTENT, "TRANIBOR_PUBLIC_HOSTS", {"TRANIBOR_PUBLIC_HOSTS": json.dumps(["Content.example.com"])}),
        (CONTENT, "TRANIBOR_PUBLIC_HOSTS", {"TRANIBOR_PUBLIC_HOSTS": json.dumps(["*.example.com"])}),
        (
            CONTENT,
            "TRANIBOR_RUN_DOOR_HOSTS",
            {"TRANIBOR_RUN_DOOR_HOSTS": '["content.example.com"]'},
        ),
        (CONTENT, "TRANIBOR_OUTPOSTS_DOOR_URL", {"TRANIBOR_OUTPOSTS_DOOR_URL": CONTENT}),
        (CONTENT, "TRANIBOR_INTERNAL_API_URL", {"TRANIBOR_INTERNAL_API_URL": f"{CONTENT}/api"}),
        (
            "http://127.0.0.1:8001",
            "TRANIBOR_LOOPBACK_URL",
            {"TRANIBOR_LOOPBACK_URL": "http://127.0.0.1:8700"},
        ),
    ],
)
def test_a_host_the_platform_is_reached_by_is_refused_by_name(
    monkeypatch: pytest.MonkeyPatch, content: str, setting: str, more: dict[str, str]
) -> None:
    """Whatever the port: a browser sends a host's cookies to each of its ports."""
    with pytest.raises(ValueError, match=f"TRANIBOR_CONTENT_ORIGIN.*shares its host with {setting}"):
        _settings(monkeypatch, content, **more)


def test_a_sibling_and_a_wildcard_beside_it_are_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    hosts = json.dumps(["*.customers.example.com", "notcontent.example.com"])
    assert _settings(monkeypatch, CONTENT, TRANIBOR_PUBLIC_HOSTS=hosts).content_origin_declared is not None


async def test_an_organisation_never_owns_the_content_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """A custom host is claimed at run time (ADR 0175), after the settings were checked."""
    asked: list[str] = []

    def resolver(session: Any, host: str) -> str:
        asked.append(host)
        return "northwind"

    tenant_host.declare_host_resolver(resolver)
    assert await tenant_host.resolve_host(None, "content.example.com") == "northwind"
    _settings(monkeypatch, CONTENT)
    reset_settings_cache()
    assert await tenant_host.resolve_host(None, "Content.example.com:443") is None
    assert await tenant_host.resolve_host(None, "agentic.client.com") == "northwind"
    assert asked == ["content.example.com", "agentic.client.com"]
