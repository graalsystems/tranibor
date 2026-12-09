"""A work item names several repositories, on the API (S58-08, ADR 0275 §1-2).

The project of the scene holds `billing-api` (its primary) and `diamctl`. `fields.repository` is a name or
a list of names, checked at birth and on `PATCH`; the work item's page lists its scope, its lead first. A
fixed scope widens freely, and drops a repository only while the work item holds no pushed branch and no
pull request there (409 `narrowing_removes`).
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

DIAMCTL = {"name": "diamctl", "url": "https://github.com/northwind/diamctl.git"}


async def _two_repositories(client: AsyncClient, project: dict[str, Any], **delivery: Any) -> str:
    pid = str(project["id"])
    section = {**project["config"]["delivery"], "repositories": [DIAMCTL], **delivery}
    saved = await client.patch(
        f"/api/v1/projects/{pid}", json={"config": {**project["config"], "delivery": section}}
    )
    assert saved.status_code == 200, saved.text
    return pid


async def _file(client: AsyncClient, pid: str, **fields: Any) -> Any:
    return await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "Rename the tenant field", "start": False, "fields": fields},
    )


async def _set(item_id: str, *, documents: dict[str, Any] | None = None, pr_url: str | None = None) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        if documents is not None:
            item.documents = {**(item.documents or {}), **documents}
        if pr_url is not None:
            item.pr_url = pr_url


async def _documents(item_id: str) -> dict[str, Any]:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        return dict(item.documents or {})


async def test_a_list_of_repositories_is_taken_at_birth_and_the_page_lists_them_lead_first(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = await _two_repositories(client, project)
    both = await _file(client, pid, repository=["diamctl", "billing-api"])
    assert both.status_code == 201, both.text
    assert both.json()["fields"]["repository"] == ["diamctl", "billing-api"], "kept as written"
    assert both.json()["workspaces"] == ["billing-api", "diamctl"], "the primary leads when it is a member"
    assert both.json()["workspace"] == "billing-api"

    one = (await _file(client, pid, repository="diamctl")).json()
    assert one["workspaces"] == ["diamctl"] and one["workspace"] == "diamctl", "a string is one repository"
    default = (await _file(client, pid)).json()
    assert default["workspaces"] == ["billing-api", "diamctl"], "absent: every repository (`all`)"
    listed = await client.get(f"/api/v1/projects/{pid}/work-items")
    assert {i["id"]: i["workspaces"] for i in listed.json()["items"]}[default["id"]] == [
        "billing-api",
        "diamctl",
    ]


async def test_a_project_that_keeps_its_work_items_on_the_primary_lists_the_primary_alone(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = await _two_repositories(client, project, work_item_scope="primary")
    assert (await _file(client, pid)).json()["workspaces"] == ["billing-api"]


async def test_a_project_with_one_repository_lists_it(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _file(client, str(project["id"]))
    assert item.status_code == 201, item.text
    assert item.json()["workspaces"] == ["billing-api"] and item.json()["workspace"] == "billing-api"


async def test_a_list_with_an_unknown_member_is_refused_at_birth_and_on_patch(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = await _two_repositories(client, project)
    refused = await _file(client, pid, repository=["diamctl", "diamclt"])
    assert refused.status_code == 422, refused.text
    assert "`diamclt` is not a repository" in refused.text
    assert refused.json()["errors"][0]["loc"] == ["fields", "repository"]

    item = (await _file(client, pid)).json()
    patched = await client.patch(
        f"/api/v1/work-items/{item['id']}", json={"fields": {"repository": ["x", "diamctl"]}}
    )
    assert patched.status_code == 422, patched.text
    assert "`x` is not a repository" in patched.text


async def test_more_repositories_than_a_scope_holds_is_refused(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = await _two_repositories(client, project)
    eleven = [f"repo-{n}" for n in range(11)]
    refused = await _file(client, pid, repository=eleven)
    assert refused.status_code == 422, refused.text
    assert "names 11 repositories, and a work item changes at most 10" in refused.text

    item = (await _file(client, pid)).json()
    patched = await client.patch(f"/api/v1/work-items/{item['id']}", json={"fields": {"repository": eleven}})
    assert patched.status_code == 422, patched.text


async def test_a_fixed_scope_widens(client: AsyncClient, project: dict[str, Any]) -> None:
    pid = await _two_repositories(client, project)
    item = (await _file(client, pid, repository="diamctl")).json()
    await _set(
        item["id"],
        documents={"repository_fixed": "diamctl"},
        pr_url="https://github.com/northwind/diamctl/pull/3",
    )
    url = f"/api/v1/work-items/{item['id']}"

    widened = await client.patch(url, json={"fields": {"repository": ["diamctl", "billing-api"]}})
    assert widened.status_code == 200, widened.text
    assert widened.json()["workspaces"] == ["billing-api", "diamctl"]
    assert widened.json()["workspace_fixed"] is True
    assert (await _documents(item["id"]))["repository_fixed"] == "diamctl", (
        "the next step on git fixes the rest"
    )


async def test_narrowing_away_a_repository_with_a_pull_request_is_refused(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = await _two_repositories(client, project)
    item = (await _file(client, pid)).json()
    await _set(
        item["id"],
        documents={"repository_fixed": ["billing-api", "diamctl"]},
        pr_url="https://github.com/northwind/diamctl/pull/3",
    )
    url = f"/api/v1/work-items/{item['id']}"

    refused = await client.patch(url, json={"fields": {"repository": "billing-api"}})
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "narrowing_removes"
    assert refused.json()["repositories"] == ["diamctl"]
    assert (await client.get(url)).json()["workspaces"] == ["billing-api", "diamctl"], "nothing changed"

    # `billing-api` holds no branch and no pull request: the scope may drop it, and is fixed to the rest.
    narrowed = await client.patch(url, json={"fields": {"repository": "diamctl"}})
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["workspaces"] == ["diamctl"] and narrowed.json()["workspace_fixed"] is True
    assert (await _documents(item["id"]))["repository_fixed"] == "diamctl"


async def test_narrowing_away_a_repository_a_run_pushed_to_or_the_gates_judged_is_refused(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """Until the `change_requests` table (S58-12), the change set is read from the runs' pushed branches
    and the commit the gates judged."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    pid = await _two_repositories(client, project)
    pushed = (await _file(client, pid)).json()
    await _set(pushed["id"], documents={"repository_fixed": ["billing-api", "diamctl"]})
    async with session_scope(orgs="*") as session:
        session.add(
            Run(
                work_item_id=pushed["id"],
                project_id=pid,
                stage_role="implement",
                attempt=1,
                status="succeeded",
                stage_input={"delivery": {"repo": {"url": "https://github.com/northwind/billing-api.git"}}},
                result={
                    "status": "done",
                    "delivery": {
                        "branch": "tranibor/1",
                        "repositories": [{"name": "diamctl", "branch": "tranibor/1"}],
                    },
                },
            )
        )
    for narrower in ("billing-api", "diamctl"):
        refused = await client.patch(
            f"/api/v1/work-items/{pushed['id']}", json={"fields": {"repository": narrower}}
        )
        assert refused.status_code == 409, (narrower, refused.text)

    judged = (await _file(client, pid)).json()
    await _set(
        judged["id"],
        documents={
            "repository_fixed": ["billing-api", "diamctl"],
            "judged_commit": {
                "sha": "c0ffee",
                "repository": "northwind/diamctl",
                "branch": "tranibor/2",
                "state": "todo",
            },
        },
    )
    refused = await client.patch(
        f"/api/v1/work-items/{judged['id']}", json={"fields": {"repository": "billing-api"}}
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["repositories"] == ["diamctl"]
