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


async def _everything_but_the_base(client: AsyncClient, project: dict[str, Any]) -> None:
    """Léa has a decision waiting on a keyed ticket, and reads billing-api, created (so updated) now."""
    await _member(client, LEA, "contributor", [])
    await _request(client, project["id"], "Ship 1.2", user=LEA)


async def test_five_candidates_about_everything_are_cut_to_four(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _everything_but_the_base(client, project)
    await _base("handbook")
    keys = _keys(await _get(app, LEA, SUGGESTIONS))
    assert keys == ["waiting", "project_changed", "summarise_item", "find_in_documents"], (
        "all five apply; the last one, changed_everywhere, is cut"
    )


async def test_documents_are_not_offered_when_no_base_is_hers_to_search(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _everything_but_the_base(client, project)
    await _base("rates", hidden_from_ask=True)
    await _base("salaries", restricted=True, grant_to="someone-else@northwind.dev")
    await _base("finance-team", scope="groups", groups=["finance"])
    keys = _keys(await _get(app, LEA, SUGGESTIONS))
    assert "find_in_documents" not in keys, "a base hidden from Ask, or one she cannot read, is not hers"
    assert keys == ["waiting", "project_changed", "summarise_item", "changed_everywhere"]


async def test_a_base_she_reads_through_a_grant_is_offered(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _everything_but_the_base(client, project)
    await _base("salaries", restricted=True, grant_to=LEA)
    assert "find_in_documents" in _keys(await _get(app, LEA, SUGGESTIONS))
