# SPDX-License-Identifier: Apache-2.0
"""An extension declares how many agents of an organisation may work at once (ADR 0379)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from tranibor_core.admission import concurrency_limit, declare_concurrency_limit, reset


@pytest.fixture(autouse=True)
def _nothing_declared() -> Iterator[None]:
    reset()
    yield
    reset()


async def test_no_declaration_is_no_limit() -> None:
    assert await concurrency_limit("northwind") is None


async def test_the_smallest_declared_limit_wins_and_a_source_may_abstain() -> None:
    async def asynchronous(org: str) -> int | None:
        return {"northwind": 5}.get(org)

    declare_concurrency_limit("plan", asynchronous)
    declare_concurrency_limit("trial", lambda org: 3)
    assert await concurrency_limit("northwind") == 3
    declare_concurrency_limit("trial", lambda org: None)  # loaded again: replaced, not doubled
    assert await concurrency_limit("northwind") == 5
    assert await concurrency_limit("another") is None


async def test_zero_is_a_limit_and_a_negative_one_is_zero() -> None:
    declare_concurrency_limit("plan", lambda org: 0)
    assert await concurrency_limit("northwind") == 0
    declare_concurrency_limit("plan", lambda org: -4)
    assert await concurrency_limit("northwind") == 0


async def test_an_outage_of_the_source_is_not_a_limit() -> None:
    def unreachable(org: str) -> int:
        raise ConnectionError("database unreachable")

    declare_concurrency_limit("plan", unreachable)
    with pytest.raises(ConnectionError):
        await concurrency_limit("northwind")


async def test_a_limit_must_be_callable() -> None:
    with pytest.raises(TypeError, match="plan"):
        declare_concurrency_limit("plan", 3)  # type: ignore[arg-type]
