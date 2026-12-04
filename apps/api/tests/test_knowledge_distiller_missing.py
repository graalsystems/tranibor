"""An organisation without the `knowledge-distiller` agent (OR-1204-12).

On production the `authoring` plugin, which ships the agent, was installed nowhere: `Distill` asked for
the estimate, `instructions_for` raised, and the console showed "an unexpected error occurred; quote the
correlation id". The estimate now states the refusal (Start disabled, what to do), and starting is a 409
with a code, never a 500.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

BASE = "/api/v1/orgs/northwind/knowledge"


async def _no_distiller(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.knowledge.conversion import conversions
    from tranibor_api.services import agent_catalogue

    async def nothing(*_: object) -> None:
        return None

    monkeypatch.setattr(agent_catalogue, "catalogue_instructions", nothing)
    await client.post(BASE, json={"slug": "cos", "name": "Corporate operating system"})
    document = b"# Expenses\n\nEvery expense report is filed in Boond before the fifth of the month.\n"
    upload = await client.post(f"{BASE}/cos/documents", files={"file": ("expenses.md", document)})
    assert upload.status_code == 202
    await conversions.drain()


async def test_the_estimate_says_what_to_install_instead_of_answering_500(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _no_distiller(client, monkeypatch)
    answer = await client.get(f"{BASE}/cos/distill/estimate")
    assert answer.status_code == 200, answer.text
    estimate = answer.json()
    assert estimate["documents"] == 1 and estimate["characters"] > 0, "the corpus is still measured"
    assert "knowledge-distiller" in estimate["refused_reason"]
    assert "authoring" in estimate["refused_reason"]


async def test_starting_without_a_distiller_is_a_409_with_a_code_and_starts_nothing(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _no_distiller(client, monkeypatch)
    assert (await client.post(f"{BASE}/cos/distill")).status_code == 409
    refused = await client.post(f"{BASE}/cos/distill", json={"max_usd": 5})
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "distill_no_distiller"
    assert "authoring" in refused.json()["detail"]
    assert (await client.get(f"{BASE}/cos")).json()["distillation"] is None


async def test_with_the_agent_the_estimate_refuses_nothing(client: AsyncClient, admin: str) -> None:
    from tranibor_api.knowledge.conversion import conversions

    await client.post(BASE, json={"slug": "cos", "name": "Corporate operating system"})
    document = b"# Expenses\n\nEvery expense report is filed in Boond before the fifth of the month.\n"
    await client.post(f"{BASE}/cos/documents", files={"file": ("expenses.md", document)})
    await conversions.drain()
    estimate = (await client.get(f"{BASE}/cos/distill/estimate")).json()
    assert estimate["refused_reason"] is None
