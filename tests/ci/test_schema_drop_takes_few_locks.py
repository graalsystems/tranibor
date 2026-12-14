# SPDX-License-Identifier: Apache-2.0
"""The suites on PostgreSQL drop their schema a table at a time (#3136).

`DROP SCHEMA public CASCADE` holds a lock on every object until it commits; four workers doing it at once ran
a server on its defaults out of lock space, and the `python-postgres` job was red with no test at fault. Both
kits (the API's and the orchestrator's) drop the tables first, each in a statement of its own.
"""

from __future__ import annotations

from typing import Any

import asyncpg
import pytest
from tranibor_testkit import api, postgres

URL = "postgresql+asyncpg://someone:nothing@localhost:1/none"


class _Server:
    """What the kit sends, in order, every connection together."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    async def fetch(self, _query: str) -> list[dict[str, str]]:
        return [{"name": "public.runs"}, {"name": "public.projects"}]

    async def execute(self, statement: str) -> None:
        self.sent.append(statement)

    async def close(self) -> None:
        return None


@pytest.mark.parametrize("kit", ["orchestrator", "api"])
async def test_the_tables_go_one_statement_each_before_the_schema(
    kit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = _Server()

    async def connect(_url: str) -> Any:
        return server

    monkeypatch.setattr(asyncpg, "connect", connect)
    if kit == "orchestrator":
        await postgres.prepare(URL)
    else:
        monkeypatch.setattr(api, "PG_URL", URL)
        monkeypatch.setenv("TRANIBOR_DATABASE_URL", "")
        await api._prepare_postgres()
    assert server.sent[:4] == [
        "DROP TABLE IF EXISTS public.runs CASCADE",
        "DROP TABLE IF EXISTS public.projects CASCADE",
        "DROP SCHEMA public CASCADE",
        "CREATE SCHEMA public",
    ]
    assert sum("DROP SCHEMA" in statement for statement in server.sent) == 1
