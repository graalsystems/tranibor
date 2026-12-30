"""A work item filed in Tranibor is born in its external tracker first (S39-16, ADR 0059)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.errors import AdapterError
from tranibor_adapters.fakes.tracker import FakeTracker
from tranibor_contracts import InboundEvent, InboundEventType
from tranibor_core.domain import TRACKER_FIELD, NewItem, WorkItemData

ONBOARDING = """apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: onboarding
  version: 1
  inputs:
    type: object
    required: [role]
    additionalProperties: false
    properties:
      role: {type: string, minLength: 1}
actors:
  rh: {type: human, group: rh}
states:
  arrivee: {display: Arrivee, kind: wait}
  fait: {display: Fait, terminal: true}
transitions:
  - {id: t-accueillir, from: arrivee, to: fait, by: rh}
budget: {ticket_usd: 4, on_exceeded: arrivee}
"""


class RefusingTracker(FakeTracker):
    async def create_item(self, data: NewItem) -> str:
        self.calls.append(("create_item", data.title))
        raise AdapterError("403 Resource not accessible by integration")


@pytest.fixture
def tracker(monkeypatch: pytest.MonkeyPatch) -> FakeTracker:
    return _install(monkeypatch, FakeTracker("billing-api"))


def _install(monkeypatch: pytest.MonkeyPatch, fake: FakeTracker) -> FakeTracker:
    from tranibor_api.services import tickets

    real = tickets.project_tracker

    async def with_the_fake(session: Any, project: Any) -> Any:
        row, _ = await real(session, project)
        return row, (fake if row is not None and row.type not in {"internal", "fake"} else None)

    monkeypatch.setattr(tickets, "project_tracker", with_the_fake)
    return fake


async def _github(client: AsyncClient, project: dict[str, Any]) -> str:
    # The real builder cannot run here (no GitHub App): the test replaces it, the row is real.
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker",
        json={"type": "github-issues", "config": {"repo": "northwind/billing-api"}},
    )
    assert put.status_code == 200, put.text
    published = await client.put(
        f"/api/v1/projects/{project['id']}/workflows/onboarding", json={"yaml": ONBOARDING}
    )
    assert published.status_code == 200, published.text
    return str(project["id"])


async def test_a_github_project_files_the_issue_then_the_work_item(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker
) -> None:
    from tranibor_api.temporal import get_temporal, interpreter_id

    pid = await _github(client, project)
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={
            "title": "Add SSO",
            "body": "Please.",
            "workflow": "onboarding",
            "fields": {"role": "data"},
            "budget_usd": 1.5,
            "labels": ["team:identity"],
        },
    )
    assert created.status_code == 201, created.text
    key = created.json()["tracker_key"]
    assert key == "billing-api#1" and tracker.calls[0] == ("create_item", key)
    issue = tracker.items[key]
    assert {"source:tranibor", "team:identity"} <= set(issue.labels)
    assert "source:choregos" not in issue.labels, "not written since 0.34.0 (ADR 0226, R9c)"
    assert "agent-ready" not in issue.labels
    assert "Filed from Tranibor by admin@northwind.dev" in issue.body and issue.body.startswith("Please.")
    body = created.json()
    assert body["fields"] == {"role": "data"} and body["budget_usd"] == 1.5
    assert body["url"] == f"https://fake.tracker/{key}"
    # The person, not the platform's tracker account that files the issue (#1179).
    assert body["reporter"] == "admin@northwind.dev"
    assert interpreter_id("northwind", "billing-api", key) in get_temporal().started  # type: ignore[attr-defined]


class TellingTracker(FakeTracker):
    """A tracker that says what it knows about an issue, as Jira's does (S51-04)."""

    async def fetch_item(self, key: str) -> WorkItemData:
        item = await super().fetch_item(key)
        item.fields[TRACKER_FIELD] = {"kind": "jira", "key": key, "labels": list(item.labels)}
        return item


class UnreadableTracker(FakeTracker):
    async def fetch_item(self, key: str) -> WorkItemData:
        raise AdapterError("503 try later")


async def test_a_filed_work_item_is_born_with_what_the_tracker_says_about_it(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its first step starts at once: a job that reads `fields.tracker.labels` must not depend on a
    webhook that comes later. The caller still may not write that field."""
    fake = _install(monkeypatch, TellingTracker("billing-api"))
    pid = await _github(client, project)
    ask = {"title": "x", "workflow": "onboarding", "fields": {"role": "a"}, "labels": ["team:identity"]}
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json=ask)
    assert created.status_code == 201, created.text
    key, fields = created.json()["tracker_key"], created.json()["fields"]
    assert fields["role"] == "a"
    assert fields["tracker"] == {"kind": "jira", "key": key, "labels": fake.items[key].labels}
    assert "team:identity" in fields["tracker"]["labels"]

    forged = {**ask, "fields": {"role": "a", "tracker": {"labels": ["forged"]}}}
    refused = await client.post(f"/api/v1/projects/{pid}/work-items", json=forged)
    assert refused.status_code == 422 and len(fake.items) == 1, refused.text


async def test_an_issue_filed_then_unreadable_still_has_its_work_item(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _install(monkeypatch, UnreadableTracker("billing-api"))
    pid = await _github(client, project)
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "x", "workflow": "onboarding", "fields": {"role": "a"}},
    )
    assert created.status_code == 201, created.text
    assert created.json()["fields"] == {"role": "a"} and len(fake.items) == 1


async def test_refused_fields_leave_no_issue(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker
) -> None:
    pid = await _github(client, project)
    refused = await client.post(
        f"/api/v1/projects/{pid}/work-items", json={"title": "x", "workflow": "onboarding", "fields": {}}
    )
    assert refused.status_code == 422, refused.text
    wider = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "x", "workflow": "onboarding", "fields": {"role": "a"}, "budget_usd": 99},
    )
    assert wider.status_code == 422, wider.text
    assert not [call for call in tracker.calls if call[0] == "create_item"] and not tracker.items


async def test_a_tracker_refusal_is_a_readable_502(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    _install(monkeypatch, RefusingTracker("billing-api"))
    pid = await _github(client, project)
    refused = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "x", "workflow": "onboarding", "fields": {"role": "a"}},
    )
    assert refused.status_code == 502, refused.text
    assert "Resource not accessible by integration" in refused.text and "github-issues" in refused.text
    async with session_scope() as session:
        assert (await session.execute(select(WorkItem))).first() is None


async def test_internal_or_absent_tracker_unchanged(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker
) -> None:
    created = await client.post(f"/api/v1/projects/{project['id']}/work-items", json={"title": "Plain"})
    assert created.status_code == 201, created.text
    assert created.json()["tracker_key"] == "BILLING-API-1"
    assert created.json()["reporter"] == "admin@northwind.dev"
    assert tracker.calls == []


async def test_the_webhook_ignores_the_issue_until_labelled(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers.webhooks import dispatch
    from tranibor_api.temporal import get_temporal

    pid = await _github(client, project)
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "Add SSO", "workflow": "onboarding", "fields": {"role": "a"}},
    )
    key = created.json()["tracker_key"]
    started = dict(get_temporal().started)  # type: ignore[attr-defined]
    event = InboundEvent(
        type=InboundEventType.ITEM_CREATED,
        source="github",
        delivery_id="d-1",
        project_slug="billing-api",
        work_item_key=key,
        actor="choregos-bot",
        payload={"labels": tracker.items[key].labels, "title": "Add SSO"},
    )
    async with session_scope() as session:
        await dispatch(session, [event])
        rows = (await session.execute(select(WorkItem))).scalars().all()
    assert [row.tracker_key for row in rows] == [key]
    assert get_temporal().started == started  # type: ignore[attr-defined]


async def test_a_fan_out_child_is_born_in_the_platform_and_nothing_is_filed_in_the_tracker(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker
) -> None:
    """ADR 0199: a child keeps the key its fan-out gives (`<parent>.<rank>`), whatever the tracker — so
    a replayed fan-out finds it — and the external tracker receives nothing."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.schemas.tickets import WorkItemCreate
    from tranibor_api.services.tickets import create_work_item

    pid = await _github(client, project)
    request = WorkItemCreate(title="Review AAA", workflow="onboarding", fields={"role": "data"}, start=False)
    async with session_scope() as session:
        row = await session.get(Project, pid)
        assert row is not None
        child = await create_work_item(
            session, SYSTEM, row, request, key="northwind/billing-api#7.1", in_platform=True
        )
        assert child.tracker_key == "northwind/billing-api#7.1"
        with pytest.raises(ApiError):
            await create_work_item(session, SYSTEM, row, request, in_platform=True)
    assert not [call for call in tracker.calls if call[0] == "create_item"]
