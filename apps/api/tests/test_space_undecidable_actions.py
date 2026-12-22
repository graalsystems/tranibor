# SPDX-License-Identifier: Apache-2.0
"""A governed action its space's owner could never decide is refused when it is proposed (ADR 0348 §4,
S105-13).

In a space only its owner decides: nobody else reads it, the organisation's administrator included. A rule
that asks for a rank above a project owner's, for more than one approver, or for someone other than the
owner (who proposed it, owns the agent that did, or is excluded) used to leave the action waiting for good.
It is refused at the proposal with `undecidable_in_space`, saying what the rule asks; the installation's
sole member meets alone what a rule asks of other people (ADR 0242 §3), never the rank. A team's project
refuses nothing of it, and what the policy approves by itself, or a caller confirms, is not judged.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

ORG = "northwind"
ADMIN = "admin@northwind.dev"
EFFECTS = [{"effect": "test.noop", "with": {}}]


@pytest.fixture(autouse=True)
def noop_effect() -> Iterator[None]:
    from tranibor_api import effects

    async def noop(_ctx: Any, _params: dict[str, Any]) -> dict[str, Any]:
        return {}

    effects.declare_effect("test.noop", noop)
    yield
    effects.reset()


async def _space(email: str = ADMIN) -> Any:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == ORG))
        ).scalar_one()
        return await space_of(session, organisation, user)


def _body(**approval: Any) -> dict[str, Any]:
    return {
        "kind": "test.noop",
        "title": "Change the firewall",
        "params": {},
        "effects": EFFECTS,
        "approval": approval,
    }


async def _actions(project_id: str) -> int:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        count = await session.execute(select(func.count(Action.id)).where(Action.project_id == project_id))
        return int(count.scalar_one())


@pytest.mark.parametrize(
    ("approval", "asked"),
    [
        (
            {"approvers": [{"role": "org_admin"}], "separation_of_duties": False},
            "the rank of org_admin",
        ),
        (
            {"approvers": [{"role": "project_owner", "min": 2}], "separation_of_duties": False},
            "2 approvers",
        ),
        ({"separation_of_duties": False, "excluded": [ADMIN.upper()]}, "whom it excludes"),
        ({}, "who proposes it (separation of duties)"),
    ],
    ids=["rank", "count", "excluded", "proposer"],
)
async def test_a_rule_the_owner_could_never_meet_is_refused_when_proposed(
    client: AsyncClient, admin: str, approval: dict[str, Any], asked: str
) -> None:
    space = await _space()
    refused = await client.post(f"/api/v1/projects/{space.id}/actions", json=_body(**approval))
    assert refused.status_code == 422, refused.text
    problem = refused.json()
    assert problem["code"] == "undecidable_in_space"
    assert any(asked in entry for entry in problem["asked"]), problem
    assert "only its owner decides" in problem["detail"]
    assert await _actions(space.id) == 0, "nothing is left waiting for a decision nobody can take"


async def test_a_rule_the_owner_meets_is_proposed_and_decided_by_them(
    client: AsyncClient, admin: str
) -> None:
    space = await _space()
    proposed = await client.post(
        f"/api/v1/projects/{space.id}/actions", json=_body(separation_of_duties=False)
    )
    assert proposed.status_code == 201, proposed.text
    decided = await client.post(
        f"/api/v1/projects/{space.id}/actions/{proposed.json()['id']}/decision", json={"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text


async def test_a_team_project_refuses_none_of_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    proposed = await client.post(
        f"/api/v1/projects/{project['id']}/actions",
        json=_body(approvers=[{"role": "org_admin", "min": 2}], excluded=[ADMIN]),
    )
    assert proposed.status_code == 201, proposed.text


async def test_the_sole_member_meets_alone_what_asks_for_another_person_never_the_rank(
    admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services import actions

    space = await _space()

    async def sole(_session: Any, _org_id: str) -> str:
        return str(space.owner_user_id)

    monkeypatch.setattr(actions, "the_sole_member", sole)
    me = {"kind": "user", "id": ADMIN}
    async with session_scope(orgs="*") as session:
        await actions.refuse_what_nobody_could_decide(
            session, space, {"approvers": [{"role": "project_owner", "min": 2}], "excluded": [ADMIN]}, me
        )
        with pytest.raises(ApiError) as refused:
            await actions.refuse_what_nobody_could_decide(
                session, space, {"approvers": [{"role": "org_admin", "min": 2}]}, me
            )
    assert refused.value.extra["asked"] == ["the rank of org_admin"]


@pytest.mark.parametrize(("decided_by", "refused"), [("approvers", True), ("caller", False)])
async def test_only_what_a_person_decides_is_judged(admin: str, decided_by: str, refused: bool) -> None:
    """A batch its owner confirmed is approved by its caller at once: no approver is asked, nothing
    refused."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.schemas.actions import ActionCreate
    from tranibor_api.services import actions

    space = await _space()
    body = ActionCreate.model_validate(_body())
    async with session_scope(orgs="*") as session:
        proposing = actions.propose(
            session,
            space,
            body,
            origin="tool",
            proposed_by={"kind": "user", "id": ADMIN},
            principal=SYSTEM,
            decided_by=decided_by,  # type: ignore[arg-type]
        )
        if refused:
            with pytest.raises(ApiError) as caught:
                await proposing
            assert caught.value.extra["code"] == "undecidable_in_space"
        else:
            assert (await proposing).status == "pending_approval"
