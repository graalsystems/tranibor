# SPDX-License-Identifier: Apache-2.0
"""An action approved today leaves at the date its approver chose (ADR 0398, S100-24)."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.oauth_provider import FakeOAuthProvider
from tranibor_core import utcnow

from .kits.connected_accounts import _consent, provider, sealed_store  # noqa: F401
from .kits.dated_actions import _archive, _declared, _item, _proposed
from .kits.governed_actions import _action
from .kits.human_actor import _member, _session
from .kits.user_exchange import source  # noqa: F401

LEA, PAUL = "lea@northwind.dev", "paul@northwind.dev"


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """The actions whose workflow was started, by the decision or by the relay."""
    from tranibor_api.temporal import get_temporal

    seen: list[str] = []

    async def start(_workflow_id: str, payload: dict[str, Any]) -> str:
        seen.append(str(payload["action_id"]))
        return "run"

    monkeypatch.setattr(get_temporal(), "start_action", start)
    yield seen


@pytest.fixture
async def lea(app: Any, client: AsyncClient, project: dict[str, Any]) -> AsyncIterator[AsyncClient]:
    await _member(client, LEA, "project_owner", [])
    person = await _session(app, LEA)
    yield person
    await person.aclose()


async def _decide(person: AsyncClient, pid: str, action: str, **body: Any) -> Any:
    send_at = body.get("send_at")
    if isinstance(send_at, datetime):
        body["send_at"] = send_at.isoformat()
    return await person.post(f"/api/v1/projects/{pid}/actions/{action}/decision", json=body)


def _instant(said: str) -> datetime:
    from tranibor_api.services.action_schedule import aware

    return aware(datetime.fromisoformat(said))


async def _of_a_run(action: str) -> None:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(Action, action)
        assert row is not None
        row.run_id = "run-1"


async def _relayed(monkeypatch: pytest.MonkeyPatch, **later: float) -> None:
    """One pass of the relay, `later` from now."""
    from tranibor_api.services import action_relay

    moment = utcnow() + timedelta(**later)
    with monkeypatch.context() as patch:
        patch.setattr(action_relay, "utcnow", lambda: moment)
        await action_relay.start_approved_actions()


async def _set(item_id: str, **values: Any) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        for name, value in values.items():
            setattr(item, name, value)


async def test_it_leaves_at_its_date_and_not_before(
    lea: AsyncClient, project: dict[str, Any], started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = project["id"]
    now_one = await _action(pid, "Today's post", origin="transition")
    later = await _action(pid, "Next week's post", origin="transition")
    assert (await _decide(lea, pid, now_one, decision="approve")).status_code == 200
    when = utcnow() + timedelta(days=7)
    approved = await _decide(lea, pid, later, decision="approve", send_at=when)
    assert approved.status_code == 200, approved.text
    said = approved.json()
    assert said["status"] == "approved" and _instant(said["send_at"]) == when
    assert _instant(said["decisions"][0]["send_at"]) == when
    assert started == [now_one], "one without a date leaves at once, the other does not"

    await _relayed(monkeypatch, days=6)
    assert later not in started
    await _relayed(monkeypatch, days=7, minutes=1)
    assert later in started


async def test_a_date_nothing_could_honour_is_refused_and_nothing_is_decided(
    lea: AsyncClient, project: dict[str, Any], started: list[str]
) -> None:
    pid = project["id"]
    step = await _action(pid, "A post", origin="transition")
    tool = await _action(pid, "A call", origin="tool")
    await _of_a_run(tool)
    soon = utcnow() + timedelta(days=1)
    for action, body, why in [
        (step, {"decision": "approve", "send_at": utcnow() - timedelta(minutes=1)}, "is past"),
        (step, {"decision": "approve", "send_at": utcnow() + timedelta(days=91)}, "90 days"),
        (step, {"decision": "reject", "reason": "no", "send_at": soon}, "with an approval only"),
        (step, {"decision": "approve", "send_at": "2099-01-01T09:00:00"}, "timezone"),
        (tool, {"decision": "approve", "send_at": soon}, "waits for what this call answers"),
    ]:
        refused = await _decide(lea, pid, action, **body)
        assert refused.status_code == 422 and why in refused.text, refused.text
        read = (await lea.get(f"/api/v1/projects/{pid}/actions/{action}")).json()
        assert read["status"] == "pending_approval" and read["decisions"] == []
    assert started == []


async def test_its_approver_changes_their_mind_before_the_date(
    lea: AsyncClient, project: dict[str, Any], started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = project["id"]
    action = await _action(pid, "A post", origin="transition")
    when = utcnow() + timedelta(days=2)
    assert (await _decide(lea, pid, action, decision="approve", send_at=when)).status_code == 200
    again = await _decide(lea, pid, action, decision="approve")
    assert again.status_code == 409, "approved already: only a rejection still counts"
    stopped = await _decide(lea, pid, action, decision="reject", reason="the figure is wrong")
    assert stopped.status_code == 200 and stopped.json()["status"] == "rejected", stopped.text
    assert [d["decision"] for d in stopped.json()["decisions"]] == ["approve", "reject"]
    await _relayed(monkeypatch, days=3)
    assert started == []


async def test_one_that_left_is_no_longer_rejected(lea: AsyncClient, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    action = await _action(pid, "A post", origin="transition")
    when = utcnow() + timedelta(days=2)
    assert (await _decide(lea, pid, action, decision="approve", send_at=when)).status_code == 200
    async with session_scope(orgs="*") as session:
        row = await session.get(Action, action)
        assert row is not None
        row.status = "running"
    late = await _decide(lea, pid, action, decision="reject", reason="too late")
    assert late.status_code == 409 and "already running" in late.text


async def test_the_end_of_its_work_item_keeps_it_from_leaving(
    lea: AsyncClient, project: dict[str, Any], started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.ended_actions import end_with_the_work_item

    pid = project["id"]
    item = await _item(lea, pid)
    action = await _action(pid, "A post", origin="transition", work_item_id=item)
    when = utcnow() + timedelta(days=2)
    assert (await _decide(lea, pid, action, decision="approve", send_at=when)).status_code == 200
    async with session_scope(orgs="*") as session:
        row, owner = await session.get(WorkItem, item), await session.get(Project, pid)
        assert row is not None and owner is not None
        assert await end_with_the_work_item(session, owner, row, "cancelled") == 1
    read = (await lea.get(f"/api/v1/projects/{pid}/actions/{action}")).json()
    assert read["status"] == "rejected" and "before the action left" in read["decisions"][-1]["reason"]
    await _relayed(monkeypatch, days=3)
    assert started == []


async def test_a_paused_work_item_or_an_archived_project_holds_it(
    lea: AsyncClient, project: dict[str, Any], started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = project["id"]
    item = await _item(lea, pid)
    action = await _action(pid, "A post", origin="transition", work_item_id=item)
    when = utcnow() + timedelta(days=2)
    assert (await _decide(lea, pid, action, decision="approve", send_at=when)).status_code == 200
    await _set(item, paused=True)
    await _relayed(monkeypatch, days=3)
    assert started == [], "paused: it leaves when the work item resumes"
    await _set(item, paused=False)
    await _relayed(monkeypatch, days=3)
    assert started == [action]

    other = await _action(pid, "Another", origin="transition")
    assert (await _decide(lea, pid, other, decision="approve", send_at=when)).status_code == 200
    await _archive(pid)
    await _relayed(monkeypatch, days=3)
    assert other not in started


async def test_of_two_approvals_the_latest_date_is_kept(
    app: Any, lea: AsyncClient, client: AsyncClient, project: dict[str, Any], started: list[str]
) -> None:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    action = await _action(pid, "A post", origin="transition")
    async with session_scope(orgs="*") as session:
        row = await session.get(Action, action)
        assert row is not None
        row.approval = {"approvers": [{"role": "project_owner", "min": 2}]}
    when = utcnow() + timedelta(days=5)
    first = await _decide(lea, pid, action, decision="approve", send_at=when)
    assert first.json()["status"] == "pending_approval" and first.json()["send_at"] is None
    await _member(client, PAUL, "project_owner", [])
    paul = await _session(app, PAUL)
    try:
        sooner = utcnow() + timedelta(days=1)
        last = await _decide(paul, pid, action, decision="approve", send_at=sooner)
    finally:
        await paul.aclose()
    assert last.json()["status"] == "approved", last.text
    assert _instant(last.json()["send_at"]) == when and started == []


async def test_an_account_that_ends_before_the_date_is_asked_again_now(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    await _declared(client, provider)
    provider.refreshing, provider.access_ttl_s = False, 10 * 24 * 3600
    await _consent(client, provider, [])
    action = await _proposed(client, app, project["id"])
    pid = project["id"]
    after = await _decide(
        client, pid, action["id"], decision="approve", send_at=utcnow() + timedelta(days=11)
    )
    assert after.status_code == 409, after.text
    said = after.json()
    assert said["code"] == "account_not_connected" and "after your account ends" in said["detail"]
    assert said["accounts"][0]["connector"] == "fournisseur"
    before = await _decide(
        client, pid, action["id"], decision="approve", send_at=utcnow() + timedelta(days=9)
    )
    assert before.status_code == 200 and before.json()["status"] == "approved", before.text


async def test_an_action_settled_after_its_date_leaves_at_once(
    lea: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Action, ActionEffect
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    action = await _action(pid, "A post", origin="transition")
    async with session_scope(orgs="*") as session:
        row = await session.get(Action, action)
        assert row is not None
        row.status, row.send_at = "in_doubt", utcnow() - timedelta(hours=1)
        session.add(
            ActionEffect(
                org_id=row.org_id,
                action_id=row.id,
                position=0,
                key=f"{row.id}:0",
                effect="x",
                status="in_doubt",
            )
        )
    settled = await lea.post(
        f"/api/v1/projects/{pid}/actions/{action}/settlement", json={"outcome": "made", "note": "it is there"}
    )
    assert settled.status_code == 200, settled.text
    assert settled.json()["status"] == "approved" and settled.json()["send_at"] is None
