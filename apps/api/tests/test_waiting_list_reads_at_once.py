# SPDX-License-Identifier: Apache-2.0
"""What waits for a person is read in a number of statements that does not grow with it (S100-20, #3976).

`GET /me/waiting`, `/me/suggestions` and `/me/pending` weigh every waiting action with the check the decision
applies (`actions._one_of_its_approvers`). That check read the proposing agent, its owner, the run that
proposed, its runner and the work item's responsible person, for each action: with some six hundred things
waiting, a person read each list in more than two seconds and a few open pages held every connection.
`ApproverFacts` now reads them for the whole list at once, and the verdict stays the decision's own.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event

from .kits.human_actor import _member, _session

LEA, MAX = "lea@northwind.dev", "max@northwind.dev"
LISTS = ("/api/v1/me/waiting", "/api/v1/me/suggestions", "/api/v1/me/pending?limit=200")

#: How each action was proposed, cycling, and whether Lea may approve it.
SHAPES = {
    "an agent of nobody": True,
    "an agent of Lea": False,
    "an agent of Max": True,
    "a run on Lea's own runner": False,
    "a run on Max's own runner": True,
    "a run on the platform": True,
    "Lea is responsible for the work item": False,
    "Max is responsible for the work item": True,
}


async def _seed(project_id: str, prefix: str, count: int) -> dict[str, str]:
    """`count` waiting actions, each with its own agent, run and work item; their shape by id."""
    from sqlalchemy import select
    from tranibor_api.db.models import Action, Agent, Outpost, Project, Run, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import RESPONSIBLE_TEMPLATE
    from tranibor_core import utcnow

    shapes: dict[str, str] = {}
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        people = {
            name: (await session.execute(select(User).where(User.email == email))).scalar_one().id
            for name, email in (("Lea", LEA), ("Max", MAX))
        }
        for n in range(count):
            shape = list(SHAPES)[n % len(SHAPES)]
            whom = next((person for name, person in people.items() if name in shape), None)
            item = WorkItem(project_id=project_id, tracker_key=f"{prefix}-{n}", title=f"T {n}", state="ready")
            session.add(item)
            action = Action(
                org_id=project.org_id,
                project_id=project_id,
                origin="tool",
                kind="net.firewall_rule",
                title=f"{prefix} {n}",
                effects=[],
                proposed_by={"kind": "agent", "id": f"agent:{prefix.lower()}-{n}"},
                approval={"approvers": [{"role": "project_owner", "min": 1}], "separation_of_duties": True},
                status="pending_approval",
            )
            if "agent" in shape and whom:
                slug = f"{prefix.lower()}-{n}"
                session.add(Agent(org_id=project.org_id, slug=slug, display_name="A", owner_id=whom))
            if "responsible" in shape:
                item.responsible_user_id, item.responsible_state = whom, "accepted"
                item.responsible_since, item.responsible_source = utcnow(), "claim"
                action.approval = {**action.approval, "excluded": [RESPONSIBLE_TEMPLATE]}
            await session.flush()
            action.work_item_id = item.id
            if "run" in shape:
                place = "platform"
                if whom:
                    found = select(Outpost).where(Outpost.owner_user_id == whom)  # one runner per person
                    runner = (await session.execute(found)).scalar_one_or_none()
                    if runner is None:
                        runner = Outpost(
                            org_id=project.org_id,
                            slug=f"runner-{whom[-12:]}",
                            display_name="r",
                            capabilities=["runs"],
                            owner_user_id=whom,
                        )
                        session.add(runner)
                        await session.flush()
                    place = f"outpost:{runner.id}"
                run = Run(
                    id=f"{prefix}-{n}-implement-1",
                    work_item_id=item.id,
                    project_id=project_id,
                    stage_role="implement",
                    status="succeeded",
                    executed_at=place,
                )
                session.add(run)
                await session.flush()
                action.run_id = run.id
            session.add(action)
            await session.flush()
            action.created_at = utcnow() - timedelta(minutes=count - n)
            shapes[action.id] = shape
    return shapes


async def _read(person: AsyncClient, path: str) -> tuple[list[str], Any]:
    from tranibor_api.db.session import get_engine

    seen: list[str] = []

    def keep(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", keep)
    try:
        answer = await person.get(path)
    finally:
        event.remove(engine, "before_cursor_execute", keep)
    assert answer.status_code == 200, answer.text
    return seen, answer.json()


@pytest.mark.parametrize("path", LISTS)
async def test_a_long_list_is_read_in_as_many_statements_as_a_short_one(
    client: AsyncClient, project: dict[str, Any], app: Any, path: str
) -> None:
    await _member(client, LEA, "project_owner", [])
    await _member(client, MAX, "project_owner", [])
    await _seed(project["id"], "FEW", len(SHAPES))
    person = await _session(app, LEA)
    try:
        await _read(person, path)  # what is read once per process is read
        few, _ = await _read(person, path)
        await _seed(project["id"], "MANY", 20 * len(SHAPES))
        many, _ = await _read(person, path)
    finally:
        await person.aclose()
    assert len(many) == len(few), (
        f"168 waiting actions read {len(many)} statements and 8 read {len(few)}: "
        "something is still read once per action"
    )


async def test_the_list_offers_exactly_what_the_decision_accepts(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    """Each action is listed exactly when the check the decision makes, on that action alone and with nothing
    read ahead, lets the person approve it."""
    from sqlalchemy import select
    from tranibor_api.db.models import Action, Project, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_for_user
    from tranibor_api.errors import ApiError
    from tranibor_api.services.actions import _one_of_its_approvers

    await _member(client, LEA, "project_owner", [])
    await _member(client, MAX, "project_owner", [])
    shapes = await _seed(project["id"], "ONE", 2 * len(SHAPES))
    person = await _session(app, LEA)
    try:
        _, listed = await _read(person, "/api/v1/me/pending?limit=200")
    finally:
        await person.aclose()
    accepted: set[str] = set()
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == LEA))).scalar_one()
        principal = await principal_for_user(session, user)
        rows = await session.execute(select(Action, Project).join(Project, Project.id == Action.project_id))
        for action, of in rows.all():
            try:
                await _one_of_its_approvers(session, of, "northwind", action, principal, "deciding", "decide")
            except ApiError:
                continue
            accepted.add(action.id)
    assert {entry["id"] for entry in listed["items"]} == accepted
    assert {shapes[action_id] for action_id in accepted} == {shape for shape, may in SHAPES.items() if may}
