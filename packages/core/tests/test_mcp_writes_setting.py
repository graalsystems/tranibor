"""The organisation's limit of writes through the MCP and A2A doors: what is unreadable is the default."""

from __future__ import annotations

import pytest
from tranibor_core.mcp_writes_setting import mcp_writes_per_day_of


@pytest.mark.parametrize(
    ("stored", "expected"),
    [(1, 1), (50, 50), (10_000, 10_000), (0, 500), (10_001, 500), ("50", 500), (True, 500), (None, 500)],
)
def test_the_limit_is_read_within_its_bounds(stored: object, expected: int) -> None:
    assert mcp_writes_per_day_of({"mcp_writes_per_day": stored}) == expected
    assert mcp_writes_per_day_of(None) == mcp_writes_per_day_of({}) == 500
