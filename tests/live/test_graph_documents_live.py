"""The SharePoint / OneDrive document source against a real Microsoft Graph tenant (S93-04).

What the simulated transport cannot prove: that a real tenant accepts our sign-in, our delta listing and our
download. The test lists a drive (the first delta pages) and downloads a few files; it reads only.

    TRANIBOR_LIVE_GRAPH_TENANT_ID=<directory id> \\
    TRANIBOR_LIVE_GRAPH_CLIENT_ID=<application id> \\
    TRANIBOR_LIVE_GRAPH_CLIENT_SECRET=<secret> \\
    TRANIBOR_LIVE_GRAPH_DRIVE_ID=<drive id> \\
    [TRANIBOR_LIVE_GRAPH_FOLDER=Policies] \\
      uv run pytest tests/live/test_graph_documents_live.py -m live

The application needs `Sites.Selected` (or `Files.Read.All`) on the drive. Without the variables the tests are
skipped (`TRANIBOR_LIVE_REQUIRED=graph` turns the skip into a failure).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
from tranibor_adapters.documents.graph import GraphDriveSource

from .conftest import require

pytestmark = pytest.mark.live

FETCHED = 3


@pytest.fixture
async def source() -> AsyncIterator[GraphDriveSource]:
    env = require(
        "TRANIBOR_LIVE_GRAPH_TENANT_ID",
        "TRANIBOR_LIVE_GRAPH_CLIENT_ID",
        "TRANIBOR_LIVE_GRAPH_CLIENT_SECRET",
        "TRANIBOR_LIVE_GRAPH_DRIVE_ID",
    )
    yield GraphDriveSource(
        tenant_id=env["TRANIBOR_LIVE_GRAPH_TENANT_ID"],
        client_id=env["TRANIBOR_LIVE_GRAPH_CLIENT_ID"],
        client_secret=env["TRANIBOR_LIVE_GRAPH_CLIENT_SECRET"],
        drive_id=env["TRANIBOR_LIVE_GRAPH_DRIVE_ID"],
        folder=os.environ.get("TRANIBOR_LIVE_GRAPH_FOLDER") or None,
        max_pages=3,  # a real drive has many delta pages: the first ones are enough to prove the call
    )


async def test_the_drive_is_listed_with_names_versions_and_links(source: GraphDriveSource) -> None:
    changes = await source.changes(None)
    assert changes.items, "the drive (or its folder) lists at least one file in its first delta pages"
    assert changes.cursor is not None, "the listing ends on a delta link or on the page to resume from"
    for item in changes.items[:FETCHED]:
        assert item.ref and item.name and item.version, item


async def test_a_few_files_are_downloaded(source: GraphDriveSource) -> None:
    changes = await source.changes(None)
    small = [item for item in changes.items if (item.size or 0) < 5 * 1024 * 1024][:FETCHED]
    assert small, "the first delta pages hold at least one small file"
    for item in small:
        data = await source.fetch(item)
        assert isinstance(data, bytes) and data, item.name
