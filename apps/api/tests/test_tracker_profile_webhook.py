"""A project's tracker is an in-house tool that serves the tracker profile at its own URL (ADR 0378).

The tools are in-memory servers that speak real MCP over an httpx transport, one per address, and the adapter
is the one production builds. Each guard has its test: the connector test names a missing tool; the egress
allowlist refuses an address the organisation has not opened; two projects of one organisation follow two
projects of the tool, each at its address and under its token; the webhook is 404 for a project without this
tracker, 401 for a delivery the tool does not recognise, 413 for a large one, 502 when the tool cannot be
asked; a replayed delivery does nothing, and an item is acted on as re-read, never as the payload says.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.plugin_tracker import FakePluginTrackerServer

from .egress_support import ORG

HOST = "tracker.example.com"


class Tool:
    """The in-house tool: one server of the profile per project of its own, each with its token."""

    def __init__(self) -> None:
        self.servers: dict[str, FakePluginTrackerServer] = {}

    def url(self, project: str) -> str:
        return f"https://{HOST}/api/projects/{project}/tracker/mcp"

    def serve(self, project: str) -> FakePluginTrackerServer:
        server = FakePluginTrackerServer(f"{project}-hook", token=f"{project}-token")
        self.servers[self.url(project)] = server
        return server

    def handle(self, request: httpx.Request) -> httpx.Response:
        server = self.servers.get(str(request.url))
        return httpx.Response(404) if server is None else server._handle(request)


@pytest.fixture
def tool(monkeypatch: pytest.MonkeyPatch) -> Tool:
    """The type is built as itself, over the tool (under fakes, the registry gives the generic fake)."""
    from tranibor_adapters import registry
    from tranibor_adapters.tracker import tracker_profile

    found = Tool()
    pair = ("tracker", tracker_profile.TYPE)
    monkeypatch.setattr(registry, "BUILT_UNDER_FAKES", registry.BUILT_UNDER_FAKES | {pair})
    monkeypatch.setattr(tracker_profile, "TRANSPORT", httpx.MockTransport(found.handle))
    return found


@pytest.fixture
def enforce(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_EGRESS_MODE", "enforce")
    reset_settings_cache()


async def _project(client: AsyncClient, slug: str, **config: Any) -> str:
    created = await client.post(
        f"{ORG}/projects",
        json={"slug": slug, "name": slug, "config": {"slug": slug, "org": "northwind", **config}},
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _connect(client: AsyncClient, project_id: str, url: str, token: str) -> httpx.Response:
    return await client.put(
        f"/api/v1/projects/{project_id}/connectors/tracker",
        json={"type": "tracker-profile", "config": {"url": url}, "secret_values": {"token": token}},
    )


async def _followed(client: AsyncClient, tool: Tool, slug: str, of_tool: str) -> str:
    tool.serve(of_tool)
    project_id = await _project(client, slug)
    put = await _connect(client, project_id, tool.url(of_tool), f"{of_tool}-token")
    assert put.status_code == 200 and put.json()["status"] == "ok", put.text
    return project_id


async def _deliver(
    client: AsyncClient, project_id: str, body: bytes, secret: str, **headers: str
) -> httpx.Response:
    return await client.post(
        f"/api/v1/webhooks/trackers/{project_id}",
        content=body,
        headers={"X-Tranibor-Secret": secret, **headers},
    )


async def _items(client: AsyncClient, project_id: str) -> list[dict[str, Any]]:
    return list((await client.get(f"/api/v1/projects/{project_id}/work-items")).json()["items"])


# -- the connector ----------------------------------------------------------------------------------------


async def test_the_connector_keeps_its_address_and_never_answers_its_token(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    project_id = await _followed(client, tool, "inhouse", "ACME")
    (tracker,) = [
        c
        for c in (await client.get(f"/api/v1/projects/{project_id}/connectors")).json()
        if c["kind"] == "tracker"
    ]
    assert (tracker["type"], tracker["config"]) == ("tracker-profile", {"url": tool.url("ACME")})
    assert "ACME-token" not in json.dumps(tracker), "the token is sealed"


async def test_the_token_of_the_tracker_before_is_not_sent_to_the_tool(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    """GitLab's connector and this one both call their secret `token`: a change of type keeps none."""
    tool.serve("ACME")
    project_id = await _project(client, "inhouse")
    url = f"/api/v1/projects/{project_id}/connectors/tracker"
    gitlab = await client.put(
        url,
        json={
            "type": "gitlab-issues",
            "config": {"project": "acme/app"},
            "secret_values": {"token": "ACME-token"},
        },
    )
    assert gitlab.status_code == 200, gitlab.text
    assert [s["field"] for s in gitlab.json()["secrets"]] == ["token"]

    # Nor by naming it: the reference is the connector's own, and it still holds GitLab's token.
    body = {"type": "tracker-profile", "config": {"url": tool.url("ACME")}}
    named = await client.put(
        url, json={**body, "secret_refs": {"token": "store:project/inhouse/tracker/token"}}
    )
    assert named.status_code == 422 and "type it again" in named.text, named.text
    (kept,) = [
        c
        for c in (await client.get(f"/api/v1/projects/{project_id}/connectors")).json()
        if c["kind"] == "tracker"
    ]
    assert kept["type"] == "gitlab-issues" and [s["field"] for s in kept["secrets"]] == ["token"]

    moved = await client.put(url, json=body)
    assert moved.status_code == 200, moved.text
    assert moved.json()["secrets"] == [], "the token typed for GitLab is gone"
    assert moved.json()["status"] != "ok", "the tool, which would have accepted that value, never got it"


async def test_the_connector_test_names_a_tool_that_is_not_served(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    project_id = await _followed(client, tool, "inhouse", "ACME")
    server = tool.servers[tool.url("ACME")]
    server.tools.remove("tracker_parse_event")
    tested = await client.post(f"/api/v1/projects/{project_id}/connectors/tracker/test")
    assert tested.status_code == 200 and tested.json()["ok"] is False, tested.text
    assert "tracker_parse_event" in tested.text


@pytest.mark.parametrize(
    "config",
    [{}, {"url": "tracker.example.com"}, {"url": "https://a:b@tracker.example.com/mcp"}],  # gitleaks:allow
)
async def test_a_wrong_address_is_refused_before_anything_is_written(
    client: AsyncClient, admin: str, tool: Tool, config: dict[str, Any]
) -> None:
    project_id = await _project(client, "inhouse")
    put = await client.put(
        f"/api/v1/projects/{project_id}/connectors/tracker",
        json={"type": "tracker-profile", "config": config, "secret_values": {"token": "t"}},
    )
    assert put.status_code == 422, put.text


async def test_an_address_the_organisation_has_not_opened_is_never_called(
    client: AsyncClient, admin: str, enforce: None, tool: Tool
) -> None:
    server = tool.serve("ACME")
    project_id = await _project(client, "inhouse")
    put = await _connect(client, project_id, tool.url("ACME"), "ACME-token")
    assert put.status_code == 200 and put.json()["status"] == "error", put.text
    assert "egress refused" in put.text and HOST in put.text
    server.add("ACME-1", "Export fails")
    refused = await _deliver(client, project_id, server.delivery("ACME-1"), "ACME-hook")
    assert refused.status_code == 502 and HOST not in refused.text, "an unknown sender learns nothing"
    assert server.requests == []

    # Opened to the API alone, the workers could not write a status: the test says so.
    opened = await client.post(f"{ORG}/egress/rules", json={"host": HOST, "ports": [443], "reason": "tool"})
    assert opened.status_code == 201, opened.text
    tested = await client.post(f"/api/v1/projects/{project_id}/connectors/tracker/test")
    assert tested.json()["ok"] is False and "workers" in tested.text
    widened = await client.patch(
        f"{ORG}/egress/rules/{opened.json()['id']}", json={"used_by": ["api", "workers"]}
    )
    assert widened.status_code == 200, widened.text
    tested = await client.post(f"/api/v1/projects/{project_id}/connectors/tracker/test")
    assert tested.json()["ok"] is True, tested.text


# -- the webhook ------------------------------------------------------------------------------------------


async def test_two_projects_follow_two_projects_of_the_tool(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    """The same key in both: each delivery reaches its own project, read at its own address and token."""
    first = await _followed(client, tool, "one", "ACME")
    second = await _followed(client, tool, "two", "ORBIT")
    one, two = tool.servers[tool.url("ACME")], tool.servers[tool.url("ORBIT")]
    one.add("T-1", "Of the first", labels=["agent-ready"])
    two.add("T-1", "Of the second", labels=["agent-ready"])

    sent = await _deliver(client, first, one.delivery("T-1", "insert"), "ACME-hook")
    assert sent.status_code == 202 and sent.json()["events"] == 1, sent.text
    assert [i["title"] for i in await _items(client, first)] == ["Of the first"]
    assert await _items(client, second) == []

    sent = await _deliver(client, second, two.delivery("T-1", "insert"), "ORBIT-hook")
    assert sent.status_code == 202 and sent.json()["events"] == 1, "the same delivery id, another connector"
    assert [i["title"] for i in await _items(client, second)] == ["Of the second"]
    assert {str(r.headers["authorization"]) for r in one.requests} == {"Bearer ACME-token"}
    assert {str(r.headers["authorization"]) for r in two.requests} == {"Bearer ORBIT-token"}
    # One's secret opens nothing of the other.
    crossed = await _deliver(client, second, one.delivery("T-1", "insert"), "ACME-hook")
    assert crossed.status_code == 401


async def test_a_project_without_this_tracker_is_404(client: AsyncClient, admin: str, tool: Tool) -> None:
    other = await _project(client, "internal")
    archived = await _followed(client, tool, "former", "ACME")
    assert (await client.delete(f"/api/v1/projects/{archived}")).status_code == 204
    server = tool.servers[tool.url("ACME")]
    server.add("ACME-1", "Export fails")
    called = len(server.requests)
    for project_id in ("0" * 32, other, archived):
        answered = await _deliver(client, project_id, server.delivery("ACME-1"), "ACME-hook")
        assert answered.status_code == 404, (project_id, answered.text)
    assert len(server.requests) == called, "nothing was asked for any of them"


async def test_a_delivery_the_tool_does_not_recognise_is_401(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    project_id = await _followed(client, tool, "inhouse", "ACME")
    server = tool.servers[tool.url("ACME")]
    server.add("ACME-1", "Export fails", labels=["agent-ready"])
    answered = await _deliver(client, project_id, server.delivery("ACME-1", "insert"), "wrong")
    assert answered.status_code == 401
    assert await _items(client, project_id) == []


async def test_the_sender_s_own_credentials_are_not_forwarded(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    project_id = await _followed(client, tool, "inhouse", "ACME")
    server = tool.servers[tool.url("ACME")]
    server.add("ACME-1", "Export fails")
    body = server.delivery("ACME-1")
    sent = await _deliver(client, project_id, body, "ACME-hook", Authorization="Bearer x", Cookie="s=1")
    assert sent.status_code == 202, sent.text
    (seen,) = [args for name, args in server.calls if name == "tracker_parse_event"]
    names = {name.lower() for name in seen["headers"]}
    assert "x-tranibor-secret" in names and not names & {"authorization", "cookie", "host"}
    assert seen["body"] == body.decode()


async def test_a_large_delivery_is_refused_before_the_tool_is_asked(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    project_id = await _followed(client, tool, "inhouse", "ACME")
    server = tool.servers[tool.url("ACME")]
    called = len(server.requests)
    answered = await _deliver(client, project_id, b"x" * (256 * 1024 + 1), "ACME-hook")
    assert answered.status_code == 413 and len(server.requests) == called


async def test_a_replayed_delivery_does_nothing(client: AsyncClient, admin: str, tool: Tool) -> None:
    project_id = await _followed(client, tool, "inhouse", "ACME")
    server = tool.servers[tool.url("ACME")]
    server.add("ACME-1", "Export fails", labels=["agent-ready"])
    body = server.delivery("ACME-1", "insert")
    first = await _deliver(client, project_id, body, "ACME-hook")
    assert first.json() == {"accepted": True, "duplicate": False, "events": 1}
    read = [c for c in server.calls if c[0] == "tracker_fetch_item"]
    again = await _deliver(client, project_id, body, "ACME-hook")
    assert again.status_code == 202 and again.json() == {"accepted": True, "duplicate": True, "events": 0}
    assert [c for c in server.calls if c[0] == "tracker_fetch_item"] == read
    assert len(await _items(client, project_id)) == 1


async def test_an_item_is_acted_on_as_the_tool_says_it_is_now(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    """The delivery says `agent-ready` and another title; the tool says neither, so nothing starts."""
    project_id = await _followed(client, tool, "inhouse", "ACME")
    server = tool.servers[tool.url("ACME")]
    item = server.add("ACME-1", "Export fails", body="The real description.")
    item.author = "Noah Petit"
    forged = {
        "kind": "tracker.item.created",
        "item_key": "ACME-1",
        "delivery_id": "1",
        "labels": ["agent-ready"],
    }
    server.answers["tracker_parse_event"] = {"structuredContent": {"verified": True, "events": [forged]}}
    sent = await _deliver(client, project_id, b"{}", "ACME-hook")
    assert sent.status_code == 202 and await _items(client, project_id) == []

    item.labels.append("agent-ready")
    server.answers["tracker_parse_event"]["structuredContent"]["events"][0]["delivery_id"] = "2"
    await _deliver(client, project_id, b"{}", "ACME-hook")
    (born,) = await _items(client, project_id)
    detail = (await client.get(f"/api/v1/work-items/{born['id']}")).json()
    assert (detail["title"], detail["tracker_key"]) == ("Export fails", "ACME-1")
    assert detail["reporter"] == "Noah Petit"
    assert detail["fields"]["tracker"]["kind"] == "tracker-profile"


async def test_each_kind_of_event_reaches_the_work_item_and_none_closes_it(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    """`created` with `agent-ready` starts it; `updated`, `commented` and `closed` are signals to its
    workflow. An `updated` on an item no project holds starts nothing by its label alone: the poll does."""
    from tranibor_api.temporal import get_temporal

    project_id = await _followed(client, tool, "inhouse", "ACME")
    server = tool.servers[tool.url("ACME")]
    item = server.add("ACME-1", "Export fails", labels=["agent-ready"])
    await _deliver(client, project_id, server.delivery("ACME-1", "update"), "ACME-hook")
    assert await _items(client, project_id) == [], "an update never takes on an item by its label"
    await _deliver(client, project_id, server.delivery("ACME-1", "insert"), "ACME-hook")
    (born,) = await _items(client, project_id)

    signals = get_temporal().signals  # type: ignore[attr-defined]
    signals.clear()
    item.labels.append("payments")
    for operation in ("update", "comment", "close"):
        sent = await _deliver(client, project_id, server.delivery("ACME-1", operation), "ACME-hook")
        assert sent.json()["events"] == 1, operation
    kinds = [payload["type"] for _, name, payload in signals if name == "inbound"]
    assert kinds == ["tracker.item.updated", "tracker.item.commented", "tracker.item.closed"]
    after = (await client.get(f"/api/v1/work-items/{born['id']}")).json()
    assert after["state"] == born["state"], "the tool's end is not the work item's"
    assert set(after["fields"]["tracker"]["labels"]) == {"agent-ready", "payments"}


async def test_a_tool_that_cannot_be_asked_is_a_502_and_the_delivery_can_come_again(
    client: AsyncClient, admin: str, tool: Tool
) -> None:
    project_id = await _followed(client, tool, "inhouse", "ACME")
    server = tool.servers[tool.url("ACME")]
    server.add("ACME-1", "Export fails", labels=["agent-ready"])
    body = server.delivery("ACME-1", "insert")
    server.answers["tracker_fetch_item"] = {"structuredContent": {"key": "ACME-1"}}
    failed = await _deliver(client, project_id, body, "ACME-hook")
    assert failed.status_code == 502 and "profile" not in failed.text, failed.text
    del server.answers["tracker_fetch_item"]
    again = await _deliver(client, project_id, body, "ACME-hook")
    assert again.status_code == 202 and again.json()["events"] == 1, "it was not remembered as seen"


async def test_under_fakes_no_tool_vouches_for_a_delivery(client: AsyncClient, admin: str) -> None:
    project_id = await _project(client, "inhouse")
    put = await _connect(client, project_id, f"https://{HOST}/mcp", "t")
    assert put.status_code == 200, put.text
    assert (await _deliver(client, project_id, b"{}", "any")).status_code == 401
