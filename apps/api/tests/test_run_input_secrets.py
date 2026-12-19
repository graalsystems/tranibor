"""A run's MCP credentials are sealed on its row and opened for its runner only (`run_input_secrets`).

On production, on 2026-12-16, every run bound to its project's memory kept the deployment's Ecphoria key
in clear in `runs.stage_input.tools.mcp.memory.env`: the row outlives the run and every backup copies it.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .test_network_policy_api import _run

EXAMPLE = Path(__file__).parents[3] / "packages/contracts/schemas/examples/stage-input.example.json"
KEY = "Bearer the-memory-key"  # gitleaks:allow


@pytest.fixture
def keks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", "k1:" + base64.b64encode(os.urandom(32)).decode())


def _with_memory_key(run_id: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(EXAMPLE.read_text())
    document["run_id"] = run_id
    document["tools"]["mcp"]["memory"]["env"] = {"Authorization": KEY, "X-Ecphoria-Tenant": "billing-api"}
    return document


@pytest.mark.usefixtures("keks")
def test_every_credential_is_sealed_and_opens_back() -> None:
    from tranibor_api.services.run_input_secrets import is_sealed, open_mcp_env, seal_mcp_env

    plain = _with_memory_key("run-1")
    sealed = seal_mcp_env(plain)

    env = sealed["tools"]["mcp"]["memory"]["env"]
    assert all(is_sealed(value) for value in env.values())
    assert "the-memory-key" not in json.dumps(sealed)
    assert sealed["tools"]["mcp"]["tranibor"] == plain["tools"]["mcp"]["tranibor"], "nothing else changes"
    assert seal_mcp_env(sealed) == sealed, "a sealed value is not sealed twice"
    assert open_mcp_env(sealed) == plain


@pytest.mark.usefixtures("keks")
def test_an_envelope_opens_only_on_its_own_run() -> None:
    from tranibor_api.secret_store import SecretStoreUnavailable
    from tranibor_api.services.run_input_secrets import open_mcp_env, seal_mcp_env

    stolen = seal_mcp_env(_with_memory_key("run-1"))["tools"]["mcp"]["memory"]["env"]
    other = _with_memory_key("run-2")
    other["tools"]["mcp"]["memory"]["env"] = stolen
    with pytest.raises(SecretStoreUnavailable):
        open_mcp_env(other)


def test_without_a_key_nothing_is_sealed_and_a_sealed_value_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.secret_store import SecretStoreUnavailable
    from tranibor_api.services.run_input_secrets import open_mcp_env, seal_mcp_env

    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", "k1:" + base64.b64encode(os.urandom(32)).decode())
    sealed = seal_mcp_env(_with_memory_key("run-1"))
    monkeypatch.delenv("TRANIBOR_SECRETS_KEKS")
    plain = _with_memory_key("run-1")
    assert seal_mcp_env(plain) == plain, "a deployment with no key keeps the values as they are"
    with pytest.raises(SecretStoreUnavailable):
        open_mcp_env(sealed)


@pytest.mark.usefixtures("keks")
async def test_the_runner_reads_its_credential_and_the_row_keeps_it_sealed(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.run_input_secrets import seal_mcp_env

    headers = await _run(project, "run-sealed-1", stage_input=seal_mcp_env(_with_memory_key("run-sealed-1")))

    response = await client.get("/api/v1/internal/runs/run-sealed-1/input", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["tools"]["mcp"]["memory"]["env"]["Authorization"] == KEY
    async with session_scope() as session:
        run = await session.get(Run, "run-sealed-1")
        assert run is not None and "the-memory-key" not in json.dumps(run.stage_input)
