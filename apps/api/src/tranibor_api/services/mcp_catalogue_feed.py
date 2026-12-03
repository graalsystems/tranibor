# SPDX-License-Identifier: Apache-2.0
"""Keeping the MCP catalogue newer than the image, from the project's signed feed (ADR 0263).

Off unless `TRANIBOR_MCP_CATALOGUE_FEED_URL` is set. Then each replica, for itself:

1. at start, serves the bundle it kept in `TRANIBOR_MCP_CATALOGUE_FEED_CACHE` (verified again), so a
   restart does not fall back to an older list while the network is slow;
2. downloads the bundle and its signature (`<url>.sig`) shortly after start, then about every
   `TRANIBOR_MCP_CATALOGUE_FEED_REFRESH_HOURS`, with a jitter so that replicas do not ask at once;
3. serves it only if `tranibor_core.mcp_catalogue.feed` accepts it: the signature verifies, the members
   are a catalogue and icons, the catalogue honours this code's schema, and it is newer than the image.

Every refusal and every network failure keeps what was served, is logged, and is shown in the catalogue's
meta (`sources.feed`), so an administrator reading the page sees why the list is the image's. The
download goes through the API's own HTTP client settings (`HTTPS_PROXY` honoured); the feed's host
belongs in the deployment's egress allowlist, which the chart adds when the feed is enabled.
"""

from __future__ import annotations

import asyncio
import random
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import structlog
from tranibor_core import mcp_catalogue
from tranibor_core.mcp_catalogue import feed

from ..config import Settings, get_settings
from .catalogues import egress_of

log = structlog.get_logger(__name__)

#: A download larger than the bundle limit is cut there and refused.
_TIMEOUT = httpx.Timeout(30.0, read=120.0)
#: How long after start the first download waits at most: replicas started together spread out.
_START_JITTER_SECONDS = 60.0

#: What the last attempt did, for the catalogue's meta: `None` before any attempt.
_last: str | None = None


def status() -> str | None:
    """How the last download of the feed went, in a line: shown as `sources.feed` (ADR 0263)."""
    return _last


def _note(outcome: str) -> None:
    global _last  # noqa: PLW0603 - one feed per process
    _last = f"{outcome} ({datetime.now(UTC).replace(microsecond=0).isoformat()})"


def _cache(settings: Settings) -> Path:
    return Path(settings.mcp_catalogue_feed_cache)


def serve_kept(settings: Settings | None = None) -> bool:
    """Serves the bundle kept by an earlier download, if it is still valid and newer; whether it did."""
    settings = settings or get_settings()
    cache = _cache(settings)
    try:
        kept = feed.kept(cache, public_key=settings.mcp_catalogue_feed_public_key)
    except feed.FeedError as refusal:
        log.warning("mcp_catalogue.feed.kept_refused", reason=str(refusal))
        _note(f"kept bundle refused: {refusal}")
        return False
    if kept is None:
        return False
    mcp_catalogue.use_feed(kept, feed.icons_of(cache))
    log.info("mcp_catalogue.feed.kept_served", version=kept.meta.catalogue_version)
    _note(f"serving {kept.meta.catalogue_version}, kept from an earlier download")
    return True


async def _get(client: httpx.AsyncClient, url: str) -> bytes:
    async with client.stream("GET", url) as response:
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > feed.MAX_BUNDLE_BYTES:
                raise feed.FeedError(f"{url} is larger than {feed.MAX_BUNDLE_BYTES} bytes")
        return bytes(body)


async def refresh(settings: Settings | None = None, *, client: httpx.AsyncClient | None = None) -> str:
    """Downloads the feed once and serves it when it is accepted; answers what happened.

    Never raises for a network failure or a refused bundle: the catalogue served before stays served.
    """
    settings = settings or get_settings()
    url = settings.mcp_catalogue_feed_url
    if not url:
        return "off"
    owned = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=True)
    try:
        bundle = await _get(client, url)
        signature = await _get(client, f"{url}.sig")
        taken = await asyncio.to_thread(
            feed.take,
            bundle,
            signature,
            _cache(settings),
            public_key=settings.mcp_catalogue_feed_public_key,
        )
    except feed.FeedError as refusal:
        outcome = "kept" if mcp_catalogue.load().meta.origin == "feed" else "bundled"
        log.warning("mcp_catalogue.feed.refused", reason=str(refusal), serving=outcome)
        _note(f"refused: {refusal}")
        return f"refused: {refusal}"
    except (httpx.HTTPError, OSError) as failure:
        log.warning("mcp_catalogue.feed.unreachable", url=url, error=str(failure)[:300])
        _note(f"unreachable: {str(failure)[:200]}")
        return f"unreachable: {failure}"
    finally:
        if owned:
            await client.aclose()
    mcp_catalogue.use_feed(taken, feed.icons_of(_cache(settings)))
    log.info("mcp_catalogue.feed.served", version=taken.meta.catalogue_version, entries=len(taken.entries))
    _note(f"serving {taken.meta.catalogue_version}")
    return f"served {taken.meta.catalogue_version}"


def _undeclared_host(settings: Settings) -> str | None:
    """The feed's host when the deployment declares its egress and does not name it."""
    host = urlsplit(settings.mcp_catalogue_feed_url or "").hostname
    if host and egress_of([host], settings.api_egress_hosts) == "undeclared":
        return host
    return None


async def feed_loop(settings: Settings | None = None) -> None:
    """Keeps the feed fresh in this replica for its whole life; returns at once when it is off."""
    settings = settings or get_settings()
    if not settings.mcp_catalogue_feed_url:
        return
    if host := _undeclared_host(settings):
        log.warning(
            "mcp_catalogue.feed.host_undeclared",
            host=host,
            detail="TRANIBOR_API_EGRESS_HOSTS does not name the feed's host: the download may time out",
        )
    await asyncio.to_thread(serve_kept, settings)
    period = settings.mcp_catalogue_feed_refresh_hours * 3600
    await asyncio.sleep(random.uniform(0, _START_JITTER_SECONDS))  # noqa: S311 - spreading, not secrecy
    while True:
        await refresh(settings)
        await asyncio.sleep(period * random.uniform(0.9, 1.1))  # noqa: S311 - spreading, not secrecy


def forget() -> None:
    """Back to the bundled catalogue and no status (tests)."""
    global _last  # noqa: PLW0603 - one feed per process
    _last = None
    mcp_catalogue.use_feed(None)


__all__ = ["feed_loop", "forget", "refresh", "serve_kept", "status"]
