"""A workflow's validation names a job image the deployment does not declare (#2397).

A job step whose image `TRANIBOR_JOB_IMAGES` does not declare ends the interpreter at its first run
(`job_image_unknown`). The API reads the same variable as the orchestrator, so the workflow's page warns
before anyone starts a work item on it.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from tranibor_api.config import get_settings

WORKFLOW = """
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: research, version: 1 }
actors:
  engine: { type: job, role: backtest, image: quant, command: [tranibor-quant, backtest] }
  owner: { type: human, group: owner }
states:
  inbox: { display: Inbox }
  backtested: { display: Backtested }
  done: { display: Done, terminal: true }
transitions:
  - { id: t-backtest, from: inbox, to: backtested, by: engine }
  - { id: t-review, from: backtested, to: done, by: owner }
"""


async def _warnings(client: AsyncClient) -> list[dict[str, str]]:
    response = await client.post("/api/v1/workflows/validate", json={"yaml": WORKFLOW})
    assert response.status_code == 200, response.text
    return [w for w in response.json()["warnings"] if w["code"] == "job_image_unknown"]


async def test_an_undeclared_job_image_is_named_with_its_step(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "job_images", {"procurement": "registry/procurement:1"})
    (warning,) = await _warnings(client)
    assert warning["path"] == "actors.engine.image"
    assert "`quant`" in warning["message"] and "procurement" in warning["message"]


async def test_a_declared_job_image_raises_no_warning(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "job_images", {"quant": "registry/quant:1"})
    assert await _warnings(client) == []
