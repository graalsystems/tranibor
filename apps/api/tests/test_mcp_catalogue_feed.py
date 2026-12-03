# SPDX-License-Identifier: Apache-2.0
"""The API keeps the MCP catalogue fresh from the signed feed, and says where its list comes from (ADR 0263).

The download is faked with an `httpx.MockTransport`: a valid feed is served and the catalogue's meta says
`feed`; a forged one, an unreachable one or an older one leaves the bundled catalogue served and says
why in `sources.feed`. With no feed URL the API never downloads anything.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from httpx import AsyncClient
from tranibor_api.config import Settings, reset_settings_cache
from tranibor_api.services import mcp_catalogue_feed
from tranibor_core import mcp_catalogue
from tranibor_core.catalogues import read_catalogue
from tranibor_core.mcp_catalogue import feed

BASE = "/api/v1/orgs/northwind/mcp-catalogue"
URL = "https://feed.example.org/catalogue-feed/mcp-catalogue.tar.gz"


@pytest.fixture(autouse=True)
def _bundled_again() -> Iterator[None]:
    mcp_catalogue_feed.forget()
    yield
    mcp_catalogue_feed.forget()
    reset_settings_cache()


def _signed(**changes: Any) -> tuple[bytes, bytes, str]:
    raw = copy.deepcopy(read_catalogue(mcp_catalogue.CATALOGUE_PATH, mcp_catalogue.SCHEMA_PATH))
    raw.update({"catalogue_version": "2099.1.0", "generated_at": "2099-01-01T00:00:00Z", **changes})
    raw["entries"][0]["title"] = "Only in the feed"
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    bundle = feed.build_bundle(raw)
    return bundle, feed.sign(bundle, pem), feed.public_key_of(pem)


def _settings(tmp_path: Path, public_key: str, url: str | None = URL) -> Settings:
    return Settings(
        mcp_catalogue_feed_url=url,
        mcp_catalogue_feed_public_key=public_key,
        mcp_catalogue_feed_cache=str(tmp_path / "feed"),
    )


def _client(bundle: bytes, signature: bytes, *, fail: bool = False) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        if fail:
            raise httpx.ConnectError("no route to host", request=request)
        if str(request.url) == URL:
            return httpx.Response(200, content=bundle)
        if str(request.url) == f"{URL}.sig":
            return httpx.Response(200, content=signature)
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


async def _listed(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setenv("TRANIBOR_MCP_CATALOGUE_FEED_URL", URL)
    reset_settings_cache()
    response = await client.get(BASE)
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


async def test_a_verified_newer_feed_is_served_and_the_page_says_so(
    client: AsyncClient, admin: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle, signature, public = _signed()
    async with _client(bundle, signature) as http:
        outcome = await mcp_catalogue_feed.refresh(_settings(tmp_path, public), client=http)
    assert outcome == "served 2099.1.0"
    body = await _listed(client, monkeypatch)
    assert body["meta"]["origin"] == "feed" and body["meta"]["fetched_at"]
    assert body["meta"]["catalogue_version"] == "2099.1.0"
    assert body["meta"]["sources"]["feed"].startswith("serving 2099.1.0")
    assert body["entries"][0]["title"] == "Only in the feed"


async def test_a_restart_serves_the_kept_bundle_before_any_download(tmp_path: Path) -> None:
    bundle, signature, public = _signed()
    settings = _settings(tmp_path, public)
    async with _client(bundle, signature) as http:
        await mcp_catalogue_feed.refresh(settings, client=http)
    mcp_catalogue_feed.forget()
    assert mcp_catalogue.load().meta.origin == "bundled"
    assert mcp_catalogue_feed.serve_kept(settings) is True
    assert mcp_catalogue.load().meta.catalogue_version == "2099.1.0"


@pytest.mark.parametrize("trouble", ["forged", "other key", "unreachable", "older", "schema"])
async def test_every_failure_keeps_the_bundled_catalogue_and_says_why(
    client: AsyncClient, admin: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, trouble: str
) -> None:
    changes: dict[str, Any] = {}
    if trouble == "older":
        changes = {"catalogue_version": "2020.1.0", "generated_at": "2020-01-01T00:00:00Z"}
    if trouble == "schema":
        changes = {"schema_version": 7}
    bundle, signature, public = _signed(**changes)
    if trouble == "forged":
        signature = feed.sign(bundle + b"?", Ed25519PrivateKey.generate().private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))  # fmt: skip
    if trouble == "other key":
        public = _signed()[2]
    async with _client(bundle, signature, fail=trouble == "unreachable") as http:
        outcome = await mcp_catalogue_feed.refresh(_settings(tmp_path, public), client=http)
    assert outcome.startswith("unreachable" if trouble == "unreachable" else "refused")
    body = await _listed(client, monkeypatch)
    assert body["meta"]["origin"] == "bundled" and body["meta"]["fetched_at"] is None
    assert body["meta"]["catalogue_version"] == mcp_catalogue.bundled().meta.catalogue_version
    assert body["meta"]["sources"]["feed"].startswith(outcome.split(":")[0])
    assert not (tmp_path / "feed" / feed.BUNDLE_NAME).exists()


async def test_a_refused_download_keeps_a_feed_already_served(tmp_path: Path) -> None:
    bundle, signature, public = _signed()
    settings = _settings(tmp_path, public)
    async with _client(bundle, signature) as http:
        await mcp_catalogue_feed.refresh(settings, client=http)
    async with _client(bundle, b"broken") as http:
        assert (await mcp_catalogue_feed.refresh(settings, client=http)).startswith("refused")
    assert mcp_catalogue.load().meta.origin == "feed"


async def test_without_a_url_nothing_is_downloaded_and_the_meta_says_nothing(
    client: AsyncClient, admin: str, tmp_path: Path
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"downloaded {request.url}")

    settings = _settings(tmp_path, _signed()[2], url=None)
    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as http:
        assert await mcp_catalogue_feed.refresh(settings, client=http) == "off"
    await mcp_catalogue_feed.feed_loop(settings)  # returns at once
    body = (await client.get(BASE)).json()
    assert body["meta"]["origin"] == "bundled" and "feed" not in body["meta"]["sources"]


def test_the_settings_refuse_a_plain_http_feed_or_a_malformed_key() -> None:
    with pytest.raises(ValueError, match="https"):
        Settings(mcp_catalogue_feed_url="http://feed.example.org/x.tar.gz")
    with pytest.raises(ValueError, match="32 bytes"):
        Settings(mcp_catalogue_feed_public_key="not-a-key")
