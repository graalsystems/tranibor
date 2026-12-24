"""S89-18 (ADR 0262 §7-10, ADR 0264 §2-3, ADR 0242 §8): a run is placed on its work owner's runner, or
refused, never downgraded.

`place_run` is the first decision of `prepare_stage` once the step is known, before the model is resolved and
before anything is reserved. It decides where the run executes (`platform`, or `outpost:<id>` for a person's
runner), on which credential (the organisation's gateway, or the person's own subscription) and for whom:

- the work owner is the owner of the personal space the run belongs to, never its initiator, who may be a
  teammate, a token or an automation; a shared project's run is its item's accepted holder's (S89-82), and has
  none while nobody accepted;
- `required` takes the work owner's runner or nothing: no runner, or a step a laptop cannot honour, is a
  refusal a person reads, never a run on the platform instead; a runner that exists but is offline (or paused)
  is placed, and the offer waits (S89-17);
- `preferred` takes the runner when it is online and can honour the step, otherwise the platform, on the
  gateway only, so a policy that lists only the subscription refuses rather than fall back;
- the personal posture defaults to `required` and `subscription`;
- a subscription run's model is the provider's own id, never a gateway alias, and no gateway is asked;
- `start_run` starts a run where it was placed or not at all.

The work item is started by Bob, who has a runner of his own; the space is Ada's."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from temporalio.exceptions import ApplicationError

from .conftest import Fixture

ADA, BOB = "ada@northwind.dev", "bob@northwind.dev"
REQUIRED = {"placement": "required", "credential": ["subscription"]}
PREFERRED = {"placement": "preferred", "credential": ["gateway", "subscription"]}
#: The base plan of the fixture's implementation step.
PLAN: dict[str, Any] = {
    "transition_id": "t-implement",
    "role": "implement",
    "actor": "dev",
    "from_state": "ready",
    "to_state": "in_progress",
    "attempt": 1,
}


async def _runner(session: Any, org_id: str, owner_id: str, state: str) -> str:
    """A person's runner in `state`: `online` (an approved machine polled just now), `offline` (one that
    polled an hour ago), `paused` or `revoked`. Returns its id."""
    from tranibor_api.db.models import Outpost, OutpostInstance
    from tranibor_api.db.session import in_outpost_scope
    from tranibor_api.services.personal_runners import runner_slug
    from tranibor_core import utcnow

    digest = hashlib.sha256(owner_id.encode()).hexdigest()
    status = {"paused": "paused", "revoked": "revoked"}.get(state, "active")
    runner = Outpost(
        org_id=org_id,
        slug=runner_slug(owner_id),
        display_name="runner",
        capabilities=["runs"],
        owner_user_id=owner_id,
        status=status,
    )
    session.add(runner)
    await session.flush()
    seen = utcnow() - (timedelta(hours=1) if state == "offline" else timedelta(seconds=1))
    # A personal runner's machines are written and read under its outpost's name (row-level security).
    async with in_outpost_scope(session, runner.id):
        session.add(
            OutpostInstance(
                id=f"{runner.id}-machine",
                org_id=org_id,
                outpost_id=runner.id,
                status="revoked" if state == "revoked" else "active",
                signing_key=digest[:43],
                sealing_key=digest[-43:],
                fingerprint="SHA256:test",
                daemon_version="0.30.0",
                protocol=2,
                capabilities=["runs"],
                last_seen_at=seen,
            )
        )
        await session.flush()
    return str(runner.id)


#: Secret masking is on by default (S91-07) and a subscription run's model calls never cross the gateway
#: that masks (ADR 0084, ADR 0264 section 5): the scenes that place a run on a runner state it off, as the
#: solo preset did before S91-07. `test_what_a_runner_cannot_honour_is_refused_under_required` writes it on.
_NO_MASKING: dict[str, Any] = {"llm_security_analyzer": False}


async def _scene(
    setup: Fixture,
    *,
    personal: bool = True,
    ada_runner: str | None = "offline",
    bob_runner: str | None = "online",
    personal_runner: dict[str, Any] | None = None,
    **sandbox: Any,
) -> dict[str, str]:
    """Ada and Bob in the fixture's organisation; the project made Ada's personal space (or left a team's),
    the work item started by Bob, each person's runner in the state asked, and the project's policy with the
    `sandbox.personal_runner` (and the other `sandbox` fields) asked. Returns the ids."""
    from tranibor_api.db.models import Membership, PolicyDef, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import policy_model

    async with session_scope() as session:
        ada, bob = User(email=ADA, display_name="Ada Lovelace"), User(email=BOB, display_name="Bob")
        session.add_all([ada, bob])
        await session.flush()
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert project is not None and item is not None
        # Members: a space's owner who is none is a former member, whose space is frozen (ADR 0348 §10).
        session.add_all(
            [Membership(org_id=project.org_id, user_id=who.id, role="contributor") for who in (ada, bob)]
        )
        if personal:
            project.kind, project.owner_user_id = "personal", ada.id
        item.initiated_by = f"person:{BOB}"
        ids = {"ada": str(ada.id), "bob": str(bob.id)}
        for name, who, state in (("ada_runner", ada, ada_runner), ("bob_runner", bob, bob_runner)):
            if state is not None:
                ids[name] = await _runner(session, project.org_id, str(who.id), state)
        row = (
            await session.execute(
                select(PolicyDef).where(PolicyDef.project_id == project.id, PolicyDef.is_active.is_(True))
            )
        ).scalar_one()
        policy = policy_model(row).model_dump(mode="json", exclude_none=True)
        policy["sandbox"] = {**policy.get("sandbox", {}), **_NO_MASKING, **sandbox}
        if personal_runner is not None:
            policy["sandbox"]["personal_runner"] = personal_runner
        else:
            policy["sandbox"].pop("personal_runner", None)
        row.json_doc = policy
        await session.flush()
    return ids


async def _prepare(**plan: Any) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage

    return await stage.prepare_stage({**PLAN, **plan})


async def _prepared(setup: Fixture, **plan: Any) -> Any:
    """Prepare the step and return its run's row."""
    prepared = await _prepare(project_id=setup.project_id, work_item_id=setup.work_item_id, **plan)
    return await _run(str(prepared["run_id"]))


async def _refused(setup: Fixture, **plan: Any) -> ApplicationError:
    with pytest.raises(ApplicationError) as refused:
        await _prepare(project_id=setup.project_id, work_item_id=setup.work_item_id, **plan)
    error = refused.value
    # A refusal a person reads, escalated as a configuration the person fixes (`CONFIGURATION_REFUSALS`),
    # never retried: retrying would not give Ada a runner.
    assert error.type == "AgentUnavailable" and error.non_retryable, (error.type, str(error))
    return error


async def _run(run_id: str) -> Any:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None, f"no run {run_id}"
        return run


def _run_id(setup: Fixture) -> str:
    return f"{setup.work_item_id}-{PLAN['transition_id']}-{PLAN['attempt']}"


async def _no_run(setup: Fixture) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        assert await session.get(Run, _run_id(setup)) is None, "a refused placement leaves no run behind"


# ───────────────────────── whose runner ─────────────────────────


async def test_the_run_goes_to_its_work_owner_s_runner_never_the_initiator_s(setup: Fixture) -> None:
    """Bob started the work item and his runner is online; the space is Ada's, and her runner is offline. The
    run is Ada's: placed on her runner (it waits for her machine), on her subscription, acting for Bob."""
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    ids = await _scene(setup, ada_runner="offline", bob_runner="online", personal_runner=REQUIRED)

    run = await _prepared(setup)

    assert run.executed_at == f"outpost:{ids['ada_runner']}", "the work owner's runner, never the initiator's"
    assert run.executed_at != f"outpost:{ids['bob_runner']}"
    assert run.work_owner_user_id == ids["ada"]
    assert run.on_behalf_of == f"initiator:{ids['bob']}"
    assert run.credential == "subscription"
    assert run.initiated_by == f"person:{BOB}", "the chain is unchanged: placement adds to it"
    async with session_scope() as session:
        journaled = (
            (
                await session.execute(
                    select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.type == "placement.decided")
                )
            )
            .scalars()
            .all()
        )
    assert len(journaled) == 1, journaled
    line = journaled[0]
    assert line.seq < 0, "the platform's line takes a number no run can take"
    assert line.payload["executed_at"] == run.executed_at
    assert line.payload["placement"] == "required" and line.payload["mode"] == "docker"
    assert line.payload["credential"] == "subscription"


async def test_a_standing_run_whose_delegation_cannot_be_resolved_is_still_placed_acting_for_nobody(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A standing run (`subscriber:`) has its delegation resolved at placement (ADR 0273 §12). When that
    resolution fails (a lookup or `check` raising), the step is still placed, and the run
    acts for nobody: the read door judges it again, so no restricted base is read. A placement that fails for
    that would stop a run that may read no restricted base at all."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import on_behalf

    async def broken(*_: Any, **__: Any) -> str | None:
        raise RuntimeError("the delegation check failed")

    monkeypatch.setattr(on_behalf, "_unbacked", broken)
    await _scene(
        setup, ada_runner="online", bob_runner=None, personal_runner=REQUIRED, llm_security_analyzer=False
    )
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.initiated_by = f"subscriber:{BOB}"
        item.documents = {"task": {"task": "morning_brief", "delegation_id": "d-1"}}

    run = await _prepared(setup)

    assert run.on_behalf_of is None
    assert run.executed_at is not None and run.credential == "subscription", "placed all the same"


async def test_never_another_persons_runner(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ada has no runner; Bob, who started the work, has one online. `required` refuses, naming Ada, before
    any model is resolved or anything reserved: never Bob's runner, never the platform instead."""
    from tranibor_orchestrator.activities import stage, stage_refusals

    asked: list[str] = []

    async def reservation(*_: Any, **__: Any) -> Any:
        asked.append("reservation")
        raise AssertionError("nothing is reserved for a refused placement")

    def resolve_model(*_: Any, **__: Any) -> Any:
        asked.append("model")
        raise AssertionError("no model is resolved for a refused placement")

    monkeypatch.setattr(stage, "_reserved_budget", reservation)
    monkeypatch.setattr(stage_refusals, "_reservation", reservation)
    monkeypatch.setattr(stage, "_resolve_model", resolve_model)
    await _scene(setup, ada_runner=None, bob_runner="online", personal_runner=REQUIRED)

    error = await _refused(setup)

    assert "no_personal_runner" in str(error) and "Ada Lovelace" in str(error), str(error)
    assert "Bob" not in str(error)
    assert asked == []
    await _no_run(setup)


async def test_an_item_nobody_accepted_is_never_placed_on_a_runner(setup: Fixture) -> None:
    """Nobody accepted the item of a team's project, so it has no work owner (ADR 0248 §4):
    `required` refuses, whatever its policy says, and `preferred` stays on the platform,
    on the gateway, Bob's online runner notwithstanding."""
    await _scene(setup, personal=False, ada_runner=None, bob_runner="online", personal_runner=REQUIRED)
    error = await _refused(setup)
    assert "no_work_owner" in str(error), str(error)

    await _scene_policy(setup, PREFERRED)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential, run.work_owner_user_id) == ("platform", "gateway", None)


async def _scene_policy(setup: Fixture, personal_runner: dict[str, Any] | None, **sandbox: Any) -> None:
    """Change the project's `sandbox.personal_runner` (and other `sandbox` fields) only."""
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(
                    PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        policy = dict(row.json_doc)
        policy["sandbox"] = {**policy.get("sandbox", {}), **_NO_MASKING, **sandbox}
        if personal_runner is None:
            policy["sandbox"].pop("personal_runner", None)
        else:
            policy["sandbox"]["personal_runner"] = personal_runner
        row.json_doc = policy


# ───────────────────────── the table ─────────────────────────

RUNNER, PLATFORM = "runner", "platform"
GATEWAY_ONLY = {"placement": "never", "credential": ["gateway"]}
SUBSCRIPTION_ONLY_PREFERRED = {"placement": "preferred", "credential": ["subscription"]}
REQUIRED_ON_THE_GATEWAY = {"placement": "required", "credential": ["gateway"]}


@pytest.mark.parametrize(
    ("ada_runner", "policy", "expected"),
    [
        ("online", REQUIRED, RUNNER),
        ("offline", REQUIRED, RUNNER),  # placed: the offer waits for her machine (S89-17)
        ("paused", REQUIRED, RUNNER),  # placed: it waits until she resumes it
        ("paused", PREFERRED, PLATFORM),  # not taken: a paused runner is not one that can claim
        ("revoked", REQUIRED, "no_personal_runner"),
        (None, REQUIRED, "no_personal_runner"),
        ("online", REQUIRED_ON_THE_GATEWAY, "subscription_not_listed"),
        ("online", PREFERRED, RUNNER),
        ("offline", PREFERRED, PLATFORM),
        (None, PREFERRED, PLATFORM),
        ("offline", SUBSCRIPTION_ONLY_PREFERRED, "gateway_not_listed"),
        ("online", GATEWAY_ONLY, PLATFORM),
    ],
)
async def test_placement_table(
    setup: Fixture, ada_runner: str | None, policy: dict[str, Any], expected: str
) -> None:
    """A personal space's run, by the state of its owner's runner and the policy: on the runner (on the
    subscription), on the platform (on the gateway), or refused with the code that says why. Never on the
    platform under `required`, and never on Bob's runner."""
    ids = await _scene(setup, ada_runner=ada_runner, bob_runner="online", personal_runner=policy)
    if expected == RUNNER:
        run = await _prepared(setup)
        assert (run.executed_at, run.credential) == (f"outpost:{ids['ada_runner']}", "subscription")
        assert run.work_owner_user_id == ids["ada"]
    elif expected == PLATFORM:
        run = await _prepared(setup)
        assert (run.executed_at, run.credential) == ("platform", "gateway")
        assert run.work_owner_user_id == ids["ada"], "the work owner is recorded wherever the run executes"
    else:
        error = await _refused(setup)
        assert f"`{expected}`" in str(error), str(error)
        await _no_run(setup)


# ───────────────────────── what a laptop cannot honour ─────────────────────────


@pytest.mark.parametrize(
    ("sandbox", "plan", "named"),
    [
        ({"runtime": "gvisor"}, {}, "sandbox.runtime"),
        ({"runtime": "kata"}, {}, "sandbox.runtime"),
        ({"llm_security_analyzer": True}, {}, "sandbox.llm_security_analyzer: false"),
        ({}, {"backend": "codex"}, "codex"),
    ],
)
async def test_what_a_runner_cannot_honour_is_refused_under_required(
    setup: Fixture, sandbox: dict[str, Any], plan: dict[str, Any], named: str
) -> None:
    """Ada's runner is online; the step asks what a person's machine cannot honour, or what no subscription
    runs. `required` refuses with the field named; it does not run it on the platform instead."""
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED, **sandbox)
    error = await _refused(setup, **plan)
    assert "not_for_a_runner" in str(error) and named in str(error), str(error)
    await _no_run(setup)


@pytest.mark.parametrize("mode", ["mask", "block"])
async def test_personal_data_the_gateway_guards_keeps_a_run_off_the_runner(setup: Fixture, mode: str) -> None:
    """`content.pii` is the gateway's, as secret masking is, and a run on the runner does not cross it: with
    `llm_security_analyzer: false` it sent the model what the policy masks (#3175). `required` refuses it,
    naming the field; `preferred` keeps it on the platform."""
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(
                    PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        row.json_doc = {**row.json_doc, "content": {"pii": {"mode": mode, "types": ["email"]}}}
    error = await _refused(setup)
    assert "not_for_a_runner" in str(error) and "content.pii" in str(error), str(error)
    await _no_run(setup)

    await _scene_policy(setup, PREFERRED)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway")


async def test_preferred_keeps_on_the_platform_what_a_runner_cannot_honour(setup: Fixture) -> None:
    await _scene(setup, ada_runner="online", personal_runner=PREFERRED, runtime="gvisor")
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway")


def test_a_remote_or_hosted_agent_and_another_provider_are_not_for_a_runner() -> None:
    """The rule itself (`tranibor_core.placement.decide`): an A2A step calls its agent from the platform, a
    hosted agent's container runs beside the platform's runner, and the `google` provider waits for its own
    record (ADR 0264 §12). Each is refused under `required` and kept on the platform under `preferred`."""
    from tranibor_core.placement import (
        PLATFORM as ON_THE_PLATFORM,
    )
    from tranibor_core.placement import (
        PlacementRefused,
        RunFacts,
        RunnerPolicy,
        RunnerSeen,
        decide,
    )

    runner = RunnerSeen(outpost_id="o1", status="active", online=True)
    for facts, named in (
        (RunFacts(backend="a2a", remote=True), "A2A"),
        (RunFacts(backend="hosted", hosted=True), "hosted"),
        # A hosted or remote agent whose backend IS a vendor's CLI: the branch itself, not the no-CLI one.
        (RunFacts(backend="claude-code", hosted=True), "ADR 0080"),
        (RunFacts(backend="claude-code", remote=True), "ADR 0062"),
        (RunFacts(backend="gemini-cli"), "google"),
        (RunFacts(backend="prompt"), "prompt"),
    ):
        required = RunnerPolicy(placement="required", credential=("subscription",))
        with pytest.raises(PlacementRefused) as refused:
            decide(policy=required, work_owner="ada", owner_name="Ada", runner=runner, facts=facts)
        assert refused.value.code == "not_for_a_runner" and named in str(refused.value), str(refused.value)
        preferred = RunnerPolicy(placement="preferred", credential=("gateway", "subscription"))
        placed = decide(policy=preferred, work_owner="ada", owner_name="Ada", runner=runner, facts=facts)
        assert (placed.executed_at, placed.credential) == (ON_THE_PLATFORM, "gateway")
    placed = decide(
        policy=RunnerPolicy(placement="required", credential=("subscription",)),
        work_owner="ada",
        owner_name="Ada",
        runner=runner,
        facts=RunFacts(backend="claude-code"),
    )
    assert (placed.executed_at, placed.credential, placed.provider) == (
        "outpost:o1",
        "subscription",
        "anthropic",
    )


# ───────────────────────── the personal posture ─────────────────────────


async def test_the_personal_posture_defaults_to_required_and_subscription(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing written: in the personal posture Ada's run goes to her runner, on her subscription, and without
    a runner it is refused; outside the posture the same policy keeps the run on the platform
    (ADR 0242 §8)."""
    from tranibor_orchestrator.config import reset_settings_cache

    ids = await _scene(setup, ada_runner="offline", personal_runner=None)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway"), "outside the posture: never"

    await _reset(setup)
    monkeypatch.setenv("TRANIBOR_ENV", "personal")
    reset_settings_cache()
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == (f"outpost:{ids['ada_runner']}", "subscription")

    await _reset(setup)
    await _without_runner(ids["ada_runner"])
    error = await _refused(setup)
    assert "no_personal_runner" in str(error), str(error)


def test_the_posture_sets_defaults_and_keeps_what_was_written() -> None:
    from tranibor_contracts.policy import PersonalRunnerPolicy
    from tranibor_core.placement import effective_runner_policy

    unsaid = PersonalRunnerPolicy()
    assert effective_runner_policy(unsaid, "personal").placement == "required"
    assert effective_runner_policy(unsaid, "personal").credential == ("subscription",)
    assert effective_runner_policy(unsaid, "prod").placement == "never"
    assert effective_runner_policy(unsaid, "prod").credential == ("gateway",)
    written = PersonalRunnerPolicy(placement="preferred", credential=["gateway", "subscription"])
    assert effective_runner_policy(written, "personal").placement == "preferred"
    assert effective_runner_policy(written, "personal").credential == ("gateway", "subscription")


async def _reset(setup: Fixture) -> None:
    """Forget the prepared run, so that the step is prepared again."""
    from sqlalchemy import delete
    from tranibor_api.db.models import GatewayKeyRow, Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        await session.execute(delete(GatewayKeyRow).where(GatewayKeyRow.run_id == _run_id(setup)))
        await session.execute(delete(Run).where(Run.id == _run_id(setup)))


async def _without_runner(runner_id: str) -> None:
    from sqlalchemy import delete
    from tranibor_api.db.models import Outpost, OutpostInstance
    from tranibor_api.db.session import in_outpost_scope, session_scope

    async with session_scope() as session:
        async with in_outpost_scope(session, runner_id):
            await session.execute(delete(OutpostInstance).where(OutpostInstance.outpost_id == runner_id))
        await session.execute(delete(Outpost).where(Outpost.id == runner_id))


# ───────────────────────── the model of a subscription run ─────────────────────────


async def test_a_subscription_run_names_the_provider_s_model_and_asks_no_gateway(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`platform/standard` means nothing to Anthropic: a subscription run's model is the provider's own id
    (ADR 0264 §3), resolved without asking the gateway for its catalogue."""
    from tranibor_orchestrator.activities import stage

    async def no_gateway(*_: Any) -> list[Any]:
        raise AssertionError("a subscription run asks no gateway")

    monkeypatch.setattr(stage, "_gateway_catalogue", no_gateway)
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)

    run = await _prepared(setup)  # size M: `profile:by_size` is the standard tier

    model = run.stage_input["model"]
    assert run.model == "claude-sonnet-5-5"
    assert (model["litellm_model"], model["provider_model"]) == ("claude-sonnet-5-5", "claude-sonnet-5-5")
    assert model["base_url"] == "", "no gateway sits on a subscription run's model path"
    assert run.backend == "claude-code"


async def test_a_model_the_provider_does_not_serve_is_refused(setup: Fixture) -> None:
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    with pytest.raises(ApplicationError) as refused:
        await _prepare(
            project_id=setup.project_id, work_item_id=setup.work_item_id, model_request="openai/gpt-5"
        )
    assert refused.value.type == "ModelResolutionError" and "anthropic" in str(refused.value), str(
        refused.value
    )


def test_the_subscription_map() -> None:
    from tranibor_contracts.enums import SubscriptionProvider
    from tranibor_core.models import subscription_model_id

    anthropic = SubscriptionProvider.ANTHROPIC
    assert subscription_model_id("platform/strong", anthropic) == "claude-opus-5-5"
    assert subscription_model_id("platform/standard", anthropic) == "claude-sonnet-5-5"
    assert subscription_model_id("platform/cheap", anthropic) == "claude-haiku-5-5"
    # The platform's aliases of one Claude family, which a step may name through a profile (#3208).
    assert subscription_model_id("platform/claude-opus", anthropic) == "claude-opus-5-5"
    assert subscription_model_id("platform/claude-sonnet", anthropic) == "claude-sonnet-5-5"
    assert subscription_model_id("platform/claude-haiku", anthropic) == "claude-haiku-5-5"
    assert subscription_model_id("anthropic/claude-opus-5", anthropic) == "claude-opus-5"
    assert subscription_model_id("platform/embed", anthropic) is None
    assert subscription_model_id("openai/gpt-5", anthropic) is None


# ───────────────────────── started where it was placed, or not at all ─────────────────────────


async def _start(setup: Fixture, run: Any) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage

    return await stage.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": run.id,
            "stage_input": run.stage_input,
        }
    )


async def test_a_run_placed_on_a_runner_is_never_started_on_the_platform(setup: Fixture) -> None:
    """The project's executor is the platform's (the fake): a run placed on Ada's runner is refused at its
    start, not retried, before a key is minted, and the platform's executor starts nothing."""
    await _scene(setup, ada_runner="offline", personal_runner=REQUIRED)
    run = await _prepared(setup)
    gateway = setup.adapters.gateway
    keys_before = dict(gateway.keys)

    with pytest.raises(ApplicationError) as refused:
        await _start(setup, run)

    assert refused.value.type == "subscription_needs_personal_runner" and refused.value.non_retryable
    assert setup.adapters.executor.started == [], "never downgraded to the platform's executor"
    assert gateway.keys == keys_before, "no gateway key for a run placed on a person's subscription"
    closed = await _run(run.id)
    assert closed.status == "failed" and closed.result["reason"] == "subscription_needs_personal_runner"


async def test_a_run_placed_on_the_platform_is_never_offered_to_a_runner(setup: Fixture) -> None:
    """The other way round: a run placed on the platform, on the gateway, is not offered to a person's runner,
    which would run it on their subscription."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    await _scene(setup, ada_runner="online", personal_runner=GATEWAY_ONLY)
    run = await _prepared(setup)
    offers = FakeRunOffers()
    setup.adapters.executor = OutpostRunExecutor(offers)

    with pytest.raises(ApplicationError) as refused:
        await _start(setup, run)

    assert refused.value.type == "placed_on_the_platform" and refused.value.non_retryable
    assert offers.asked == []


async def test_the_offer_is_the_placement_s(setup: Fixture) -> None:
    """Started on the outpost executor, the run is offered for its recorded work owner, in docker mode (the
    agent in a container of its own), and a `preferred` run waits for the runner `prefer_wait_minutes` at
    most."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    ids = await _scene(setup, ada_runner="online", personal_runner={**PREFERRED, "prefer_wait_minutes": 7})
    run = await _prepared(setup)
    offers = FakeRunOffers()
    setup.adapters.executor = OutpostRunExecutor(offers)

    await _start(setup, run)

    [offer] = offers.asked
    assert offer.work_owner_user_id == ids["ada"]
    assert offer.isolation == "container"
    assert offer.queue_minutes == 7
    assert offer.provider == "anthropic"


# ───────────────────────── the provider's hosts (S89-24) ─────────────────────────

PROVIDER_HOST = "api.anthropic.com"


async def test_a_subscription_run_s_permissions_name_its_provider_s_host_and_a_gateway_run_s_do_not(
    setup: Fixture,
) -> None:
    """ADR 0264 §9: the run's `Permissions` are what the runner's CONNECT listener enforces
    (`loopback/connect.py`): without the provider's host there, the vendor CLI's tunnel to its provider is
    refused. A subscription run gets it, beside the repository's host; the same step on the gateway does
    not."""
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    run = await _prepared(setup)
    assert run.credential == "subscription"
    permissions = run.stage_input["permissions"]
    assert PROVIDER_HOST in permissions["allow_domains"], permissions
    assert "github.com" in permissions["allow_domains"], "the repository's host is still there"
    assert PROVIDER_HOST not in permissions["deny_domains"]

    await _reset(setup)
    await _scene_policy(setup, GATEWAY_ONLY)
    run = await _prepared(setup)
    assert run.credential == "gateway"
    assert PROVIDER_HOST not in run.stage_input["permissions"]["allow_domains"], (
        "a gateway run never gets a provider host: its model calls cross the gateway"
    )


async def _set_ceiling_network(setup: Fixture, network: dict[str, Any]) -> None:
    """The organisation's policy ceiling, with this `network` bound only (`ceiling_of`), as the bundle reads
    it (`bundle.ceiling.network`)."""
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import CEILING_KEY

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        organisation = await session.get(Organization, project.org_id)
        assert organisation is not None
        ceiling = {"ceiling": {"network": network}}
        organisation.settings = {**(organisation.settings or {}), CEILING_KEY: ceiling}


@pytest.mark.parametrize(
    ("network", "ceiling", "instance_deny"),
    [
        ({"deny_domains": ["anthropic.com"]}, None, ""),
        ({}, {"deny_domains": ["*.anthropic.com"]}, ""),
        ({}, None, "evil.example, *.anthropic.com"),
    ],
    ids=["project", "ceiling", "instance"],
)
async def test_a_denied_provider_host_refuses_under_required_and_keeps_preferred_on_the_platform(
    setup: Fixture,
    monkeypatch: pytest.MonkeyPatch,
    network: dict[str, Any],
    ceiling: dict[str, Any] | None,
    instance_deny: str,
) -> None:
    """A deny list wins over the provider's host, and placement then refuses the subscription: `required`
    refuses with `provider_host_denied`, before any model or money, and does not run it on the platform
    instead; `preferred` keeps the run on the platform, on the gateway, which needs no provider host. Each
    of the three deny lists does: the project's, the organisation's ceiling and the instance's."""
    from tranibor_orchestrator.config import reset_settings_cache

    if instance_deny:
        monkeypatch.setenv("TRANIBOR_NETWORK_INSTANCE_DENY", instance_deny)
    reset_settings_cache()
    try:
        sandbox = {"network": {"allow_domains": ["pypi.org"], **network}}
        await _scene(setup, ada_runner="online", personal_runner=REQUIRED, **sandbox)
        if ceiling is not None:
            await _set_ceiling_network(setup, ceiling)
        error = await _refused(setup)
        assert "`provider_host_denied`" in str(error) and PROVIDER_HOST in str(error), str(error)
        await _no_run(setup)

        await _scene_policy(setup, PREFERRED, **sandbox)
        run = await _prepared(setup)
        assert (run.executed_at, run.credential) == ("platform", "gateway")
        assert PROVIDER_HOST not in run.stage_input["permissions"]["allow_domains"]
    finally:
        monkeypatch.delenv("TRANIBOR_NETWORK_INSTANCE_DENY", raising=False)
        reset_settings_cache()


def test_every_caller_of_place_run_states_the_run_s_deny_list() -> None:
    """`place_run`'s `deny` has no default: a caller that left it out would skip the rule that a deny list
    covering the provider's host refuses the subscription (ADR 0264 §9), and nothing would fail. Every
    caller (the stage today, a runner-placed conversation turn tomorrow) states the run's deny list, `()`
    when it has none."""
    import inspect

    from tranibor_orchestrator.activities.placement import place_run

    deny = inspect.signature(place_run).parameters["deny"]
    assert deny.kind is inspect.Parameter.KEYWORD_ONLY
    assert deny.default is inspect.Parameter.empty, "a default deny list would let a caller forget it"


def test_the_rule_reads_the_deny_list_it_is_given() -> None:
    """`tranibor_core.placement.decide`: a deny list that covers the provider's host is an obstacle of its
    own; one that does not (a narrower host, another provider's) is none."""
    from tranibor_core.placement import (
        PROVIDER_HOST_DENIED,
        PlacementRefused,
        RunFacts,
        RunnerPolicy,
        RunnerSeen,
        decide,
    )

    runner = RunnerSeen(outpost_id="o1", status="active", online=True)
    required = RunnerPolicy(placement="required", credential=("subscription",))
    preferred = RunnerPolicy(placement="preferred", credential=("gateway", "subscription"))
    for deny in (("api.anthropic.com",), ("anthropic.com",), ("*.anthropic.com",), ("*",)):
        facts = RunFacts(backend="claude-code", denied_hosts=deny)
        with pytest.raises(PlacementRefused) as refused:
            decide(policy=required, work_owner="ada", owner_name="Ada", runner=runner, facts=facts)
        assert refused.value.code == PROVIDER_HOST_DENIED, deny
        kept = decide(policy=preferred, work_owner="ada", owner_name="Ada", runner=runner, facts=facts)
        assert (kept.executed_at, kept.credential, kept.passed_over) == (
            "platform",
            "gateway",
            (PROVIDER_HOST_DENIED,),
        )
    for deny in (("eu.api.anthropic.com",), ("openai.com",), ()):
        facts = RunFacts(backend="claude-code", denied_hosts=deny)
        placed = decide(policy=required, work_owner="ada", owner_name="Ada", runner=runner, facts=facts)
        assert placed.subscription, deny


# ───────────────────────── a job step, the journal once, the start's facts ─────────────────────────

JOB_PLAN: dict[str, Any] = {
    "transition_id": "t-backtest",
    "role": "backtest",
    "from_state": "inbox",
    "to_state": "backtested",
    "actor": "engine",
    "attempt": 1,
    "outputs": ["metrics"],
    "output_types": {"metrics": "json"},
    "job": {"command": ["tool", "run"], "image": None},
}


async def test_a_job_step_runs_on_the_platform_and_is_recorded_there_under_every_policy(
    setup: Fixture,
) -> None:
    """A job has no model and no credential, so it uses no subscription and is never refused for lacking one
    (S89-18b): under `required` in Ada's personal space too, where an agent step would wait for her runner, it
    is placed on the platform, recorded (`executed_at`, the work owner, `on_behalf_of`) with its
    `placement.decided` line, and never offered to her runner."""
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    ids = await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    for policy in (REQUIRED, PREFERRED, GATEWAY_ONLY):
        await _scene_policy(setup, policy)
        prepared = await _prepare(project_id=setup.project_id, work_item_id=setup.work_item_id, **JOB_PLAN)
        run = await _run(str(prepared["run_id"]))
        assert (run.executed_at, run.credential) == ("platform", "gateway"), policy
        assert run.work_owner_user_id == ids["ada"] and run.on_behalf_of == f"initiator:{ids['bob']}"
        async with session_scope() as session:
            lines = (
                (
                    await session.execute(
                        select(RunEvent).where(
                            RunEvent.run_id == run.id, RunEvent.type == "placement.decided"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(lines) == 1 and lines[0].payload["executed_at"] == "platform"
            for line in lines:
                await session.delete(line)
            await session.delete(await session.get(type(run), run.id))


async def test_a_job_step_of_a_personal_installation_is_refused_at_start_with_its_own_message(
    setup: Fixture,
) -> None:
    """A personal installation's only executor is the outpost's (ADR 0242 §6), which offers its runs to a
    person's runner. A job is recorded on the platform (ADR 0262 §7) and never offered there, so it cannot
    start: the refusal says that a personal installation has no platform executor for a job step, not that the
    run was placed on the platform as an agent step would be (S89-18b). Nothing is offered, no key minted."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    prepared = await _prepare(project_id=setup.project_id, work_item_id=setup.work_item_id, **JOB_PLAN)
    run = await _run(str(prepared["run_id"]))
    assert (run.executed_at, run.backend) == ("platform", "job")
    offers = FakeRunOffers()
    setup.adapters.executor = OutpostRunExecutor(offers)
    keys_before = dict(setup.adapters.gateway.keys)

    with pytest.raises(ApplicationError) as refused:
        await _start(setup, run)

    assert refused.value.type == "a_job_has_no_platform_executor" and refused.value.non_retryable
    assert "no platform executor for a job step" in str(refused.value), str(refused.value)
    assert offers.asked == [] and setup.adapters.gateway.keys == keys_before


async def test_a_job_step_on_a_hosted_deployment_is_recorded_and_journaled_like_any_placed_run(
    setup: Fixture,
) -> None:
    """Hosted deployments record a job too (`executed_at`, `credential`, one `placement.decided`): the
    platform's
    executor starts it where it was placed."""
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    await _scene(setup, ada_runner="online", personal_runner=GATEWAY_ONLY)
    prepared = await _prepare(project_id=setup.project_id, work_item_id=setup.work_item_id, **JOB_PLAN)
    run = await _run(str(prepared["run_id"]))
    assert (run.executed_at, run.credential) == ("platform", "gateway")
    async with session_scope() as session:
        lines = (
            (
                await session.execute(
                    select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.type == "placement.decided")
                )
            )
            .scalars()
            .all()
        )
    assert len(lines) == 1
    await _start(setup, run)  # the fake platform executor: starts it
    assert setup.adapters.executor.started, "the platform's executor starts a job it was placed for"


async def test_the_placement_is_journaled_once_when_the_step_is_prepared_again(setup: Fixture) -> None:
    """The same step prepared twice with no reset (a replayed activity that finds its run without a
    `stage_input` yet): exactly one `placement.decided` line."""
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope

    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    run = await _prepared(setup)
    async with session_scope() as session:  # the first attempt died before its stage input was stored
        (await session.get(Run, run.id)).stage_input = None  # type: ignore[union-attr]

    again = await _prepared(setup)

    assert again.id == run.id
    async with session_scope() as session:
        lines = (
            (
                await session.execute(
                    select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.type == "placement.decided")
                )
            )
            .scalars()
            .all()
        )
    assert len(lines) == 1, [line.seq for line in lines]


async def test_start_keeps_the_recorded_work_owner_and_names_the_provider(setup: Fixture) -> None:
    """The offer carries the work owner recorded at placement, not one recomputed at start (the space changed
    hands in between), and the provider of the backend, on the spec the executor receives."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_contracts.enums import SubscriptionProvider

    ids = await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    run = await _prepared(setup)
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        project.owner_user_id = ids["bob"]
    offers = FakeRunOffers()
    # The executor's own default is another provider: only the spec's can say `anthropic`.
    setup.adapters.executor = OutpostRunExecutor(offers, provider=SubscriptionProvider.GOOGLE)

    await _start(setup, run)

    [offer] = offers.asked
    assert offer.work_owner_user_id == ids["ada"], "recorded at placement, never recomputed"
    assert offer.provider == "anthropic"


def test_a_job_is_placed_on_the_platform_whatever_the_policy_lists() -> None:
    """The rule itself (`tranibor_core.placement.decide`, S89-18b): a job step uses no credential, so the
    credential list never refuses it (`required` with `[subscription]` only, no runner, no work owner), and it
    is never offered to a runner (`preferred` with an online one)."""
    from tranibor_core.placement import PLATFORM as ON_THE_PLATFORM
    from tranibor_core.placement import RunFacts, RunnerPolicy, RunnerSeen, decide

    runner = RunnerSeen(outpost_id="o1", status="active", online=True)
    for placement, credential, seen, owner in (
        ("required", ("subscription",), None, "u1"),
        ("required", ("subscription",), runner, "u1"),
        ("preferred", ("gateway", "subscription"), runner, "u1"),
        ("required", ("subscription",), None, None),
        ("never", ("gateway",), None, None),
    ):
        placed = decide(
            policy=RunnerPolicy(placement=placement, credential=credential),
            work_owner=owner,
            owner_name="Ada",
            runner=seen,
            facts=RunFacts(backend="job", job=True, llm_guard=True, runtime="gvisor"),
        )
        assert placed.executed_at == ON_THE_PLATFORM and not placed.subscription
        assert placed.work_owner_user_id == owner and "job" in placed.why


# ───────────────────────── an offer nobody claims (#2664) ─────────────────────────


async def _unclaimed(
    setup: Fixture, personal_runner: dict[str, Any], *, executor: str = "placed", end: str = "expired"
) -> tuple[Any, dict[str, Any], Any]:
    """Ada's run placed on her online runner and offered there, then closed `queue_timeout` with no machine
    of hers having run it: its offer `expired` by its own bound, or `withdrawn` at the orchestrator's queue
    bound; `claimed` is an offer a machine claimed just as it was withdrawn. `executor`: `placed` is a hosted
    deployment's (the platform's executor beside the outpost's), `outpost` a personal installation's (the
    outpost's alone). Returns the run's row, what `collect_spend` answered and the offers."""
    from dataclasses import replace

    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.executor.placed import PlacedRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities import stage

    await _scene(setup, ada_runner="online", personal_runner=personal_runner)
    run = await _prepared(setup)
    assert run.executed_at.startswith("outpost:"), run.executed_at
    offers = FakeRunOffers()
    outposts = OutpostRunExecutor(offers)
    setup.adapters.executor = (
        PlacedRunExecutor(platform=setup.adapters.executor, runner=outposts)
        if executor == "placed"
        else outposts
    )
    await _start(setup, run)
    bounds: dict[str, Any] = {"timeout_minutes": 10, "poll_seconds": 0.01}
    if end == "expired":
        offers.expire(run.id)
    else:
        bounds["queue_timeout_minutes"] = 0.0005
    awaited = await stage.await_run({"project_id": setup.project_id, "run_id": run.id, **bounds})
    assert awaited["result"]["reason"] == "queue_timeout", awaited
    if end == "claimed":
        offers.offers[run.id] = replace(offers.offers[run.id], claimed_at=utcnow())
    spend = await stage.collect_spend({"project_id": setup.project_id, "run_id": run.id})
    return await _run(run.id), spend, offers


@pytest.mark.parametrize("end", ["expired", "withdrawn"])
async def test_a_preferred_run_nobody_claims_runs_again_on_the_platform(setup: Fixture, end: str) -> None:
    """#2664 (ADR 0262 §9): `preferred` waits `prefer_wait_minutes` for the work owner's runner, then the
    platform. An offer no machine claimed closed the run `queue_timeout` and the stage with it:
    `collect_spend` now answers `falls_back: platform`, and the step's next run, told so, is placed on the
    platform, on the gateway, saying why. Unclaimed and closed, the offer can never run on the runner: the
    step runs in one place only."""
    from tranibor_api.services.run_placement import _placement_line

    closed, spend, offers = await _unclaimed(setup, PREFERRED, end=end)

    assert spend.get("falls_back") == "platform", spend
    assert offers.offers[closed.id].state in {"expired", "cancelled"}
    again = await _prepared(setup, attempt=2, runner_unclaimed=True)
    assert (again.executed_at, again.credential) == ("platform", "gateway")
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        why = (await _placement_line(session, again.id))["why"]
    assert "claimed" in why and "prefer_wait_minutes" in why, why
    # Told nothing, the step's next run is offered to the runner again: the answer is what moves it.
    control = await _prepared(setup, attempt=3)
    assert control.executed_at.startswith("outpost:"), control.executed_at


@pytest.mark.parametrize(
    ("personal_runner", "executor", "end"),
    [
        (SUBSCRIPTION_ONLY_PREFERRED, "placed", "expired"),
        ({"placement": "required", "credential": ["gateway", "subscription"]}, "placed", "expired"),
        (PREFERRED, "outpost", "expired"),
        (PREFERRED, "placed", "claimed"),
    ],
    ids=["the subscription only", "required", "a personal installation", "claimed as it was withdrawn"],
)
async def test_an_unclaimed_run_stays_closed_where_the_platform_cannot_take_it(
    setup: Fixture, personal_runner: dict[str, Any], executor: str, end: str
) -> None:
    """No fallback where the policy or the deployment forbids one, or where the run may have run: a policy
    that lists only the subscription, or `required`, keeps the run off the platform; a personal
    installation has no platform executor; an offer a machine claimed is not known never to have run. The
    run closes `queue_timeout`, as before."""
    closed, spend, _ = await _unclaimed(setup, personal_runner, executor=executor, end=end)

    assert closed.result["reason"] == "queue_timeout"
    assert "falls_back" not in spend, spend


def test_unclaimed_is_the_platform_under_preferred_only() -> None:
    """The rule (`decide`): told the step's last run was withdrawn unclaimed, `preferred` places the next on
    the platform although the runner is online; `required` still places it on the runner."""
    from tranibor_core.placement import PLATFORM as ON_THE_PLATFORM
    from tranibor_core.placement import RunFacts, RunnerPolicy, RunnerSeen, decide

    runner = RunnerSeen(outpost_id="o1", status="active", online=True)
    facts = RunFacts(backend="claude-code")
    preferred = RunnerPolicy(placement="preferred", credential=("gateway", "subscription"))
    required = RunnerPolicy(placement="required", credential=("gateway", "subscription"))

    def placed(policy: RunnerPolicy, unclaimed: bool) -> str:
        return decide(
            policy=policy, work_owner="u1", owner_name="Ada", runner=runner, facts=facts, unclaimed=unclaimed
        ).executed_at

    assert placed(preferred, unclaimed=True) == ON_THE_PLATFORM
    assert placed(preferred, unclaimed=False) == "outpost:o1"
    assert placed(required, unclaimed=True) == "outpost:o1"
