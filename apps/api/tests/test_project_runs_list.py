# SPDX-License-Identifier: Apache-2.0
"""A project's runs in one list (OR-1204A-project-runs, ADR 0265): newest first, paged by the server (ADR
0206), each with the work item it ran for; a trial's runs and those of a marked work item the caller may
not read (ADR 0114) are left out."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import AsyncClient
from tranibor_core.domain import utcnow

from .test_knowledge_rights import _as
from .test_restricted_outputs import MEMBER, READER, STRANGER, _marked


async def _runs(project: dict[str, Any], specs: list[tuple[str, str, str]]) -> None:
    """One work item per key, and runs `(id, key, status)` one second apart, the last the newest."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    start = utcnow() - timedelta(hours=1)
    async with session_scope() as session:
        items: dict[str, str] = {}
        for _, key, _ in specs:
            if key in items:
                continue
            state = "trial" if key.startswith("TRIAL") else "ready"
            item = WorkItem(project_id=project["id"], tracker_key=key, title=f"Title of {key}", state=state)
            session.add(item)
            await session.flush()
            items[key] = item.id
        for index, (run_id, key, status) in enumerate(specs):
            session.add(
                Run(
                    id=run_id,
                    work_item_id=items[key],
                    project_id=project["id"],
                    stage_role="implement",
                    status=status,
                    cost_usd=0.5,
                    created_at=start + timedelta(seconds=index),
                )
            )


async def test_the_runs_of_a_project_come_newest_first_with_their_work_item_page_after_page(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _runs(project, [(f"run-{i:02d}", f"BILL-{i % 3}", "succeeded") for i in range(7)])
    url = f"/api/v1/projects/{project['id']}/runs"
    first = await client.get(url, params={"limit": 4})
    assert first.status_code == 200, first.text
    body = first.json()
    assert [run["id"] for run in body["items"]] == ["run-06", "run-05", "run-04", "run-03"]
    assert body["items"][0]["work_item_key"] == "BILL-0"
    assert body["items"][0]["work_item_title"] == "Title of BILL-0"
    assert body["items"][0]["project_slug"] == project["slug"]
    assert body["meta"]["has_more"] is True
    rest = await client.get(url, params={"limit": 4, "cursor": body["meta"]["next_cursor"]})
    assert [run["id"] for run in rest.json()["items"]] == ["run-02", "run-01", "run-00"]
    assert rest.json()["meta"]["has_more"] is False


async def test_the_list_is_narrowed_by_status_and_leaves_a_trial_out(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _runs(
        project,
        [
            ("run-ok", "BILL-1", "succeeded"),
            ("run-ko", "BILL-1", "failed"),
            ("run-trial", "TRIAL-1", "failed"),
        ],
    )
    url = f"/api/v1/projects/{project['id']}/runs"
    assert [run["id"] for run in (await client.get(url)).json()["items"]] == ["run-ko", "run-ok"]
    failed = await client.get(url, params={"status": "failed"})
    assert [run["id"] for run in failed.json()["items"]] == ["run-ko"]
    assert (await client.get(url, params={"status": "done"})).status_code == 422
    for params in ({"cursor": "not-a-cursor"}, {"limit": 201}, {"limit": 0}):
        assert (await client.get(url, params=params)).status_code == 422, params


async def test_a_marked_work_item_s_runs_are_listed_only_to_its_readers(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    item = await _marked(client, project)
    url = f"/api/v1/projects/{project['id']}/runs"
    async with _as(client, STRANGER, **MEMBER) as stranger:
        assert (await stranger.get(url)).json()["items"] == []
    async with _as(client, READER, **MEMBER) as reader:
        assert [run["id"] for run in (await reader.get(url)).json()["items"]] == [item["run"]]


async def test_a_stranger_to_the_project_reads_none_of_its_runs(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _runs(project, [("run-1", "BILL-1", "succeeded")])
    async with _as(client, "outsider@northwind.dev", projects={}) as outsider:
        refused = await outsider.get(f"/api/v1/projects/{project['id']}/runs")
        assert refused.status_code in (403, 404)
