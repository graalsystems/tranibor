# SPDX-License-Identifier: Apache-2.0
"""What is merged is what was judged (S65-05, ADR 0171).

The gates of a work item used to judge its branch by its name, and the merge named no commit: a
branch whose head moved after the gates had ruled was merged as it then stood. An evaluation now
reads the head of the branch once and judges that commit; the merge names it, and the forge refuses
a pull request whose head is elsewhere.

Played on `FakeScm`, which has commits as a forge does: a write moves a branch's head, a commit
keeps the diff it was pushed with, and a merge on a stale commit is refused.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError
from tranibor_testkit.interpreter import pr_ref as _pr_ref
from tranibor_testkit.interpreter import scripted, start
from tranibor_testkit.interpreter import ticket as _ticket
from tranibor_testkit.interpreter import wait_state as _wait_state
from tranibor_testkit.interpreter import wait_until as _wait_until
from tranibor_testkit.orchestrator import Fixture, recording_history, stage_result
from tranibor_testkit.workers import worker_with

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[4] / "tests" / "replay" / "histories"
REPOSITORY = "northwind/billing-api"
BRANCH = "tranibor/123"
#: What the fixture's branch holds: inside the work item's allowed paths.
IN_SCOPE = [("src/orders/total.py", 20, 4), ("tests/orders/test_total.py", 30, 0)]
#: A commit nobody judged: a file outside the allowed paths.
OUT_OF_SCOPE = [*IN_SCOPE, (".github/workflows/release.yml", 12, 0)]
DIFF_GATES = [{"name": "scope_respected"}, {"name": "no_secrets"}, {"name": "diff_size_max"}]


def _ids(setup: Fixture, **more: Any) -> dict[str, Any]:
    return {"project_id": setup.project_id, "work_item_id": setup.work_item_id, **more}


async def _run(setup: Fixture, *, commits: list[str], start_commit: str = "") -> str:
    """A finished implement run, as the runner declares it: its branch, its commits, where it began."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    result = stage_result("implemented", artifacts={"branch": BRANCH, "commits": commits})
    if start_commit:
        result.artifacts.reports["start_commit"] = start_commit
    async with session_scope() as session:
        run = Run(
            id=f"{setup.work_item_id}-t-implement-1",
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-implement",
            stage_role="implement",
            attempt=1,
            status="succeeded",
            result=result.model_dump(mode="json", by_alias=True),
        )
        session.add(run)
    return str(run.id)


async def _open_pull_request(setup: Fixture, *, state: str = "pr_open") -> Any:
    """The work item's pull request, open and green, the work item waiting in its merge state."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    scm = setup.adapters.scm
    ref = await scm.open_pr(REPOSITORY, BRANCH, "main", "fix: credits", "body", False)
    scm.set_checks(ref, "success")
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.pr_url = ref.url
        item.state = state
    return ref


async def _judged(setup: Fixture) -> dict[str, Any] | None:
    """What the gates left on the work item for the merge."""
    return ((await _ticket(setup)).documents or {}).get("judged_commit")


async def _gate_journal(run_id: str) -> list[dict[str, Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.type == "gate.outcome")
        )
        return [dict(r.payload) for r in rows.scalars()]


# ───────────────────────── the gates judge a commit ─────────────────────────


async def test_the_gates_read_the_head_once_and_judge_that_commit(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every comparison of an evaluation carries the commit read once, never the branch's name; the
    verdicts are journaled with it and it is left on the work item for the merge."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    scm = setup.adapters.scm
    scm.set_diff(REPOSITORY, "base0", BRANCH, IN_SCOPE)  # what the run wrote since it began
    run_id = await _run(setup, commits=["c0ffee"], start_commit="base0")
    head = await scm.head_of(REPOSITORY, BRANCH)
    reads: list[str] = []
    compared: list[tuple[str, str]] = []
    read_head, compare = scm.head_of, scm.compare

    async def counted_head(repo: str, branch: str) -> Any:
        reads.append(branch)
        return await read_head(repo, branch)

    async def recorded_compare(repo: str, base: str, to: str) -> Any:
        compared.append((base, to))
        return await compare(repo, base, to)

    monkeypatch.setattr(scm, "head_of", counted_head)
    monkeypatch.setattr(scm, "compare", recorded_compare)

    verdicts = await evaluate_gates(_ids(setup, run_id=run_id, gates=DIFF_GATES))

    assert all(v["passed"] for v in verdicts), verdicts
    assert reads == [BRANCH], "the head of the branch is read once per evaluation"
    assert compared == [("main", head), ("base0", head)], "the diff and the run's scope, both at the commit"
    assert {v["head_sha"] for v in await _gate_journal(run_id)} == {head}, "each verdict names its commit"
    assert await _judged(setup) == {"sha": head, "repository": REPOSITORY, "branch": BRANCH, "state": "inbox"}


async def test_a_commit_that_lands_during_the_evaluation_is_not_the_one_judged(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A push between two reads of the same evaluation: the verdict is about the commit that was read,
    which is the one recorded — the later one is not judged, and is not what a merge would name."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    scm = setup.adapters.scm
    read_head = scm.head_of
    landed: list[str] = []

    async def read_then_a_push_lands(repo: str, branch: str) -> Any:
        head = await read_head(repo, branch)
        landed.append(scm.push(REPOSITORY, BRANCH, OUT_OF_SCOPE))
        return head

    judged = await scm.head_of(REPOSITORY, BRANCH)
    monkeypatch.setattr(scm, "head_of", read_then_a_push_lands)

    [scope] = await evaluate_gates(_ids(setup, gates=[{"name": "scope_respected"}]))

    assert scope["passed"] is True, "the commit that was read is inside the allowed paths"
    record = await _judged(setup)
    assert record is not None and record["sha"] == judged != landed[0]


async def test_judging_twice_records_the_same_thing(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.gates import evaluate_gates

    payload = _ids(setup, gates=[{"name": "no_secrets"}])
    first = await evaluate_gates(payload)
    recorded = await _judged(setup)
    assert await evaluate_gates(payload) == first
    assert await _judged(setup) == recorded


async def test_a_branch_whose_head_cannot_be_read_is_not_judged(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a commit there is nothing to judge: the diff guarantees refuse, and nothing is recorded
    that a merge could name."""
    from tranibor_adapters.errors import UpstreamError
    from tranibor_orchestrator.activities.gates import evaluate_gates

    async def unreadable(repo: str, branch: str) -> Any:
        raise UpstreamError("github", "GET ref → 502", status_code=502)

    monkeypatch.setattr(setup.adapters.scm, "head_of", unreadable)
    verdicts = await evaluate_gates(_ids(setup, gates=DIFF_GATES))
    assert all(not v["passed"] and "diff unavailable" in v["detail"] for v in verdicts), verdicts
    assert await _judged(setup) is None


async def test_the_check_runs_carry_the_judged_commit(setup: Fixture) -> None:
    """`tranibor/scope` and `tranibor/evidence` mark the commit the verdict is about, not the one the
    run declared; until 0.32.0 each is posted under its former name too, a branch protection may require
    it (ADR 0226, R9c)."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    scm = setup.adapters.scm
    run_id = await _run(setup, commits=["declared-by-the-run"])
    await _open_pull_request(setup)
    head = await scm.head_of(REPOSITORY, BRANCH)

    await evaluate_gates(
        _ids(setup, run_id=run_id, gates=[{"name": "scope_respected"}, {"name": "evidence_present"}])
    )

    assert [(c["name"], c["sha"]) for c in scm.check_runs] == [
        ("tranibor/scope", head),
        ("tranibor/evidence", head),
    ], "the new names only since 0.34.0 (ADR 0226, R9c)"


async def test_the_checks_of_another_head_say_nothing_of_the_judged_commit(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pull request moved after the head was read: its green checks are another commit's, and
    `ci_green` stays pending instead of passing on them."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    scm = setup.adapters.scm
    await _open_pull_request(setup)
    payload = _ids(setup, gates=[{"name": "ci_green"}])
    [green] = await evaluate_gates(payload)
    assert green["passed"] is True, "the pull request's head is the judged commit: its checks count"

    get_pr = scm.get_pr

    async def a_push_lands_then_the_pull_request_is_read(ref: Any) -> Any:
        scm.push(REPOSITORY, BRANCH)
        return await get_pr(ref)

    monkeypatch.setattr(scm, "get_pr", a_push_lands_then_the_pull_request_is_read)
    [moved] = await evaluate_gates(payload)
    assert moved["passed"] is False and moved["pending"] is True, moved


# ───────────────────────── the merge names the commit that was judged ─────────────────────────


async def test_the_merge_names_the_judged_commit(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import enqueue_merge

    scm = setup.adapters.scm
    ref = await _open_pull_request(setup)
    [green] = await evaluate_gates(_ids(setup, gates=[{"name": "ci_green"}]))
    assert green["passed"] is True
    head = await scm.head_of(REPOSITORY, BRANCH)

    merged = await enqueue_merge(_ids(setup))

    assert merged == {"enqueued": True, "pr_url": ref.url, "sha": head}
    assert scm.merged_at == {(REPOSITORY, ref.number): head}
    assert [(r.repo, r.number) for r in scm.merge_queue] == [(REPOSITORY, ref.number)]


async def test_a_commit_that_lands_after_the_gates_is_not_merged(setup: Fixture) -> None:
    """The gap this story closes: an extra commit after the verdict. The merge names the judged
    commit, the forge refuses it, and the refusal is typed and final — until the gates judge again."""
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import HEAD_MOVED, enqueue_merge

    scm = setup.adapters.scm
    await _open_pull_request(setup)
    gates = [{"name": "ci_green"}, {"name": "scope_respected"}]
    assert all(v["passed"] for v in await evaluate_gates(_ids(setup, gates=gates)))
    judged = await scm.head_of(REPOSITORY, BRANCH)
    unjudged = scm.push(REPOSITORY, BRANCH, OUT_OF_SCOPE)

    for _ in range(2):  # asked again, it is refused again: never a merge without the commit
        with pytest.raises(ApplicationError) as refused:
            await enqueue_merge(_ids(setup))
        assert refused.value.type == HEAD_MOVED and refused.value.non_retryable
        assert judged[:12] in str(refused.value) and unjudged[:12] in str(refused.value)
        assert "Nothing was merged" in str(refused.value)
        assert "Replay the stage" in str(refused.value) and "mark_agent_ready" not in str(refused.value)
    assert scm.merge_queue == [] and scm.merged_at == {}, "nothing unjudged was merged"

    # Judged again, the new head is refused by the guarantee that reads it, and is still not merged.
    again = {v["name"]: v for v in await evaluate_gates(_ids(setup, gates=gates))}
    assert again["scope_respected"]["passed"] is False
    assert again["scope_respected"]["annotations"] == [".github/workflows/release.yml"]


async def test_a_moved_head_that_is_judged_again_is_merged_at_the_new_commit(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import enqueue_merge

    scm = setup.adapters.scm
    ref = await _open_pull_request(setup)
    gates = [{"name": "ci_green"}, {"name": "scope_respected"}]
    await evaluate_gates(_ids(setup, gates=gates))
    later = scm.push(REPOSITORY, BRANCH, IN_SCOPE)
    with pytest.raises(ApplicationError):
        await enqueue_merge(_ids(setup))

    assert all(v["passed"] for v in await evaluate_gates(_ids(setup, gates=gates)))
    await enqueue_merge(_ids(setup))
    assert scm.merged_at == {(REPOSITORY, ref.number): later}


async def test_merging_twice_is_not_a_second_merge(setup: Fixture) -> None:
    """ADR 0008: the activity replayed after its merge went through asks for nothing more."""
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import enqueue_merge

    scm = setup.adapters.scm
    await _open_pull_request(setup)
    await evaluate_gates(_ids(setup, gates=[{"name": "ci_green"}]))

    assert await enqueue_merge(_ids(setup)) == await enqueue_merge(_ids(setup))
    assert len(scm.merge_queue) == 1


async def _recorded(setup: Fixture) -> tuple[str, str | None, bool, list[str] | None]:
    """What the pull request's row says of the merge: state, commit, whether it is dated, changed paths."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import change_set

    async with session_scope() as session:
        [row] = await change_set(session, setup.work_item_id)
        return row.state, row.merged_sha, row.merged_at is not None, row.changed_paths


async def _ready_to_merge(setup: Fixture) -> tuple[Any, str]:
    """A pull request the platform opened after a run whose diff it read, its gates green."""
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import collect_run_artifacts, open_pull_request

    scm = setup.adapters.scm
    scm.set_diff(REPOSITORY, "main", BRANCH, IN_SCOPE)
    run_id = await _run(setup, commits=["c0ffee"])
    assert (await collect_run_artifacts(_ids(setup, run_id=run_id)))["files"] == 2
    await open_pull_request(_ids(setup))
    [ref] = [pr.ref for pr in scm.prs.values()]
    scm.set_checks(ref, "success")
    assert all(v["passed"] for v in await evaluate_gates(_ids(setup, gates=[{"name": "ci_green"}])))
    return ref, await scm.head_of(REPOSITORY, BRANCH)


async def test_the_merge_is_kept_with_its_date_and_the_files_it_changed(setup: Fixture) -> None:
    """ADR 0390 §3: the work items beside it read it, whether or not the forge sends its webhook."""
    from tranibor_software_delivery.source_control import enqueue_merge

    _, head = await _ready_to_merge(setup)
    assert await _recorded(setup) == ("open", None, False, None)

    await enqueue_merge(_ids(setup))

    assert await _recorded(setup) == ("merged", head, True, [path for path, *_ in IN_SCOPE])


async def test_a_merge_the_forge_only_queued_is_not_recorded_as_made(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import enqueue_merge

    await _ready_to_merge(setup)
    setup.adapters.scm.queues_merges = True

    await enqueue_merge(_ids(setup))

    assert await _recorded(setup) == ("open", None, False, None), "its webhook will say when it lands"


async def test_a_merge_that_cannot_be_read_back_is_a_merge_all_the_same(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.errors import UpstreamError
    from tranibor_software_delivery.source_control import enqueue_merge

    ref, head = await _ready_to_merge(setup)

    scm = setup.adapters.scm
    read = scm.get_pr

    async def unreachable_once_merged(asked: Any) -> Any:
        if scm.merged_at:
            raise UpstreamError("scm", "502 Bad Gateway")
        return await read(asked)

    monkeypatch.setattr(scm, "get_pr", unreachable_once_merged)

    assert await enqueue_merge(_ids(setup)) == {"enqueued": True, "pr_url": ref.url, "sha": head}
    assert scm.merged_at == {(REPOSITORY, ref.number): head}
    assert (await _recorded(setup))[0] == "open", "its webhook will say it"


async def test_a_connector_that_cannot_name_a_commit_is_not_asked_to_merge(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0101: a merge the platform cannot hold to the judged commit is refused, not made blind."""
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import MERGE_UNPINNED, enqueue_merge

    scm = setup.adapters.scm
    await _open_pull_request(setup)
    await evaluate_gates(_ids(setup, gates=[{"name": "ci_green"}]))
    asked: list[Any] = []

    async def blind_merge(ref: Any, *args: Any) -> None:
        asked.append(ref)

    monkeypatch.setattr(scm, "capabilities", frozenset())
    monkeypatch.setattr(scm, "enqueue_merge", blind_merge)
    with pytest.raises(ApplicationError) as refused:
        await enqueue_merge(_ids(setup))
    assert refused.value.type == MERGE_UNPINNED and refused.value.non_retryable
    assert "merge_at_commit" in str(refused.value)
    assert asked == [], "the connector was never asked"


async def test_a_merge_transition_without_gates_names_the_head_it_reads(setup: Fixture) -> None:
    """No gate ruled in the state the work item merges from: a verdict given in an earlier state is
    not this merge's. The head is read once, by the merge, and named all the same."""
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import HEAD_MOVED, enqueue_merge

    scm = setup.adapters.scm
    await evaluate_gates(_ids(setup, gates=DIFF_GATES))  # judged in `inbox`, an earlier state
    earlier = await scm.head_of(REPOSITORY, BRANCH)
    ref = await _open_pull_request(setup, state="approved")
    later = scm.push(REPOSITORY, BRANCH, IN_SCOPE)  # a later step wrote: its head is the pull request's

    race = [lambda _ref: scm.push(REPOSITORY, BRANCH)]
    scm.before_merge.extend(race)
    with pytest.raises(ApplicationError) as refused:
        await enqueue_merge(_ids(setup))
    assert refused.value.type == HEAD_MOVED, "a push that races the merge is refused here too"
    assert "Replay the stage" in str(refused.value) and "mark_agent_ready" not in str(refused.value)
    assert scm.merge_queue == []

    scm.before_merge.clear()
    current = await scm.head_of(REPOSITORY, BRANCH)
    merged = await enqueue_merge(_ids(setup))
    assert merged["sha"] == current and current not in (earlier, later)
    assert scm.merged_at == {(REPOSITORY, ref.number): current}


# ───────────────────────── end to end, with a real interpreter ─────────────────────────


async def test_an_extra_commit_after_the_gates_escalates_the_work_item_and_nothing_is_merged(
    setup: Fixture, temporal_env: Any
) -> None:
    """`default-simple` up to its merge: the gates pass, then a commit lands before the merge is asked.
    Nothing is merged and the interpreter does not fail: the work item escalates with a request
    (ADR TRANIBOR-11).
    "Replay the stage" on that same interpreter judges the head as it stands and merges that one."""
    from temporalio import activity
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_software_delivery.source_control import enqueue_merge
    from tranibor_testkit.escalation import requests_of

    scm = setup.adapters.scm
    landed: list[str] = []
    asked: list[dict[str, Any]] = []

    @activity.defn(name="enqueue_merge")
    async def a_commit_lands_then_the_merge_runs(payload: dict[str, Any]) -> dict[str, Any]:
        """Between the last verdict and the merge, once: the commit nobody judged."""
        asked.append(payload)
        if not landed:
            landed.append(scm.push(REPOSITORY, BRANCH, OUT_OF_SCOPE))
        return await enqueue_merge(payload)

    scripted(
        setup.adapters,
        stage_result("spec written", outputs={"size": "M", "risk": "low", "spec_markdown": "## Spec"}),
        stage_result("implemented", artifacts={"branch": BRANCH, "commits": ["fix(orders): credits"]}),
        stage_result("verified"),
    )
    setup.adapters.cd.set_health("billing-api", "Healthy")

    async with worker_with(temporal_env, {"enqueue_merge": a_commit_lands_then_the_merge_runs}):
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal(
            "human_decision", {"approved": True, "decided_by": "augustin", "kind": "approval"}
        )
        await _wait_state(handle, "pr_open")
        judged = await scm.head_of(REPOSITORY, BRANCH)
        scm.set_checks(_pr_ref(setup), "success")
        scm.submit_review(_pr_ref(setup), "marie", "approved")
        for number, event in enumerate(("scm.check.completed", "scm.pr.review_submitted")):
            payload = {"conclusion": "success"} if number == 0 else {"state": "approved"}
            await handle.signal(
                "inbound",
                {"type": event, "source": "github", "delivery_id": f"d{number}", "payload": payload},
            )
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "the work item waits for a person", lambda s: s["pending_request"])

        description = await handle.describe()
        assert description.status is not None and description.status.name == "RUNNING", "not failed: parked"
        assert len(asked) == 1, "the merge is not retried on a head that moved"
        assert scm.merge_queue == [] and scm.merged_at == {}, "nothing unjudged was merged"
        item = await _ticket(setup)
        assert item.state == "needs_human" and item.failure is None
        refused = [r for r in await requests_of(setup) if (r.payload or {}).get("reason") == "head_moved"]
        assert len(refused) == 1 and refused[0].kind == "approval", await requests_of(setup)
        question = refused[0].payload["question"]
        assert "`t-merge`" in question and "Nothing was merged" in question
        assert judged[:12] in question and landed[0][:12] in question
        assert "Replay the stage" in question and "mark_agent_ready" not in question

        # The stray commit is taken back; the same interpreter replays the stage: no stop, no second one.
        scm.push(REPOSITORY, BRANCH, IN_SCOPE)
        current = await scm.head_of(REPOSITORY, BRANCH)
        await handle.signal("control", {"action": "rerun_stage"})
        assert (await asyncio.wait_for(handle.result(), timeout=120))["state"] == "merged"

        assert len(asked) == 2, "the replayed stage merges once more"
        assert scm.merged_at == {(REPOSITORY, _pr_ref(setup).number): current}
        closed = next(r for r in await requests_of(setup) if r.id == refused[0].id)
        assert closed.decision is not None and "superseded" in closed.decision
        history = await handle.fetch_history()

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / "wi-merge-head-moved-escalates-TRANIBOR-11.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")
