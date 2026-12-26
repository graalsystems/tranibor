"""API fixtures: ephemeral database, application, identities, test project.

They are the test kit's (`tranibor_testkit.api`, ADR 0181 round D), shared with the first-party plugins'
API tests; this suite adds its own kits' fixtures.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator

import pytest
from tranibor_testkit import cli_width
from tranibor_testkit.api import *  # noqa: F403 - the suite's fixtures, and the names its tests import
from tranibor_testkit.api import SUITE_ON_POSTGRES, login  # noqa: F401 - imported by `from .conftest`

# Shared fixtures of the kits: every test module of the directory can use them by name.
from .kits.artifact_pages import content_host, page_store, people  # noqa: F401
from .kits.identity_seams import extended_client, identity_extension  # noqa: F401
from .kits.mcp_two_organisations import two_organisations  # noqa: F401


@pytest.fixture(autouse=True)
def _cli_consoles_at_the_suites_width(monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI tests of this suite (`test_outposts_cli.py`, `test_a2a_cli.py`, the documentation's pages) draw
    at one width: a console the CLI built while another test had set `COLUMNS` kept it, and whether that test
    ran first in the worker depended on xdist's split (#2356)."""
    cli_width.cli_consoles_follow_the_environment(monkeypatch)


@pytest.fixture(autouse=True)
def _the_knowledge_worker_ends_with_its_test() -> Iterator[None]:
    """The offload's worker pool belongs to the process: one a test started outlived its event loop, and a
    teardown that waited for its child waited for ever (#3184). It ends with the test that started it: the
    child is killed and the pool dropped, the next job starts a new one."""
    yield
    offload = sys.modules.get("tranibor_api.knowledge.offload")
    if offload is not None and offload._pool is not None:
        offload.shutdown()


@pytest.fixture(autouse=True)
def _the_usage_series_are_not_kept_between_tests() -> None:
    """The open month's series are kept ten minutes by the process (ADR 0383): a test would read, or count the
    queries of, the reading another test left."""
    usage_metrics = sys.modules.get("tranibor_api.usage_metrics")
    if usage_metrics is not None:
        usage_metrics.forget()


@pytest.fixture(autouse=True)
def _plugin_indexes_are_not_kept_between_tests() -> None:
    """The plugin sources' indexes are kept by the process (ten minutes for a remote one, until its files
    change for the offline directory): a test that scripts a source by a name another test used would read
    the other test's copy (OR-1204-13)."""
    from tranibor_api.services import plugin_sources, plugin_supply

    plugin_supply._index_cache.clear()
    plugin_supply._index_refresh.clear()
    plugin_sources._offline_cache.clear()
