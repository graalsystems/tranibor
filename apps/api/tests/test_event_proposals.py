"""An event proposal waits in my pending list and only my session confirms it (S89-67, ADR 0273 §11).

A person's `propose` rule files a proposal when an event addressed to them matches: nothing starts. It is the
person's own: `/me/pending` lists it, nobody else reads it, a token cannot confirm it, a stale sign-in cannot
either, and a confirmation re-checks the person's right in the project at that moment, then files the work
item as the person (`person:<email>`) through the one creation path. A proposal expires after seven days.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from tranibor_core.domain import aware
from tranibor_testkit.api import SUITE_ON_POSTGRES

from .agent_scopes_kit import add_member, make_project
from .conftest import login
from .kits.assistant_launches import publish_review
from .kits.spaces import become_space
from .test_chat_door import TEXT, _configure, _link, _rows
from .test_event_rules import (  # noqa: F401
    RULES,
    _decide,
    _dm,
    _event,
    _items,
    _member,
    _mention,
    _outcomes,
    _post,
    _write,
    intake_clock,
)

#: A row lock queues two requests only on PostgreSQL (`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`): SQLite has none.
on_postgres = pytest.mark.skipif(not SUITE_ON_POSTGRES, reason="row locks exist on PostgreSQL only")
PENDING = "/api/v1/me/pending"
PROPOSALS = "/api/v1/me/event-proposals"
WAITING = "/api/v1/me/waiting"
PROPOSE = {"project": "billing-api", "workflow": "review", "fields": {"portfolio": "/where/channel"}}
ANN, BOB = "ann@northwind.dev", "bob@northwind.dev"


@pytest.fixture
async def door(app: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    # The intake's deadline is the door's answer to a slow intake, tested where it is the point (with its
    # own short value); elsewhere a loaded CI runner must not turn a routed event into a 503.
    from tranibor_api.services import chat_intake

    monkeypatch.setattr(chat_intake, "DEADLINE_S", 60.0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.fixture
async def people(client: AsyncClient, org: str, app: Any) -> AsyncIterator[dict[str, AsyncClient]]:
    """A Slack connector, a shared project that publishes `review`, Ann (a contributor there) and Bob (a
    viewer of the organisation, nothing in the project), each with a PROVEN Slack account and a session."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    project = await make_project(client, "billing-api")  # as the organisation's administrator
    await _configure(client)
    await publish_review(client, project["id"])
    await add_member(client, ANN, "viewer")
    await add_member(client, BOB, "viewer")
    await add_member(client, ANN, "contributor", "billing-api")
    found: dict[str, AsyncClient] = {}
    for email, slack_id in ((ANN, "U0ANN"), (BOB, "U0BOB")):
        found[email.split("@")[0]] = person = AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        )
        await login(person, email)
        async with session_scope(orgs="*") as session:
            user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        await _link(user.id, slack_id)
    yield found
    for person in found.values():
        await person.aclose()


async def _proposals() -> list[Any]:
    from tranibor_api.db.models import EventProposal
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = list(
            (await session.execute(select(EventProposal).order_by(EventProposal.created_at))).scalars()
        )
        for row in found:
            session.expunge(row)
        return found


async def _audit(action: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())
        for row in found:
            session.expunge(row)
        return found


async def _proposed(door: AsyncClient, ann: AsyncClient, **over: Any) -> str:
    """Ann's `propose` rule, a colleague's mention of her, and the id of what waits for her."""
    await _write(
        ann,
        name="reviews",
        action="propose",
        target=over.pop("target", PROPOSE),
        **{"from": "anyone"},
        **over,
    )
    await _post(door, _mention(f"Ev-{time.monotonic_ns()}", "U0ANN", channel="C1"))
    (row,) = [p for p in await _proposals() if p.status == "proposed"][-1:]
    return str(row.id)


# ───────────────────────────── it waits, and is mine ─────────────────────────────


async def test_a_propose_rule_files_a_proposal_that_waits_in_my_pending_list(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann, bob = people["ann"], people["bob"]
    rule = await _write(ann, name="reviews", action="propose", target=PROPOSE, **{"from": "anyone"})
    await _post(door, _mention("Ev-1", "U0ANN", channel="C7"))
    [row] = await _rows()
    assert (row.outcome, row.rule_id) == ("routed", rule["id"])

    assert await _items() == [], "a proposal starts nothing"
    [held] = await _proposals()
    assert (held.status, held.workflow, held.fields, held.rule_id) == (
        "proposed",
        "review",
        {"portfolio": "C7"},
        rule["id"],
    )
    assert held.title == "reviews (slack)", "the title names the rule"
    assert TEXT not in repr(vars(held)), "the event's words are kept only where a pointer takes them"
    assert abs(aware(held.expires_at) - aware(held.created_at) - timedelta(days=7)) < timedelta(minutes=5)

    pending = (await ann.get(PENDING)).json()["items"]
    [mine] = [i for i in pending if i["kind"] == "event_proposal"]
    assert mine["id"] == held.id and mine["where"]["project_slug"] == "billing-api"
    assert mine["decision"]["path"] == f"/me/event-proposals/{held.id}/confirm"
    assert mine["decision"]["url"].endswith(f"/space?proposal={held.id}"), "the console page that answers it"
    assert mine["due_at"] is not None
    # The waiting list opens it where it is answered: My space's waiting band (ADR 0348), a real page.
    waiting = (await ann.get(WAITING)).json()["items"]
    [band] = [i for i in waiting if i["source"] == "event_proposal"]
    assert band["open_path"] == f"/space?proposal={held.id}"
    assert [i for i in (await bob.get(PENDING)).json()["items"] if i["kind"] == "event_proposal"] == []
    await add_member(client, BOB, "contributor", "billing-api")  # he could confirm one, still not hers
    assert [i for i in (await bob.get(PENDING)).json()["items"] if i["kind"] == "event_proposal"] == []

    shown = (await ann.get(f"{PROPOSALS}/{held.id}")).json()
    assert (
        shown["status"] == "proposed"
        and shown["fields"] == {"portfolio": "C7"}
        and shown["project_slug"] == "billing-api"
    )


async def test_another_persons_proposal_is_unknown_to_me(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    pid = await _proposed(door, people["ann"])
    bob = people["bob"]
    assert (await bob.get(f"{PROPOSALS}/{pid}")).status_code == 404
    assert (await bob.post(f"{PROPOSALS}/{pid}/confirm")).status_code == 404
    assert (await bob.post(f"{PROPOSALS}/{pid}/refuse", json={"reason": "no"})).status_code == 404
    assert [p.status for p in await _proposals()] == ["proposed"] and await _items() == []


# ───────────────────────────── only my session confirms it ─────────────────────────────


async def test_a_token_cannot_confirm_an_event_proposal(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann = people["ann"]
    pid = await _proposed(door, ann)
    token = (await ann.post("/api/v1/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    async with AsyncClient(transport=ann._transport, base_url="http://test") as machine:  # no cookie
        for verb, path, body in (
            ("GET", f"{PROPOSALS}/{pid}", None),
            ("POST", f"{PROPOSALS}/{pid}/confirm", None),
            ("POST", f"{PROPOSALS}/{pid}/refuse", {"reason": "x"}),
        ):
            refused = await machine.request(verb, path, json=body, headers=bearer)
            assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session", path
    assert [p.status for p in await _proposals()] == ["proposed"]
    assert await _items() == [], "a token started nothing"


async def test_confirming_files_the_work_item_as_the_person(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann = people["ann"]
    pid = await _proposed(door, ann)
    done = await ann.post(f"{PROPOSALS}/{pid}/confirm")
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["status"] == "confirmed" and body["work_item_key"] and body["decided_at"]

    [item] = await _items()
    assert item.initiated_by == "person:ann@northwind.dev", "filed as the person who confirmed it"
    assert item.reporter == ANN and item.workflow_def_id is not None and item.fields == {"portfolio": "C1"}
    assert TEXT not in item.title and TEXT not in (item.body_snapshot or "")
    assert [i for i in (await ann.get(PENDING)).json()["items"] if i["kind"] == "event_proposal"] == []

    again = await ann.post(f"{PROPOSALS}/{pid}/confirm")
    assert again.status_code == 409 and again.json()["code"] == "proposal_decided"
    assert len(await _items()) == 1, "confirming twice files once"
    [audit] = await _audit("event_proposal.confirm")
    assert audit.target_type == "event_proposal" and audit.target_id == pid
    assert audit.payload["project"] == "billing-api" and audit.payload["work_item"] == item.id
    assert await _audit("event_proposal.refuse") == []


async def test_confirming_rechecks_my_right_in_the_project_at_that_moment(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    from tranibor_api.db.models import Membership, Project
    from tranibor_api.db.session import session_scope

    ann = people["ann"]
    pid = await _proposed(door, ann)
    async with session_scope(orgs="*") as session:  # her project role is withdrawn after the proposal
        project_id = (
            await session.execute(select(Project.id).where(Project.slug == "billing-api"))
        ).scalar_one()
        await session.execute(delete(Membership).where(Membership.project_id == project_id))
    assert [i for i in (await ann.get(PENDING)).json()["items"] if i["kind"] == "event_proposal"] == [], (
        "the list never offers what the decision would refuse"
    )
    refused = await ann.post(f"{PROPOSALS}/{pid}/confirm")
    assert refused.status_code == 403 and refused.json()["code"] == "proposal_forbidden"
    assert await _items() == [] and [p.status for p in await _proposals()] == ["proposed"]


async def test_a_sign_in_older_than_ten_minutes_cannot_confirm(
    door: AsyncClient, people: dict[str, AsyncClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import freshness

    ann = people["ann"]
    pid = await _proposed(door, ann)
    real = time.time
    monkeypatch.setattr(freshness.time, "time", lambda: real() + 11 * 60)
    stale = await ann.post(f"{PROPOSALS}/{pid}/confirm")
    assert stale.status_code == 401 and stale.json()["errors"][0]["error"] == "step_up_required"
    assert await _items() == []
    monkeypatch.setattr(freshness.time, "time", lambda: real() + 5 * 60)
    assert (await ann.post(f"{PROPOSALS}/{pid}/confirm")).status_code == 200


async def test_a_proposal_expires_after_seven_days(door: AsyncClient, people: dict[str, AsyncClient]) -> None:
    from tranibor_api.db.models import EventProposal
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    ann = people["ann"]
    pid = await _proposed(door, ann)
    [held] = await _proposals()
    assert timedelta(days=6, hours=23) < aware(held.expires_at) - utcnow() <= timedelta(days=7)
    async with session_scope(orgs="*") as session:
        row = await session.get(EventProposal, pid)
        assert row is not None
        row.expires_at = utcnow() - timedelta(minutes=1)
    assert [i for i in (await ann.get(PENDING)).json()["items"] if i["kind"] == "event_proposal"] == []
    assert (await ann.get(f"{PROPOSALS}/{pid}")).json()["status"] == "expired"
    gone = await ann.post(f"{PROPOSALS}/{pid}/confirm")
    assert gone.status_code == 409 and gone.json()["code"] == "proposal_expired"
    assert (await ann.post(f"{PROPOSALS}/{pid}/refuse", json={"reason": "late"})).status_code == 409
    assert await _items() == []


async def test_a_workflow_that_refuses_the_fields_files_nothing_and_the_proposal_waits(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann = people["ann"]
    pid = await _proposed(
        door, ann, target={"project": "billing-api", "workflow": "review"}
    )  # no `portfolio`
    refused = await ann.post(f"{PROPOSALS}/{pid}/confirm")
    assert refused.status_code == 422, refused.text
    assert await _items() == [] and [p.status for p in await _proposals()] == ["proposed"]


async def test_refusing_keeps_the_reason_and_needs_my_session(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann = people["ann"]
    pid = await _proposed(door, ann)
    assert (await ann.post(f"{PROPOSALS}/{pid}/refuse", json={})).status_code == 422
    assert (await ann.post(f"{PROPOSALS}/{pid}/refuse", json={"reason": ""})).status_code == 422
    done = await ann.post(f"{PROPOSALS}/{pid}/refuse", json={"reason": "not mine to review"})
    assert done.status_code == 200 and done.json()["status"] == "refused"
    assert (await ann.get(f"{PROPOSALS}/{pid}")).json()["reason"] == "not mine to review"
    assert [i for i in (await ann.get(PENDING)).json()["items"] if i["kind"] == "event_proposal"] == []
    assert (await ann.post(f"{PROPOSALS}/{pid}/confirm")).status_code == 409
    assert await _items() == []
    [audit] = await _audit("event_proposal.refuse")
    assert audit.target_type == "event_proposal" and audit.target_id == pid
    assert audit.payload["reason"] == "not mine to review"
    assert await _audit("event_proposal.confirm") == []

    again = await ann.post(f"{PROPOSALS}/{pid}/refuse", json={"reason": "twice"})
    assert again.status_code == 409 and again.json()["code"] == "proposal_decided"
    assert (await ann.get(f"{PROPOSALS}/{pid}")).json()["reason"] == "not mine to review"
    other = await _proposed(door, ann)
    assert (await ann.post(f"{PROPOSALS}/{other}/confirm")).status_code == 200
    late = await ann.post(f"{PROPOSALS}/{other}/refuse", json={"reason": "too late"})
    assert late.status_code == 409 and late.json()["code"] == "proposal_decided"


async def test_a_workflow_unpublished_after_the_proposal_cannot_be_confirmed(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import WorkflowDef
    from tranibor_api.db.session import session_scope

    ann = people["ann"]
    pid = await _proposed(door, ann)
    async with session_scope(orgs="*") as session:
        await session.execute(update(WorkflowDef).where(WorkflowDef.name == "review").values(is_active=False))
    gone = await ann.post(f"{PROPOSALS}/{pid}/confirm")
    assert gone.status_code == 409 and gone.json()["code"] == "workflow_gone", gone.text
    assert await _items() == [] and [p.status for p in await _proposals()] == ["proposed"]
    assert await _audit("event_proposal.confirm") == []


@on_postgres
async def test_two_confirmations_at_once_start_one_work_item(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    """The status is read and then acted on: without the row lock (PostgreSQL) both read `proposed` and both
    file a work item, one orphaned. The second waits, sees `confirmed` and gets the 409."""
    ann = people["ann"]
    pid = await _proposed(door, ann)
    answers = await asyncio.gather(*(ann.post(f"{PROPOSALS}/{pid}/confirm") for _ in range(2)))
    assert sorted(a.status_code for a in answers) == [200, 409], [a.text for a in answers]
    [lost] = [a for a in answers if a.status_code == 409]
    assert lost.json()["code"] == "proposal_decided"
    assert len(await _items()) == 1, "one proposal, one work item"
    assert len(await _audit("event_proposal.confirm")) == 1


@on_postgres
async def test_a_confirmation_and_a_refusal_at_once_decide_once(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann = people["ann"]
    pid = await _proposed(door, ann)
    confirmed, refused = await asyncio.gather(
        ann.post(f"{PROPOSALS}/{pid}/confirm"), ann.post(f"{PROPOSALS}/{pid}/refuse", json={"reason": "no"})
    )
    assert sorted((confirmed.status_code, refused.status_code)) in ([200, 409],), (
        confirmed.text,
        refused.text,
    )
    [held] = await _proposals()
    decided = len(await _audit("event_proposal.confirm")) + len(await _audit("event_proposal.refuse"))
    assert decided == 1 and len(await _items()) == (1 if held.status == "confirmed" else 0)


# ───────────────────────────── what a rule may propose ─────────────────────────────


async def test_a_rule_that_proposes_what_cannot_be_started_files_nothing_and_says_why(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann, bob = people["ann"], people["bob"]
    for name, target in (
        ("nowhere", {"project": "nope", "workflow": "review"}),
        ("no flow", {"project": "billing-api", "workflow": "nope"}),
    ):
        await _write(ann, name=name, action="propose", target=target, contains=name, **{"from": "anyone"})
    await _write(bob, name="not mine", action="propose", target=PROPOSE, **{"from": "anyone"})
    await _post(door, _mention("Ev-a", "U0ANN").replace(b"<@U0ANN>", b"<@U0ANN> nowhere"))
    await _post(door, _mention("Ev-b", "U0ANN").replace(b"<@U0ANN>", b"<@U0ANN> no flow"))
    await _post(door, _mention("Ev-c", "U0BOB"))
    assert _outcomes(await _rows()) == [
        ("refused", "project_unknown"),
        ("refused", "workflow_unknown"),
        ("refused", "no_project_right"),
    ]
    assert await _proposals() == [] and await _items() == []


async def test_a_personal_space_cannot_be_the_target_of_a_proposal(
    client: AsyncClient, door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    ann = people["ann"]
    space = await make_project(client, "ann-space")
    await publish_review(client, space["id"])
    await add_member(client, ANN, "contributor", "ann-space")
    async with session_scope(orgs="*") as session:
        owner = (await session.execute(select(User.id).where(User.email == ANN))).scalar_one()
    await become_space(space["id"], owner)
    await _write(
        ann, name="mine", action="propose", target={**PROPOSE, "project": "ann-space"}, **{"from": "anyone"}
    )
    await _post(door, _mention("Ev-p", "U0ANN"))
    assert _outcomes(await _rows()) == [("refused", "project_unknown")]
    assert await _proposals() == []


async def test_the_same_event_for_the_same_rule_is_one_proposal_and_a_person_holds_a_bounded_number(
    door: AsyncClient, people: dict[str, AsyncClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import event_proposals

    ann = people["ann"]
    rule = await _write(
        ann, name="reviews", action="propose", target=PROPOSE, **{"from": "anyone"}, limit_per_hour=60
    )
    event = _event("Ev-same", kind="mention", actor={"id": "U0OTHER", "instance": _event().instance})
    assert (await _decide(event)).outcome == "routed"
    assert (await _decide(event)).outcome == "routed", "the replay files nothing more"
    assert len(await _proposals()) == 1

    monkeypatch.setattr(event_proposals, "MAX_OPEN", 2)
    assert (
        await _decide(_event("Ev-2", kind="mention", actor={"id": "U0OTHER", "instance": event.instance}))
    ).outcome == "routed"
    over = await _decide(_event("Ev-3", kind="mention", actor={"id": "U0OTHER", "instance": event.instance}))
    assert (over.outcome, over.reason, over.rule_id) == ("refused", "too_many_proposals", rule["id"])
    assert len(await _proposals()) == 2


async def test_a_permalink_is_cut_at_2048_characters(people: dict[str, AsyncClient]) -> None:
    await _write(people["ann"], name="reviews", action="propose", target=PROPOSE, **{"from": "anyone"})
    link = "https://acme.slack.com/archives/C1/p" + "9" * 3000
    event = _event("Ev-link", kind="mention", actor={"id": "U0OTHER", "instance": _event().instance})
    assert (await _decide(event.model_copy(update={"permalink": link}))).outcome == "routed"
    [held] = await _proposals()
    assert held.permalink == link[:2048] and len(held.permalink) == 2048
    shown = (await people["ann"].get(f"{PROPOSALS}/{held.id}")).json()
    assert len(shown["permalink"]) == 2048


async def test_a_member_with_the_right_sees_none_of_anothers_proposals_in_pending_and_waiting(
    door: AsyncClient, people: dict[str, AsyncClient], client: AsyncClient
) -> None:
    """On SQLite no RLS backs this: the owner filter of `waiting()` alone keeps Ann's proposal from Bob, who
    may control items in the same project."""
    pid = await _proposed(door, people["ann"])
    await add_member(client, BOB, "contributor", "billing-api")
    bob = people["bob"]
    assert [i for i in (await bob.get(PENDING)).json()["items"] if i["kind"] == "event_proposal"] == []
    assert [i for i in (await bob.get("/api/v1/me/waiting")).json()["items"] if i.get("id") == pid] == []
    ann_items = (await people["ann"].get(PENDING)).json()["items"]
    assert [i["id"] for i in ann_items if i["kind"] == "event_proposal"] == [pid]


async def test_a_rule_takes_only_the_events_content_into_a_proposal(people: dict[str, AsyncClient]) -> None:
    """The pointers of a rule are checked when it is written: the event's people are never copied."""
    ann = people["ann"]
    for pointer in ("/actor/id", "/addressed", "/addressed/0/id", "text", "/", "/text/../actor"):
        refused = await ann.post(
            RULES,
            json={"org": "northwind", "name": "x", "action": "propose", "from": "anyone",
                  "target": {"project": "p", "workflow": "w", "fields": {"who": pointer}}},
        )  # fmt: skip
        assert refused.status_code == 422, pointer
    ok = await ann.post(
        RULES,
        json={"org": "northwind", "name": "x", "action": "propose", "from": "anyone",
              "target": {"project": "p", "workflow": "w", "fields": {"a": "/text", "b": "/where/channel"}}},
    )  # fmt: skip
    assert ok.status_code == 201, ok.text


async def test_a_field_is_cut_at_two_thousand_characters() -> None:
    from tranibor_api.services.event_proposals import take

    event = _event().model_copy(update={"text": "x" * 5000})
    assert len(take(event, {"a": "/text"})["a"]) == 2000


async def test_a_pointer_to_nothing_or_to_more_than_a_scalar_takes_nothing() -> None:
    from tranibor_api.services.event_proposals import take

    event = _event()
    assert take(event, {"a": "/text", "b": "/where", "c": "/where/thread", "d": "/nothing/here"}) == {
        "a": TEXT
    }
