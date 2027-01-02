"""S89-99 (ADR 0404 §4): what a work item accepted through an agreement lends to its run.

Bob started the item; Ada carries it, through the agreement she gave in advance. Her lent subscription serves
the run when Bob is a maintainer of the project. The run keeps Bob's rights and never goes to her machine,
online as it is, until she accepts the item herself."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import delete
from tranibor_core import utcnow

from .conftest import Fixture
from .kits.lent_subscription import ADA_TOKEN, choose, lend, lending
from .kits.work_owner import holds, switch_project_subscriptions
from .test_placement import PREFERRED, REQUIRED, _prepared, _refused, _reset, _run, _run_id, _scene, _start

pytestmark = pytest.mark.asyncio

__all__ = ["lending"]


async def _agreed(setup: Fixture, ids: dict[str, str], *, bob: str | None) -> None:
    """Ada holds the item through an agreement; Bob has `bob` as a role in the project, or none."""
    from tranibor_api.db.models import Membership, Project, StandingAcceptance, WorkItem
    from tranibor_api.db.session import session_scope

    await holds(setup.work_item_id, ids["ada"])
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        project = await session.get(Project, setup.project_id)
        assert item is not None and project is not None
        now = utcnow()
        agreement = StandingAcceptance(
            org_id=project.org_id,
            user_id=ids["ada"],
            project_id=None,
            openers="members",
            max_open=10,
            via="cookie",
            given_at=now,
            expires_at=now + timedelta(days=90),
        )
        session.add(agreement)
        await session.flush()
        item.responsible_agreement_id = agreement.id
        await session.execute(
            delete(Membership).where(Membership.user_id == ids["bob"], Membership.project_id == project.id)
        )
        if bob is not None:
            session.add(
                Membership(org_id=project.org_id, user_id=ids["bob"], project_id=project.id, role=bob)
            )


async def _lent(setup: Fixture, ids: dict[str, str]) -> None:
    await lend(setup, ids["ada"], ADA_TOKEN)
    await choose(setup, ids["ada"], serves="all")
    await switch_project_subscriptions(setup, "every_project")


async def test_her_subscription_serves_what_another_maintainer_opened_under_his_rights(
    setup: Fixture, lending: None
) -> None:
    ids = await _scene(setup, personal=False, ada_runner="online", bob_runner=None, personal_runner=PREFERRED)
    await _lent(setup, ids)
    await _agreed(setup, ids, bob="approver")
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "subscription"), (
        "not her machine, online as it is"
    )
    assert (run.work_owner_user_id, run.on_behalf_of) == (ids["ada"], f"initiator:{ids['bob']}")
    await _start(setup, await _run(_run_id(setup)))
    assert setup.adapters.executor.started[-1].lent_subscription == ("CLAUDE_CODE_OAUTH_TOKEN", ADA_TOKEN)

    # Accepted by hand: her machine and her rights.
    await _reset(setup)
    await holds(setup.work_item_id, ids["ada"])
    await _by_hand(setup)
    own = await _prepared(setup)
    assert own.executed_at == f"outpost:{ids['ada_runner']}"
    assert own.on_behalf_of == f"responsible:{ids['ada']}"


async def _by_hand(setup: Fixture) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.responsible_agreement_id = None


async def test_what_a_plain_member_opened_goes_to_the_gateway(setup: Fixture, lending: None) -> None:
    ids = await _scene(setup, personal=False, ada_runner="online", bob_runner=None, personal_runner=PREFERRED)
    await _lent(setup, ids)
    await _agreed(setup, ids, bob=None)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway")
    assert (run.work_owner_user_id, run.on_behalf_of) == (None, f"initiator:{ids['bob']}")


async def test_a_project_that_requires_a_persons_machine_waits_for_her_own_gesture(setup: Fixture) -> None:
    ids = await _scene(setup, personal=False, ada_runner="online", bob_runner=None, personal_runner=REQUIRED)
    await switch_project_subscriptions(setup, True)
    await _agreed(setup, ids, bob="approver")
    error = await _refused(setup)
    assert "accepted_in_advance" in str(error) and "no_personal_runner" not in str(error)


async def test_through_her_token_her_subscription_serves_it_and_her_machine_does_not(
    setup: Fixture, lending: None
) -> None:
    """ADR 0405: she named the item, so it serves whoever opened it; a plain member here."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    ids = await _scene(setup, personal=False, ada_runner="online", bob_runner=None, personal_runner=PREFERRED)
    await _lent(setup, ids)
    await _agreed(setup, ids, bob=None)
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.responsible_agreement_id = None
        item.responsible_by_token = True
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "subscription")
    assert (run.work_owner_user_id, run.on_behalf_of) == (ids["ada"], f"initiator:{ids['bob']}")
