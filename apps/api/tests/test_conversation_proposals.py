"""Platform proposals in a discussion (S63-62): `propose_item_action` and `save_to_ticket`.

Proposals only: calling a tool stores a `write` action of the reserved need `tranibor` and does nothing.
The person confirms it in a person session, one gesture, and the proposal is checked again then: their
right on that work item, the state of the work item. The pause, resume and replay go through the console's
own services; a save is a file handed to the work item (ADR 0201) when its workflow takes markdown, else a
note of the work item.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore

from .agent_scopes_kit import add_member, as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import installation_id
from .kits.conversation_proposals import (
    ADMIN,
    FORM,
    INPUTS,
    MARKDOWN,
    ME,
    _confirm,
    _conversation,
    _propose,
    _publish,
    _ready,
    _set_up,
)
from .kits.conversations import _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")


@pytest.fixture
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


def _told(upstream: Upstream) -> str:
    (_, last) = upstream.model.requests[-1]
    return " ".join(str(m["content"]) for m in last["messages"] if m["role"] == "tool")


def _controls() -> list[dict[str, Any]]:
    from tranibor_api.temporal import FakeTemporal, get_temporal

    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    return [dict(payload) for _, name, payload in fake.signals if name == "control"]


async def _row(item_id: str) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        session.expunge(row)
        return row


async def _set(item_id: str, **fields: Any) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        for name, value in fields.items():
            setattr(row, name, value)


async def _artifacts(item_id: str) -> list[Any]:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(ArtifactRecord).where(ArtifactRecord.work_item_id == item_id))
        found = list(rows.scalars())
        for row in found:
            session.expunge(row)
        return found


async def _reads() -> list[tuple[str, str, str | None]]:
    from tranibor_api.db.models import AssistantRead
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(AssistantRead).order_by(AssistantRead.at))
        return [(r.need, r.operation, r.work_item_key) for r in rows.scalars()]


def _pause(item: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"work_item": item["tracker_key"], "action": "pause", **extra}


async def test_a_pause_is_proposed_in_plain_words_and_nothing_happens(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _ready(client, project, offline)
    before = len(_controls())
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation, "propose_item_action", _pause(item))

    (_, first) = upstream.model.requests[0]
    assert {"propose_item_action", "save_to_ticket"} <= {t["function"]["name"] for t in first["tools"]}
    assert action["kind"] == "write" and action["need"] == "tranibor" and action["status"] == "proposed"
    assert action["summary"].startswith(f"Pause {item['tracker_key']} at step "), action["summary"]
    assert "NOTHING was done" in _told(upstream)
    assert len(_controls()) == before, "a proposal signals nothing"
    assert not (await _row(item["id"])).paused
    assert ("tranibor", "propose_item_action", item["tracker_key"]) in await _reads()


async def test_confirming_pauses_through_the_console_service_once(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _ready(client, project, offline)
    before = len(_controls())
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation, "propose_item_action", _pause(item))

    confirmed = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "executed" and body["result"]["action"] == "pause"
    (signal,) = _controls()[before:]
    assert signal["action"] == "pause" and signal["by"] == ADMIN
    assert (await _row(item["id"])).paused

    again = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert again.status_code == 409 and again.json()["code"] == "action_executed"
    assert len(_controls()) == before + 1, "one gesture, one signal"


async def test_a_resume_is_proposed_only_for_a_paused_work_item(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _ready(client, project, offline)
    conversation = await _conversation()
    resume = {"work_item": item["tracker_key"], "action": "resume"}
    assert await _propose(client, upstream, conversation, "propose_item_action", resume) == []
    assert "is not paused" in _told(upstream)

    await _set(item["id"], paused=True)
    (action,) = await _propose(client, upstream, conversation, "propose_item_action", resume)
    assert action["summary"].startswith(f"Resume {item['tracker_key']}, paused at step ")
    assert (await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")).status_code == 200
    assert _controls()[-1]["action"] == "resume" and not (await _row(item["id"])).paused


async def test_a_replay_names_the_step_and_a_wrong_step_is_not_proposed(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _ready(client, project, offline)
    conversation = await _conversation()
    wrong = {"work_item": item["tracker_key"], "action": "rerun_stage", "stage": "No such step"}
    assert await _propose(client, upstream, conversation, "propose_item_action", wrong) == []
    assert "not No such step" in _told(upstream)

    state = (await _row(item["id"])).state
    right = {"work_item": item["tracker_key"], "action": "rerun_stage", "stage": state}
    (action,) = await _propose(client, upstream, conversation, "propose_item_action", right)
    assert action["summary"].startswith("Run step ") and action["summary"].endswith(
        f"of {item['tracker_key']} again"
    )
    assert (await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")).status_code == 200
    assert _controls()[-1]["action"] == "rerun_stage"


async def test_the_state_is_checked_again_at_confirmation(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _ready(client, project, offline)
    before = len(_controls())
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation, "propose_item_action", _pause(item))

    await _set(item["id"], paused=True)  # someone else paused it meanwhile
    refused = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert refused.status_code == 409 and refused.json()["code"] == "item_state_changed"
    assert "already paused" in refused.json()["detail"]

    await _set(item["id"], paused=False, state="no-longer-there")  # and it moved on
    moved = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert moved.status_code == 409 and moved.json()["code"] == "item_state_changed"
    assert len(_controls()) == before, "nothing was signalled"
    (still,) = (await client.get(f"{ME}/{conversation}/actions")).json()["items"]
    assert still["status"] == "proposed"


async def test_a_person_without_the_right_is_not_offered_the_action(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _ready(client, project, offline)
    await add_member(client, "reader@northwind.dev", "viewer")
    conversation = await _conversation("reader@northwind.dev")
    await as_user(client, "reader@northwind.dev")
    assert await _propose(client, upstream, conversation, "propose_item_action", _pause(item)) == []
    assert "may control" in _told(upstream)
    unknown = _pause(item) | {"work_item": "NOPE-1"}
    assert await _propose(client, upstream, conversation, "propose_item_action", unknown) == []


async def test_a_right_lost_after_the_proposal_leaves_nothing_done(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import Membership, Project
    from tranibor_api.db.session import session_scope

    item = await _ready(client, project, offline)
    before = len(_controls())
    await add_member(client, "dev@northwind.dev", "viewer")
    await add_member(client, "dev@northwind.dev", "contributor", project="billing-api")
    conversation = await _conversation("dev@northwind.dev")
    await as_user(client, "dev@northwind.dev")
    (action,) = await _propose(client, upstream, conversation, "propose_item_action", _pause(item))

    async with session_scope(orgs="*") as session:
        pid = (await session.execute(select(Project.id).where(Project.slug == "billing-api"))).scalar_one()
        from sqlalchemy import delete

        await session.execute(delete(Membership).where(Membership.project_id == pid))
    await as_user(client, "dev@northwind.dev")
    refused = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert refused.status_code == 403 and refused.json()["code"] == "item_forbidden"
    assert len(_controls()) == before and not (await _row(item["id"])).paused


async def test_an_api_token_cannot_confirm(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, app: Any
) -> None:
    item = await _ready(client, project, offline)
    before = len(_controls())
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation, "propose_item_action", _pause(item))
    token = (await client.post("/api/v1/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as by_token:
        refused = await by_token.post(
            f"{ME}/{conversation}/actions/{action['id']}/confirm",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"
    assert len(_controls()) == before and not (await _row(item["id"])).paused


async def test_a_refused_proposal_does_nothing(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _ready(client, project, offline)
    before = len(_controls())
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation, "propose_item_action", _pause(item))
    refused = await client.post(f"{ME}/{conversation}/actions/{action['id']}/refuse")
    assert refused.status_code == 200 and refused.json()["status"] == "refused"
    assert (await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")).status_code == 409
    assert len(_controls()) == before


async def test_a_save_is_a_note_of_the_work_item_when_its_workflow_takes_no_file(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, store: FakeObjectStore
) -> None:
    item = await _ready(client, project, offline)
    conversation = await _conversation()
    arguments = {"work_item": item["tracker_key"], "title": "Supplier findings", "markdown": MARKDOWN}
    (action,) = await _propose(client, upstream, conversation, "save_to_ticket", arguments)
    assert action["summary"] == f"Save “Supplier findings” to {item['tracker_key']} as a note"
    assert action["target"]["path"] == "artefact" and await _artifacts(item["id"]) == []

    confirmed = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["result"]["path"] == "artefact"
    (row,) = await _artifacts(item["id"])
    assert row.name == "note-Supplier-findings.md" and row.type == "markdown"
    assert row.run_id == f"assistant:{conversation}"
    content = await client.get(f"/api/v1/work-items/{item['id']}/artifacts/{row.name}/content")
    assert content.status_code == 200 and content.text == MARKDOWN
    listed = (await client.get(f"/api/v1/work-items/{item['id']}/artifacts")).json()["items"]
    assert [a["name"] for a in listed] == [row.name]

    assert (await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")).status_code == 409
    assert len(await _artifacts(item["id"])) == 1, "one gesture, one save"


async def test_a_save_is_a_handed_file_when_the_workflow_takes_markdown(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, store: FakeObjectStore
) -> None:
    item = await _ready(client, project, offline, {"accept": ["markdown", "pdf"], "max": 3})
    conversation = await _conversation()
    arguments = {"work_item": item["tracker_key"], "title": "Supplier findings", "markdown": MARKDOWN}
    (action,) = await _propose(client, upstream, conversation, "save_to_ticket", arguments)
    assert action["summary"].endswith("as a file its workflow can read")

    confirmed = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["result"]["path"] == "handed_file"
    (row,) = await _artifacts(item["id"])
    assert row.name == "Supplier-findings.md" and row.run_id.startswith("person:")
    listed = (await client.get(f"/api/v1/work-items/{item['id']}/artifacts")).json()["items"]
    assert listed[0]["handed_by"] == "person"


async def test_a_workflow_that_takes_no_markdown_gets_a_note_not_a_handed_file(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, store: FakeObjectStore
) -> None:
    item = await _ready(client, project, offline, {"accept": ["pdf"]})
    conversation = await _conversation()
    arguments = {"work_item": item["tracker_key"], "title": "Supplier findings", "markdown": MARKDOWN}
    (action,) = await _propose(client, upstream, conversation, "save_to_ticket", arguments)
    assert action["target"]["path"] == "artefact"
    assert (await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")).status_code == 200
    (row,) = await _artifacts(item["id"])
    assert row.name.startswith("note-") and not row.run_id.startswith("person:")


async def test_a_person_who_does_not_read_the_work_item_cannot_save_to_it(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, store: FakeObjectStore
) -> None:
    item = await _ready(client, project, offline)
    await add_member(client, "reader@northwind.dev", "viewer")
    conversation = await _conversation("reader@northwind.dev")
    await as_user(client, "reader@northwind.dev")
    arguments = {"work_item": item["tracker_key"], "title": "Notes", "markdown": MARKDOWN}
    assert await _propose(client, upstream, conversation, "save_to_ticket", arguments) == []
    assert await _artifacts(item["id"]) == []


# ---- S63-61: propose_work_item, a form from metadata.inputs, confirmed through tickets.create_work_item ----


async def _items() -> list[str]:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return sorted((await session.execute(select(WorkItem.tracker_key))).scalars())


async def _call_directly(conversation: str, arguments: dict[str, Any]) -> str:
    """The tool called as the loop would call it, whether or not it was offered to the model."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_work_items import call

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        return await call(session, record, arguments)


async def _tools(upstream: Upstream) -> set[str]:
    (_, first) = upstream.model.requests[0]
    return {t["function"]["name"] for t in first["tools"]}


async def test_a_work_item_is_proposed_with_a_form_and_nothing_is_created(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    before = await _items()
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )

    assert "propose_work_item" in await _tools(upstream)
    assert action["kind"] == "launch" and action["need"] == "tranibor" and action["status"] == "proposed"
    assert action["summary"] == "Create the work item “Chase the supplier” in billing-api (core-simple)"
    form = {f["name"]: f for f in action["target"]["form"]["fields"]}
    assert form["supplier"]["required"] and form["supplier"]["value"] == "Acme"
    assert form["days"]["type"] == "integer" and form["days"]["value"] == 2, "the workflow's default"
    assert not form["days"]["required"]
    assert "NOTHING was created" in _told(upstream)
    assert await _items() == before, "a proposal creates no work item"


async def test_a_work_item_proposal_is_booked_once_through_call_extra(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from .kits.conversation_bases import _lines

    await _set_up(client, project, offline)
    conversation = await _conversation()
    await _propose(client, upstream, conversation, "propose_work_item", FORM)

    seen = await _lines(conversation)
    assert [m for k, p, m, *_ in seen["ledger"] if k == "tool"] == ["propose_work_item"]
    assert [e for e in seen["events"] if e[0] == "tranibor.tool.called"] == [
        ("tranibor.tool.called", "propose_work_item", 200)
    ]
    assert [r[:2] for r in seen["reads"] if r[1] == "propose_work_item"] == [
        ("platform", "propose_work_item")
    ], "one journal line, written by the booking, not a second one by the tool"
    assert seen["tool_calls"] == 1


async def test_confirming_creates_the_work_item_through_the_one_path_and_records_it(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    before = await _items()
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )

    confirmed = await _confirm(client, conversation, action)
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "executed"
    key = body["result"]["work_item_key"]
    assert [k for k in await _items() if k not in before] == [key]
    row = await _row(body["result"]["work_item_id"])
    # The card showed the workflow's default (2 days): the work item is born with it (S100-06).
    assert row.tracker_key == key and row.fields == {"supplier": "Acme", "days": 2}
    assert row.reporter == ADMIN and row.initiated_by == f"person:{ADMIN}", row.initiated_by
    assert row.restricted_knowledge == ["investment-assistant-investment-policy"], (
        "the assistant's own restricted base"
    )
    assert body["result"]["url"].endswith(f"/p/billing-api/items/{row.id}")

    again = await _confirm(client, conversation, action)
    assert again.status_code == 409 and again.json()["code"] == "action_executed"
    assert len(await _items()) == len(before) + 1, "one gesture, one work item"


async def test_the_person_edits_the_form_and_the_edits_are_what_is_created(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation, "propose_work_item", FORM)
    form = {f["name"]: f for f in action["target"]["form"]["fields"]}
    assert form["supplier"]["required"] and form["supplier"]["value"] is None, "left for the person"

    edited = {"title": "Chase Globex", "fields": {"supplier": "Globex", "days": 5}}
    done = await _confirm(client, conversation, action, edited)
    assert done.status_code == 200, done.text
    row = await _row(done.json()["result"]["work_item_id"])
    assert row.title == "Chase Globex" and row.fields == {"supplier": "Globex", "days": 5}


async def test_fields_are_validated_at_the_proposal_and_again_at_the_confirmation(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    before = await _items()
    conversation = await _conversation()
    unknown = FORM | {"fields": {"supplier": "Acme", "colour": "red"}}
    assert await _propose(client, upstream, conversation, "propose_work_item", unknown) == []
    assert "do not match the workflow's inputs" in _told(upstream)
    wrong = FORM | {"fields": {"supplier": "Acme", "days": "many"}}
    assert await _propose(client, upstream, conversation, "propose_work_item", wrong) == []
    reserved = FORM | {"fields": {"supplier": "Acme", "tracker": {"id": "x"}}}
    assert await _propose(client, upstream, conversation, "propose_work_item", reserved) == []

    (action,) = await _propose(client, upstream, conversation, "propose_work_item", FORM)
    missing = await _confirm(client, conversation, action)  # the required supplier was never filled
    assert missing.status_code == 422, missing.text
    bad = await _confirm(client, conversation, action, {"fields": {"supplier": "Acme", "colour": "red"}})
    assert bad.status_code == 422, bad.text
    assert await _items() == before, "nothing was created by a refused confirmation"
    (still,) = (await client.get(f"{ME}/{conversation}/actions")).json()["items"]
    assert still["status"] == "proposed"
    assert (await _confirm(client, conversation, action, {"fields": {"supplier": "Acme"}})).status_code == 200


async def test_it_is_refused_without_item_control(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import Membership, Project
    from tranibor_api.db.session import session_scope

    await _set_up(client, project, offline)
    before = await _items()
    await add_member(client, "reader@northwind.dev", "viewer")
    reading = await _conversation("reader@northwind.dev")
    await as_user(client, "reader@northwind.dev")
    upstream.model.say("Nothing to propose.")
    await _say(client, reading, "Start a work item.")
    assert "propose_work_item" not in await _tools(upstream), (
        "not offered to a person who controls no project"
    )
    refused = await _call_directly(reading, FORM | {"fields": {"supplier": "Acme"}})
    assert refused.startswith("not proposed") and "may start work" in refused
    assert (await client.get(f"{ME}/{reading}/actions")).json()["items"] == []

    # A right lost between the proposal and the gesture: 403 and nothing created.
    await add_member(client, "dev@northwind.dev", "viewer")
    await add_member(client, "dev@northwind.dev", "contributor", project="billing-api")
    conversation = await _conversation("dev@northwind.dev")
    await as_user(client, "dev@northwind.dev")
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    async with session_scope(orgs="*") as session:
        from sqlalchemy import delete

        pid = (await session.execute(select(Project.id).where(Project.slug == "billing-api"))).scalar_one()
        await session.execute(delete(Membership).where(Membership.project_id == pid))
    await as_user(client, "dev@northwind.dev")
    forbidden = await _confirm(client, conversation, action)
    assert forbidden.status_code == 403 and forbidden.json()["code"] == "item_forbidden"
    assert await _items() == before


async def test_an_api_token_cannot_confirm_a_work_item(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, app: Any
) -> None:
    await _set_up(client, project, offline)
    before = await _items()
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    token = (await client.post("/api/v1/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as by_token:
        refused = await by_token.post(
            f"{ME}/{conversation}/actions/{action['id']}/confirm",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"
    assert await _items() == before


async def test_a_workflow_that_became_inactive_is_409_and_nothing_is_created(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import WorkflowDef
    from tranibor_api.db.session import session_scope

    await _set_up(client, project, offline)
    before = await _items()
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    async with session_scope(orgs="*") as session:
        for row in (
            await session.execute(select(WorkflowDef).where(WorkflowDef.name == "core-simple"))
        ).scalars():
            row.is_active = False

    refused = await _confirm(client, conversation, action)
    assert refused.status_code == 409 and refused.json()["code"] == "workflow_inactive", refused.text
    assert await _items() == before
    gone = await _call_directly(conversation, FORM | {"fields": {"supplier": "Acme"}})
    assert gone.startswith("not proposed") and "no workflow" in gone, "an inactive workflow is not proposed"


async def test_a_workflow_that_hides_itself_is_not_offered_and_not_confirmed(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    before = await _items()
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    await _publish(client, project, inputs=INPUTS, requestable=False, version=2)

    refused = await _confirm(client, conversation, action)
    assert refused.status_code == 409 and refused.json()["code"] == "workflow_not_requestable", refused.text
    assert await _items() == before
    hidden = await _call_directly(conversation, FORM | {"fields": {"supplier": "Acme"}})
    assert hidden.startswith("not proposed"), "a workflow marked requestable: false is not proposed"

    second = await _conversation()
    upstream.model.say("Nothing to propose.")
    await _say(client, second, "Start something.")
    (_, last) = upstream.model.requests[-1]
    (listed,) = [t for t in last["tools"] if t["function"]["name"] == "propose_work_item"]
    assert "`core-simple`" not in listed["function"]["description"], (
        "the hidden workflow is not in the catalogue"
    )
    # The project's own default: `default-simple` with the `software-delivery` plugin's extension,
    # `default-request` without it (the nightly's `core-without-plugins`, ADR 0181 round D).
    from tranibor_api.services.templates import workflow_without_template

    default = workflow_without_template(has_repository=True).removeprefix("template:").partition("@")[0]
    assert f"`{default}`" in listed["function"]["description"], "the others still are"


async def test_a_bound_organisation_is_offered_no_generic_proposal(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    before = await _items()
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    assert (
        await client.patch("/api/v1/orgs/northwind", json={"start_workflows": "bound"})
    ).status_code == 200

    refused = await _confirm(client, conversation, action)
    assert refused.status_code == 409 and refused.json()["code"] == "start_workflows_bound", refused.text
    assert await _items() == before
    bound = await _call_directly(conversation, FORM | {"fields": {"supplier": "Acme"}})
    assert bound.startswith("not proposed") and "bound" in bound

    second = await _conversation()
    upstream.model.say("Nothing to propose.")
    await _say(client, second, "Start something.")
    (_, last) = upstream.model.requests[-1]
    assert "propose_work_item" not in {t["function"]["name"] for t in last["tools"]}


async def test_the_restricted_mark_of_the_discussion_is_carried_to_the_work_item(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import KnowledgeBase, Organization
    from tranibor_api.db.session import session_scope

    await _set_up(client, project, offline)
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            KnowledgeBase(
                org_id=org.id,
                slug="board-notes",
                name="board",
                scope="org",
                restricted=True,
                serving_mode="files",
                installation_id=await installation_id(),
            )
        )
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    assert action["target"]["restricted_knowledge"] == [
        "board-notes",
        "investment-assistant-investment-policy",
    ]

    done = await _confirm(client, conversation, action)
    assert done.status_code == 200, done.text
    assert (await _row(done.json()["result"]["work_item_id"])).restricted_knowledge == [
        "board-notes",
        "investment-assistant-investment-policy",
    ]


async def test_two_proposals_are_two_cards_and_confirming_one_leaves_the_other(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    before = await _items()
    conversation = await _conversation()
    await _propose(client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "A"}})
    both = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "B"}}
    )
    assert len(both) == 2 and {a["status"] for a in both} == {"proposed"}

    assert (await _confirm(client, conversation, both[0])).status_code == 200
    after = (await client.get(f"{ME}/{conversation}/actions")).json()["items"]
    assert sorted(a["status"] for a in after) == ["executed", "proposed"]
    assert len(await _items()) == len(before) + 1


@pytest.mark.parametrize("tool", ["propose_item_action", "save_to_ticket"])
async def test_a_platform_proposal_made_after_a_restricted_read_carries_the_mark(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, tool: str
) -> None:
    from tranibor_api.services.conversation_web import MARKED_SUMMARY

    from .kits.conversations import proposed_events, taint

    item = await _ready(client, project, offline)
    conversation = await _conversation()
    await taint(conversation)
    arguments = (
        _pause(item)
        if tool == "propose_item_action"
        else {"work_item": item["tracker_key"], "title": "Supplier findings", "markdown": MARKDOWN}
    )
    (action,) = await _propose(client, upstream, conversation, tool, arguments)
    assert action["summary"].endswith(MARKED_SUMMARY), action["summary"]
    (event,) = await proposed_events(conversation)
    assert event["tainted_restricted"] is True and event["summary"].endswith(MARKED_SUMMARY)


async def test_a_work_item_proposed_after_a_restricted_read_carries_the_mark(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.services.conversation_web import MARKED_SUMMARY

    from .kits.conversations import proposed_events, taint

    await _set_up(client, project, offline)
    conversation = await _conversation()
    await taint(conversation)
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    assert action["summary"].endswith(MARKED_SUMMARY), action["summary"]
    (event,) = await proposed_events(conversation)
    assert event["tainted_restricted"] is True and event["summary"].endswith(MARKED_SUMMARY)


async def _comments(item_id: str) -> list[str]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(Event).where(Event.work_item_id == item_id, Event.type == "tranibor.workitem.commented")
        )
        return [str(row.payload["markdown"]) for row in rows.scalars()]


async def test_a_comment_is_proposed_with_its_whole_text_and_posted_only_once_confirmed(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-83: an ended work item takes a comment, through the person's confirmation."""
    item = await _ready(client, project, offline)
    await _set(item["id"], closed_at=datetime.now(UTC))
    conversation = await _conversation()
    text = "Already fixed by 8b57f01. " * 40
    arguments = {"work_item": item["tracker_key"], "markdown": text}
    (action,) = await _propose(client, upstream, conversation, "propose_work_item_comment", arguments)

    assert action["summary"] == f"Comment on {item['tracker_key']}" and action["status"] == "proposed"
    lines = {line["label"]: line["value"] for line in action["preview"]["lines"]}
    assert lines["Text"] == text.strip(), "the person reads exactly what will be posted"
    assert "NOTHING was done" in _told(upstream)
    assert await _comments(item["id"]) == []

    confirmed = await _confirm(client, conversation, action)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["receipt"]["text"] == f"Commented on {item['tracker_key']}"
    assert await _comments(item["id"]) == [text.strip()]
    assert (await _confirm(client, conversation, action)).status_code == 409
    assert await _comments(item["id"]) == [text.strip()]


async def test_a_comment_confirmed_again_after_a_lost_answer_is_posted_once(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S63-83c: the action is the key."""
    from tranibor_adapters.fakes.tracker import FakeTracker
    from tranibor_api.services import tickets

    item = await _ready(client, project, offline)
    fake = FakeTracker("billing-api")
    fake.seed("Wrong total")
    fake.items[item["tracker_key"]] = fake.items.pop(next(iter(fake.items)))

    async def outside(session: Any, project_row: Any) -> Any:
        return SimpleNamespace(type="github-issues"), fake

    monkeypatch.setattr(tickets, "project_tracker", outside)
    conversation = await _conversation()
    arguments = {"work_item": item["tracker_key"], "markdown": "Fixed by 8b57f01."}
    (action,) = await _propose(client, upstream, conversation, "propose_work_item_comment", arguments)

    fake.lost_answers = 1
    assert (await _confirm(client, conversation, action)).status_code == 502
    confirmed = await _confirm(client, conversation, action)
    assert confirmed.status_code == 200, confirmed.text
    assert (await _confirm(client, conversation, action)).status_code == 409
    assert len(fake.items[item["tracker_key"]].comments) == 1
    assert await _comments(item["id"]) == ["Fixed by 8b57f01."]


@pytest.mark.parametrize("tainted", [False, True])
async def test_a_comment_for_a_tracker_outside_is_not_proposed_after_a_restricted_read(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
    tainted: bool,
) -> None:
    from tranibor_adapters.fakes.tracker import FakeTracker
    from tranibor_api.services import tickets

    from .kits.conversations import taint

    item = await _ready(client, project, offline)

    async def outside(session: Any, project_row: Any) -> Any:
        return SimpleNamespace(type="github-issues"), FakeTracker("billing-api")

    monkeypatch.setattr(tickets, "project_tracker", outside)
    conversation = await _conversation()
    if tainted:
        await taint(conversation)
    arguments = {"work_item": item["tracker_key"], "markdown": "Fixed by 8b57f01."}
    actions = await _propose(client, upstream, conversation, "propose_work_item_comment", arguments)

    if tainted:
        assert actions == [] and "restricted content" in _told(upstream)
    else:
        (action,) = actions
        assert action["target"]["tracker"] == "github-issues"
        assert action["preview"]["warnings"] == ["Public in the project's tracker, signed with your address."]
