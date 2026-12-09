# SPDX-License-Identifier: Apache-2.0
"""A work item's change set on the API (S58-12, ADR 0275 §5): `change_requests` rows read into
`WorkItem.change_set` and `change_set_state`, and the members the narrowing of a fixed scope may no longer
drop (`members_with_change`).

A work item without a pull request answers as before: neither field is in the answer.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

API = "https://github.com/northwind/billing-api"
CLIENT = "https://github.com/Northwind/Client.git"


async def _work_item(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    pid = project["id"]
    await client.put(f"/api/v1/projects/{pid}/connectors/tracker", json={"type": "internal", "config": {}})
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": "T", "start": False})
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _opened(item_id: str, repository: str, url: str, number: int) -> None:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import record_opened

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        await record_opened(
            session,
            org_id=project.org_id,
            project_id=project.id,
            work_item_id=item.id,
            repository=repository,
            url=url,
            branch="feat/1",
            head=None,
            pr_url=f"{url.removesuffix('.git')}/pull/{number}",
            pr_number=number,
        )


async def _state(item_id: str, repository: str, state: str) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import ChangeRequest
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ChangeRequest)
            .where(ChangeRequest.work_item_id == item_id, ChangeRequest.repository == repository)
            .values(state=state)
        )


async def test_the_change_set_is_read_from_its_pull_requests(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _work_item(client, project)
    assert "change_set" not in item and "change_set_state" not in item, "no pull request: as before"

    await _opened(item["id"], "billing-api", API, 7)
    await _opened(item["id"], "client", CLIENT, 3)
    read = (await client.get(f"/api/v1/work-items/{item['id']}")).json()
    assert read["change_set"] == [
        {"workspace": "billing-api", "url": f"{API}/pull/7", "ref": "feat/1", "state": "open"},
        {
            "workspace": "client",
            "url": "https://github.com/Northwind/Client/pull/3",
            "ref": "feat/1",
            "state": "open",
        },
    ]
    assert read["change_set_state"] == "open"
    assert [link["url"] for link in read["links"] if link["rel"] == "change_request"] == [
        f"{API}/pull/7",
        "https://github.com/Northwind/Client/pull/3",
    ], "one link per pull request of the change set (S58-12b)"

    await _state(item["id"], "client", "merged")
    read = (await client.get(f"/api/v1/work-items/{item['id']}")).json()
    assert read["change_set_state"] == "partially_merged"
    listed = (await client.get(f"/api/v1/projects/{project['id']}/work-items")).json()
    (entry,) = [e for e in listed["items"] if e["id"] == item["id"]]
    assert entry["change_set_state"] == "partially_merged", "a list reads it as the detail does"


async def test_a_replayed_pull_request_writes_the_same_row(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import change_set

    item = await _work_item(client, project)
    await _opened(item["id"], "client", CLIENT, 3)
    await _state(item["id"], "client", "merged")
    await _opened(item["id"], "client", CLIENT, 3)
    async with session_scope(orgs="*") as session:
        (row,) = await change_set(session, item["id"])
    assert (row.repo_path, row.pr_number, row.state) == ("northwind/client", 3, "merged"), (
        "one row per member, and a merged member is never reopened"
    )


async def test_the_members_with_a_change_are_its_pull_requests_and_its_pushed_branches(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import members_with_change

    item = await _work_item(client, project)
    async with session_scope(orgs="*") as session:
        assert await members_with_change(session, item["id"]) == []
    await _opened(item["id"], "client", CLIENT, 3)
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.documents = {
            "repositories": {"handbook": {"branch": "feat/1", "head": "abc"}, "client": {"branch": "x"}}
        }
    async with session_scope(orgs="*") as session:
        assert await members_with_change(session, item["id"]) == ["client", "handbook"]


@pytest.mark.parametrize(
    ("states", "whole"),
    [
        ([], None),
        (["open"], "open"),
        (["open", "closed"], "open"),
        (["merged", "merged"], "merged"),
        (["merged", "open"], "partially_merged"),
        (["merged", "closed"], "partially_merged"),
        (["closed", "closed"], "closed"),
    ],
)
def test_the_state_of_a_change_set_is_derived_from_its_members(states: list[str], whole: str | None) -> None:
    from tranibor_api.services.change_requests import change_set_state

    assert change_set_state(states) == whole


@pytest.mark.parametrize(
    "address",
    [CLIENT, "git@github.com:northwind/client.git", "ssh://git@github.com/Northwind/client", "a/b/c"],
)
def test_the_repository_path_is_the_webhooks_own(address: str) -> None:
    from tranibor_api.routers.webhooks import repository_path as webhooks
    from tranibor_api.services.change_requests import repository_path

    assert repository_path(address) == webhooks(address)
