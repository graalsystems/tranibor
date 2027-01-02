"""What Ask proposes and what waits for me on the home page (S63-57, ADR 0236).

`GET /me/suggestions` computes up to four questions from state, with no model call, as keys and parameters.
`GET /me/waiting` merges the decisions that wait for the person and the proposals an assistant made in their
conversations, with a count. Both read only what the person may read.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import make_project
from .kits.conversations import _open
from .kits.governed_actions import _action
from .kits.human_actor import _member, _session
from .kits.human_requests import _request
from .kits.memberships import _only
from .kits.proposals import _proposal
from .test_agent_sessions import _agent, upstream  # noqa: F401

SUGGESTIONS = "/api/v1/me/suggestions"
WAITING = "/api/v1/me/waiting"
LEA = "lea@northwind.dev"


async def _get(app: Any, email: str, url: str, **params: Any) -> Any:
    person = await _session(app, email)
    try:
        return await person.get(url, params=params)
    finally:
        await person.aclose()


def _keys(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [i["key"] for i in response.json()["items"]]


async def test_a_person_without_a_session_is_refused(client: AsyncClient, org: str) -> None:
    assert (await client.get(SUGGESTIONS)).status_code == 401
    assert (await client.get(WAITING)).status_code == 401


async def test_suggestions_call_no_model_and_are_at_most_four(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    upstream: Any,  # noqa: F811
) -> None:
    await _member(client, LEA, "contributor", [])
    await _request(client, project["id"], "Ship 1.2", user=LEA)
    response = await _get(app, LEA, SUGGESTIONS)
    keys = _keys(response)
    assert 1 <= len(keys) <= 4
    assert keys[0] == "waiting" and response.json()["items"][0]["params"] == {"count": 1}
    assert upstream.urls == [], "a suggestion is computed from state: the model is not asked"
    assert upstream.gateway.keys == {}, "no key was even minted for it"


async def test_suggestions_about_a_project_count_what_is_stuck_and_what_waits(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _member(client, LEA, "contributor", [])
    _, _, old = await _request(client, project["id"], "Old one", user=LEA)
    await _request(client, project["id"], "Fresh one", user=LEA)
    async with session_scope() as session:
        row = await session.get(HumanRequest, old)
        assert row is not None
        row.requested_at = utcnow() - timedelta(days=10)

    response = await _get(app, LEA, SUGGESTIONS, about="northwind:billing-api")
    assert _keys(response) == ["stuck", "changed_week", "decisions_waiting", "status_update"]
    assert response.json()["about"] == "project"
    assert response.json()["items"][0]["params"] == {"count": 1}, "only the old request is stuck"


async def test_suggestions_about_a_work_item_say_why_it_waits(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _member(client, LEA, "contributor", [])
    _, key, _ = await _request(client, project["id"], "Ship 1.2", user=LEA)
    response = await _get(app, LEA, SUGGESTIONS, about=key)
    assert response.json()["about"] == "work_item"
    assert _keys(response)[0] == "why_waiting" and response.json()["items"][0]["params"] == {"key": key}


async def test_a_project_the_person_cannot_read_is_neither_suggested_nor_found(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    other = await make_project(client, "payroll")
    _, secret_key, _ = await _request(client, other["id"], "Payroll step", user=LEA)
    person = await _session(app, LEA)
    try:
        await _only(LEA, "contributor", "billing-api")
        about_project = await person.get(SUGGESTIONS, params={"about": "northwind:payroll"})
        about_item = await person.get(SUGGESTIONS, params={"about": secret_key})
        everything = await person.get(SUGGESTIONS)
    finally:
        await person.aclose()
    assert about_project.status_code == 404 and about_item.status_code == 404
    assert "changed_everywhere" in _keys(everything), "the one project she reads (billing-api) is offered"
    assert "payroll" not in everything.text, "an unreadable project is not offered by name"


async def test_a_step_of_an_unreadable_project_does_not_count_as_waiting(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    other = await make_project(client, "payroll")
    _, _, visible = await _request(client, project["id"], "Billing step", user=LEA)
    await _request(client, other["id"], "Payroll step", user=LEA)
    person = await _session(app, LEA)
    try:
        await _only(LEA, "contributor", "billing-api")
        response = await person.get(WAITING)
    finally:
        await person.aclose()
    body = response.json()
    assert body["count"] == 1 and [i["id"] for i in body["items"]] == [visible]


async def test_waiting_merges_decisions_and_proposals_with_the_place_that_opens_each(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    upstream: Any,  # noqa: F811
) -> None:
    await _agent(client)
    admin = "admin@northwind.dev"
    item_id, _, request_id = await _request(client, project["id"], "Ship 1.2", user=admin)
    conversation = await _open("northwind", admin)
    proposal = await _proposal(conversation, admin, "Order two laptops")
    action = await _action(project["id"], "Open port 8443", work_item_id=item_id)

    response = await _get(app, admin, WAITING)
    body = response.json()
    assert body["count"] == 3
    by_id = {i["id"]: i for i in body["items"]}
    assert by_id[request_id]["kind"] == "decision"
    assert by_id[request_id]["open_path"] == f"/p/billing-api/items/{item_id}#decision"
    assert by_id[action]["kind"] == "decision" and by_id[action]["where"]["work_item_id"] == item_id
    assert by_id[action]["open_path"] == f"/p/billing-api/actions/{action}", (
        "an action on a work item is approved on its own page, not the ticket's"
    )
    assert by_id[proposal]["kind"] == "proposal"
    assert by_id[proposal]["open_path"] == f"/ask/{conversation}"
    assert upstream.urls == []


async def test_waiting_counts_beyond_the_page_and_filters_by_organisation(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _member(client, LEA, "contributor", [])
    for n in range(3):
        await _request(client, project["id"], f"Step {n}", user=LEA)
    page = (await _get(app, LEA, WAITING, limit=2)).json()
    assert page["count"] == 3 and len(page["items"]) == 2, "the badge counts all, the popover lists a page"
    assert (await _get(app, LEA, WAITING, org="northwind")).json()["count"] == 3
    assert (await _get(app, LEA, WAITING, org="elsewhere")).json()["count"] == 0, "another organisation's"


async def test_a_marked_work_item_is_not_counted_as_stuck_for_someone_who_cannot_read_it(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _member(client, LEA, "contributor", [])
    item_id, _, request_id = await _request(client, project["id"], "Payroll run", user=LEA)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(WorkItem).where(WorkItem.id == item_id).values(restricted_knowledge=["hr-x"])
        )
        row = await session.get(HumanRequest, request_id)
        assert row is not None
        row.requested_at = utcnow() - timedelta(days=10)

    keys = _keys(await _get(app, LEA, SUGGESTIONS, about="northwind:billing-api"))
    assert keys == ["changed_week", "status_update"], "no stuck, no waiting: its content is not hers"


async def _base(slug: str, **fields: Any) -> None:
    """An active, indexed knowledge base of northwind, scoped to the whole organisation unless `fields`
    say otherwise; `grant_to` gives a viewer grant to that e-mail."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeGrant, Organization
    from tranibor_api.db.session import session_scope

    grant_to = fields.pop("grant_to", None)
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        base = KnowledgeBase(
            org_id=org.id, slug=slug, name=slug, **{"scope": "org", "serving_mode": "index", **fields}
        )
        session.add(base)
        await session.flush()
        if grant_to:
            session.add(
                KnowledgeGrant(
                    org_id=org.id,
                    knowledge_base_id=base.id,
                    subject_type="user",
                    subject=grant_to,
                    role="viewer",
                )
            )


async def _moved(project_id: str, item_id: str, *, days_ago: float = 0) -> None:
    """The `state_changed` event the interpreter writes when a work item takes another state."""
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import EventType
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        session.add(
            Event(
                project_id=project_id,
                work_item_id=item_id,
                type=EventType.WORKITEM_STATE_CHANGED,
                payload={"from": "inbox", "to": "triage"},
                ts=utcnow() - timedelta(days=days_ago),
            )
        )


async def _set_project(project_id: str, **fields: Any) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(update(Project).where(Project.id == project_id).values(**fields))


async def test_the_work_suggested_is_the_item_that_moved_last(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _member(client, LEA, "contributor", [])
    first, _, _ = await _request(client, project["id"], "Ship 1.2", user=LEA)
    second, second_key, _ = await _request(client, project["id"], "Ship 1.3", user=LEA)
    await _moved(project["id"], second, days_ago=1)
    await _moved(project["id"], first, days_ago=2)
    response = await _get(app, LEA, SUGGESTIONS)
    assert _keys(response) == ["waiting", "item_moved", "summarise_item", "changed_everywhere"]
    items = response.json()["items"]
    assert items[1]["params"] == {"key": second_key, "project": project["name"]}
    assert items[2]["params"]["key"] != second_key, "the summary is offered for another item"


async def test_a_project_that_was_only_edited_or_moved_long_ago_is_not_named(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    """The project's row was written now (creation, then settings); its one item moved eight days ago."""
    from tranibor_core import utcnow

    await _member(client, LEA, "contributor", [])
    item_id, _, _ = await _request(client, project["id"], "Ship 1.2", user=LEA)
    await _set_project(project["id"], name="Billing, renamed", updated_at=utcnow())
    await _moved(project["id"], item_id, days_ago=8)
    response = await _get(app, LEA, SUGGESTIONS)
    assert _keys(response) == ["waiting", "summarise_item", "changed_everywhere"]
    assert "renamed" not in response.text


async def test_an_archived_project_is_never_named(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _member(client, LEA, "contributor", [])
    item_id, key, _ = await _request(client, project["id"], "Ship 1.2", user=LEA)
    await _moved(project["id"], item_id)
    await _set_project(project["id"], status="archived")
    everything = await _get(app, LEA, SUGGESTIONS)
    assert _keys(everything) == [], "nothing waits, moved or changed outside the archived project"
    for about, kind in (("northwind:billing-api", "project"), (key, "work_item")):
        response = await _get(app, LEA, SUGGESTIONS, about=about)
        assert _keys(response) == [] and response.json()["about"] == kind


async def test_a_moved_item_the_person_cannot_read_is_not_named(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    other = await make_project(client, "payroll")
    await _member(client, LEA, "contributor", [])
    readable, readable_key, _ = await _request(client, project["id"], "Billing step", user=LEA)
    marked, marked_key, _ = await _request(client, project["id"], "Marked step", user=LEA)
    hidden, hidden_key, _ = await _request(client, other["id"], "Payroll step", user=LEA)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(WorkItem).where(WorkItem.id == marked).values(restricted_knowledge=["hr-x"])
        )
    await _moved(project["id"], readable, days_ago=3)
    await _moved(project["id"], marked, days_ago=2)
    await _moved(other["id"], hidden, days_ago=1)
    person = await _session(app, LEA)
    try:
        await _only(LEA, "contributor", "billing-api")
        response = await person.get(SUGGESTIONS)
    finally:
        await person.aclose()
    moved = [i for i in response.json()["items"] if i["key"] == "item_moved"]
    assert [i["params"]["key"] for i in moved] == [readable_key]
    assert marked_key not in response.text and hidden_key not in response.text


async def test_documents_are_no_longer_proposed(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _member(client, LEA, "contributor", [])
    await _base("handbook")
    await _base("salaries", restricted=True, grant_to=LEA)
    assert _keys(await _get(app, LEA, SUGGESTIONS)) == ["changed_everywhere"]


async def _filed(client: AsyncClient, project_id: str, title: str) -> tuple[str, str]:
    """A work item that waits for nobody: its id and its key."""
    created = await client.post(
        f"/api/v1/projects/{project_id}/work-items", json={"title": title, "start": False}
    )
    assert created.status_code == 201, created.text
    return created.json()["id"], created.json()["tracker_key"]


async def _mark(*item_ids: str) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(WorkItem).where(WorkItem.id.in_(item_ids)).values(restricted_knowledge=["hr-x"])
        )


async def test_only_the_latest_moves_are_loaded_to_name_one(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    """A work item carries its documents: thirty that moved this week are not loaded to name the last."""
    from sqlalchemy import event
    from tranibor_api.db.models import WorkItem

    await _member(client, LEA, "contributor", [])
    moved = [await _filed(client, project["id"], f"Step {n}") for n in range(30)]
    for n, (item_id, _) in enumerate(moved):
        await _moved(project["id"], item_id, days_ago=1 + n / 10)
    loaded: list[str] = []

    def count(target: Any, context: Any) -> None:
        loaded.append(target.id)

    event.listen(WorkItem, "load", count)
    try:
        response = await _get(app, LEA, SUGGESTIONS)
    finally:
        event.remove(WorkItem, "load", count)
    named = [i["params"]["key"] for i in response.json()["items"] if i["key"] == "item_moved"]
    assert named == [moved[0][1]]
    assert len(set(loaded)) <= 2, "the work items nobody is shown were loaded"


async def test_marked_moves_ahead_of_the_readable_one_do_not_hide_it(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _member(client, LEA, "contributor", [])
    moved = [await _filed(client, project["id"], f"Step {n}") for n in range(61)]
    for n, (item_id, _) in enumerate(moved):
        await _moved(project["id"], item_id, days_ago=1 + n / 100)
    await _mark(*(item_id for item_id, _ in moved[:60]))
    response = await _get(app, LEA, SUGGESTIONS)
    named = [i["params"]["key"] for i in response.json()["items"] if i["key"] == "item_moved"]
    assert named == [moved[60][1]]
    assert not any(key in response.text.split('"') for _, key in moved[:60])


async def test_what_waits_in_an_archived_project_does_not_hide_the_rest(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    """The newest fifty-five wait in an archived project, two in a living one: two are counted."""
    await _member(client, LEA, "contributor", [])
    for n in range(2):
        await _request(client, project["id"], f"Living {n}", user=LEA)
    other = await make_project(client, "payroll")
    for n in range(55):
        await _request(client, other["id"], f"Over {n}", user=LEA)
    await _set_project(other["id"], status="archived")
    first = (await _get(app, LEA, SUGGESTIONS)).json()["items"][0]
    assert first["key"] == "waiting" and first["params"] == {"count": 2}
