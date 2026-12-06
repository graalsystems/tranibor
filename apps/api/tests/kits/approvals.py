"""The fixture and the decision gesture of the tests of an action's approvers."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from ..conftest import login


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.entra import FakeEntra

    fake_entra = FakeEntra()
    monkeypatch.setattr(tranibor_adapters, "FAKE_ENTRA", fake_entra)
    monkeypatch.setenv("CONNECTOR_ENTRA_CLIENT_SECRET", "connector-secret")
    yield fake_entra


async def _decide(app: Any, email: str, path: str) -> Any:
    other = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    try:
        await login(other, email)
        return await other.post(f"{path}/decision", json={"decision": "approve"})
    finally:
        await other.aclose()
