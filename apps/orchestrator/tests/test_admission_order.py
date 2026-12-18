"""The orchestrator gives each run its admission class and slot when it starts it (ADR 0332, S101-02).

On 2026-12-17 a ticket's last steps waited behind the triage and plan of six findings the agents had opened,
because the executor admitted queued runs in arrival order alone. `start_run` now reads three facts of the
work item's current pass — a person approved something of it, a run of it already succeeded, an agent
opened it as a finding — and the executor's queue orders by the class they give, then by arrival.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from tranibor_adapters.executor.k8s_job import KubernetesJobExecutor
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_contracts import StageInput
from tranibor_contracts.stage import JobSpec
from tranibor_core import utcnow
from tranibor_core.admission_order import AdmissionClass, Slot

from .conftest import Fixture
from .test_gateway_key_through_the_secret import _prepare_and_start

pytestmark = pytest.mark.asyncio

ADMISSION = "tranibor/admission"
SLOT = "tranibor/slot"


async def _admission(run_id: str, *, job: bool = False) -> dict[str, object]:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.execution import admission_of

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None and run.stage_input is not None
        stage_input = StageInput.model_validate(run.stage_input)
        if job:
            stage_input = stage_input.model_copy(update={"job": JobSpec(command=["make", "notes"])})
        return await admission_of(session, run, stage_input)


async def _set_run(run_id: str, **values: object) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        for name, value in values.items():
            setattr(run, name, value)
        await session.commit()


async def _set_item(setup: Fixture, **values: object) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        for name, value in values.items():
            setattr(item, name, value)
        await session.commit()


async def _decided(setup: Fixture, kind: str, *, approved: bool) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.human_requests import new_human_request

    async with session_scope(orgs="*") as session:
        row = new_human_request(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-approve",
            kind=kind,
            payload={},
        )
        row.decided_at = utcnow()
        row.decided_by = "maintainer@example.org"
        row.decision = {"approved": approved}
        session.add(row)
        await session.commit()


def _cluster(setup: Fixture) -> FakeKubernetesApi:
    api = FakeKubernetesApi()
    setup.adapters.executor = KubernetesJobExecutor(client=api, max_active=1)  # type: ignore[arg-type]
    return api


async def test_the_first_step_of_a_work_item_is_other_and_the_next_one_further_along(setup: Fixture) -> None:
    api = _cluster(setup)
    first = await _prepare_and_start(setup, attempt=1)
    labels = api.jobs[f"run-{first}"]["metadata"]["labels"]
    assert (labels[ADMISSION], labels[SLOT]) == ("other", "agent"), "carried to the executor's object"

    await _set_run(first, status="succeeded")
    api.jobs[f"run-{first}"]["status"] = {"succeeded": 1}
    second = await _prepare_and_start(setup, attempt=2)
    assert api.jobs[f"run-{second}"]["metadata"]["labels"][ADMISSION] == "further-along"
    assert not api.jobs[f"run-{second}"]["spec"].get("suspend"), "the first one succeeded: a slot is free"


async def test_a_failed_first_step_replayed_is_still_other(setup: Fixture) -> None:
    _cluster(setup)
    first = await _prepare_and_start(setup, attempt=1)
    await _set_run(first, status="failed")
    second = await _prepare_and_start(setup, attempt=2)
    assert (await _admission(second))["admission"] == AdmissionClass.OTHER


async def test_a_finding_an_agent_opened_is_admitted_last_until_a_person_approves_it(setup: Fixture) -> None:
    _cluster(setup)
    await _set_item(setup, initiated_by="finding:f-1")
    first = await _prepare_and_start(setup, attempt=1)
    assert (await _admission(first))["admission"] == AdmissionClass.FINDING

    await _set_run(first, status="succeeded")
    second = await _prepare_and_start(setup, attempt=2)
    assert (await _admission(second))["admission"] == AdmissionClass.FINDING, "past a step, still a finding"

    await _decided(setup, "question", approved=True)
    assert (await _admission(second))["admission"] == AdmissionClass.FINDING, "an answer is no approval"
    await _decided(setup, "approval", approved=False)
    assert (await _admission(second))["admission"] == AdmissionClass.FINDING, "a rejection is no approval"
    await _decided(setup, "approval", approved=True)
    assert (await _admission(second))["admission"] == AdmissionClass.FURTHER_ALONG


async def test_a_finding_is_known_by_the_finding_that_created_it_too(setup: Fixture) -> None:
    """A work item born from a finding before its initiator was recorded (S40-22) is named by the finding."""
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope

    _cluster(setup)
    async with session_scope(orgs="*") as session:
        session.add(
            Finding(
                project_id=setup.project_id,
                title="a stale doc",
                type="docs",
                severity="low",
                evidence="README says 0.1",
                status="created",
                created_work_item_id=setup.work_item_id,
            )
        )
        await session.commit()
    first = await _prepare_and_start(setup, attempt=1)
    assert (await _admission(first))["admission"] == AdmissionClass.FINDING


async def test_an_approval_of_an_earlier_pass_does_not_count(setup: Fixture) -> None:
    """A work item that came back (C1) starts its new pass from its first step."""
    _cluster(setup)
    await _decided(setup, "approval", approved=True)
    first = await _prepare_and_start(setup, attempt=1)
    assert (await _admission(first))["admission"] == AdmissionClass.FURTHER_ALONG
    await _set_run(first, status="succeeded")
    await _set_item(setup, recurrence=1, recurred_at=utcnow() + timedelta(seconds=1))
    assert (await _admission(first))["admission"] == AdmissionClass.OTHER


async def test_a_job_step_counts_against_the_jobs_cap(setup: Fixture) -> None:
    _cluster(setup)
    run = await _prepare_and_start(setup, attempt=1)
    assert (await _admission(run))["slot"] == Slot.AGENT
    assert (await _admission(run, job=True))["slot"] == Slot.JOB
