"""`tracker.update` (ADR 0232): a governed action writes fields and a note on its OWN work item, through its
project's tracker, as the workflow's other tracker writes do.

- An external tracker receives the fields (`set_fields`) and one note under a marker of the effect's key:
  played again, it leaves one note, not two.
- The built-in ServiceNow tracker writes its updatable fields and a work note, and refuses `priority`: the
  action is refused, nothing written.
- An internal tracker holds the item in the platform: nothing is written outside, and the effect says so.
- Without fields nor note, without an approval, or without a work item of the project: refused.
- Its policy is `approval`: a workflow's action that writes on the tracker waits for a person.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.servicenow import FakeServiceNowInstance
from tranibor_adapters.fakes.tracker import FakeTracker
from tranibor_adapters.tracker.servicenow import ServiceNowTracker
from tranibor_adapters.tracker.servicenow_api import ServiceNowClient


def _use_tracker(monkeypatch: pytest.MonkeyPatch, adapter: Any) -> None:
    """Every project whose tracker is not internal answers with `adapter`."""
    from tranibor_api.services import tickets

    real = tickets.project_tracker

    async def with_it(session: Any, project: Any) -> Any:
        row, _ = await real(session, project)
        return row, (adapter if row is not None and row.type not in {"internal", "fake"} else None)

    monkeypatch.setattr(tickets, "project_tracker", with_it)


async def _external(client: AsyncClient, project: dict[str, Any], kind: str = "github-issues") -> None:
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker",
        json={"type": kind, "config": {"repo": "northwind/billing-api"}},
    )
    assert put.status_code == 200, put.text


async def _action(project_id: str, key: str, status: str = "approved", *, with_item: bool = True) -> str:
    from tranibor_api.db.models import Action, Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item_id = None
        if with_item:
            item = WorkItem(project_id=project_id, tracker_key=key, title="the VPN drops", state="x")
            session.add(item)
            await session.flush()
            item_id = item.id
        project = await session.get(Project, project_id)
        assert project is not None
        action = Action(project_id=project_id, origin="transition", kind="itsm.apply", title="Apply it",
                        params={}, effects=[], proposed_by={}, approval={}, decisions=[], status=status,
                        work_item_id=item_id, org_id=project.org_id)  # fmt: skip
        session.add(action)
        await session.flush()
        return str(action.id)


async def _play(project_id: str, action_id: str, params: dict[str, Any], key: str = "a:1") -> dict[str, Any]:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, effect

    async with session_scope() as session:
        project = await session.get(Project, project_id)
        action = await session.get(Action, action_id)
        assert project is not None and action is not None
        return await effect("tracker.update")(EffectContext(session, action, project, key=key), params)


TRIAGE = {"fields": {"impact": "2", "urgency": "2", "category": "network"}, "note": "Triage approved: VPN."}


async def test_an_external_tracker_receives_the_fields_and_one_note_even_when_played_again(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.effects import effect_policy

    assert effect_policy("tracker.update") == "approval", "writing on the tracker waits for a person"
    fake = FakeTracker("billing-api")
    key = fake.seed("the VPN drops")
    _use_tracker(monkeypatch, fake)
    await _external(client, project)
    action = await _action(project["id"], key)

    done = await _play(project["id"], action, TRIAGE)
    assert done == {
        "key": key,
        "fields": ["category", "impact", "urgency"],
        "note": True,
        "tracker": "github-issues",
        "written": True,
    }
    assert fake.items[key].fields["impact"] == "2" and fake.items[key].fields["category"] == "network"
    assert [c.body for c in fake.items[key].comments] == ["Triage approved: VPN."]

    again = await _play(project["id"], action, TRIAGE)
    assert again == done
    assert len(fake.items[key].comments) == 1, "a replayed effect leaves one note"


async def test_the_built_in_servicenow_tracker_writes_work_notes_and_refuses_priority(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.effects import EffectRefused

    instance = FakeServiceNowInstance()
    number = instance.seed("incident", "the VPN drops")
    http = httpx.AsyncClient(transport=instance.transport())
    client_sn = ServiceNowClient(
        "https://acme.service-now.com", username=instance.username, password=instance.password, client=http
    )
    _use_tracker(
        monkeypatch, ServiceNowTracker(client_sn, webhook_secret="s", assignment_groups=["Service Desk"])
    )
    await _external(client, project)
    action = await _action(project["id"], number)

    await _play(project["id"], action, TRIAGE)
    record = instance.by_number(number)
    assert (record["impact"], record["urgency"], record["category"]) == ("2", "2", "network")
    assert [n for n in instance.journal(number) if "Triage approved" in n], "a work note"
    assert not instance.journal(number, "comments"), "never a customer-visible comment"
    await _play(project["id"], action, TRIAGE)
    assert len([n for n in instance.journal(number) if "Triage approved" in n]) == 1

    with pytest.raises(EffectRefused, match="priority is never written"):
        await _play(project["id"], action, {"fields": {"priority": "1"}}, key="a:2")
    assert instance.by_number(number)["priority"] == "5"


async def test_an_internal_tracker_writes_nothing_outside_and_says_so(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    action = await _action(project["id"], "BIL-9")
    done = await _play(project["id"], action, TRIAGE)
    assert done["tracker"] == "internal" and done["written"] is False


@pytest.mark.parametrize(
    ("params", "status", "with_item", "refusal"),
    [
        ({}, "approved", True, "needs `fields` or a `note`"),
        ({"fields": ["impact"]}, "approved", True, "is a mapping"),
        (TRIAGE, "pending_approval", True, "not approved"),
        (TRIAGE, "approved", False, "no work item"),
    ],
    ids=["nothing", "fields-not-a-mapping", "not-approved", "no-work-item"],
)
async def test_what_cannot_be_written_is_refused_before_the_tracker(
    client: AsyncClient,
    project: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    params: dict[str, Any],
    status: str,
    with_item: bool,
    refusal: str,
) -> None:
    from tranibor_api.effects import EffectRefused

    fake = FakeTracker("billing-api")
    key = fake.seed("the VPN drops")
    _use_tracker(monkeypatch, fake)
    await _external(client, project)
    action = await _action(project["id"], key, status, with_item=with_item)
    with pytest.raises(EffectRefused, match=refusal):
        await _play(project["id"], action, params)
    assert not [c for c in fake.calls if c[0] in {"set_fields", "upsert_status_comment"}]
