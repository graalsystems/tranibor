# SPDX-License-Identifier: Apache-2.0
"""A forge event of any repository of a change set reaches its work item (S58-15, ADR 0275 §9).

A pull request's branch used to name the work item as `<event repository>#<n>`: an event of another
repository than the issue's looked up a key no work item has, and was dropped, so `scm.pr.merged` never
reached a work item that changed a secondary repository. The webhook now matches the event's
`(repository, head branch)` against the change set's rows first, in the project the event routed to and
never in another organisation's, and delivers `scm.pr.merged` only once every member is merged.
"""

from __future__ import annotations

import importlib.util
import json
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_contracts.delivery import RepoConfig

from .github_app_kit import add_organisation, claim_for

#: The forge's pull request events (`scm.pr.*`) are types the `software-delivery` plugin declares: without
#: it the webhook delivers none and records no member (the nightly's core-without-plugins job, ADR 0181).
needs_the_plugin = pytest.mark.skipif(
    importlib.util.find_spec("tranibor_software_delivery") is None,
    reason="the pull request events are the software-delivery plugin's types",
)

PLATFORM = {
    "repo": {"name": "platform", "url": "https://github.com/acme/platform"},
    "repositories": [{"name": "agents", "url": "git@github.com:Acme/platform-agents.git"}],
}
#: The branch `branch_for` gives issue #7 with the default prefix, the one the `<repo>#<n>` regex reads.
BRANCH = f"{RepoConfig.model_fields['branch_prefix'].default}7-fix-it"
KEY = "acme/platform#7"


async def _post(client: AsyncClient, event: str, delivery: str, body: dict[str, Any]) -> None:
    sent = await client.post(
        "/api/v1/webhooks/github",
        content=json.dumps(body).encode(),
        headers={"X-GitHub-Event": event, "X-GitHub-Delivery": delivery, "content-type": "application/json"},
    )
    assert sent.status_code == 202, sent.text


async def _work_item(client: AsyncClient, delivery: dict[str, Any] = PLATFORM) -> dict[str, Any]:
    """The project, and the work item its issue #7 opened in the primary repository."""
    config = {"slug": "platform", "org": "northwind", "delivery": delivery}
    created = await client.post(
        "/api/v1/orgs/northwind/projects", json={"slug": "platform", "name": "platform", "config": config}
    )
    assert created.status_code == 201, created.text
    issue = {"number": 7, "title": "Fix it", "labels": [{"name": "agent-ready"}]}
    full_name = KEY.split("#", 1)[0]
    opened = {"action": "opened", "repository": {"full_name": full_name}, "issue": issue, "sender": {}}
    await _post(client, "issues", "issue-7", opened)
    page = (await client.get(f"/api/v1/projects/{created.json()['id']}/work-items")).json()
    (item,) = page["items"] if isinstance(page, dict) else page
    assert item["tracker_key"] == KEY
    return dict(item)


async def _opened(item_id: str, repository: str, url: str, number: int) -> None:
    """The member's pull request, as `open_pull_request` records it (S58-12)."""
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
            branch=BRANCH,
            head=None,
            pr_url=f"{url}/pull/{number}",
            pr_number=number,
        )


async def _pull_request(client: AsyncClient, full_name: str, action: str, delivery: str, **pr: Any) -> None:
    body = {
        "action": action,
        "repository": {"full_name": full_name},
        "pull_request": {
            "number": 31,
            "html_url": f"https://github.com/{full_name}/pull/31",
            "head": {"ref": BRANCH, "sha": f"head-{delivery}"},
            "base": {"ref": "main"},
            "labels": [],
            **pr,
        },
        "sender": {"login": "a"},
    }
    await _post(client, "pull_request", delivery, body)


async def _rows(item_id: str) -> dict[str, tuple[str, str | None]]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import change_set

    async with session_scope(orgs="*") as session:
        return {row.repository: (row.state, row.merged_sha) for row in await change_set(session, item_id)}


def _inbound(kind: str, key: str = KEY) -> list[dict[str, Any]]:
    """The `kind` events the work item's interpreter received."""
    from tranibor_api.temporal import get_temporal, interpreter_id

    return [
        payload
        for workflow, name, payload in get_temporal().signals  # type: ignore[attr-defined]
        if workflow == interpreter_id("northwind", "platform", key)
        and name == "inbound"
        and payload["type"] == kind
    ]


@needs_the_plugin
async def test_a_pull_request_of_a_secondary_repository_reaches_its_work_item(
    client: AsyncClient, admin: str
) -> None:
    item = await _work_item(client)
    await _opened(item["id"], "platform", "https://github.com/acme/platform", 30)
    await _opened(item["id"], "agents", "git@github.com:Acme/platform-agents.git", 31)

    await _pull_request(client, "acme/platform-agents", "synchronize", "sync-agents")

    (event,) = _inbound("scm.pr.synchronized")
    assert event["work_item_key"] == KEY, "the work item's key, not `acme/platform-agents#7`"
    assert event["payload"]["pr_url"] == "https://github.com/acme/platform-agents/pull/31"


@needs_the_plugin
async def test_a_branch_without_the_number_still_finds_its_member(client: AsyncClient, admin: str) -> None:
    """A repository's own `branch_prefix` gives a branch the `<repo>#<n>` regex cannot read: the change
    set still names its work item."""
    item = await _work_item(client)
    await _opened(item["id"], "agents", "git@github.com:Acme/platform-agents.git", 31)
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        from sqlalchemy import update
        from tranibor_api.db.models import ChangeRequest

        await session.execute(update(ChangeRequest).values(branch="feature/fix-it"))

    await _pull_request(
        client, "acme/platform-agents", "synchronize", "sync-prefix", head={"ref": "feature/fix-it"}
    )

    assert len(_inbound("scm.pr.synchronized")) == 1


@needs_the_plugin
async def test_one_merged_member_of_two_is_recorded_and_signals_nothing(
    client: AsyncClient, admin: str
) -> None:
    item = await _work_item(client)
    await _opened(item["id"], "platform", "https://github.com/acme/platform", 30)
    await _opened(item["id"], "agents", "git@github.com:Acme/platform-agents.git", 31)

    await _pull_request(
        client, "acme/platform-agents", "closed", "merge-agents", merged=True, merge_commit_sha="m-agents"
    )

    assert await _rows(item["id"]) == {"platform": ("open", None), "agents": ("merged", "m-agents")}
    assert _inbound("scm.pr.merged") == [], "the change set is not merged: the workflow is not told"
    read = (await client.get(f"/api/v1/work-items/{item['id']}")).json()
    assert read["change_set_state"] == "partially_merged"


@needs_the_plugin
async def test_the_last_merged_member_signals_the_merge_once(client: AsyncClient, admin: str) -> None:
    item = await _work_item(client)
    await _opened(item["id"], "platform", "https://github.com/acme/platform", 30)
    await _opened(item["id"], "agents", "git@github.com:Acme/platform-agents.git", 31)

    await _pull_request(
        client, "acme/platform-agents", "closed", "merge-agents", merged=True, merge_commit_sha="m-agents"
    )
    await _pull_request(
        client, "acme/platform", "closed", "merge-platform", merged=True, merge_commit_sha="m-platform"
    )

    assert await _rows(item["id"]) == {
        "platform": ("merged", "m-platform"),
        "agents": ("merged", "m-agents"),
    }
    (merged,) = _inbound("scm.pr.merged")
    assert merged["payload"]["pr_url"] == "https://github.com/acme/platform/pull/31"
    read = (await client.get(f"/api/v1/work-items/{item['id']}")).json()
    assert read["change_set_state"] == "merged"


@needs_the_plugin
async def test_a_change_set_the_platform_merged_delivers_its_merge_once(
    client: AsyncClient, admin: str
) -> None:
    """The orchestrator merged both members itself and recorded each as it landed (S58-14): each member's
    merge webhook then finds the whole set merged, and only the first reaches the work item
    (S58-17's end to end found it delivered twice)."""
    from sqlalchemy import update
    from tranibor_api.db.models import ChangeRequest
    from tranibor_api.db.session import session_scope

    item = await _work_item(client)
    await _opened(item["id"], "platform", "https://github.com/acme/platform", 30)
    await _opened(item["id"], "agents", "git@github.com:Acme/platform-agents.git", 31)
    async with session_scope(orgs="*") as session:
        await session.execute(update(ChangeRequest).values(state="merged", merged_sha="judged"))

    await _pull_request(
        client, "acme/platform-agents", "closed", "merge-agents", merged=True, merge_commit_sha="m-agents"
    )
    await _pull_request(
        client, "acme/platform", "closed", "merge-platform", merged=True, merge_commit_sha="m-platform"
    )

    (merged,) = _inbound("scm.pr.merged")
    assert merged["payload"]["repository"] == "acme/platform-agents", "the first one delivered"


@needs_the_plugin
async def test_a_closed_member_is_recorded_and_the_event_delivered(client: AsyncClient, admin: str) -> None:
    item = await _work_item(client)
    await _opened(item["id"], "platform", "https://github.com/acme/platform", 30)
    await _opened(item["id"], "agents", "git@github.com:Acme/platform-agents.git", 31)

    await _pull_request(client, "acme/platform-agents", "closed", "close-agents", merged=False)

    assert (await _rows(item["id"]))["agents"] == ("closed", None)
    assert len(_inbound("scm.pr.closed")) == 1


async def test_another_organisations_repository_with_the_same_branch_leaves_the_row_alone(
    client: AsyncClient, admin: str
) -> None:
    """Another organisation's project declares the same `owner/name` and holds its owner's installation
    (ADR 0073): its pull request on the same branch name routes there, and never touches this change set."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    item = await _work_item(client)
    await _opened(item["id"], "platform", "https://github.com/acme/platform", 30)
    await _opened(item["id"], "agents", "git@github.com:Acme/platform-agents.git", 31)
    theirs = await add_organisation("acme-org")
    async with session_scope(orgs="*") as session:
        session.add(
            Project(
                org_id=theirs,
                slug="theirs",
                name="theirs",
                status="active",
                config={
                    "slug": "theirs",
                    "delivery": {"repo": {"url": "https://github.com/acme/platform-agents"}},
                },
            )
        )
    await claim_for(41, "Acme", theirs)

    await _pull_request(
        client, "acme/platform-agents", "closed", "merge-theirs", merged=True, merge_commit_sha="m-theirs"
    )

    assert await _rows(item["id"]) == {"platform": ("open", None), "agents": ("open", None)}
    assert _inbound("scm.pr.merged") == []


@needs_the_plugin
async def test_a_single_repository_work_item_is_merged_as_before(client: AsyncClient, admin: str) -> None:
    """One repository, one member: its merge is the change set's, delivered once, as it always was."""
    item = await _work_item(client, {"repo": {"url": "https://github.com/acme/platform"}})
    await _opened(item["id"], "platform", "https://github.com/acme/platform", 30)

    await _pull_request(client, "acme/platform", "closed", "merge-one", merged=True, merge_commit_sha="m1")

    assert await _rows(item["id"]) == {"platform": ("merged", "m1")}
    (merged,) = _inbound("scm.pr.merged")
    assert merged["work_item_key"] == KEY


@needs_the_plugin
async def test_a_merge_made_on_the_forge_is_dated_once_with_what_it_changed(
    client: AsyncClient, admin: str
) -> None:
    """ADR 0390 §3: whoever merged it, the work items beside it read when and which files. A webhook sent
    twice changes nothing; the merge of another commit does."""
    from tranibor_api.db.models import ChangeRequest, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import change_set

    async def record(run: str, files: list[str]) -> None:
        async with session_scope(orgs="*") as session:
            found = await session.get(WorkItem, item["id"])
            assert found is not None
            reports = {"diff_files": json.dumps([{"path": path} for path in files])}
            session.add(
                Run(
                    id=run,
                    work_item_id=found.id,
                    project_id=found.project_id,
                    transition_id=run,
                    stage_role="implement",
                    attempt=1,
                    status="succeeded",
                    result={"artifacts": {"reports": reports}},
                )
            )

    async def merged(delivery: str, sha: str) -> ChangeRequest:
        await _pull_request(client, "acme/platform", "closed", delivery, merged=True, merge_commit_sha=sha)
        async with session_scope(orgs="*") as session:
            [row] = await change_set(session, item["id"])
            return row

    item = await _work_item(client)
    await _opened(item["id"], "platform", "https://github.com/acme/platform", 31)
    await record("run-1", ["src/a.py", "docs/a.md"])

    first = await merged("merge-1", "m-1")
    assert first.merged_at is not None and first.changed_paths == ["src/a.py", "docs/a.md"]

    await record("run-2", ["src/b.py"])
    again = await merged("merge-2", "m-1")
    assert (again.merged_at, again.changed_paths) == (first.merged_at, first.changed_paths)

    later = await merged("merge-3", "m-2")
    assert later.merged_at is not None and later.merged_at > first.merged_at
    assert later.changed_paths == ["src/b.py"]
