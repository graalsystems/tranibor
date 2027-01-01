"""The first finding of a project starts its triage (production, 2027-01-01).

`findings-<slug>` is one Temporal workflow per project, started by its first signal. The orchestrator
signals with a start; the API signalled only. On a project that had never had a finding, the tool
`report_finding` answered 500 three times ("workflow not found for ID: findings-security"). `FakeTemporal`
accepts any signal, so only a real server shows it. Uses a local Temporal dev server, or the one
`TRANIBOR_TEST_TEMPORAL_ADDRESS` names.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from temporalio import workflow

from .test_reprovision_after_success import _temporal, env  # noqa: F401 - the fixture


@workflow.defn(name="FindingsTriage")
class _Triage:
    """Stands for the orchestrator's: says what it was started with and what it received."""

    def __init__(self) -> None:
        self.received: list[str] = []

    @workflow.signal
    def finding(self, payload: dict[str, Any]) -> None:
        self.received.append(payload["finding_id"])

    @workflow.signal
    def create_ticket(self, payload: dict[str, Any]) -> None:
        self.received.append("ticket:" + payload["finding_id"])

    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        await workflow.wait_condition(lambda: len(self.received) >= 2)
        return {"started_with": payload, "received": self.received}


async def test_the_first_signal_starts_the_triage_and_the_next_joins_it(env: Any) -> None:  # noqa: F811
    from temporalio.worker import UnsandboxedWorkflowRunner, Worker
    from tranibor_api.temporal import findings_id

    slug, queue = f"security-{uuid.uuid4().hex[:8]}", f"findings-{uuid.uuid4().hex[:8]}"
    temporal = _temporal(env, queue)
    worker = Worker(
        env.client, task_queue=queue, workflows=[_Triage], workflow_runner=UnsandboxedWorkflowRunner()
    )
    async with worker:
        await temporal.signal_findings(slug, "org-1", "finding", {"finding_id": "f1"})
        handle = env.client.get_workflow_handle(findings_id(slug))
        first = (await handle.describe()).run_id
        await temporal.signal_findings(slug, "org-1", "create_ticket", {"finding_id": "f2"})
        answer = await asyncio.wait_for(handle.result(), 30)
        assert (await handle.describe()).run_id == first, "one triage per project, not one per finding"
    assert answer == {"started_with": {"project_slug": slug}, "received": ["f1", "ticket:f2"]}


@pytest.mark.parametrize("never_had_one", [True, False])
async def test_a_person_s_ticket_from_a_finding_reaches_the_triage(
    client: AsyncClient, project: dict[str, Any], never_had_one: bool
) -> None:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import get_temporal

    temporal: Any = get_temporal()
    if never_had_one:
        temporal.gone.add("findings-billing-api")  # a plain signal is NOT_FOUND, as on the real server
    async with session_scope() as session:
        row = Finding(
            project_id=project["id"],
            title="Leak",
            type="bug",
            severity="high",
            evidence="x",
            status="pending",
        )
        session.add(row)
        await session.flush()
        finding_id = row.id
    answer = await client.post(f"/api/v1/findings/{finding_id}/actions", json={"action": "create_ticket"})
    assert answer.status_code == 200, answer.text
    assert [s[:2] for s in temporal.signals if s[0] == "findings-billing-api"] == [
        ("findings-billing-api", "create_ticket")
    ]
