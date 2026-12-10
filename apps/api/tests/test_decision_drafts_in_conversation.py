"""A discussion prepares the person's decision; the person decides (S63-64, ADR 0163 amended, ADR 0235).

`draft_decision` is offered in a discussion only when `decision_drafts.own_requests` holds a request that
waits for the person. It deposits the same draft as the MCP door's tool, labelled by its origin (`via.door`
is `ask`), and decides nothing: the request keeps waiting, no decision is written or delivered, and no
discussion action exists. The decision is the person's click on `POST /work-items/{id}/decisions`, which an
API token cannot take.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from .agent_scopes_kit import add_member, as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import AUDIENCE, install, installation_id, set_groups
from .kits.conversations import _open, _say
from .kits.human_requests import _request
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

ME = "/api/v1/me/conversations"
ADMIN = "admin@northwind.dev"
OTHER = "max@northwind.dev"
DRAFT = "draft_decision"


async def _ready(client: AsyncClient, offline: Path) -> None:
    await install(client, offline)
    await _agent(client)


async def _conversation(email: str = ADMIN) -> str:
    await set_groups(email, [AUDIENCE])
    return await _open("northwind", email, installation_id=await installation_id())


def _offered(upstream: Upstream) -> set[str]:
    (_, first) = upstream.model.requests[0]
    return {t["function"]["name"] for t in first.get("tools", [])}


def _told(upstream: Upstream) -> str:
    (_, last) = upstream.model.requests[-1]
    return [str(m["content"]) for m in last["messages"] if m["role"] == "tool"][-1]


async def _draft(
    client: AsyncClient, upstream: Upstream, conversation: str, **arguments: Any
) -> dict[str, Any]:
    upstream.model.call(DRAFT, arguments).say("I left you a draft; please review it.")
    answer = await _say(client, conversation, "Prepare my answer.")
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


async def _row(request_id: str) -> Any:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(HumanRequest, request_id)


async def _audit(action: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


async def _count(model: Any, *where: Any) -> int:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return int(
            (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()
        )


async def _decisions_delivered() -> int:
    from tranibor_api.db.models import Event
    from tranibor_contracts import EventType

    return await _count(Event, Event.type == EventType.WORKITEM_HUMAN_DECIDED.value)


async def test_the_tool_is_offered_only_when_a_request_waits_for_the_person(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _ready(client, offline)
    conversation = await _conversation()
    upstream.model.say("Nothing waits for you.")
    assert (await _say(client, conversation, "Anything for me?")).status_code == 200
    assert DRAFT not in _offered(upstream), "no request waits: the tool does not exist"
    assert "propose_item_action" in _offered(upstream), "the other platform tools are unaffected"

    await _request(client, project["id"], "Ship 2.0", user=OTHER)  # another person's request
    upstream.model.say("Still nothing for you.")
    assert (await _say(client, conversation, "And now?")).status_code == 200
    assert DRAFT not in {t["function"]["name"] for t in upstream.model.requests[-1][1].get("tools", [])}

    _, key, _ = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    upstream.model.say("Something waits.")
    assert (await _say(client, conversation, "And now?")).status_code == 200
    (_, last) = upstream.model.requests[-1]
    tools = {t["function"]["name"]: t for t in last["tools"]}
    assert DRAFT in tools
    assert key not in tools[DRAFT]["function"]["description"], "the description is static (ADR 0283)"
    assert "platform_get_pending_decision" in tools[DRAFT]["function"]["description"]


async def test_the_description_of_the_tool_never_changes_with_what_waits_and_the_card_says_it(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """ADR 0283: a description that listed the waiting requests changed the tool list, and with it the
    prompt cache's prefix, at every new request. It is static, and a ticket's or a project's focus card (the
    last message of the prompt) says which requests wait."""
    await _ready(client, offline)
    await set_groups(ADMIN, [AUDIENCE])
    conversation = await _open(
        "northwind",
        ADMIN,
        installation_id=await installation_id(),
        scope=("project", project["id"]),
    )
    _, first_key, _ = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    upstream.model.say("Ok.")
    assert (await _say(client, conversation, "Anything for me?")).status_code == 200
    _, second_key, _ = await _request(client, project["id"], "Ship 1.3", user=ADMIN)
    upstream.model.say("Ok.")
    assert (await _say(client, conversation, "And now?")).status_code == 200

    def description(index: int) -> str:
        (_, sent) = upstream.model.requests[index]
        tool = next(t for t in sent["tools"] if t["function"]["name"] == DRAFT)
        return str(tool["function"]["description"])

    assert description(0) == description(-1), "one more request waits: not one byte of the tool changed"
    (_, sent) = upstream.model.requests[-1]
    card = str(sent["messages"][-1]["content"])
    assert card.startswith("<focus_card>") and first_key in card and second_key in card
    assert "Requests that wait for the person" in card


async def test_a_draft_is_deposited_labelled_and_decides_nothing(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import ConversationAction

    await _ready(client, offline)
    item_id, key, request_id = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    conversation = await _conversation()
    delivered = await _decisions_delivered()
    await _draft(client, upstream, conversation, work_item=key, kind="approve", note="The checks are green.")

    assert DRAFT in _offered(upstream)
    assert "NOTHING was decided" in _told(upstream)
    row = await _row(request_id)
    assert row.decided_at is None and row.decision is None, "the request still waits for the person"
    assert row.draft["kind"] == "approve" and row.draft["by"] == ADMIN
    assert row.draft["via"]["door"] == "ask" and row.draft["via"]["client"] == conversation
    assert row.draft["note"] == "The checks are green."
    assert await _audit("workitem.decision") == [], "nothing was decided"
    assert await _decisions_delivered() == delivered, "nothing reached the workflow"
    assert await _count(ConversationAction) == 0, "a draft is not a discussion action (ADR 0168)"
    (entry,) = await _audit("workitem.decision.draft")
    assert entry.payload["request_id"] == request_id and entry.payload["via"]["door"] == "ask"

    shown = (await client.get(f"/api/v1/work-items/{item_id}")).json()["pending_request"]
    assert shown["draft"]["kind"] == "approve", "the ticket page shows the same draft, to review"


async def test_the_answer_says_which_request_it_left_a_draft_for(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _ready(client, offline)
    item_id, key, request_id = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    conversation = await _conversation()
    await _draft(client, upstream, conversation, work_item=key, kind="reject", reason="not yet")

    messages = (await client.get(f"{ME}/{conversation}")).json()["messages"]
    answer = [m for m in messages if m["role"] == "assistant"][-1]
    assert answer["decisions"] == [{"work_item": item_id, "request": request_id}]
    asked = [m for m in messages if m["role"] == "user"][-1]
    assert asked["decisions"] == []


async def test_the_persons_click_decides_through_the_same_route_and_a_token_cannot(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, app: Any
) -> None:
    await _ready(client, offline)
    item_id, key, request_id = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    conversation = await _conversation()
    await _draft(client, upstream, conversation, work_item=key, kind="approve")
    token = (await client.post("/api/v1/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]
    delivered = await _decisions_delivered()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as by_token:
        refused = await by_token.post(
            f"/api/v1/work-items/{item_id}/decisions",
            json={"kind": "approve"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"
    assert (await _row(request_id)).decided_at is None and await _decisions_delivered() == delivered

    decided = await client.post(f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve"})
    assert decided.status_code == 202, decided.text
    assert await _decisions_delivered() == delivered + 1, "the person's decision, and only it, was delivered"
    (decision,) = await _audit("workitem.decision")
    assert decision.payload["draft"] == "same"


async def test_a_request_that_is_not_the_persons_is_refused_like_one_that_does_not_exist(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _ready(client, offline)
    _, mine, _ = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    _, theirs, their_request = await _request(client, project["id"], "Ship 2.0", user=OTHER)
    conversation = await _conversation()

    await _draft(client, upstream, conversation, work_item=theirs, kind="approve")
    foreign = _told(upstream)
    await _draft(client, upstream, conversation, work_item="NOPE-1", kind="approve")
    missing = _told(upstream)
    assert "not drafted" in foreign and foreign.replace(theirs, "X") == missing.replace("NOPE-1", "X")
    assert (await _row(their_request)).draft is None
    assert await _audit("workitem.decision.draft") == []
    assert mine not in foreign


async def test_a_person_without_the_right_to_decide_is_not_offered_the_tool(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _ready(client, offline)
    await add_member(client, "reader@northwind.dev", "viewer")
    await _request(client, project["id"], "Ship 1.2", user="reader@northwind.dev")
    conversation = await _conversation("reader@northwind.dev")
    await as_user(client, "reader@northwind.dev")
    upstream.model.say("Nothing I may answer.")
    assert (await _say(client, conversation, "Anything for me?")).status_code == 200
    assert DRAFT not in _offered(upstream), "own_requests holds no request the viewer may answer"


async def test_a_read_only_discussion_is_offered_no_draft_and_one_called_anyway_is_refused(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _ready(client, offline)
    _, key, request_id = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    conversation = await _conversation()
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.origin = {"project_id": None, "writes": False}
    await _draft(client, upstream, conversation, work_item=key, kind="approve")
    assert DRAFT not in _offered(upstream)
    assert (await _row(request_id)).draft is None


async def test_drafts_are_capped_like_the_doors_writes(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, monkeypatch: Any
) -> None:
    from tranibor_api.services import conversation_decision_drafts as drafts

    monkeypatch.setattr(drafts, "WRITES_PER_DAY", 1)
    await _ready(client, offline)
    _, key, _ = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    conversation = await _conversation()
    await _draft(client, upstream, conversation, work_item=key, kind="approve")
    assert "NOTHING was decided" in _told(upstream)
    await _draft(client, upstream, conversation, work_item=key, kind="reject", reason="changed my mind")
    assert "drafts a day is the limit" in _told(upstream)
    assert len(await _audit("workitem.decision.draft")) == 1


async def test_another_organisations_backlog_does_not_crowd_the_discussions_organisation_out(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """S63-64 review: `own_requests` was read with its limit and filtered to the organisation afterwards, so a
    person with 50 older waiting requests elsewhere was offered no tool here, and refused when they called it
    (the discussion's principal is narrowed to its organisation, so this guards that narrowing)."""
    from datetime import timedelta

    from tranibor_api.db.models import HumanRequest, Membership, Organization, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _ready(client, offline)
    conversation = await _conversation()
    async with session_scope(orgs="*") as session:
        organisation = Organization(slug="contoso", name="Contoso")
        session.add(organisation)
        await session.flush()
        other = Project(org_id=organisation.id, slug="billing-api", name="Contoso billing")
        session.add(other)
        await session.flush()
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        session.add(Membership(user_id=user.id, org_id=organisation.id, role="admin"))
        for number in range(55):
            item = WorkItem(project_id=other.id, tracker_key=f"BIL-{number}", title=f"Old {number}")
            session.add(item)
            await session.flush()
            session.add(
                HumanRequest(
                    work_item_id=item.id,
                    project_id=other.id,
                    kind="approval",
                    payload={"question": "Ship?"},
                    requested_at=utcnow() - timedelta(days=30),
                    assignee={"user": ADMIN, "group": None},
                )
            )
    _, key, _ = await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    upstream.model.call(DRAFT, {"work_item": key, "kind": "approve", "note": "Fine [1]."}).say("Drafted.")
    assert (await _say(client, conversation, "Prepare my answer.")).status_code == 200
    assert DRAFT in _offered(upstream), (
        "the discussion's own request is offered despite the backlog elsewhere"
    )
    assert _told(upstream).startswith(f"Draft left on {key}"), _told(upstream)
