"""A test that needs the API suite's own fixtures (`client`, `admin`, the helpers of the other tests) but on a
real PostgreSQL, whatever the suite's run (S93-09).

`TRANIBOR_TEST_SUITE_ON_POSTGRES` moves the WHOLE suite onto PostgreSQL; a run without it plays the API on
SQLite and keeps the PostgreSQL for the files that name it (`test_rls_postgres.py`,
`test_migrations_postgres.py`). A test that uses `on_postgres` is one of the latter and goes on any run that
has a PostgreSQL (`without_postgres` skips it otherwise): `app`, `client`, `org` and `admin` then build the
migrated schema, as the non-superuser role, under forced row-level security, exactly as the suite does when
it is on PostgreSQL as a whole."""

from __future__ import annotations

import pytest
import tranibor_testkit.api as kit


@pytest.fixture
def on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    """Request it first (`@pytest.mark.usefixtures("on_postgres")`): the kit's `app` reads the flag at
    its start."""
    monkeypatch.setattr(kit, "SUITE_ON_POSTGRES", True)
