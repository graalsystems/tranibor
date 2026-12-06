"""A person's own rules decide what an event addressed to them does (S89-66, ADR 0267 §9 and §10).

The tests post to the real chat door with a real signature, over the real connector, links and rules, and
read what the journal and the work items hold. Each guard has its test: a rule is the person's own and is
written only in their session; an event someone else wrote can never start work in the person's name, in the
rule's 422 and at intake whatever the table holds; the first matching rule acts and does one thing; an
hourly cap bounds a rule; a rule that cannot do what it says starts nothing and says why.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from .kits.assistant_tasks import _ready as _install_the_assistant
from .kits.assistant_tasks import _subscriber, markets, offline  # noqa: F401
from .test_assistant_task_events import _subscribe
from .test_chat_door import (
    DOOR,
    TEAM,
    TEXT,
    _configure,
    _link,
    _rows,
    sign,
)

RULES = "/api/v1/me/event-rules"
TASK = {"installation": "investment-assistant", "task": "meeting_prep"}
SINCE = 1_700_000_000


@pytest.fixture(autouse=True)
def _the_minute_does_not_turn_mid_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """The journal collapses repeats within a minute: pin the intake's clock to the middle of one."""
    from tranibor_api.services import chat_intake
    from tranibor_core import utcnow

    monkeypatch.setattr(chat_intake, "utcnow", lambda: utcnow().replace(second=30, microsecond=0))


@pytest.fixture
async def door(app: Any) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.fixture
async def people(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any
) -> dict[str, AsyncClient]:
    """The assistant installed, a Slack connector, and Ann and Bob, each with a PROVEN Slack account and a
    session of their own."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    await _install_the_assistant(client)
    await _configure(client)
    found: dict[str, AsyncClient] = {}
    for name, slack_id in (("ann", "U0ANN"), ("bob", "U0BOB")):
        found[name] = await _subscriber(client, app, f"{name}@northwind.dev")
        async with session_scope(orgs="*") as session:
            user = (
                await session.execute(select(User).where(User.email == f"{name}@northwind.dev"))
            ).scalar_one()
        await _link(user.id, slack_id)
    return found


def _rule(**over: Any) -> dict[str, Any]:
    return {"org": "northwind", "name": "mine", "action": "notify", "from": "me", **over}


async def _write(person: AsyncClient, **over: Any) -> dict[str, Any]:
    made = await person.post(RULES, json=_rule(**over))
    assert made.status_code == 201, made.text
    return dict(made.json())


def _dm(event_id: str, author: str = "U0ANN", *, text: str = TEXT, channel: str = "D1") -> bytes:
    """A direct message to the app: addressed to its author."""
    return json.dumps(
        {
            "team_id": TEAM,
            "type": "event_callback",
            "event_id": event_id,
            "event_time": int(time.time()),
            "event": {
                "type": "message",
                "channel_type": "im",
                "user": author,
                "user_team": TEAM,
                "text": text,
                "channel": channel,
            },
        }
    ).encode()


def _mention(event_id: str, who: str, author: str = "U0AUTHOR", *, channel: str = "C1") -> bytes:
    """Someone writes in a channel and mentions `who`."""
    return json.dumps(
        {
            "team_id": TEAM,
            "type": "event_callback",
            "event_id": event_id,
            "event_time": int(time.time()),
            "event": {
                "type": "message",
                "channel_type": "channel",
                "user": author,
                "user_team": TEAM,
                "text": f"<@{who}> {TEXT}",
                "channel": channel,
            },
        }
    ).encode()


async def _post(door: AsyncClient, body: bytes) -> None:
    answer = await door.post(DOOR, content=body, headers=sign(body))
    assert answer.status_code == 200, answer.text


async def _items() -> list[Any]:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = list((await session.execute(select(WorkItem).order_by(WorkItem.tracker_key))).scalars())
        for item in found:
            session.expunge(item)
        return found


def _outcomes(rows: list[Any]) -> list[tuple[str, str | None]]:
    return [(r.outcome, r.reason) for r in rows]


# ───────────────────────────── a rule is the person's own ─────────────────────────────


async def test_a_rule_is_written_read_and_deleted_by_its_owner_in_a_session(
    people: dict[str, AsyncClient],
) -> None:
    ann, bob = people["ann"], people["bob"]
    made = await _write(ann, name="notify me", where={"channels": ["C1"]}, contains="Q3", limit_per_hour=3)
    assert made["from"] == "me" and made["position"] == 0 and made["limit_per_hour"] == 3
    assert (await _write(ann, name="second"))["position"] == 1, "a new rule goes last"

    listed = await ann.get(RULES, params={"org": "northwind"})
    assert [r["name"] for r in listed.json()["items"]] == ["notify me", "second"]
    assert (await bob.get(RULES, params={"org": "northwind"})).json()["items"] == [], "nobody else's rules"
    assert (await bob.delete(f"{RULES}/{made['id']}")).status_code == 404, "another person's rule is unknown"

    token = (await ann.post("/api/v1/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    for verb, path, body in (
        ("POST", RULES, _rule()),
        ("GET", f"{RULES}?org=northwind", None),
        ("DELETE", f"{RULES}/{made['id']}", None),
    ):
        refused = await ann.request(verb, path, json=body, headers=bearer)
        assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session", verb
    assert len((await ann.get(RULES, params={"org": "northwind"})).json()["items"]) == 2

    assert (await ann.delete(f"{RULES}/{made['id']}")).status_code == 204
    assert [r["name"] for r in (await ann.get(RULES, params={"org": "northwind"})).json()["items"]] == [
        "second"
    ]
    assert (await ann.post(RULES, json=_rule(org="elsewhere"))).status_code == 404


async def test_a_rule_for_anyones_event_cannot_task_or_start(people: dict[str, AsyncClient]) -> None:
    ann = people["ann"]
    for action, target in (("task", TASK), ("start", {"workflow": "morning-brief"})):
        refused = await ann.post(RULES, json=_rule(action=action, target=target, **{"from": "anyone"}))
        assert refused.status_code == 422, action
        assert "own events only" in refused.text
    for action, target in (("notify", {}), ("propose", {"project": "p", "workflow": "w"})):
        assert (
            await ann.post(RULES, json=_rule(action=action, target=target, **{"from": "anyone"}))
        ).status_code == 201
    # What an action reaches is named, and nothing else.
    for action, target in (
        ("task", {"installation": "x"}),
        ("start", {}),
        ("notify", {"workflow": "w"}),
        ("propose", {"project": "p"}),
    ):
        assert (await ann.post(RULES, json=_rule(action=action, target=target))).status_code == 422, action
    assert (await ann.post(RULES, json=_rule(limit_per_hour=0))).status_code == 422
    assert (await ann.post(RULES, json=_rule(limit_per_hour=61))).status_code == 422


async def test_a_person_keeps_a_bounded_number_of_rules(people: dict[str, AsyncClient]) -> None:
    from tranibor_api.schemas.event_rules import MAX_RULES

    ann = people["ann"]
    for n in range(MAX_RULES):
        await _write(ann, name=f"r{n}")
    assert (await ann.post(RULES, json=_rule())).status_code == 422


# ───────────────────────────── what a rule does ─────────────────────────────


async def test_a_third_party_event_cannot_start_work_in_my_name(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    """The write refuses it (422, above), and so does intake: a `task` and a `start` rule that a migration or
    a bug left with `from: anyone` still start nothing for an event someone else wrote."""
    from tranibor_api.db.models import EventRule, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        ann_id = (
            await session.execute(select(User.id).where(User.email == "ann@northwind.dev"))
        ).scalar_one()
        for position, (action, target) in enumerate(
            (("task", TASK), ("start", {"workflow": "morning-brief"}))
        ):
            session.add(
                EventRule(
                    org_id=org_id,
                    user_id=ann_id,
                    name=action,
                    position=position,
                    sender="anyone",
                    action=action,
                    target=target,
                )
            )
    await _post(door, _mention("Ev-third", "U0ANN"))
    [row] = await _rows()
    assert (row.outcome, row.rule_id) == ("no_rule", None), "the colleague's mention started nothing"
    assert await _items() == [] or all((i.documents or {}).get("task") is None for i in await _items())
    assert not [i for i in await _items() if i.initiated_by.startswith("subscriber:")]

    # The same table, for the same event, with a rule that may only tell: it acts.
    await _write(people["ann"], name="tell me", **{"from": "anyone"})
    await _post(door, _mention("Ev-third-2", "U0ANN"))
    last = (await _rows())[-1]
    assert last.outcome == "routed" and last.rule_id is not None
    assert not [i for i in await _items() if i.initiated_by.startswith("subscriber:")]


async def test_a_guest_with_my_id_in_a_shared_channel_is_not_me(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    """An actor whose workspace is not the connector's is someone else, whatever id it carries."""
    await _subscribe(people["ann"])
    await _write(people["ann"], action="task", target=TASK)
    body = json.loads(_dm("Ev-guest"))
    body["event"]["user_team"] = "T0OTHER"
    raw = json.dumps(body).encode()
    await door.post(DOOR, content=raw, headers=sign(raw))
    assert [r.outcome for r in await _rows() if r.outcome != "refused"] in ([], ["no_rule"], ["unmatched"])
    assert not [i for i in await _items() if i.initiated_by.startswith("subscriber:")]


async def test_my_own_message_starts_my_task_as_its_subscriber(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann, bob = people["ann"], people["bob"]
    await _subscribe(ann)
    await _subscribe(bob)
    rule = await _write(ann, name="meeting", action="task", target=TASK, kinds=["direct_message"])
    await _write(bob, name="bob's", action="task", target=TASK)

    await _post(door, _dm("Ev-own"))
    [row] = await _rows()
    assert (row.outcome, row.rule_id, row.user_id is not None) == ("routed", rule["id"], True)
    [item] = [i for i in await _items() if (i.documents or {}).get("task")]
    assert item.initiated_by == "subscriber:ann@northwind.dev", "a rule is the subscription, not the person"
    assert item.documents["task"]["task"] == "meeting_prep"
    assert TEXT not in json.dumps(item.documents) and TEXT not in item.title, (
        "the event's words are not copied"
    )

    await _post(door, _dm("Ev-own"))  # the vendor's replay
    assert len([i for i in await _items() if (i.documents or {}).get("task")]) == 1
    assert [r.outcome for r in await _rows()] == ["routed", "duplicate"]


async def test_a_start_rule_files_a_work_item_in_my_space_on_a_workflow_it_already_runs(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann = people["ann"]
    await _subscribe(ann)
    task_rule = await _write(ann, name="meeting", action="task", target=TASK)
    await _post(door, _dm("Ev-1"))  # the task's run publishes `morning-brief` in Ann's space
    assert (await ann.delete(f"{RULES}/{task_rule['id']}")).status_code == 204
    started = await _write(ann, name="file it", action="start", target={"workflow": "morning-brief"})
    unknown = await _write(ann, name="elsewhere", action="start", target={"workflow": "nope"}, contains="zzz")

    await _post(door, _dm("Ev-2"))
    rows = await _rows()
    assert (rows[-1].outcome, rows[-1].rule_id) == ("routed", started["id"])
    filed = [i for i in await _items() if i.initiated_by == "subscriber:ann@northwind.dev"]
    [plain] = [i for i in filed if not (i.documents or {}).get("task")]
    assert len(filed) == 2, "the task's run, and the one the `start` rule filed"
    assert plain.tracker_key.startswith("CHAT-") and plain.workflow_def_id is not None
    assert TEXT not in plain.title

    await _post(door, _dm("Ev-3", text="zzz"))  # now the unknown workflow's rule is first to match
    await ann.delete(f"{RULES}/{started['id']}")
    await _post(door, _dm("Ev-4", text="zzz"))
    last = (await _rows())[-1]
    assert (last.outcome, last.reason, last.rule_id) == ("refused", "workflow_not_in_space", unknown["id"])
    assert len([i for i in await _items() if i.initiated_by == "subscriber:ann@northwind.dev"]) == 3


async def test_a_rule_that_cannot_do_what_it_says_starts_nothing_and_says_why(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    await _write(people["ann"], action="task", target=TASK)  # Ann never subscribed to the task
    await _post(door, _dm("Ev-nosub"))
    [row] = await _rows()
    assert _outcomes([row]) == [("refused", "no_subscription")], "the vendor still got its 2xx"
    assert not [i for i in await _items() if (i.documents or {}).get("task")]


async def test_the_first_matching_rule_in_the_persons_order_acts_once(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    ann = people["ann"]
    await _write(ann, name="never", kinds=["shortcut"])
    await _write(ann, name="elsewhere", where={"channels": ["C9"]})
    await _write(ann, name="not this connector", connectors=["other"])
    await _write(ann, name="absent word", contains="zebra")
    off = await _write(ann, name="off", enabled=False)
    first = await _write(ann, name="margins", contains="MARGIN 41.7")
    await _write(ann, name="everything")
    reorder = await _write(ann, name="before all", position=0, action="propose",
                           target={"project": "p", "workflow": "w"}, contains="never said")  # fmt: skip
    assert off["id"] != first["id"] and reorder["position"] == 0

    await _post(door, _dm("Ev-order", channel="C1"))
    rows = await _rows()
    assert len(rows) == 1, "one routed event does at most one thing"
    assert (rows[0].outcome, rows[0].rule_id) == ("routed", first["id"])

    await _post(door, _dm("Ev-order-2", text="something else"))
    assert (await _rows())[-1].rule_id != first["id"], "the rule's text condition is read"


async def test_another_persons_rules_never_act_on_my_event(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    await _write(people["bob"], name="bob's")
    await _post(door, _dm("Ev-mine"))
    [row] = await _rows()
    assert (row.outcome, row.rule_id) == ("no_rule", None)


async def test_a_rule_is_capped_per_hour(
    door: AsyncClient, people: dict[str, AsyncClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import chat_intake

    ann = people["ann"]
    await _subscribe(ann)
    rule = await _write(ann, action="task", target=TASK, limit_per_hour=2)
    for n in range(3):
        await _post(door, _dm(f"Ev-cap-{n}"))
    rows = await _rows()
    assert [r.outcome for r in rows] == ["routed", "routed", "throttled"]
    assert rows[2].rule_id == rule["id"], "the rule that was capped is named"
    assert len([i for i in await _items() if (i.documents or {}).get("task")]) == 2, (
        "the capped event did nothing"
    )

    now = chat_intake.utcnow()
    monkeypatch.setattr(chat_intake, "utcnow", lambda: now + timedelta(minutes=61))
    await _post(door, _dm("Ev-cap-3"))
    assert [r.outcome for r in await _rows()][-1] == "routed", "an hour later the rule acts again"
    # The cap is the rule's own: a second person's rule has its own count.
    await _write(people["bob"], limit_per_hour=1)
    await _post(door, _dm("Ev-bob", "U0BOB"))
    assert (await _rows())[-1].outcome == "routed"
