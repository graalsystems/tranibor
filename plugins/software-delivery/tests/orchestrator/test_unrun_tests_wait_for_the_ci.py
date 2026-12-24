# SPDX-License-Identifier: Apache-2.0
"""A step that could not run every test waits for the change request's CI before its verdict counts
(ADR 0312, amendment of S99-05; issue #3246).

Played on the fakes with a real interpreter; the history of the green case is archived for `tests/replay`
(`TRANIBOR_RECORD_HISTORY=1`).
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import pytest
from tranibor_testkit.delivery.software_delivery import (
    REPOSITORY,
    create_dev_project,
    create_ticket,
    runs_of,
    scripted_agents,
    start_interpreter,
)
from tranibor_testkit.orchestrator import Fixture, recording_history, stage_result

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[4] / "tests" / "replay" / "histories"

#: A change request opened, then tested: the shape where the test step has a CI to read.
TESTED_AFTER_THE_PR = ("t-implement", "t-open-pr", "t-test")
#: As the shipped templates do: tested before the change request exists.
TESTED_BEFORE_THE_PR = ("t-implement", "t-test", "t-open-pr")

STEPS = {
    "t-implement": "by: dev",
    "t-open-pr": "by: platform\n    does: open_pr",
    "t-test": "by: tester\n    on_fail: {{ to: {start}, max_attempts: 1, escalate_to: needs_human }}",
}


def workflow(order: tuple[str, ...], *, fix_ci: bool = False) -> str:
    """`fix_ci`: a red CI at the merge goes to an agent's step, as the shipped workflows do."""
    states = ["inbox", "one", "two", "three"]
    steps = "".join(
        f"  - id: {key}\n    from: {states[n]}\n    to: {states[n + 1]}\n    "
        f"{STEPS[key].format(start=states[n])}\n"
        for n, key in enumerate(order)
    )
    on_fail, fixing, fix = "needs_human", "", ""
    if fix_ci:
        on_fail = "fixing"
        fixing = "  fixing: { display: Fixing, tracker: { status: In progress } }\n"
        fix = (
            "  - id: t-fix\n    from: fixing\n    to: three\n    by: dev\n"
            "    on_fail: { to: fixing, max_attempts: 2, escalate_to: needs_human }\n"
        )
    return f"""\
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: unrun-tests
  version: 1
  description: A step that could not run every test, and the merge the CI holds.
actors:
  dev: {{ type: agent, role: implement, model: "profile:standard", needs: [scm] }}
  tester: {{ type: agent, role: verify, model: "profile:standard" }}
  platform: {{ type: system }}
  owner: {{ type: human, group: product-owners, sla_hours: 24 }}
states:
  inbox: {{ display: To do, kind: wait, tracker: {{ status: Todo }} }}
  one: {{ display: One, tracker: {{ status: In progress }} }}
  two: {{ display: Two, tracker: {{ status: In progress }} }}
  three: {{ display: Three, tracker: {{ status: In review }} }}
{fixing}  merged: {{ display: Merged, terminal: true, tracker: {{ status: Done }} }}
  needs_human: {{ display: Needs a human, kind: wait, tracker: {{ status: Blocked }} }}
  abandoned: {{ display: Abandoned, terminal: true, tracker: {{ status: Cancelled }} }}
transitions:
{steps}  - id: t-merge
    from: three
    to: merged
    by: platform
    does: merge_pr
    gates: [ci_green]
    timeout_hours: 4
    on_fail: {{ to: {on_fail}, max_attempts: 3, escalate_to: needs_human }}
{fix}  - id: t-abandon
    from: needs_human
    to: abandoned
    by: owner
    timeout_hours: 168
defaults:
  from_any_agent_state:
    on_question: needs_human
    on_budget_exceeded: needs_human
    on_timeout: needs_human
  needs_human:
    on_answer: resume
    on_abandon: abandoned
"""


def _a_result(not_run: int = 66) -> Any:
    from tranibor_contracts import Evidence

    facts: dict[str, Any] = {"tests_passed": True, "tests_run": 43, "tests_failed": 0}
    if not_run:
        facts |= {"tests_skipped": not_run, "tests_not_run": not_run}
    return stage_result("tested", evidence=Evidence(facts=facts))


async def _start(
    setup: Fixture, env: Any, order: tuple[str, ...], not_run: int = 66, *, fix_ci: bool = False
) -> tuple[Any, str]:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_contracts.delivery import RepoConfig

    project_id = await create_dev_project(setup)
    item_id, key = await create_ticket(setup, project_id, 14, "study")
    async with session_scope() as session:
        project = await session.get(Project, project_id)
        item = await session.get(WorkItem, item_id)
        assert project is not None and item is not None
        definition = await publish_workflow(session, SYSTEM, project, workflow(order, fix_ci=fix_ci))
        item.workflow_def_id = definition.id
    branch = RepoConfig(url=f"https://github.com/{REPOSITORY}.git").branch_prefix + "14"
    setup.adapters.scm.set_diff(REPOSITORY, "main", branch, [("src/a.py", 1, 0, "+x = 1")])
    setup.adapters.executor.handler = scripted_agents(
        {"t-implement": lambda: stage_result("done"), "t-test": lambda: _a_result(not_run)}
    )
    return (project_id, item_id, key), item_id


async def _ci_lines(item_id: str) -> list[dict[str, Any]]:
    """The `ci_green` verdicts journaled for the test step's runs."""
    from sqlalchemy import select
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(RunEvent.payload)
            .join(Run, Run.id == RunEvent.run_id)
            .where(Run.work_item_id == item_id, Run.transition_id == "t-test")
            .where(RunEvent.type == "gate.outcome")
            .order_by(Run.created_at, RunEvent.seq)
        )
        lines = [dict(p) for p in rows.scalars()]
    return [p for p in lines if "unrun_tests" in p["annotations"]]


async def _in_state(ticket: Any, state: str) -> None:
    for _ in range(600):
        if (await ticket.query("status"))["state"] == state:
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"the work item never reached `{state}`")


async def _waiting(item_id: str) -> None:
    for _ in range(600):
        if any(v["pending"] for v in await _ci_lines(item_id)):
            return
        await asyncio.sleep(0.1)
    raise AssertionError("the step never waited for the CI")


async def _said_on_the_map(item_id: str) -> str | None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.journey import journey

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        steps = (await journey(session, item)).steps
    return next(s.evidence.get("unrun_tests_ci") for s in steps if s.transition_id == "t-test")


def _checks(setup: Fixture, *checks: tuple[str, str | None]) -> None:
    from tranibor_core.domain import CheckRun

    pr = next(iter(setup.adapters.scm.prs.values()))
    pr.checks = [
        CheckRun(name=name, status="completed" if done else "in_progress", conclusion=done)
        for name, done in checks
    ]


async def _signal_ci(ticket: Any, conclusion: str) -> None:
    event = {"type": "scm.check.completed", "source": "github", "delivery_id": f"ci-{conclusion}"}
    await ticket.signal("inbound", event | {"payload": {"conclusion": conclusion}})


@pytest.mark.parametrize("conclusion", ["success", "failure"])
async def test_the_verdict_waits_for_the_ci_and_follows_it(
    setup: Fixture, temporal_env: Any, worker_factory: Any, conclusion: str
) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    args, item_id = await _start(setup, temporal_env, TESTED_AFTER_THE_PR)
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket = await start_interpreter(temporal_env, setup, *args)
            await _waiting(item_id)
            status = await ticket.query("status")
            assert status["state"] == "two", "the verdict does not count before the CI answers"
            assert await _said_on_the_map(item_id) == "waiting"
            _checks(setup, ("ci", conclusion))
            await _signal_ci(ticket, conclusion)
            if conclusion == "success":
                outcome = await asyncio.wait_for(ticket.result(), timeout=90)
            else:
                for _ in range(600):
                    if (await ticket.query("status"))["state"] == "needs_human":
                        break
                    await asyncio.sleep(0.1)
                outcome = await ticket.query("status")
                await ticket.signal("control", {"action": "stop"})
                await asyncio.wait_for(ticket.result(), timeout=90)
            history = await ticket.fetch_history()

    last = (await _ci_lines(item_id))[-1]
    assert not last["pending"]
    if conclusion == "success":
        assert outcome["state"] == "merged" and last["passed"]
        assert await _said_on_the_map(item_id) == "green"
    else:
        assert outcome["state"] == "needs_human" and not last["passed"]
        assert "CI failure" in last["detail"]
        assert await _said_on_the_map(item_id) == "red"

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history() and conclusion == "success":
        target = HISTORIES / "wi-unrun-tests-wait-for-the-ci-S99-05.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("checks", "hours", "why"),
    [
        # The platform's own verdict on the pull request is no CI of the project's.
        ((("tranibor/evidence", "success"),), 1, "no check of the project's CI"),
        ((("ci", None),), 4, "waiting for the CI"),
    ],
    ids=["a project with no CI", "a CI that never answers"],
)
async def test_the_wait_is_bounded_and_the_verdict_stays_partial(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    checks: tuple[tuple[str, str | None], ...],
    hours: int,
    why: str,
) -> None:
    from datetime import timedelta

    args, item_id = await _start(setup, temporal_env, TESTED_AFTER_THE_PR)
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket = await start_interpreter(temporal_env, setup, *args)
            await _waiting(item_id)
            _checks(setup, *checks)
            started = await temporal_env.get_current_time()
            for _ in range(100):
                if (await ticket.query("status"))["state"] != "two":
                    break
                await temporal_env.sleep(timedelta(minutes=5))
                await asyncio.sleep(0.2)
            waited = await temporal_env.get_current_time() - started
            # The merge's own `ci_green` waits too: the platform's check is no CI of the project's.
            assert (await ticket.query("status"))["state"] == "three"
            await ticket.signal("control", {"action": "stop"})
            await asyncio.wait_for(ticket.result(), timeout=90)

    assert timedelta(hours=hours) - timedelta(minutes=10) <= waited <= timedelta(hours=hours, minutes=30)
    last = (await _ci_lines(item_id))[-1]
    assert last["pending"] and "partial" in last["annotations"] and why in last["detail"]
    assert await _said_on_the_map(item_id) is None, "the box reads partial, as before"


@pytest.mark.parametrize(
    ("order", "not_run", "lines"),
    [(TESTED_BEFORE_THE_PR, 66, 1), (TESTED_AFTER_THE_PR, 0, 0)],
    ids=["no pull request yet", "every test ran"],
)
async def test_nothing_is_waited_for(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Any,
    order: tuple[str, ...],
    not_run: int,
    lines: int,
) -> None:
    args, item_id = await _start(setup, temporal_env, order, not_run)
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket = await start_interpreter(temporal_env, setup, *args)
            for _ in range(600):
                # `t-merge` waits for a CI nothing reports: the work item got past the test step.
                if (await ticket.query("status"))["state"] == "three":
                    break
                await asyncio.sleep(0.1)
            assert (await ticket.query("status"))["state"] == "three"
            await ticket.signal("control", {"action": "stop"})
            await asyncio.wait_for(ticket.result(), timeout=90)

    said = await _ci_lines(item_id)  # the merge's own verdicts are filed on this run too, unmarked
    assert len(said) == lines
    assert all(v["pending"] and "no pull request" in v["detail"] for v in said)
    assert len(await runs_of(item_id)) == 2


@pytest.mark.parametrize(
    "checks", [(), (("tranibor/evidence", "success"),)], ids=["no check", "the platform's own only"]
)
async def test_a_merge_without_a_ci_of_the_project_asks_a_person_after_an_hour(
    setup: Fixture, temporal_env: Any, worker_factory: Any, checks: tuple[tuple[str, str | None], ...]
) -> None:
    """ADR 0171, amendment of 2026-12-24: the platform's verdicts merged a pull request nobody's CI had read,
    and with no check at all the work item waited its whole `timeout_hours` without a word. An agent named by
    `on_fail` is not asked: it cannot add a CI."""
    from datetime import timedelta

    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    args, item_id = await _start(setup, temporal_env, TESTED_AFTER_THE_PR, 0, fix_ci=True)
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            ticket = await start_interpreter(temporal_env, setup, *args)
            await _in_state(ticket, "three")
            _checks(setup, *checks)
            started = await temporal_env.get_current_time()
            for _ in range(40):
                if (await ticket.query("status"))["state"] != "three":
                    break
                await temporal_env.sleep(timedelta(minutes=5))
                await asyncio.sleep(0.2)
            waited = await temporal_env.get_current_time() - started
            assert (await ticket.query("status"))["state"] == "needs_human"
            await ticket.signal("control", {"action": "stop"})
            await asyncio.wait_for(ticket.result(), timeout=90)
            history = await ticket.fetch_history()

    assert timedelta(minutes=50) <= waited <= timedelta(hours=1, minutes=30)
    assert not any(pr.merged for pr in setup.adapters.scm.prs.values())
    assert len(await runs_of(item_id)) == 2, "no agent was sent to fix a CI that does not exist"
    await Replayer(workflows=all_workflows()).replay_workflow(history)
