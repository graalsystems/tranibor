# SPDX-License-Identifier: Apache-2.0
"""A change of several repositories merges in order and stops at its first refusal (S58-14, ADR 0275 §7).

The scene's project holds its primary, `billing-api`, and the repositories `client` and `sdk`; the work
item's pull requests are open on each member it changed, green and approved, and its gates judged each
member's head (ADR 0171). The merge takes them one by one, in `delivery.merge_order` (by default the
secondaries as declared, the primary last), each at the commit judged on its repository. The first refusal
stops it: a merged member is never reverted, the change set is `partially_merged` and the work item
escalates naming what merged and what did not; started again, the members merged are skipped. A forge's
merge queue makes the merge `pending` and the interpreter asks again until the member lands. A work item of
one repository merges exactly as it did.
"""

from __future__ import annotations

import asyncio
import base64
import json
import pathlib
from datetime import timedelta
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError
from tranibor_contracts.delivery import RepoConfig
from tranibor_testkit.escalation import requests_of
from tranibor_testkit.interpreter import start
from tranibor_testkit.interpreter import ticket as _ticket
from tranibor_testkit.interpreter import wait_state as _wait_state
from tranibor_testkit.interpreter import wait_until as _wait_until
from tranibor_testkit.orchestrator import Fixture, recording_history

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[4] / "tests" / "replay" / "histories"
PRIMARY = "northwind/billing-api"
CLIENT = "northwind/client"
SDK = "northwind/sdk"
BRANCH = f"{RepoConfig.model_fields['branch_prefix'].default}123"  # the default prefix
CLIENT_MEMBER = {"name": "client", "url": "https://github.com/northwind/client.git", "default_branch": "main"}
SDK_MEMBER = {"name": "sdk", "url": "https://github.com/northwind/sdk.git", "default_branch": "main"}
#: What `t-merge` of `default-simple` asks, on the whole change.
MERGE_GATES = [
    {"name": "ci_green"},
    {"name": "review_approved"},
    {"name": "scans_ok"},
    {"name": "no_secrets"},
    {"name": "scope_respected", "params": {"over": "work_item"}},
]
MARKER = "change-set-merge"


def _ids(setup: Fixture, **extra: Any) -> dict[str, Any]:
    return {"project_id": setup.project_id, "work_item_id": setup.work_item_id, **extra}


async def _change_set(
    setup: Fixture,
    *,
    members: list[dict[str, Any]] | None = None,
    merge_order: list[str] | None = None,
    state: str = "pr_open",
) -> dict[str, Any]:
    """The project holds `members` beside its primary; the work item's pull requests open, one per member,
    green and approved, the work item waiting in `state`. Returns the pull requests by repository."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_software_delivery.source_control import open_pull_request

    members = [CLIENT_MEMBER] if members is None else members
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert project is not None and item is not None
        delivery = dict(project.config["delivery"])
        delivery["repositories"] = members
        if merge_order is not None:
            delivery["merge_order"] = merge_order
        project.config = {**project.config, "delivery": delivery}
        item.allowed_paths = ["billing-api/src/**", "billing-api/tests/**", "client/src/**", "sdk/src/**"]
    scm = setup.adapters.scm
    for member in members:
        scm.set_diff(f"northwind/{member['name']}", "main", BRANCH, [("src/api.ts", 4, 1)])
    await open_pull_request(_ids(setup))
    found = {pr.ref.repo: pr.ref for pr in scm.prs.values()}
    for ref in found.values():
        scm.set_checks(ref, "success")
        scm.submit_review(ref, "marie", "approved")
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.state = state
    return found


async def _judge(setup: Fixture) -> dict[str, str]:
    """The merge transition's gates, as the interpreter asks them: each member's head judged."""
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_orchestrator.activities.judged import judged_commits

    verdicts = await evaluate_gates(_ids(setup, gates=MERGE_GATES))
    assert all(v["passed"] for v in verdicts), verdicts
    return judged_commits(await _ticket(setup))


async def _rows(setup: Fixture) -> dict[str, tuple[str, str | None]]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import change_set

    async with session_scope() as session:
        return {
            row.repository: (row.state, row.merged_sha)
            for row in await change_set(session, setup.work_item_id)
        }


async def _set_state(setup: Fixture) -> str | None:
    from tranibor_api.services.change_requests import change_set_state

    return change_set_state([state for state, _ in (await _rows(setup)).values()])


def _asked(scm: Any) -> list[str]:
    """Every repository the forge is asked to merge, in order (a retry included)."""
    asked: list[str] = []
    scm.before_merge.append(lambda ref: asked.append(ref.repo))
    return asked


# ───────────────────────── the order ─────────────────────────


async def test_two_members_merge_in_order_the_primary_last(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import enqueue_merge

    prs = await _change_set(setup)
    judged = await _judge(setup)
    scm = setup.adapters.scm

    answer = await enqueue_merge(_ids(setup))

    assert [ref.repo for ref in scm.merge_queue] == [CLIENT, PRIMARY], "the secondary first, the primary last"
    assert scm.merged_at == {
        (CLIENT, prs[CLIENT].number): judged[CLIENT],
        (PRIMARY, prs[PRIMARY].number): judged[PRIMARY],
    }
    assert judged[CLIENT] != judged[PRIMARY], "each member at the commit judged on its own repository"
    assert await _rows(setup) == {
        "billing-api": ("merged", judged[PRIMARY]),
        "client": ("merged", judged[CLIENT]),
    }
    assert await _set_state(setup) == "merged"
    assert answer == {
        "enqueued": True,
        "pr_url": prs[PRIMARY].url,
        "sha": judged[PRIMARY],
        "change_set": [
            {"repository": "client", "sha": judged[CLIENT]},
            {"repository": "billing-api", "sha": judged[PRIMARY]},
        ],
    }


async def test_each_member_keeps_when_it_merged_and_what_it_changed_in_its_repository(setup: Fixture) -> None:
    """ADR 0390 §3: the diff of a scope of several names its repositories; a member keeps its own paths."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import change_set
    from tranibor_software_delivery.source_control import enqueue_merge
    from tranibor_testkit.orchestrator import stage_result

    await _change_set(setup)
    diff = [{"path": "billing-api/src/a.py"}, {"path": "client/src/api.ts"}]
    result = stage_result("implemented", artifacts={"reports": {"diff_files": json.dumps(diff)}})
    async with session_scope() as session:
        session.add(
            Run(
                id=f"{setup.work_item_id}-t-implement-1",
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                transition_id="t-implement",
                stage_role="implement",
                attempt=1,
                status="succeeded",
                result=result.model_dump(mode="json", by_alias=True),
            )
        )
    await _judge(setup)

    await enqueue_merge(_ids(setup))

    async with session_scope() as session:
        rows = await change_set(session, setup.work_item_id)
        assert all(row.merged_at is not None for row in rows)
        assert {row.repository: row.changed_paths for row in rows} == {
            "billing-api": ["src/a.py"],
            "client": ["src/api.ts"],
        }


async def test_merge_order_is_honoured_and_the_members_it_leaves_out_follow_in_the_default_order(
    setup: Fixture,
) -> None:
    from tranibor_software_delivery.source_control import enqueue_merge

    await _change_set(setup, members=[CLIENT_MEMBER, SDK_MEMBER], merge_order=["billing-api"])
    await _judge(setup)

    await enqueue_merge(_ids(setup))

    assert [ref.repo for ref in setup.adapters.scm.merge_queue] == [PRIMARY, CLIENT, SDK]


async def test_the_default_order_is_the_secondaries_as_declared_then_the_primary() -> None:
    from tranibor_contracts.delivery import ProjectDelivery
    from tranibor_software_delivery.source_control import _merge_order

    delivery = ProjectDelivery.model_validate(
        {
            "repo": {"url": "https://github.com/northwind/billing-api.git"},
            "repositories": [SDK_MEMBER, CLIENT_MEMBER],
        }
    )

    class Row:
        def __init__(self, repository: str) -> None:
            self.repository = repository

    rows: Any = [Row("billing-api"), Row("client"), Row("sdk")]
    assert [r.repository for r in _merge_order(delivery, rows)] == ["sdk", "client", "billing-api"]
    ordered = delivery.model_copy(update={"merge_order": ["client"]})
    assert [r.repository for r in _merge_order(ordered, rows)] == ["client", "sdk", "billing-api"]


# ───────────────────────── the first refusal stops the change ─────────────────────────


async def test_a_moved_head_on_the_second_member_stops_the_change_and_the_first_stays_merged(
    setup: Fixture,
) -> None:
    from tranibor_software_delivery.source_control import PARTIALLY_MERGED, enqueue_merge

    prs = await _change_set(setup)
    judged = await _judge(setup)
    scm = setup.adapters.scm
    moved = scm.push(PRIMARY, BRANCH)  # a commit nobody judged lands on the primary's branch

    with pytest.raises(ApplicationError) as refused:
        await enqueue_merge(_ids(setup))

    assert refused.value.type == PARTIALLY_MERGED and refused.value.non_retryable
    message = str(refused.value)
    assert "stopped at `billing-api`" in message and moved[:12] in message and judged[PRIMARY][:12] in message
    assert f"Merged, and never reverted: `client` at {judged[CLIENT][:12]} ({prs[CLIENT].url})" in message
    assert f"Not merged: `billing-api` ({prs[PRIMARY].url})" in message
    assert scm.merged_at == {(CLIENT, prs[CLIENT].number): judged[CLIENT]}, "nothing unjudged was merged"
    assert await _rows(setup) == {"billing-api": ("open", None), "client": ("merged", judged[CLIENT])}
    assert await _set_state(setup) == "partially_merged"


async def test_a_retry_after_a_partial_merge_never_merges_the_first_member_again(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import enqueue_merge

    prs = await _change_set(setup)
    first = await _judge(setup)
    scm = setup.adapters.scm
    scm.push(PRIMARY, BRANCH)
    with pytest.raises(ApplicationError):
        await enqueue_merge(_ids(setup))
    asked = _asked(scm)

    again = await _judge(setup)  # started again: the gates judge the primary's new head
    answer = await enqueue_merge(_ids(setup))
    assert asked == [PRIMARY], "the member merged is skipped: the forge is not asked again"
    assert await enqueue_merge(_ids(setup)) == answer, "and a replay of the whole merge asks nothing more"

    assert asked == [PRIMARY]
    assert again[CLIENT] == first[CLIENT] and again[PRIMARY] != first[PRIMARY]
    assert scm.merged_at == {
        (CLIENT, prs[CLIENT].number): first[CLIENT],
        (PRIMARY, prs[PRIMARY].number): again[PRIMARY],
    }
    assert await _set_state(setup) == "merged"


async def test_a_refusal_on_the_first_member_is_the_one_of_a_single_repository(setup: Fixture) -> None:
    """Nothing merged: the change set is not partially merged, and the refusal is the one a work item of
    one repository gets on a moved head (ADR 0171), naming the member."""
    from tranibor_software_delivery.source_control import HEAD_MOVED, enqueue_merge

    prs = await _change_set(setup)
    await _judge(setup)
    scm = setup.adapters.scm
    scm.push(CLIENT, BRANCH)

    with pytest.raises(ApplicationError) as refused:
        await enqueue_merge(_ids(setup))

    assert refused.value.type == HEAD_MOVED and refused.value.non_retryable
    assert "`client`" in str(refused.value) and prs[CLIENT].url in str(refused.value)
    assert "Nothing was merged" in str(refused.value)
    assert "Replay the stage" in str(refused.value) and "mark_agent_ready" not in str(refused.value)
    assert scm.merged_at == {} and await _set_state(setup) == "open"


async def test_a_forge_that_refuses_the_second_member_stops_the_change(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A conflict (4xx) after a member merged stops the change; a 5xx is raised as it is, retried, and the
    member merged is skipped on the retry."""
    from tranibor_adapters.errors import UpstreamError
    from tranibor_software_delivery.source_control import PARTIALLY_MERGED, enqueue_merge

    await _change_set(setup)
    await _judge(setup)
    scm = setup.adapters.scm
    real = scm.enqueue_merge
    answers = [UpstreamError("github", "PUT merge → 502", status_code=502)]

    async def refusing(ref: Any, sha: str) -> None:
        if ref.repo == PRIMARY and answers:
            raise answers.pop(0)
        await real(ref, sha)

    monkeypatch.setattr(scm, "enqueue_merge", refusing)
    with pytest.raises(UpstreamError):
        await enqueue_merge(_ids(setup))
    assert await _set_state(setup) == "partially_merged", "the member merged is recorded before the retry"

    answers.append(UpstreamError("github", "PUT merge → 405 Pull Request is not mergeable", status_code=405))
    with pytest.raises(ApplicationError) as refused:
        await enqueue_merge(_ids(setup))
    assert refused.value.type == PARTIALLY_MERGED
    assert "the forge refused to merge" in str(refused.value) and "405" in str(refused.value)
    assert [ref.repo for ref in scm.merge_queue] == [CLIENT], "the client is merged once"


# ───────────────────────── a merge queue ─────────────────────────


async def test_a_member_the_merge_queue_holds_is_pending_and_the_next_waits_for_it(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import enqueue_merge

    prs = await _change_set(setup)
    judged = await _judge(setup)
    scm = setup.adapters.scm
    scm.queues_merges = True

    held = await enqueue_merge(_ids(setup))
    assert held["pending"] is True and held["waiting"] == "client" and held["merged"] == []
    assert "the merge queue holds `client`" in held["detail"]
    assert [ref.repo for ref in scm.merge_queue] == [CLIENT], "the primary waits for the client to land"
    assert await enqueue_merge(_ids(setup)) == held, "asked again, still in the queue"

    scm.merge(prs[CLIENT])  # the queue lands the client
    held = await enqueue_merge(_ids(setup))
    assert held["waiting"] == "billing-api" and held["merged"] == ["client"]
    scm.merge(prs[PRIMARY])
    done = await enqueue_merge(_ids(setup))
    assert "pending" not in done and done["sha"] == judged[PRIMARY]
    assert await _rows(setup) == {
        "billing-api": ("merged", judged[PRIMARY]),
        "client": ("merged", judged[CLIENT]),
    }


# ───────────────────────── one repository: exactly as before ─────────────────────────


async def test_a_work_item_of_one_repository_asks_the_forge_what_it_asked_before(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The snapshot of the forge calls of a merge of one repository: one merge, at the judged commit, and
    nothing recorded in a change set."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import enqueue_merge

    scm = setup.adapters.scm
    ref = await scm.open_pr(PRIMARY, BRANCH, "main", "fix: credits", "body", False)
    scm.set_checks(ref, "success")
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.pr_url, item.state = ref.url, "pr_open"
    await evaluate_gates(_ids(setup, gates=[{"name": "ci_green"}]))
    head = await scm.head_of(PRIMARY, BRANCH)
    calls: list[tuple[Any, ...]] = []
    inside: list[str] = []  # a call the fake forge makes to itself is not the activity's
    for name in ("enqueue_merge", "get_pr", "head_of", "branch_exists", "open_pr", "update_pr"):
        real = getattr(scm, name)

        async def recorded(*args: Any, _name: str = name, _real: Any = real) -> Any:
            if not inside:
                calls.append((_name, *[(a.repo, a.number) if hasattr(a, "number") else a for a in args]))
            inside.append(_name)
            try:
                return await _real(*args)
            finally:
                inside.pop()

        monkeypatch.setattr(scm, name, recorded)

    assert await enqueue_merge(_ids(setup)) == {"enqueued": True, "pr_url": ref.url, "sha": head}
    assert calls == [("enqueue_merge", (PRIMARY, ref.number), head)]
    assert await _rows(setup) == {}


# ───────────────────────── end to end, with a real interpreter ─────────────────────────


def _markers(history: Any) -> set[str]:
    """The patch ids a history asked for."""
    return {
        json.loads(base64.b64decode(payload["data"]))["id"]
        for event in json.loads(history.to_json())["events"]
        if event["eventType"] == "EVENT_TYPE_MARKER_RECORDED"
        for payload in event["markerRecordedEventAttributes"]["details"]
        .get("patch-data", {})
        .get("payloads", [])
    }


async def _record(history: Any, name: str) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / name
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_a_change_stopped_after_its_first_member_escalates_naming_both_then_merges_the_rest(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """`default-simple` from `pr_open`: the client merges, a commit lands on the primary's branch before its
    merge, the work item escalates naming what merged and what did not; the change set is
    `partially_merged`. Started again from `pr_open`, the primary's new head is judged and merged, and the
    client is not merged twice."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    prs = await _change_set(setup)
    scm = setup.adapters.scm
    landed: list[str] = []

    def a_commit_lands_on_the_primary(ref: Any) -> None:
        if ref.repo == PRIMARY and not landed:
            landed.append(scm.push(PRIMARY, BRANCH))

    scm.before_merge.append(a_commit_lands_on_the_primary)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "the work item waits for a person", lambda s: s["pending_request"])
        asked = [d for d in await requests_of(setup) if (d.payload or {}).get("reason") == "partially_merged"]
        assert asked, await requests_of(setup)
        question = asked[0].payload["question"]
        assert "`t-merge` merged part of the change" in question
        assert "Merged, and never reverted: `client`" in question and prs[CLIENT].url in question
        assert f"Not merged: `billing-api` ({prs[PRIMARY].url})" in question
        assert (await _rows(setup))["client"][0] == "merged" and await _set_state(setup) == "partially_merged"
        assert [ref.repo for ref in scm.merge_queue] == [CLIENT]
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()
    assert MARKER in _markers(history)
    await _record(history, "wi-change-set-partially-merged-S58-14.json")

    async with session_scope() as session:  # a person settles the primary, and starts it again
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.state = "pr_open"
    asked_again = _asked(scm)
    async with worker_factory():
        restarted = await start(temporal_env, setup)
        assert (await restarted.result())["state"] == "merged"
    assert asked_again == [PRIMARY], "the client, merged, is skipped"
    assert [ref.repo for ref in scm.merge_queue] == [CLIENT, PRIMARY]
    assert await _set_state(setup) == "merged"


async def test_a_head_that_moved_on_the_first_member_escalates_with_nothing_merged(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """`default-simple` from `pr_open`: a commit lands on the client's branch, the first member, before its
    merge. Nothing merged, so it is not `partially_merged`: the work item escalates as a work item of one
    repository does (ADR TRANIBOR-11), the question names the member, and no member is merged."""
    await _change_set(setup)
    scm = setup.adapters.scm
    landed: list[str] = []

    def a_commit_lands_on_the_client(ref: Any) -> None:
        if ref.repo == CLIENT and not landed:
            landed.append(scm.push(CLIENT, BRANCH))

    scm.before_merge.append(a_commit_lands_on_the_client)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "the work item waits for a person", lambda s: s["pending_request"])
        requests = await requests_of(setup)
        assert not [d for d in requests if (d.payload or {}).get("reason") == "partially_merged"], requests
        asked = [d for d in requests if (d.payload or {}).get("reason") == "head_moved"]
        assert len(asked) == 1, requests
        question = asked[0].payload["question"]
        assert "`client`" in question and "Nothing was merged" in question
        assert "Replay the stage" in question and "mark_agent_ready" not in question
        assert scm.merge_queue == [] and scm.merged_at == {}, "no member is merged"
        assert set((await _rows(setup)).values()) == {("open", None)}
        await handle.signal("control", {"action": "stop"})
        await handle.result()


async def test_a_member_held_by_the_merge_queue_is_polled_until_it_lands(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The forge queues every merge: the interpreter asks again every few minutes, the primary merges once
    the client landed, and the work item is `merged` only then."""
    prs = await _change_set(setup)
    scm = setup.adapters.scm
    scm.queues_merges = True
    asked: list[str] = []

    def the_queue_lands_on_the_next_ask(ref: Any) -> None:
        if ref.repo in asked:
            scm.merge(ref)
        asked.append(ref.repo)

    scm.before_merge.append(the_queue_lands_on_the_next_ask)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_until(handle, "the client is queued", lambda s: CLIENT in asked)
        assert (await _ticket(setup)).state == "pr_open", "not merged while the queue holds a member"
        for _ in range(10):
            if (await _ticket(setup)).state == "merged":
                break
            await temporal_env.sleep(timedelta(minutes=5))
            await asyncio.sleep(0.2)
        assert (await handle.result())["state"] == "merged"
        history = await handle.fetch_history()
    assert asked == [CLIENT, CLIENT, PRIMARY, PRIMARY], "each member asked until it landed, in order"
    assert all(scm.prs[(ref.repo, ref.number)].merged for ref in prs.values())
    assert MARKER in _markers(history)
    await _record(history, "wi-change-set-merge-queue-S58-14.json")


async def test_a_work_item_of_one_repository_merges_without_the_marker(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The history of a merge of one repository asks for no new marker: it is the history it was."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    scm = setup.adapters.scm
    ref = await scm.open_pr(PRIMARY, BRANCH, "main", "fix: credits", "body", False)
    scm.set_checks(ref, "success")
    scm.submit_review(ref, "marie", "approved")
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.pr_url, item.state = ref.url, "pr_open"
    async with worker_factory():
        handle = await start(temporal_env, setup)
        assert (await handle.result())["state"] == "merged"
        history = await handle.fetch_history()
    assert [r.repo for r in scm.merge_queue] == [PRIMARY]
    assert MARKER not in _markers(history)


@pytest.mark.parametrize(
    "name", ["wi-change-set-partially-merged-S58-14.json", "wi-change-set-merge-queue-S58-14.json"]
)
async def test_the_archived_histories_took_the_new_path(name: str) -> None:
    """`tests/replay` replays both against the code of today; each asked for the marker, so each proves the
    new path replays, not only the old one."""
    from temporalio.client import WorkflowHistory

    payload = json.loads((HISTORIES / name).read_text(encoding="utf-8"))
    assert MARKER in _markers(WorkflowHistory.from_json(payload.get("workflowId", name), payload))
