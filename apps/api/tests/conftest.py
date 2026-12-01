"""API fixtures: ephemeral database, application, identities, test project.

They are the test kit's (`tranibor_testkit.api`, ADR 0181 round D), shared with the first-party plugins'
API tests; this suite adds its own kits' fixtures.
"""

from __future__ import annotations

import pytest
from tranibor_testkit import cli_width
from tranibor_testkit.api import *  # noqa: F403 - the suite's fixtures, and the names its tests import
from tranibor_testkit.api import SUITE_ON_POSTGRES, login  # noqa: F401 - imported by `from .conftest`

# Shared fixtures of the kits: every test module of the directory can use them by name.
from .kits.identity_seams import extended_client, identity_extension  # noqa: F401
from .kits.mcp_two_organisations import two_organisations  # noqa: F401


@pytest.fixture(autouse=True)
def _cli_consoles_at_the_suites_width(monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI tests of this suite (`test_outposts_cli.py`, `test_a2a_cli.py`, the documentation's pages) draw
    at one width: a console the CLI built while another test had set `COLUMNS` kept it, and whether that test
    ran first in the worker depended on xdist's split (#2356)."""
    cli_width.cli_consoles_follow_the_environment(monkeypatch)
