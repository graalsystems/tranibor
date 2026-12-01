# SPDX-License-Identifier: Apache-2.0
"""The width a CLI test's output is drawn at, whatever ran before it in the process (#2280, #2356).

Rich reads `COLUMNS` once, when a console is built, and keeps that width for good. The CLI's module-level
consoles are built when `tranibor_cli` is first imported: under a test that set `COLUMNS=100` (the
documentation suites do, for the commands they run), every later test of the process draws at 100 columns,
and a table that needs more truncates its cells (`track…`). Which test imports the CLI first depends on how
xdist splits the files, so the failure came and went with the set of directories run together.
"""

from __future__ import annotations

import sys

import pytest

#: The width every CLI test's output is drawn at.
TEST_COLUMNS = "200"


def cli_consoles_follow_the_environment(monkeypatch: pytest.MonkeyPatch, columns: str = TEST_COLUMNS) -> None:
    """Set `COLUMNS`, and give every console a `tranibor_cli` module holds back the width of the environment:
    a console with no width of its own reads `COLUMNS` at each print."""
    from rich.console import Console

    monkeypatch.setenv("COLUMNS", columns)
    for name, module in list(sys.modules.items()):
        if not (name == "tranibor_cli" or name.startswith("tranibor_cli.")):
            continue
        for value in list(vars(module).values()):
            if isinstance(value, Console):
                monkeypatch.setattr(value, "_width", None)
