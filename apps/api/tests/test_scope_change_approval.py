"""A granted scope change reaches the work item and the asking run (#3262).

An agent asks for a path outside its scope. Under `scope.auto_grant_max_files` the API grants it; above,
it files a `scope_change` request a person approves. The approval used to change nothing: the next run of
the stage read the work item's `allowed_paths`, unchanged, asked for the same path again, and the work
item looped. An automatic grant widened the run's row but not the `StageInput` its runner reads, so the
end-of-run scope check reverted the granted change.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from httpx import AsyncClient

from .test_human_task import _waiting_work_item

POLICY = """apiVersion: tranibor/v1
kind: Policy
metadata: {{ name: scoped, version: 1 }}
scope:
  auto_grant_max_files: {auto}
  deny_paths: [".github/workflows/**"]
"""


def _stage_input(run_id: str, allowed_paths: list[str]) -> dict[str, Any]:
    from tranibor_contracts import schemas_dir

    document = json.loads(Path(schemas_dir() / "examples" / "stage-input.example.json").read_text())
    return {**document, "run_id": run_id, "allowed_paths": allowed_paths}


async def _policy(client: AsyncClient, pid: str, *, auto: int) -> None:
    put = await client.put(f"/api/v1/projects/{pid}/policy", json={"yaml": POLICY.format(auto=auto)})
    assert put.status_code == 200, put.text


async def _asking(client: AsyncClient, pid: str, paths: list[str]) -> tuple[str, str, str]:
    """A work item scoped to `src/a.py`, its open run, and the `scope_change` request that run filed:
    (work item, run, request)."""
    from tranibor_api.db.models import HumanRequest, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    ticket = await _waiting_work_item(client, pid, kind="approval")
    async with session_scope() as session:
        item = await session.get(WorkItem, ticket["id"])
        assert item is not None
        item.allowed_paths = ["src/a.py"]
        run = Run(
            work_item_id=item.id,
            project_id=pid,
            stage_role="implement",
            transition_id="t-badge",
            status="running",
            allowed_paths=["src/a.py"],
        )
        session.add(run)
        await session.flush()
        run.stage_input = _stage_input(run.id, ["src/a.py"])
        request = HumanRequest(
            work_item_id=item.id,
            project_id=pid,
            transition_id="t-badge",
            kind="scope_change",
            payload={"paths": paths, "justification": "the section lives there", "run_id": run.id},
            requested_at=utcnow(),
        )
        session.add(request)
        await session.flush()
        return item.id, run.id, request.id


async def _scopes(item_id: str, run_id: str) -> tuple[list[str], list[str], list[str]]:
    """The work item's allowed paths, the run's, and its `StageInput`'s."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        run = await session.get(Run, run_id)
        assert item is not None and run is not None
        return (
            list(item.allowed_paths),
            list(run.allowed_paths),
            list((run.stage_input or {})["allowed_paths"]),
        )


async def test_an_approved_scope_change_widens_the_work_items_scope(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import FakeTemporal, get_temporal

    item_id, run_id, request_id = await _asking(client, project["id"], ["README.md", "src/a.py"])

    approved = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": request_id}
    )

    assert approved.status_code == 202, approved.text
    item_scope, run_scope, input_scope = await _scopes(item_id, run_id)
    assert item_scope == ["src/a.py", "README.md"], "the next run of the stage writes under it"
    assert run_scope == input_scope == ["src/a.py", "README.md"], "the open run reads it again"
    async with session_scope() as session:
        row = await session.get(HumanRequest, request_id)
        assert row is not None and row.decision is not None
        assert row.decision["granted_paths"] == ["README.md", "src/a.py"]
    temporal = get_temporal()
    assert isinstance(temporal, FakeTemporal)
    delivered = [payload for _, name, payload in temporal.signals if name == "human_decision"]
    assert delivered and delivered[-1]["granted_paths"] == ["README.md", "src/a.py"]


async def test_approving_twice_the_same_path_adds_it_once(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = project["id"]
    item_id, run_id, first = await _asking(client, pid, ["README.md"])
    assert (
        await client.post(
            f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": first}
        )
    ).status_code == 202

    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        again = HumanRequest(
            work_item_id=item_id,
            project_id=pid,
            transition_id="t-badge",
            kind="scope_change",
            payload={"paths": ["README.md"], "run_id": run_id},
            requested_at=utcnow(),
        )
        session.add(again)
        await session.flush()
        second = again.id
    assert (
        await client.post(
            f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": second}
        )
    ).status_code == 202

    item_scope, run_scope, _ = await _scopes(item_id, run_id)
    assert item_scope == run_scope == ["src/a.py", "README.md"]


async def test_a_rejected_scope_change_changes_nothing(client: AsyncClient, project: dict[str, Any]) -> None:
    item_id, run_id, request_id = await _asking(client, project["id"], ["README.md"])

    rejected = await client.post(
        f"/api/v1/work-items/{item_id}/decisions",
        json={"kind": "reject", "request_id": request_id, "reason": "not in this ticket"},
    )

    assert rejected.status_code == 202, rejected.text
    assert await _scopes(item_id, run_id) == (["src/a.py"], ["src/a.py"], ["src/a.py"])


async def test_an_approval_never_grants_a_path_the_policy_denies(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The payload is the agent's: the decision reads `scope.deny_paths` again, whatever it says."""
    await _policy(client, project["id"], auto=0)
    item_id, run_id, request_id = await _asking(
        client, project["id"], [".github/workflows/ci.yml", "README.md"]
    )

    approved = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": request_id}
    )

    assert approved.status_code == 202, approved.text
    item_scope, run_scope, input_scope = await _scopes(item_id, run_id)
    assert item_scope == run_scope == input_scope == ["src/a.py", "README.md"]


async def test_an_approval_after_the_run_ended_leaves_that_runs_record(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """A closed run's scope is what it ran under: only the work item's widens, for the next run."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    item_id, run_id, request_id = await _asking(client, project["id"], ["README.md"])
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.status = "failed"

    approved = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": request_id}
    )

    assert approved.status_code == 202, approved.text
    assert await _scopes(item_id, run_id) == (["src/a.py", "README.md"], ["src/a.py"], ["src/a.py"])


async def test_an_automatic_grant_reaches_the_stage_input_the_runner_reads(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The runner reads its `StageInput` again before the scope check: the grant is in it."""
    from tranibor_api.security import mint_run_token

    await _policy(client, project["id"], auto=1)
    item_id, run_id, _ = await _asking(client, project["id"], ["unused.md"])
    token = mint_run_token(run_id, project_slug="billing-api", work_item_key="any", ttl_minutes=30)
    headers = {"Authorization": f"Bearer {token}"}

    granted = await client.post(
        f"/api/v1/internal/runs/{run_id}/scope-change",
        headers=headers,
        json={"paths": ["README.md"], "justification": "the section lives there"},
    )

    assert granted.json()["decision"] == "granted", granted.text
    fetched = await client.get(f"/api/v1/internal/runs/{run_id}/input", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["allowed_paths"] == ["src/a.py", "README.md"]
    assert await _scopes(item_id, run_id) == (["src/a.py", "README.md"],) * 3


async def test_asking_again_before_an_answer_joins_the_open_request(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """Two asks a second apart used to file two rows of the same step and kind; the interpreter's
    `create_human_request` then failed at every retry ("Multiple rows were found")."""
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    await _policy(client, project["id"], auto=0)
    item_id, run_id, request_id = await _asking(client, project["id"], ["README.md"])
    token = mint_run_token(run_id, project_slug="billing-api", work_item_key="any", ttl_minutes=30)
    headers = {"Authorization": f"Bearer {token}"}

    for paths, why in ((["README.md"], "the section"), (["docs/guide.md", "README.md"], "the guide")):
        asked = await client.post(
            f"/api/v1/internal/runs/{run_id}/scope-change",
            headers=headers,
            json={"paths": paths, "justification": why},
        )
        assert asked.json()["decision"] == "pending", asked.text

    async with session_scope() as session:
        rows = list(
            (
                await session.execute(
                    select(HumanRequest).where(
                        HumanRequest.work_item_id == item_id, HumanRequest.decided_at.is_(None)
                    )
                )
            ).scalars()
        )
    scope_rows = [row for row in rows if row.kind == "scope_change"]
    assert [row.id for row in scope_rows] == [request_id], "one open request per step"
    assert scope_rows[0].payload["paths"] == ["README.md", "docs/guide.md"]
    assert scope_rows[0].payload["run_id"] == run_id
    assert "the guide" in scope_rows[0].payload["justification"]


async def test_a_decision_on_a_request_its_run_left_behind_is_refused(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """#3492: it used to answer 202 and move nothing. The request of a run that ended is superseded."""
    from tranibor_api.db.models import Project, Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.pending_requests import end_run_requests

    item_id, run_id, request_id = await _asking(client, project["id"], ["README.md"])
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        owner = await session.get(Project, project["id"])
        assert run is not None and owner is not None
        run.status = "failed"
        await end_run_requests(session, run, owner)

    refused = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": request_id}
    )

    assert refused.status_code == 409, refused.text
    assert "already been decided" in refused.text
    assert await _scopes(item_id, run_id) == (["src/a.py"], ["src/a.py"], ["src/a.py"])
