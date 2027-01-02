"""`human_decisions.decide` with `answers_for` (S112-05, ADR 0392 point 6): the groups a role stands for
replace the person's own, with no override and nothing answered that is addressed to nobody.

The route does not pass it, so these call the service, as a caller that made the three checks would.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .kits.human_actor import GROUP, _audit, _waiting_ticket, _workflow

PERSON = "lea@northwind.dev"
ADMIN = "admin@northwind.dev"
ORG = "northwind"


async def _decide_for(
    item_id: str,
    answers_for: frozenset[str] | None,
    *,
    email: str = PERSON,
    role: str = "contributor",
    channel: str = "web",
) -> dict[str, Any]:
    """The request's decision as the service leaves it, for a person who carries no group."""
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.schemas import DecisionRequest
    from tranibor_api.services.human_decisions import decide
    from tranibor_contracts import Role

    async with session_scope() as session:
        user = User(email=f"{item_id}-{email}", display_name="x")
        session.add(user)
        await session.flush()
        principal = Principal(user_id=user.id, email=email, org_roles={ORG: Role(role)}, credential="cookie")
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        row = await decide(
            session,
            principal,
            item,
            project,
            ORG,
            DecisionRequest(kind="approve"),
            settings=get_settings(),
            channel=channel,
            answers_for=answers_for,
        )
        return dict(row.decision or {})


async def _refused(item_id: str, answers_for: frozenset[str] | None, **who: Any) -> str:
    from tranibor_api.errors import ApiError

    with pytest.raises(ApiError) as refused:
        await _decide_for(item_id, answers_for, **who)
    assert refused.value.status_code == 403, refused.value.detail
    return str(refused.value.detail)


async def _ticket(client: AsyncClient, pid: str, actor: str, *, overdue: bool = False) -> str:
    item_id, _ = await _waiting_ticket(client, pid, _workflow(actor), overdue=overdue)
    return item_id


@pytest.mark.parametrize("written", ["owner", "{project}-owner"])
async def test_answers_for_replaces_the_groups_of_the_person(
    client: AsyncClient, project: dict[str, Any], written: str
) -> None:
    item_id = await _ticket(client, project["id"], f'{{type: human, group: "{written}"}}')

    await _refused(item_id, None)
    await _refused(item_id, frozenset({"other"}))
    decided = await _decide_for(item_id, frozenset({written}))

    assert decided["approved"] is True and decided["decided_by"] == PERSON
    assert await _audit("workitem.decision.group_override") == []


async def test_answers_for_never_overrides(client: AsyncClient, project: dict[str, Any]) -> None:
    item_id = await _ticket(client, project["id"], f"{{type: human, group: {GROUP}}}")

    await _refused(item_id, frozenset(), email=ADMIN, role="org_admin")

    assert await _audit("workitem.decision.group_override") == []
    # The same administrator with no set overrides it: the refusal above is the set's doing.
    assert (await _decide_for(item_id, None, email=ADMIN, role="org_admin"))["approved"] is True


async def test_a_step_for_anyone_is_refused_to_a_set(client: AsyncClient, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    # A workflow's human actor always names someone: a request of no step is the one addressed to nobody.
    item_id, request_id = await _waiting_ticket(
        client, project["id"], _workflow(f"{{type: human, group: {GROUP}}}")
    )
    async with session_scope() as session:
        row = await session.get(HumanRequest, request_id)
        assert row is not None
        row.transition_id = None

    await _refused(item_id, frozenset({GROUP}))

    assert (await _decide_for(item_id, None))["approved"] is True


async def test_a_set_still_answers_a_step_that_names_the_person(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id = await _ticket(client, project["id"], f"{{type: human, user: {PERSON}}}")

    await _refused(item_id, frozenset({"owner"}), email="max@northwind.dev")

    assert (await _decide_for(item_id, frozenset()))["approved"] is True


async def test_a_set_waits_for_the_sla_of_a_step_that_asks_a_person_first(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    actor = f"{{type: human, user: max@northwind.dev, group: {GROUP}, sla_hours: 4}}"
    early = await _ticket(client, project["id"], actor)
    late = await _ticket(client, project["id"], actor, overdue=True)

    assert "SLA" in await _refused(early, frozenset({GROUP}))
    assert (await _decide_for(late, frozenset({GROUP})))["approved"] is True


async def test_the_channel_is_the_callers(client: AsyncClient, project: dict[str, Any]) -> None:
    item_id = await _ticket(client, project["id"], f"{{type: human, group: {GROUP}}}")

    # `app` joins the closed list with S112-10: another of its values stands for it here.
    assert (await _decide_for(item_id, frozenset({GROUP}), channel="api"))["channel"] == "api"


async def test_a_second_decision_says_already_decided(client: AsyncClient, project: dict[str, Any]) -> None:
    item_id, request_id = await _waiting_ticket(
        client, project["id"], _workflow(f"{{type: human, group: {GROUP}}}")
    )
    url = f"/api/v1/work-items/{item_id}/decisions"
    body = {"kind": "approve", "request_id": request_id}
    assert (await client.post(url, json=body)).status_code == 202

    again = await client.post(url, json=body)

    assert again.status_code == 409 and again.json()["code"] == "already_decided", again.text
