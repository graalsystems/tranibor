"""A person's comment on a work item (S63-83): `POST /work-items/{id}/comments` and the MCP door's
`comment_work_item`, which calls it.

It goes through the project's tracker, open or ended, signed with the person's address; the audit and the
timeline record it; a tracker that does not take it leaves nothing. With the internal tracker the timeline
holds it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.errors import UpstreamError
from tranibor_adapters.fakes.tracker import FakeTracker

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits.mcp_admin_kit import audit_rows, rpc
from .kits.mcp_admin_kit import mint_token as token_of

PROJECT = "northwind:billing-api"
DEVELOPER = "lea@northwind.dev"
VIEWER = "vic@northwind.dev"
EVIDENCE = "Already fixed on main by 8b57f01; `tests/test_invoice.py` covers it."


async def _tracker(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, external: bool
) -> FakeTracker:
    """The project's tracker: internal, or a `FakeTracker` behind a GitHub connector."""
    from tranibor_api.services import tickets

    fake = FakeTracker("billing-api")
    real = tickets.project_tracker

    async def with_the_fake(session: Any, project_row: Any) -> Any:
        row, adapter = await real(session, project_row)
        return row, fake if external else adapter

    monkeypatch.setattr(tickets, "project_tracker", with_the_fake)
    body: dict[str, Any] = (
        {"type": "github-issues", "config": {"repo": "northwind/billing-api"}}
        if external
        else {"type": "internal", "config": {}}
    )
    response = await client.put(f"/api/v1/projects/{project['id']}/connectors/tracker", json=body)
    assert response.status_code == 200, response.text
    return fake


async def _item(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Wrong total", "start": False}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _set(item_id: str, **fields: Any) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        for name, value in fields.items():
            setattr(row, name, value)


async def _events(item_id: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(Event).where(Event.work_item_id == item_id, Event.type == "tranibor.workitem.commented")
        )
        return [dict(row.payload) for row in rows.scalars()]


async def _comment(client: AsyncClient, item: dict[str, Any], markdown: str = EVIDENCE, key: str = "") -> Any:
    headers = {"Idempotency-Key": key} if key else {}
    return await client.post(
        f"/api/v1/work-items/{item['id']}/comments", json={"markdown": markdown}, headers=headers
    )


def _posts(fake: FakeTracker, item: dict[str, Any]) -> int:
    return fake.calls.count(("comment", item["tracker_key"]))


async def _timeline(client: AsyncClient, item: dict[str, Any]) -> list[dict[str, Any]]:
    answer = await client.get(f"/api/v1/work-items/{item['id']}/timeline")
    assert answer.status_code == 200, answer.text
    return [entry for entry in answer.json()["items"] if entry["kind"] == "comment"]


@pytest.mark.parametrize("ended", [False, True])
async def test_a_comment_is_posted_signed_audited_and_on_the_timeline(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, ended: bool
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    if ended:
        await _set(item["id"], closed_at=datetime.now(UTC), state="done")
    await add_member(client, DEVELOPER, "contributor", "billing-api")
    await as_user(client, DEVELOPER)

    answer = await _comment(client, item, f"<!-- tranibor:status -->{EVIDENCE}")
    assert answer.status_code == 201, answer.text
    posted = fake.items[item["tracker_key"]].comments[-1]
    head, _, body = posted.body.partition("\n\n")
    assert head == f"<!-- tranibor:comment -->Comment from Tranibor by {DEVELOPER}:"
    assert body == EVIDENCE, "a pasted platform marker is removed"
    said = answer.json()
    assert said["ref"] == posted.id and said["tracker"] == "github-issues" and said["posted_to_tracker"]

    (entry,) = await _timeline(client, item)
    assert entry["detail"] == EVIDENCE and entry["actor"] == DEVELOPER and entry["ref_id"] == posted.id
    assert entry["via"]["type"] == "github-issues"
    (row,) = await audit_rows("workitem.comment")
    assert row.target_id == item["id"] and EVIDENCE not in str(row.__dict__), "the audit holds no text"
    (event,) = await _events(item["id"])
    assert event["markdown"] == EVIDENCE and event["by"] == DEVELOPER
    after = (await client.get(f"/api/v1/work-items/{item['id']}")).json()
    assert after["state"] == ("done" if ended else item["state"]), "commenting moves nothing"


async def test_the_internal_tracker_keeps_the_comment_on_the_timeline(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _tracker(client, project, monkeypatch, external=False)
    item = await _item(client, project)
    # Nothing outside reads it, so nothing there runs a command.
    answer = await _comment(client, item, "/tranibor pause")
    assert answer.status_code == 201, answer.text
    said = answer.json()
    assert said["tracker"] == "internal" and not said["posted_to_tracker"]
    assert said["url"].endswith(f"/p/billing-api/items/{item['id']}")
    (entry,) = await _timeline(client, item)
    assert entry["detail"] == "/tranibor pause" and entry["ref_id"] == said["ref"]


@pytest.mark.parametrize("kept", ["imported", "child"])
async def test_a_work_item_the_tracker_does_not_hold_posts_nothing_there(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, kept: str
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    changed = {"imported": True} if kept == "imported" else {"documents": {"parent": "p1"}}
    await _set(item["id"], **changed)
    answer = await _comment(client, item)
    assert answer.status_code == 201 and not answer.json()["posted_to_tracker"], answer.text
    assert ("comment", item["tracker_key"]) not in fake.calls
    # The work item says so, so the console does not warn that the comment is public (#3818).
    read = await client.get(f"/api/v1/work-items/{item['id']}")
    assert read.json()["comments_stay_here"] is True


async def test_a_work_item_the_tracker_holds_says_its_comments_go_there(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    read = await client.get(f"/api/v1/work-items/{item['id']}")
    assert read.json()["comments_stay_here"] is False


async def test_a_viewer_is_refused_and_an_unreadable_item_does_not_exist(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    await add_member(client, VIEWER, "viewer")
    await add_member(client, DEVELOPER, "contributor", "billing-api")
    await as_user(client, VIEWER)
    refused = await _comment(client, item)
    assert refused.status_code == 403, refused.text

    await _set(item["id"], restricted_knowledge=["sealed"])
    await as_user(client, DEVELOPER)
    read = await client.get(f"/api/v1/work-items/{item['id']}")
    hidden = await _comment(client, item)
    assert read.status_code == 404 and hidden.status_code == 404, hidden.text
    assert ("comment", item["tracker_key"]) not in fake.calls
    assert await _events(item["id"]) == []


async def test_restricted_content_is_not_written_to_a_tracker_outside(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import work_item_access

    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    await _set(item["id"], restricted_knowledge=["sealed"])

    async def reads_it(*_: Any) -> None:
        return None

    monkeypatch.setattr(work_item_access, "require_readable", reads_it)
    answer = await _comment(client, item)
    assert answer.status_code == 409 and "restricted" in answer.text, answer.text
    assert ("comment", item["tracker_key"]) not in fake.calls


@pytest.mark.parametrize(
    "markdown",
    ["/tranibor pause", "Done.\n  /close", "/merge now", "   ", "<!-- tranibor:status -->", "x" * 10_001],
    ids=["command", "quick-action", "bot", "blank", "marker-only", "too-long"],
)
async def test_a_command_an_empty_or_an_oversized_comment_is_refused(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, markdown: str
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    answer = await _comment(client, item, markdown)
    assert answer.status_code == 422, answer.text
    assert ("comment", item["tracker_key"]) not in fake.calls


async def test_a_path_is_not_a_command(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    answer = await _comment(client, item, "/api/v1/invoices answers 200 now; see `/close`.")
    assert answer.status_code == 201, answer.text


async def test_a_tracker_that_does_not_take_it_leaves_nothing(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)

    async def down(key: str, markdown: str) -> str:
        raise UpstreamError("github", "connection refused")

    monkeypatch.setattr(fake, "comment", down)
    answer = await _comment(client, item)
    assert answer.status_code == 502, answer.text
    assert "did not take the comment" in answer.text and "connection refused" in answer.text
    assert await _events(item["id"]) == [] and await audit_rows("workitem.comment") == []


async def _call(app: Any, token: str, tool: str, /, **arguments: Any) -> Any:
    return await rpc(app, token, "tools/call", {"name": tool, "arguments": arguments})


async def test_the_door_comments_on_an_ended_work_item_and_points_there_when_control_is_refused(
    app: Any, client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    await _set(item["id"], closed_at=datetime.now(UTC), state="done")
    token = await token_of(app, ADMIN, "mcp:write")

    listed = (await rpc(app, token, "tools/list"))["result"]["tools"]
    (tool,) = [t for t in listed if t["name"] == "comment_work_item"]
    hints = tool["annotations"]
    assert not hints["readOnlyHint"] and not hints["destructiveHint"] and not hints["idempotentHint"]
    assert "ENDED" in tool["description"]

    stopped = (await _call(app, token, "control_work_item", work_item=item["tracker_key"], action="stop"))[
        "result"
    ]
    assert stopped["isError"] and stopped["content"][0]["text"].startswith("409 "), stopped
    assert "`comment_work_item`" in stopped["content"][0]["text"]

    said = (await _call(app, token, "comment_work_item", work_item=item["tracker_key"], markdown=EVIDENCE))[
        "result"
    ]
    assert said["isError"] is False, said
    assert said["structuredContent"]["posted_to_tracker"] is True
    assert fake.items[item["tracker_key"]].comments[-1].body.endswith(EVIDENCE)
    (row,) = await audit_rows("workitem.comment")
    assert row.payload["canal"] == "mcp", row.payload


async def test_the_door_does_not_offer_a_viewer_to_comment(
    app: Any, client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _tracker(client, project, monkeypatch, external=False)
    item = await _item(client, project)
    await add_member(client, VIEWER, "viewer")
    token = await token_of(app, VIEWER, "mcp:write")
    listed = (await rpc(app, token, "tools/list"))["result"]["tools"]
    assert "comment_work_item" not in {t["name"] for t in listed}
    called = await _call(app, token, "comment_work_item", work_item=item["tracker_key"], markdown="hello")
    assert called["error"]["code"] == -32602


@pytest.mark.parametrize("external", [True, False])
async def test_the_same_key_twice_posts_once_and_answers_the_same(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, external: bool
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=external)
    item = await _item(client, project)
    first = await _comment(client, item, key="k-1")
    second = await _comment(client, item, key="k-1")
    assert first.status_code == 201 and second.status_code == 201, second.text
    assert second.json() == first.json()
    assert _posts(fake, item) == (1 if external else 0)
    assert len(await _events(item["id"])) == 1 and len(await audit_rows("workitem.comment")) == 1

    reused = await _comment(client, item, "Another text.", key="k-1")
    assert reused.status_code == 409 and "another comment" in reused.text, reused.text
    assert _posts(fake, item) == (1 if external else 0)


async def test_different_keys_and_different_people_each_post(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    assert (await _comment(client, item, key="k-1")).status_code == 201
    assert (await _comment(client, item, key="k-2")).status_code == 201
    await add_member(client, DEVELOPER, "contributor", "billing-api")
    await as_user(client, DEVELOPER)
    assert (await _comment(client, item, key="k-1")).status_code == 201
    assert _posts(fake, item) == 3


async def test_a_timeout_after_the_post_arrived_then_a_retry_posts_once(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    fake.lost_answers = 1
    doubt = await _comment(client, item, key="k-1")
    assert doubt.status_code == 502 and "may still have arrived" in doubt.text, doubt.text
    assert await _events(item["id"]) == []

    retried = await _comment(client, item, key="k-1")
    assert retried.status_code == 201, retried.text
    assert _posts(fake, item) == 1
    assert retried.json()["ref"] == fake.items[item["tracker_key"]].comments[-1].id
    assert len(await _events(item["id"])) == 1 and len(await audit_rows("workitem.comment")) == 1


async def test_a_retry_that_cannot_read_the_ticket_posts_nothing(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)

    async def down(key: str) -> Any:
        raise UpstreamError("github", "connection refused")

    monkeypatch.setattr(fake, "fetch_item", down)
    answer = await _comment(client, item, key="k-1")
    assert answer.status_code == 502, answer.text
    assert _posts(fake, item) == 0


async def test_the_door_sending_the_same_comment_again_posts_once(
    app: Any, client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = await _tracker(client, project, monkeypatch, external=True)
    item = await _item(client, project)
    token = await token_of(app, ADMIN, "mcp:write")
    arguments = {"work_item": item["tracker_key"], "markdown": EVIDENCE}

    fake.lost_answers = 1
    lost = (await _call(app, token, "comment_work_item", **arguments))["result"]
    assert lost["isError"] and lost["content"][0]["text"].startswith("502 "), lost
    for _ in range(2):
        said = (await _call(app, token, "comment_work_item", **arguments))["result"]
        assert said["isError"] is False, said
    assert _posts(fake, item) == 1

    again = (await _call(app, token, "comment_work_item", **arguments, idempotency_key="second"))["result"]
    assert again["isError"] is False and _posts(fake, item) == 2, again
