"""S89-81 and S89-82 (ADR 0248 §1, §4-§6): who a run is for, and where a shared project's step runs.

`runs.work_owner_user_id` and `runs.on_behalf_of` are written at the stage start: in a project that is not
a personal space, the work item's accepted responsible person (ADR 0247) is both, never its initiator
and never a person it was only offered to; a fan-out child has a holder of its own (S89-81).

A project's step runs at that person's runner when its policy opts in (`sandbox.personal_runner.placement`
`preferred` or `required`) and the organisation's switch `project_subscriptions` is on; never at the
initiator's runner nor another member's; the offline runner is waited for under `required`, and the platform
takes the run only under `preferred` (S89-82)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_api.db.models import Membership, Project, WorkItem

from .conftest import Fixture
from .test_placement import (
    BOB,
    PREFERRED,
    REQUIRED,
    _no_run,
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
    where it executes (the platform: the organisation's switch is off)."""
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
    assert (accepted.executed_at, accepted.credential) == ("platform", "gateway"), (
        "the organisation's switch is off: the step stays on the platform"
    )

    await _scene_policy(setup, REQUIRED)
    error = await _refused(setup, attempt=4)
    assert "project_subscriptions_off" in str(error), "the owner is known: it is the switch that refuses"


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
                documents={"parent": {"work_item_id": parent.id, "key": parent.tracker_key}},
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


# ───────────────────────── S89-82: where a shared project's step runs ─────────────────────────


async def _switch(setup: Fixture, on: bool | None) -> None:
    """The organisation's switch `project_subscriptions` (ADR 0248 §6): on, off, or absent (off)."""
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        org = await session.get(Organization, project.org_id)
        assert org is not None
        settings = {
            key: value for key, value in (org.settings or {}).items() if key != "project_subscriptions"
        }
        if on is not None:
            settings["project_subscriptions"] = on
        org.settings = settings


async def _shared(setup: Fixture, policy: dict[str, Any], **runners: str | None) -> dict[str, str]:
    """A team's project, started by Bob, whose accepted holder is Ada; the switch on."""
    ids = await _scene(
        setup,
        personal=False,
        personal_runner=policy,
        llm_security_analyzer=False,
        **{"ada_runner": runners.get("ada"), "bob_runner": runners.get("bob")},
    )
    await _holds(setup.work_item_id, ids["ada"])
    await _switch(setup, True)
    return ids


async def test_never_the_initiators_runner(setup: Fixture) -> None:
    """Bob started the item and his runner is online; Ada accepted it and has none. `required` refuses and
    names Ada, never Bob's runner; `preferred` takes the platform, on the gateway."""
    ids = await _shared(setup, REQUIRED, ada=None, bob="online")

    error = await _refused(setup)
    assert "no_personal_runner" in str(error) and "Ada Lovelace" in str(error), str(error)
    assert "Bob" not in str(error)
    await _no_run(setup)

    await _scene_policy(setup, PREFERRED)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway")
    assert run.executed_at != f"outpost:{ids['bob_runner']}"
    assert run.work_owner_user_id == ids["ada"]


async def test_never_another_members_runner(setup: Fixture) -> None:
    """Ada accepted the item; Bob's and Ada's runners are both online. The run is offered to Ada's, and her
    runner going offline never sends it to Bob's, whose runner is online: the offer waits."""
    ids = await _shared(setup, REQUIRED, ada="online", bob="online")
    run = await _prepared(setup, attempt=1)
    assert run.executed_at == f"outpost:{ids['ada_runner']}"
    assert (run.credential, run.work_owner_user_id) == ("subscription", ids["ada"])
    assert run.on_behalf_of == f"responsible:{ids['ada']}"
    assert run.initiated_by == f"person:{BOB}"

    await _scene_policy(setup, REQUIRED)  # unchanged policy; Ada's machine now polled an hour ago
    from tranibor_api.db.models import OutpostInstance
    from tranibor_api.db.session import in_outpost_scope, session_scope
    from tranibor_core import utcnow

    async with session_scope() as session, in_outpost_scope(session, ids["ada_runner"]):
        for machine in (await session.execute(select(OutpostInstance))).scalars():
            if machine.outpost_id == ids["ada_runner"]:
                machine.last_seen_at = utcnow() - timedelta(hours=1)
        await session.flush()  # inside the scope: a later flush would be judged without the outpost named
    later = await _prepared(setup, attempt=2)
    assert later.executed_at == f"outpost:{ids['ada_runner']}", "never Bob's online runner"


async def test_nobody_accepted_has_no_work_owner(setup: Fixture) -> None:
    """Nobody holds the item, or Ada was only offered it: no work owner, so no person's runner takes the run
    (Bob's is online, Ada's too). `required` refuses with a sentence that says to take charge, accept and
    rerun; `preferred` runs it on the platform."""
    ids = await _scene(
        setup,
        personal=False,
        ada_runner="online",
        bob_runner="online",
        personal_runner=REQUIRED,
        llm_security_analyzer=False,
    )
    await _switch(setup, True)

    for held in (None, "offered"):
        if held:
            await _holds(setup.work_item_id, ids["ada"], held)
        error = await _refused(setup, attempt=1)
        assert "no_work_owner" in str(error), str(error)
        assert "take charge of it, accept it, and rerun the stage" in str(error), str(error)
        await _no_run(setup)

    await _scene_policy(setup, PREFERRED)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential, run.work_owner_user_id) == ("platform", "gateway", None)


async def test_required_waits_for_the_work_owner_s_runner(setup: Fixture) -> None:
    """Ada accepted the item and her runner is offline: `required` places the run at it, and it waits for her
    machine, on her subscription; it is never run on the platform. The placement says so, under her name."""
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    ids = await _shared(setup, REQUIRED, ada="offline", bob="online")
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == (f"outpost:{ids['ada_runner']}", "subscription")
    async with session_scope() as session:
        line = (
            await session.execute(
                select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.type == "placement.decided")
            )
        ).scalar_one()
    assert "waits for one of Ada Lovelace's machines" in line.payload["why"], line.payload["why"]
    assert line.payload["work_owner_user_id"] == ids["ada"]


async def test_preferred_falls_back_to_the_platform_only(setup: Fixture) -> None:
    """`preferred` and Ada's runner offline: the platform takes it, on the gateway, never Bob's runner; the
    policy that does not list the gateway refuses instead of running on another credential."""
    ids = await _shared(setup, PREFERRED, ada="offline", bob="online")
    run = await _prepared(setup, attempt=1)
    assert (run.executed_at, run.credential) == ("platform", "gateway")
    assert run.work_owner_user_id == ids["ada"], "still Ada's run, wherever it executes"

    await _scene_policy(setup, {"placement": "preferred", "credential": ["subscription"]})
    error = await _refused(setup, attempt=2)
    assert "gateway_not_listed" in str(error), str(error)


async def test_a_subscription_outside_a_personal_space_needs_the_organisation_switch(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The switch is off by default. Ada accepted the item, her runner is online, the policy opts in:
    `required` refuses naming the switch, `preferred` stays on the platform; turned on, the run goes to her
    runner. A personal space's own run needs no switch. The same holds in a personal installation, whose
    posture and sole member do not lift it (ADR 0248 §6, ADR 0242 §8)."""
    from tranibor_orchestrator.config import reset_settings_cache

    ids = await _shared(setup, REQUIRED, ada="online", bob=None)
    await _switch(setup, None)
    for off in (None, False, "enabled"):  # absent, off, and a value that is not exactly `true`
        await _switch(setup, off)  # type: ignore[arg-type]
        error = await _refused(setup, attempt=1)
        assert "project_subscriptions_off" in str(error), str(error)
        await _no_run(setup)
    await _scene_policy(setup, PREFERRED)
    await _switch(setup, False)
    assert (await _prepared(setup, attempt=2)).executed_at == "platform"

    await _scene_policy(setup, REQUIRED)
    await _switch(setup, True)
    on = await _prepared(setup, attempt=3)
    assert (on.executed_at, on.credential) == (f"outpost:{ids['ada_runner']}", "subscription")

    # In a personal installation: no policy written, the posture's `required` and `subscription`.
    await _switch(setup, False)
    await _scene_policy(setup, None)
    monkeypatch.setenv("TRANIBOR_ENV", "personal")
    reset_settings_cache()
    error = await _refused(setup, attempt=4)
    assert "project_subscriptions_off" in str(error), str(error)
    await _switch(setup, True)
    posture = await _prepared(setup, attempt=5)
    assert (posture.executed_at, posture.credential) == (f"outpost:{ids['ada_runner']}", "subscription")


async def test_a_personal_spaces_own_run_needs_no_switch(setup: Fixture) -> None:
    """Ada's personal space: her run goes to her runner with the switch off (her own work, ADR 0264 §2)."""
    ids = await _scene(
        setup,
        personal=True,
        ada_runner="online",
        bob_runner="online",
        personal_runner=REQUIRED,
        llm_security_analyzer=False,
    )
    await _switch(setup, None)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == (f"outpost:{ids['ada_runner']}", "subscription")


async def test_an_item_handed_over_while_its_run_is_placed_places_no_run_for_the_previous_holder(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window between the placement and the run's row (ADR 0248 §8): Ada held the item when the run was
    placed, and Bob holds it when the row is about to be written. The stage is retried, not run: no run for
    Ada is left behind, and the retry places the run for Bob."""
    from temporalio.exceptions import ApplicationError
    from tranibor_orchestrator.activities import stage
    from tranibor_orchestrator.activities.placement import HOLDER_CHANGED_TYPE

    ids = await _scene(
        setup,
        personal=False,
        ada_runner=None,
        bob_runner="online",
        personal_runner=PREFERRED,
        llm_security_analyzer=False,
    )
    await _holds(setup.work_item_id, ids["ada"])
    real = stage.place_run
    handed = False

    async def placed_then_handed_over(*args: Any, **kwargs: Any) -> Any:
        nonlocal handed
        placement = await real(*args, **kwargs)
        if not handed:
            handed = True
            await _holds(setup.work_item_id, ids["bob"])
        return placement

    monkeypatch.setattr(stage, "place_run", placed_then_handed_over)
    with pytest.raises(ApplicationError) as changed:
        await _prepare(project_id=setup.project_id, work_item_id=setup.work_item_id)
    assert changed.value.type == HOLDER_CHANGED_TYPE and not changed.value.non_retryable
    await _no_run(setup)

    retried = await _prepared(setup)
    assert retried.work_owner_user_id == ids["bob"] and retried.on_behalf_of == f"responsible:{ids['bob']}"
