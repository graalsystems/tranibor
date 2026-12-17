# SPDX-License-Identifier: Apache-2.0
"""The fake forge that starts a repository from a starter (S97-10, ADR 0005): once per key, and refusable."""

from __future__ import annotations

import pytest
from tranibor_adapters.fakes.repository_starter import FakeRepositoryStarter
from tranibor_core.applications import RepositoryStartError

STARTER = "https://forge.test/acme/app-starter"


async def test_a_key_starts_one_repository_beside_the_starter_and_a_refusal_starts_none() -> None:
    forge = FakeRepositoryStarter()
    first = await forge.start(starter=STARTER, name="slots", description="d", key="k1")
    again = await forge.start(starter=STARTER, name="slots", description="d", key="k1")
    assert (first.url, first.created) == ("https://forge.test/acme/slots", True)
    assert (again.url, again.created) == (first.url, False)
    assert len(forge.started) == 1
    forge.fail_next("taken")
    with pytest.raises(RepositoryStartError, match="taken"):
        await forge.start(starter=STARTER, name="other", description="d", key="k2")
    assert len(forge.started) == 1
