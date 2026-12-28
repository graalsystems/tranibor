# SPDX-License-Identifier: Apache-2.0
"""The documentation of the other products this deployment runs, beside the platform's own (ADR 0150).

`TRANIBOR_PRODUCT_DOCS` names, for the whole deployment, where an installed product publishes the
documentation of its own version: `{"warehouse": "https://warehouse.example.com/documentation.json"}`.
Each API replica reads the file at start and about every `TRANIBOR_PRODUCT_DOCS_REFRESH_S`, keeps the pages
in memory and searches them like the platform's own (`mcp.docs`): every organisation reads them, nothing is
written to the database, and what is served follows what the product runs, since the product publishes it.

The file (`product-documentation/1`) is JSON: `title`, `url` (where the same pages are public), `revision`,
`pages`, each a `path` (`guides/first-job.md`) and its `markdown`, and optionally `names`, what the product's
console calls in another language what the pages name in English (`docs.ConsoleNames`). A path is a key,
never a file. A page of a product is named `<id>:<slug>`; the platform's own slugs hold no colon.

A file that cannot be read, or that is refused, leaves what was served in place and is logged; until a first
one is read, `docs_search` says that this documentation is not available.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import httpx
import structlog

from ..config import Settings, get_settings
from .docs import MAX_PAGE_BYTES, MAX_PAGES, DocsError, Index, Page, console_names, is_page, page_of

log = structlog.get_logger(__name__)

FORMAT = "product-documentation/1"
#: The documentation of a product is a few hundred kilobytes of text.
MAX_BYTES = 10 * 1024 * 1024
TITLE_SIZE = 80
_TIMEOUT = httpx.Timeout(10.0, read=30.0)
#: What a title keeps: it is written in the description of a tool, as a name.
_TITLE_REFUSED = re.compile(r"[^\w .,&'()+/-]")


@dataclass(frozen=True, slots=True)
class ProductDocs:
    id: str
    title: str
    #: Where the same pages are public, for the links.
    url: str
    revision: str
    index: Index


_served: dict[str, ProductDocs] = {}


def served() -> list[ProductDocs]:
    """What this replica can search now, in the order of the ids."""
    return [_served[key] for key in sorted(_served)]


def unread(settings: Settings | None = None) -> list[str]:
    """The products the deployment names whose documentation was not read yet."""
    return sorted(set((settings or get_settings()).product_docs) - set(_served))


def forget() -> None:
    """Nothing read (tests)."""
    _served.clear()


def _text(content: Mapping[str, object], key: str) -> str:
    value = content.get(key)
    if not isinstance(value, str) or not value.strip():
        raise DocsError(f"`{key}` is missing")
    return value.strip()


def take(product: str, body: bytes) -> ProductDocs:
    """The documentation in `body`, indexed; `DocsError` says why it is refused."""
    try:
        content = json.loads(body)
    except ValueError as error:
        raise DocsError("not a JSON file") from error
    if not isinstance(content, dict) or content.get("format") != FORMAT:
        raise DocsError(f"not a `{FORMAT}` file")
    title = " ".join(_TITLE_REFUSED.sub(" ", _text(content, "title")).split())[:TITLE_SIZE] or product
    url = _text(content, "url").rstrip("/")
    if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        raise DocsError("`url` is not an http(s) address")
    written = content.get("pages")
    if not isinstance(written, list) or len(written) > MAX_PAGES:
        raise DocsError(f"`pages` is not a list of at most {MAX_PAGES} pages")
    pages: list[Page] = []
    for entry in written:
        path = entry.get("path") if isinstance(entry, dict) else None
        markdown = entry.get("markdown") if isinstance(entry, dict) else None
        if not isinstance(path, str) or not isinstance(markdown, str):
            raise DocsError("a page has no `path` or no `markdown`")
        relative = PurePosixPath(path)
        if relative.is_absolute() or ".." in relative.parts or ":" in path:
            raise DocsError(f"`{path[:100]}` is not the path of a page")
        if is_page(relative) and len(markdown.encode()) <= MAX_PAGE_BYTES:
            pages.append(page_of(relative, markdown))
    if not pages:
        raise DocsError("no page")
    names = console_names(content.get("names"))
    return ProductDocs(product, title, url, _text(content, "revision")[:40], Index(pages, names))


async def _get(client: httpx.AsyncClient, url: str) -> bytes:
    async with client.stream("GET", url) as response:
        response.raise_for_status()
        if response.status_code != 200:  # a redirect is not followed: the operator names the address itself
            raise DocsError(f"answered {response.status_code}")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise DocsError(f"larger than {MAX_BYTES} bytes")
        return bytes(body)


async def refresh(settings: Settings | None = None, *, client: httpx.AsyncClient | None = None) -> None:
    """Reads each product's file once. Never raises: what was served before stays."""
    settings = settings or get_settings()
    async with client or httpx.AsyncClient(timeout=_TIMEOUT) as http:
        for product, url in settings.product_docs.items():
            try:
                body = await _get(http, url)
                # The index is a second of work on a large documentation: not in the event loop.
                taken = await asyncio.to_thread(take, product, body)
            except DocsError as refusal:
                log.warning("product_docs.refused", product=product, reason=str(refusal))
            except (httpx.HTTPError, OSError) as failure:
                log.warning("product_docs.unreachable", product=product, error=repr(failure)[:300])
            else:
                before = _served.get(product)
                _served[product] = taken
                if before is None or before.revision != taken.revision:
                    log.info(
                        "product_docs.served",
                        product=product,
                        revision=taken.revision,
                        pages=len(taken.index),
                    )


async def product_docs_loop(settings: Settings | None = None) -> None:
    """Keeps them fresh in this replica for its whole life; returns at once when none is named. A product that
    was not read yet (it starts at the same time as the platform) is asked again within a minute."""
    settings = settings or get_settings()
    if not settings.product_docs:
        return
    while True:
        await refresh(settings)
        period = (
            min(60.0, settings.product_docs_refresh_s)
            if unread(settings)
            else settings.product_docs_refresh_s
        )
        await asyncio.sleep(period * random.uniform(0.9, 1.1))  # noqa: S311 - spreading, not secrecy


__all__ = ["ProductDocs", "forget", "product_docs_loop", "refresh", "served", "take", "unread"]
