"""S89-81 (ADR 0248 §1): the accepted responsible person is the run's work owner and the subject it acts for.

`runs.work_owner_user_id` and `runs.on_behalf_of` are written at the stage start: in a project that is not
a personal space, the work item's accepted responsible person (ADR 0247) is both, never its initiator
and never a person it was only offered to; a fan-out child has a holder of its own. These tests do not decide
where the step runs: a shared project's accepted holder is not offered a runner here (S89-82)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from tranibor_api.db.models import Membership, Project, WorkItem

from .conftest import Fixture
from .test_placement import (
    BOB,
    PREFERRED,
    REQUIRED,
    _prepare,
    _prepared,
    _refused,
    _scene,
    _scene_policy,
)


async def _holds(item_id: str, user_id: str, state: str = "accepted") -> None:
    """The person, a contributor of the organisation, holds the item as the gestures of S89-76 leave it."""
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        known = (
            await session.execute(
                select(Membership.id).where(
                    Membership.user_id == user_id, Membership.org_id == project.org_id
                )
            )
        ).first()
        if known is None:
            session.add(Membership(user_id=user_id, org_id=project.org_id, role="contributor"))
        item.responsible_user_id, item.responsible_state = user_id, state
        item.responsible_since, item.responsible_source = utcnow(), "claim"


async def test_the_work_owner_is_the_accepted_responsible_person(setup: Fixture) -> None:
    """A team's project, started by Bob, Ada's runner online. Nobody holds the item: no work owner, Bob is the
    subject. Ada is offered it: still so. Ada accepts: the run is Ada's and acts for Ada, with no change of
    where it executes (the platform: a shared project's holder is not placed on a runner here)."""
    ids = await _scene(
        setup,
        personal=False,
        ada_runner="online",
        bob_runner="online",
        personal_runner=PREFERRED,
        llm_security_analyzer=False,
    )

    nobody = await _prepared(setup, attempt=1)
    assert (nobody.work_owner_user_id, nobody.on_behalf_of) == (None, f"initiator:{ids['bob']}")

    await _holds(setup.work_item_id, ids["ada"], "offered")
    offered = await _prepared(setup, attempt=2)
    assert (offered.work_owner_user_id, offered.on_behalf_of) == (None, f"initiator:{ids['bob']}"), (
        "an offer is not consent"
    )

    await _holds(setup.work_item_id, ids["ada"])
    accepted = await _prepared(setup, attempt=3)
    assert accepted.work_owner_user_id == ids["ada"]
    assert accepted.on_behalf_of == f"responsible:{ids['ada']}"
    assert accepted.initiated_by == f"person:{BOB}", "the chain is unchanged: the initiator stays what it was"
    assert (accepted.executed_at, accepted.credential) == ("platform", "gateway")

    await _scene_policy(setup, REQUIRED)
    error = await _refused(setup, attempt=4)
    assert "no_work_owner" in str(error), "where a shared project's step runs is S89-82's, not this story's"


async def test_a_fan_out_child_is_owned_by_its_own_holder(setup: Fixture) -> None:
    """The parent is held by Ada. A child nobody holds is neither Ada's nor acts for her: it acts for its
    parent's initiator, Bob, as ADR 0097 follows. A child Bob holds is Bob's."""
    from tranibor_api.db.session import session_scope

    ids = await _scene(
        setup,
        personal=False,
        ada_runner=None,
        bob_runner="online",
        personal_runner=PREFERRED,
        llm_security_analyzer=False,
    )
    await _holds(setup.work_item_id, ids["ada"])
    async with session_scope() as session:
        parent = await session.get(WorkItem, setup.work_item_id)
        assert parent is not None
        children = {
            key: WorkItem(
                project_id=parent.project_id,
                tracker_key=key,
                title=key,
                state="ready",
                initiated_by=f"work_item:{parent.tracker_key}",
            )
            for key in ("CHILD-1", "CHILD-2")
        }
        session.add_all(children.values())
        await session.flush()
        child_ids = {key: str(child.id) for key, child in children.items()}
    await _holds(child_ids["CHILD-2"], ids["bob"])

    async def run_of(child: str) -> Any:
        from tranibor_api.db.models import Run
        from tranibor_api.db.session import session_scope as scope

        prepared = await _prepare(project_id=setup.project_id, work_item_id=child)
        async with scope() as session:
            return await session.get(Run, str(prepared["run_id"]))

    unheld = await run_of(child_ids["CHILD-1"])
    assert (unheld.work_owner_user_id, unheld.on_behalf_of) == (None, f"initiator:{ids['bob']}")
    held = await run_of(child_ids["CHILD-2"])
    assert (held.work_owner_user_id, held.on_behalf_of) == (ids["bob"], f"responsible:{ids['bob']}")
    parent_run = await _prepared(setup)
    assert parent_run.work_owner_user_id == ids["ada"], "the parent's own run is the parent's holder's"


async def test_the_owner_and_the_subject_come_from_one_reading_of_the_holder(
    setup: Fixture, monkeypatch: Any
) -> None:
    """Ada holds the item, but her right to hold it is lost between two reads (`why_not_hold` flips after its
    first answer). The run records one person for both columns, never Ada as owner and Bob as subject."""
    from tranibor_api.services import responsibility

    ids = await _scene(
        setup,
        personal=False,
        ada_runner=None,
        bob_runner="online",
        personal_runner=PREFERRED,
        llm_security_analyzer=False,
    )
    await _holds(setup.work_item_id, ids["ada"])
    real, calls = responsibility.why_not_hold, []

    async def flipping(*args: Any, **kwargs: Any) -> str | None:
        calls.append(1)
        return await real(*args, **kwargs) if len(calls) == 1 else "lost item:control"

    monkeypatch.setattr(responsibility, "why_not_hold", flipping)
    run = await _prepared(setup)
    assert (run.work_owner_user_id, run.on_behalf_of) == (ids["ada"], f"responsible:{ids['ada']}")
    assert len(calls) == 1, "the holder is judged once per placement"
