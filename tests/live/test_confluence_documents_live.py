"""The Confluence document source against a real Atlassian Cloud site (S93-04).

What the simulated transport cannot prove: that a real site accepts our listing and our fetch. The test lists
a space (or the tree under one page) and fetches the first pages; it reads only, never writes.

    TRANIBOR_LIVE_CONFLUENCE_URL=https://your-site.atlassian.net \\
    TRANIBOR_LIVE_CONFLUENCE_EMAIL=you@example.com \\
    TRANIBOR_LIVE_CONFLUENCE_TOKEN=<API token> \\
    TRANIBOR_LIVE_CONFLUENCE_SPACE=ENG \\
    [TRANIBOR_LIVE_CONFLUENCE_PAGE=<page id: only its tree>] \\
      uv run pytest tests/live/test_confluence_documents_live.py -m live

Without the variables the tests are skipped (`TRANIBOR_LIVE_REQUIRED=confluence` turns the skip into a
failure).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
from tranibor_adapters.documents.confluence import ConfluenceSource

from .conftest import require

pytestmark = pytest.mark.live

#: How many pages the test fetches: a real space is large, the test reads a few.
FETCHED = 3


@pytest.fixture
async def source() -> AsyncIterator[ConfluenceSource]:
    env = require(
        "TRANIBOR_LIVE_CONFLUENCE_URL",
        "TRANIBOR_LIVE_CONFLUENCE_EMAIL",
        "TRANIBOR_LIVE_CONFLUENCE_TOKEN",
        "TRANIBOR_LIVE_CONFLUENCE_SPACE",
    )
    page = os.environ.get("TRANIBOR_LIVE_CONFLUENCE_PAGE") or None
    yield ConfluenceSource(
        base_url=env["TRANIBOR_LIVE_CONFLUENCE_URL"],
        email=env["TRANIBOR_LIVE_CONFLUENCE_EMAIL"],
        api_token=env["TRANIBOR_LIVE_CONFLUENCE_TOKEN"],
        space_key=env["TRANIBOR_LIVE_CONFLUENCE_SPACE"],
        page_id=page,
    )


async def test_the_space_is_listed_with_names_versions_and_links(source: ConfluenceSource) -> None:
    changes = await source.changes(None)
    assert changes.items, "the space (or the page tree) lists at least one page"
    for item in changes.items[:FETCHED]:
        assert item.ref.startswith("page:"), item.ref
        assert item.name and item.version, item
        assert item.url and item.url.startswith("http"), item


async def test_a_few_pages_are_fetched_as_documents(source: ConfluenceSource) -> None:
    changes = await source.changes(None)
    fetched = 0
    for item in changes.items[: FETCHED * 3]:
        data = await source.fetch(item)
        if data:
            fetched += 1
            assert isinstance(data, bytes)
        if fetched == FETCHED:
            break
    assert fetched >= 1, "at least one listed page has a body"
