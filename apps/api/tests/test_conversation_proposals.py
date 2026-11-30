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
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_testkit.workflows import CORE_SIMPLE

from .agent_scopes_kit import add_member, as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import AUDIENCE, install, installation_id, set_groups
from .kits.conversations import _open, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

ME = "/api/v1/me/conversations"
ADMIN = "admin@northwind.dev"
MARKDOWN = "# Findings\n\nThe supplier is late twice."


@pytest.fixture
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


async def _workflow(client: AsyncClient, project: dict[str, Any], attachments: dict[str, Any] | None) -> None:
    tracker = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    document = yaml.safe_load(CORE_SIMPLE)
    if attachments is not None:
        document["metadata"]["attachments"] = attachments
    published = await client.put(
        f"/api/v1/projects/{project['id']}/workflow", json={"yaml": yaml.safe_dump(document, sort_keys=False)}
    )
    assert published.status_code == 200, published.text


async def _ready(
    client: AsyncClient, project: dict[str, Any], offline: Path, attachments: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The assistant installed, the project's workflow published, a work item filed; as the administrator."""
    await install(client, offline)
    await _agent(client)
    await _workflow(client, project, attachments)
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Late supplier"}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _conversation(email: str = ADMIN) -> str:
    await set_groups(email, [AUDIENCE])
    return await _open("northwind", email, installation_id=await installation_id())


async def _propose(
    client: AsyncClient, upstream: Upstream, conversation: str, tool: str, arguments: dict[str, Any]
) -> list[dict[str, Any]]:
    upstream.model.call(tool, arguments).say("I proposed it; please confirm.")
    answer = await _say(client, conversation, "Please do that on the ticket.")
    assert answer.status_code == 200, answer.text
    return list((await client.get(f"{ME}/{conversation}/actions")).json()["items"])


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
