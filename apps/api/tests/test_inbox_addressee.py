"""The inbox offers a decision only where the decision route accepts one (#2399).

The console's inbox splits a project's waiting tickets on `GET /me/pending`: the `human_step`s listed there
are "addressed to you" and carry the decision gesture, the rest sit behind "Addressed to others" with none.
That split is sound only while the list and `POST /work-items/{id}/decisions` apply the same rule. Here, the
purchasing demonstration's three approvals, each addressed to its own group: a member of one group sees that
step alone and may decide it; every other step is refused with a 403 that names its group, even to a project
owner; and the ticket list says whom each request is addressed to, which the page shows under "others".
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .kits.human_actor import _decide, _member, _session
from .kits.human_requests import _request

BUYER = "buyer@northwind.dev"
OWNER = "owner@northwind.dev"
GROUPS = {"Committee approval": "purchasing-committee", "Supplier review": "supplier-data", "Route": "buyers"}


async def _purchasing(client: AsyncClient, pid: str) -> dict[str, tuple[str, str]]:
    """The three waiting approvals, each addressed to its group: title -> (work item id, request id)."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    made: dict[str, tuple[str, str]] = {}
    for title, group in GROUPS.items():
        item_id, _, request_id = await _request(client, pid, title, user="nobody@northwind.dev")
        async with session_scope() as session:
            row = await session.get(HumanRequest, request_id)
            assert row is not None
            row.assignee = {"user": None, "group": group}
        made[title] = (item_id, request_id)
    return made


async def _listed(app: Any, email: str) -> set[str]:
    person = await _session(app, email)
    try:
        response = await person.get("/api/v1/me/pending")
        assert response.status_code == 200, response.text
        return {i["id"] for i in response.json()["items"] if i["kind"] == "human_step"}
    finally:
        await person.aclose()


async def test_only_the_step_of_the_persons_group_is_listed_and_decidable(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    made = await _purchasing(client, project["id"])
    await _member(client, BUYER, "contributor", ["supplier-data"])

    assert await _listed(app, BUYER) == {made["Supplier review"][1]}
    for title in ("Committee approval", "Route"):
        refused = await _decide(app, BUYER, made[title][0])
        assert refused.status_code == 403, refused.text
        assert GROUPS[title] in refused.json()["detail"], refused.text
    accepted = await _decide(app, BUYER, made["Supplier review"][0])
    assert accepted.status_code == 202, accepted.text


async def test_a_project_owner_outside_every_group_is_offered_nothing_and_refused_everything(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    made = await _purchasing(client, project["id"])
    await _member(client, OWNER, "project_owner", ["platform-team"])

    assert await _listed(app, OWNER) == set(), "the rank alone does not address a step to them"
    for title, (item_id, _) in made.items():
        refused = await _decide(app, OWNER, item_id)
        assert refused.status_code == 403 and GROUPS[title] in refused.text, refused.text


async def test_the_ticket_list_says_whom_each_request_is_addressed_to(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    made = await _purchasing(client, project["id"])
    listed = await client.get(f"/api/v1/projects/{project['id']}/work-items", params={"limit": 200})
    assert listed.status_code == 200, listed.text
    addressed = {
        item["id"]: item["pending_request"]["assignee"]["group"]
        for item in listed.json()["items"]
        if item.get("pending_request")
    }
    assert addressed == {item_id: GROUPS[title] for title, (item_id, _) in made.items()}
