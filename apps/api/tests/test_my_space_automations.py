# SPDX-License-Identifier: Apache-2.0
"""Everything that runs in a person's name is one list, with pause, resume and delete (ADR 0348 §8, S105-07).

The person's scheduled recipes, task subscriptions and event rules come back as one row shape, each with its
trigger as a sentence (ADR 0338 §3) and its next run; a pause writes the kind's own switch, so the loop that
fires it (`assistant_tasks.run_due`, `event_rules.decide`) does not fire it at its next pass, and a resume
turns it back on; a delete removes the row, never the artifact. Another person sees none of the rows, and a
non-member is refused. The space itself (`getMySpace`), its runs and its costs are read from the same rows.
The recipe's loop (`make_again.run_due`) is proved in `test_my_space_recipes.py`, where a make really runs.
The data is invented."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import tranibor_contracts as contracts
from httpx import AsyncClient
from jsonschema import Draft202012Validator
from sqlalchemy import select

from .kits.assistant_tasks import (  # noqa: F401
    TASKS,
    _as,
    _pass,
    _ready,
    _subscriber,
    at,
    markets,
    offline,
)
from .test_mcp_door import _rpc, _token

SPACE = "/api/v1/orgs/northwind/me/space"
RULES = "/api/v1/me/event-rules"
ANN = "ann@northwind.dev"
BOB = "bob@northwind.dev"
STRANGER = "stranger@acme.dev"


def _conforms(body: Any, schema: str) -> None:
    validator = Draft202012Validator(
        {"$ref": f"#/components/schemas/{schema}", "components": contracts.load_openapi()["components"]}
    )
    assert list(validator.iter_errors(body)) == [], body


@pytest.fixture
async def ann(client: AsyncClient, org: str, app: Any, offline: Path, markets: Any) -> AsyncClient:
    """The assistant installed with its tasks, and Ann, in its audience, in a session of her own."""
    await _ready(client)
    return await _subscriber(client, app, ANN)


async def _user_id(email: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str((await session.execute(select(User.id).where(User.email == email))).scalar_one())


async def _a_scheduled_recipe(email: str, *, title: str = "Weekly collections") -> str:
    """An artifact of `email`'s whose recipe runs every Monday at 07:00 UTC: its head and its schedule, as
    `make_again.put_schedule` leaves them (the make itself is `test_my_space_recipes.py`'s)."""
    from tranibor_api.db.models import ArtifactHead, ArtifactSchedule, Organization
    from tranibor_api.db.session import session_scope

    user_id = await _user_id(email)
    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        head = ArtifactHead(
            org_id=org_id, owner_user_id=user_id, name="collections.html", title=title, origin="c-1"
        )
        session.add(head)
        await session.flush()
        session.add(
            ArtifactSchedule(
                org_id=org_id, artifact_id=head.id, owner_user_id=user_id, cron="0 7 * * 1", timezone="UTC"
            )
        )
        return str(head.id)


async def _no_member(email: str) -> None:
    """The development sign-in makes everybody a member of the bench's organisation: this one is not."""
    from sqlalchemy import delete
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    user_id = await _user_id(email)
    async with session_scope(orgs="*") as session:
        await session.execute(delete(Membership).where(Membership.user_id == user_id))


async def _subscribe(person: AsyncClient, task: str, **body: Any) -> None:
    put = await person.put(f"{TASKS}/{task}", json=body)
    assert put.status_code == 200, put.text


async def _rule(person: AsyncClient, **over: Any) -> str:
    made = await person.post(
        RULES,
        json={
            "org": "northwind",
            "name": "When I am mentioned",
            "action": "notify",
            "from": "anyone",
            **over,
        },
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _rows(person: AsyncClient, **query: Any) -> list[dict[str, Any]]:
    listed = await person.get(f"{SPACE}/automations", params=query)
    assert listed.status_code == 200, listed.text
    _conforms(listed.json(), "SpaceAutomationPage")
    return list(listed.json()["items"])


async def _subscription_id(email: str, task: str) -> str:
    from tranibor_api.db.models import TaskSubscription
    from tranibor_api.db.session import session_scope

    user_id = await _user_id(email)
    async with session_scope(orgs="*") as session:
        found = select(TaskSubscription.id).where(
            TaskSubscription.user_id == user_id, TaskSubscription.task == task
        )
        return str((await session.execute(found)).scalar_one())


# ───────────────────────── one list ─────────────────────────


async def test_each_kind_appears_as_one_row_shape_with_its_trigger_as_a_sentence_and_its_next_run(
    ann: AsyncClient,
) -> None:
    await _subscribe(ann, "morning_brief", kind="schedule", timezone="Europe/Paris")
    await _subscribe(ann, "meeting_prep", kind="trigger")
    # On demand only: it runs at Ann's click, never in her name while she is away. Not a row.
    await _subscribe(ann, "delegated_brief", kind="on_demand")
    rule = await _rule(ann, kinds=["mention"], connectors=["slack"])
    artifact = await _a_scheduled_recipe(ANN)

    rows = {row["id"]: row for row in await _rows(ann)}
    brief = f"task:{await _subscription_id(ANN, 'morning_brief')}"
    prep = f"task:{await _subscription_id(ANN, 'meeting_prep')}"
    assert set(rows) == {brief, prep, f"event_rule:{rule}", f"recipe:{artifact}"}, rows
    assert rows[brief]["kind"] == "task" and rows[brief]["state"] == "active"
    assert rows[brief]["trigger"] == "Every weekday, Monday to Friday, at 7:30 (Europe/Paris)"
    assert rows[brief]["next_run_at"] is not None and rows[brief]["last_run"] is None
    assert rows[brief]["open_path"] == "/assistants/northwind/investment-assistant?tab=tasks"
    assert rows[prep]["trigger"] == "When an event names you" and rows[prep]["next_run_at"] is None
    recipe = rows[f"recipe:{artifact}"]
    assert recipe["kind"] == "recipe" and recipe["title"] == "Weekly collections"
    assert (
        recipe["trigger"] == "Every Monday at 7:00 (UTC)" and recipe["open_path"] == f"/artifacts/{artifact}"
    )
    following = datetime.fromisoformat(recipe["next_run_at"])
    assert following.weekday() == 0 and (following.hour, following.minute) == (7, 0)
    said = rows[f"event_rule:{rule}"]
    assert said["kind"] == "event_rule" and said["title"] == "When I am mentioned"
    assert said["trigger"] == "When a mention from anyone arrives on slack: tell me"
    assert said["next_run_at"] is None and said["open_path"] == "/me/event-rules"
    assert all(row["month_spent_usd"] == 0 for row in rows.values())

    assert [row["kind"] for row in await _rows(ann, kind="recipe")] == ["recipe"]
    page = await ann.get(f"{SPACE}/automations", params={"limit": 3})
    assert len(page.json()["items"]) == 3 and page.json()["meta"]["has_more"] is True
    rest = await ann.get(
        f"{SPACE}/automations", params={"limit": 3, "cursor": page.json()["meta"]["next_cursor"]}
    )
    assert {row["id"] for row in page.json()["items"] + rest.json()["items"]} == set(rows)


# ───────────────────────── pause and resume ─────────────────────────


async def test_a_paused_task_does_not_fire_at_the_next_pass_and_fires_again_once_resumed(
    ann: AsyncClient,
) -> None:
    await _subscribe(ann, "morning_brief", kind="schedule", timezone="Europe/Paris")
    row = f"task:{await _subscription_id(ANN, 'morning_brief')}"

    paused = await ann.post(f"{SPACE}/automations/{row}/pause")
    assert paused.status_code == 200, paused.text
    _conforms(paused.json(), "SpaceAutomation")
    assert paused.json()["state"] == "paused" and paused.json()["next_run_at"] is None
    assert (await ann.post(f"{SPACE}/automations/{row}/pause")).json()["state"] == "paused", "idempotent"
    assert await _pass(at(6, 30)) == {}, "07:30 in Paris came while it was paused: nothing fires"
    assert [one["state"] for one in await _rows(ann, state="paused")] == ["paused"]

    resumed = await ann.post(f"{SPACE}/automations/{row}/resume")
    assert resumed.status_code == 200 and resumed.json()["state"] == "active"
    assert resumed.json()["next_run_at"] is not None
    assert list((await _pass(datetime(2030, 1, 8, 6, 30, tzinfo=UTC))).values()) == [
        "schedule:20300108T0630Z"
    ]


async def test_a_paused_event_rule_matches_no_event_and_matches_again_once_resumed(ann: AsyncClient) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.event_rules import decide
    from tranibor_contracts import ChatEvent

    rule = await _rule(ann)
    user_id = await _user_id(ANN)

    async def delivered(event_id: str) -> str:
        event = ChatEvent.model_validate(
            {
                "source": "slack",
                "connector": "slack",
                "instance": "T0TEAM",
                "event_id": event_id,
                "kind": "mention",
                "actor": {"id": "U0SOMEONE", "instance": "T0TEAM"},
                "addressed": [{"id": "U0ANN", "instance": "T0TEAM", "why": "mentioned"}],
                "text": "can you look at this?",
                "ts": datetime.now(UTC),
            }
        )
        async with session_scope(orgs="*") as session:
            org_id = (
                await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
            ).scalar_one()
            return (await decide(session, org_id, event, user_id)).outcome

    paused = await ann.post(f"{SPACE}/automations/event_rule:{rule}/pause")
    assert paused.status_code == 200 and paused.json()["state"] == "paused"
    assert await delivered("Ev1") == "no_rule", "a paused rule matches nothing"
    assert (await ann.post(f"{SPACE}/automations/event_rule:{rule}/resume")).json()["state"] == "active"
    assert await delivered("Ev2") == "routed"


async def test_a_paused_recipe_and_a_stopped_one(ann: AsyncClient) -> None:
    from tranibor_api.db.models import ArtifactSchedule
    from tranibor_api.db.session import session_scope

    artifact = await _a_scheduled_recipe(ANN)
    row = f"recipe:{artifact}"
    assert (await ann.post(f"{SPACE}/automations/{row}/pause")).json()["state"] == "paused"
    async with session_scope(orgs="*") as session:
        schedule = (await session.execute(select(ArtifactSchedule))).scalar_one()
        assert schedule.enabled is False, "the schedule's own switch"
    assert (await ann.post(f"{SPACE}/automations/{row}/resume")).json()["state"] == "active"
    async with session_scope(orgs="*") as session:
        schedule = (await session.execute(select(ArtifactSchedule))).scalar_one()
        assert schedule.enabled is True
        schedule.enabled, schedule.stopped = False, "its owner no longer reads its input"
    (shown,) = await _rows(ann)
    assert shown["state"] == "stopped" and shown["state_detail"] == "its owner no longer reads its input"
    for gesture in ("pause", "resume"):
        refused = await ann.post(f"{SPACE}/automations/{row}/{gesture}")
        assert refused.status_code == 409 and refused.json()["code"] == "automation_stopped", refused.text


# ───────────────────────── delete ─────────────────────────


async def test_a_delete_removes_the_row_the_way_its_kind_is_removed_never_the_artifact(
    ann: AsyncClient, client: AsyncClient
) -> None:
    from tranibor_api.db.models import ArtifactHead, ArtifactSchedule, AuditLog, EventRule, TaskSubscription
    from tranibor_api.db.session import session_scope

    await _subscribe(ann, "morning_brief", kind="schedule", timezone="UTC")
    rule = await _rule(ann)
    artifact = await _a_scheduled_recipe(ANN)
    for row in [one["id"] for one in await _rows(ann)]:
        deleted = await ann.delete(f"{SPACE}/automations/{row}")
        assert deleted.status_code == 204, deleted.text
        assert (await ann.delete(f"{SPACE}/automations/{row}")).status_code == 404
    assert await _rows(ann) == []
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(ArtifactSchedule))).first() is None
        assert (await session.execute(select(TaskSubscription))).first() is None
        assert await session.get(EventRule, rule) is None
        assert await session.get(ArtifactHead, artifact) is not None, "the artifact and its versions stay"
        actions = (await session.execute(select(AuditLog.action))).scalars().all()
        assert list(actions).count("space_automation.delete") == 3
    # Her own gestures: whoever else reads the log sees them and not who made them (ADR 0359).
    seen = await client.get("/api/v1/audit", params={"action": "space_automation.delete"})
    assert seen.status_code == 200, seen.text
    assert len(seen.json()["items"]) == 3
    assert all(one["actor_withheld"] and one["actor_id"] is None for one in seen.json()["items"])


# ───────────────────────── whose ─────────────────────────


async def test_another_person_sees_none_of_my_rows_and_a_non_member_is_refused(
    ann: AsyncClient, client: AsyncClient, app: Any
) -> None:
    await _subscribe(ann, "morning_brief", kind="schedule", timezone="UTC")
    rule = await _rule(ann)
    artifact = await _a_scheduled_recipe(ANN)
    mine = [row["id"] for row in await _rows(ann)]
    assert set(mine) >= {f"event_rule:{rule}", f"recipe:{artifact}"}

    bob = await _subscriber(client, app, BOB)
    assert await _rows(bob) == []
    for row in mine:
        for gesture in ("pause", "resume"):
            assert (await bob.post(f"{SPACE}/automations/{row}/{gesture}")).status_code == 404
        assert (await bob.delete(f"{SPACE}/automations/{row}")).status_code == 404
        listed = await bob.get(f"{SPACE}/runs", params={"automation": row})
        assert listed.status_code == 404, "the runs of another person's row"
    assert len(await _rows(ann)) == len(mine) and all(row["state"] == "active" for row in await _rows(ann))

    stranger = await _as(app, STRANGER)
    await _no_member(STRANGER)
    for path in ("", "/automations", "/runs", "/costs"):
        assert (await stranger.get(f"{SPACE}{path}")).status_code == 404, path
    assert (await stranger.post(f"{SPACE}/automations/{mine[0]}/pause")).status_code == 404


# ───────────────────────── the space, its runs, its costs ─────────────────────────


async def _runs_in_the_space(email: str, subscription: str) -> tuple[str, str]:
    """Two work items of the person's space: a run of their subscription and a launch no row started, each
    with a ledger line this month (and the run one from two months ago, not this month's)."""
    from tranibor_api.db.models import CostLedger, Organization, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    now = datetime.now(UTC)
    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        space = await space_of(session, organisation, user)
        ran = WorkItem(
            project_id=space.id,
            tracker_key="TASK-morning_brief-x-20300107T0630Z",
            title="morning_brief",
            state="brief",
            documents={"task": {"task": "morning_brief", "subscription_id": subscription}},
        )
        launched = WorkItem(project_id=space.id, tracker_key="L-1", title="a launch", state="open")
        session.add_all([ran, launched])
        await session.flush()
        session.add_all(
            [
                CostLedger(project_id=space.id, work_item_id=ran.id, ts=now, cost_usd=1.25, cost_eur=1.0),
                CostLedger(project_id=space.id, work_item_id=launched.id, ts=now, cost_usd=0.5, cost_eur=0.4),
                CostLedger(
                    project_id=space.id,
                    work_item_id=ran.id,
                    ts=now - timedelta(days=62),
                    cost_usd=9.0,
                    cost_eur=8.0,
                ),
            ]
        )
        return str(ran.id), str(launched.id)


async def test_my_space_counts_what_it_holds_and_its_runs_and_costs_are_its_rows(ann: AsyncClient) -> None:
    await _subscribe(ann, "morning_brief", kind="schedule", timezone="UTC")
    await _rule(ann, enabled=False)
    row = f"task:{await _subscription_id(ANN, 'morning_brief')}"
    ran, launched = await _runs_in_the_space(ANN, row.removeprefix("task:"))

    space = await ann.get(SPACE)
    assert space.status_code == 200, space.text
    _conforms(space.json(), "MySpace")
    body = space.json()
    assert body["org"] == "northwind" and body["state"] == "active"
    assert body["month"]["spent_usd"] == pytest.approx(1.75)
    assert body["month"]["cap_usd"] == 50.0, "the space policy's default cap"
    assert body["month"]["period"] == datetime.now(UTC).strftime("%Y-%m")
    assert body["counts"]["automations_active"] == 1, "the paused rule is not active"
    assert body["counts"]["runs_open"] == 2 and body["counts"]["discussions"] == 0
    assert body["policy"]["may_spend"] is True and body["policy"]["run_retention_days"] == 90

    (shown,) = [one for one in await _rows(ann) if one["id"] == row]
    assert shown["last_run"] == {"at": shown["last_run"]["at"], "outcome": "running", "work_item_id": ran}
    assert shown["month_spent_usd"] == pytest.approx(1.25), "this month's lines of its runs only"

    everything = await ann.get(f"{SPACE}/runs")
    assert everything.status_code == 200, everything.text
    _conforms(everything.json(), "WorkItemPage")
    assert {item["id"] for item in everything.json()["items"]} == {ran, launched}
    its = await ann.get(f"{SPACE}/runs", params={"automation": row})
    assert [item["id"] for item in its.json()["items"]] == [ran]
    assert (await ann.get(f"{SPACE}/runs", params={"open": "false"})).json()["items"] == []
    first = await ann.get(f"{SPACE}/runs", params={"limit": 1})
    assert len(first.json()["items"]) == 1 and first.json()["meta"]["has_more"] is True

    costs = await ann.get(f"{SPACE}/costs", params={"group_by": "automation"})
    assert costs.status_code == 200, costs.text
    _conforms(costs.json(), "CostReport")
    by = {line["key"]: line["cost_usd"] for line in costs.json()["rows"]}
    assert by == {row: pytest.approx(1.25), "—": pytest.approx(0.5)}
    assert costs.json()["group_by"] == "automation" and costs.json()["total"]["budget_usd"] == 50.0
    by_day = await ann.get(
        f"{SPACE}/costs", params={"since": (datetime.now(UTC) - timedelta(days=90)).date().isoformat()}
    )
    assert by_day.json()["total"]["cost_usd"] == pytest.approx(10.75)
    assert (await ann.get(f"{SPACE}/costs", params={"group_by": "model"})).status_code == 422


# ───────────────────────── the MCP door ─────────────────────────


async def _call(client: AsyncClient, token: str, name: str, **arguments: Any) -> dict[str, Any]:
    response = await _rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    return dict(response.json()["result"])


async def test_the_mcp_door_lists_pauses_and_resumes_what_runs_in_my_name(
    ann: AsyncClient, client: AsyncClient
) -> None:
    from tranibor_api.db.models import TaskSubscription
    from tranibor_api.db.session import session_scope

    await _subscribe(ann, "morning_brief", kind="schedule", timezone="Europe/Paris")
    row = f"task:{await _subscription_id(ANN, 'morning_brief')}"
    writer, reader = await _token(ann, "mcp:write"), await _token(ann, "mcp:read")
    ann.cookies.clear()

    names = {tool["name"] for tool in (await _rpc(ann, writer, "tools/list")).json()["result"]["tools"]}
    assert {"list_my_automations", "pause_my_automation", "resume_my_automation"} <= names
    shown = {tool["name"] for tool in (await _rpc(ann, reader, "tools/list")).json()["result"]["tools"]}
    assert "list_my_automations" in shown and "pause_my_automation" not in shown, "a pause is a write"

    listed = await _call(ann, reader, "list_my_automations")
    assert listed["isError"] is False, listed
    (one,) = listed["structuredContent"]["automations"]
    assert one["id"] == row and one["trigger"] == "Every weekday, Monday to Friday, at 7:30 (Europe/Paris)"
    assert row in listed["content"][0]["text"]

    paused = await _call(ann, writer, "pause_my_automation", id=row)
    assert paused["isError"] is False and paused["structuredContent"]["state"] == "paused", paused
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(TaskSubscription.enabled))).scalar_one() is False
    assert await _pass(at(6, 30)) == {}, "paused from the door: nothing fires"
    resumed = await _call(ann, writer, "resume_my_automation", id=row)
    assert resumed["structuredContent"]["state"] == "active"

    unknown = await _call(ann, writer, "pause_my_automation", id="task:not-mine")
    assert unknown["isError"] is True and "not one of the things" in unknown["content"][0]["text"]
