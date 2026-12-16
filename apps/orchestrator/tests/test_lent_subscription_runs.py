"""S89-92 (ADR 0297 §1, §2, §5): a run whose work owner lent their subscription to the platform starts on
the platform's own executor, on that subscription.

On a deployment that serves lent subscriptions (`TRANIBOR_LENT_SUBSCRIPTIONS`), with a policy that lists
`subscription` before `gateway`:

- Ada's run is placed on the platform, on her subscription, and recorded so; it starts on the platform's
  executor (the suite's fake), which is handed her token for the run's Secret and what tells the runner where
  it is; no gateway key is minted, and the token is in no payload, on no row, in no dump of the specification;
- it is Ada's token because she is the run's work owner: what Bob, who started the work, lent is never read;
- withdrawn, or the deployment's switch turned off, between the placement and the start, the run is refused,
  not retried, and never started on the organisation's gateway instead;
- a deployment that does not serve it places every run as before, whatever is in the store;
- what the person chose for it decides where it serves, under the organisation's switch and its ceiling, and
  what follows a run it stops (S89-93, ADR 0303)."""

from __future__ import annotations

import base64
import json
import pathlib
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select
from temporalio.exceptions import ApplicationError
from tranibor_orchestrator.activities import stage as stage_activities
from tranibor_testkit.interpreter import start, wait_state
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, refine_result, stage_result
from .kits.cross_backend import implemented_by, set_cross_backend, stage_plan
from .kits.work_owner import holds, switch_project_subscriptions
from .test_placement import (
    GATEWAY_ONLY,
    PREFERRED,
    PROVIDER_HOST,
    _prepared,
    _reset,
    _run,
    _run_id,
    _scene,
    _scene_policy,
    _start,
)

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"

# gitleaks:allow
ADA_TOKEN = "sk-ant-oat01-" + "A" * 48
# gitleaks:allow
BOB_TOKEN = "sk-ant-oat01-" + "B" * 48
#: The cluster's own address, which the platform's pods call, and the run door a person's runner calls.
CLUSTER = "http://tranibor-api:8000"
RUN_DOOR = "https://runs.northwind.example"
SUBSCRIPTION_FIRST = {"placement": "never", "credential": ["subscription", "gateway"]}
SUBSCRIPTION_ONLY = {"placement": "never", "credential": ["subscription"]}
PREFERRED_THEN_LENT = {"placement": "preferred", "credential": ["subscription", "gateway"]}


def _serve(monkeypatch: pytest.MonkeyPatch, on: bool) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setenv("TRANIBOR_LENT_SUBSCRIPTIONS", "true" if on else "false")
    get_settings.cache_clear()


@pytest.fixture
def hosted(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A hosted deployment that serves personal runners too: the cluster's address for the platform's runs,
    a run door for a runner's (as `test_hosted_personal_runner.py` sets it)."""
    from tranibor_api.config import get_settings as api_settings
    from tranibor_orchestrator.config import get_settings

    monkeypatch.setenv("TRANIBOR_INTERNAL_API_URL", CLUSTER)
    monkeypatch.setenv("TRANIBOR_RUNNER_API_URL", RUN_DOOR)
    monkeypatch.setenv("TRANIBOR_RUN_DOOR_HOSTS", '["runs.northwind.example"]')
    get_settings.cache_clear()
    api_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()
    api_settings.cache_clear()


@pytest.fixture
def lending(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A deployment whose operator lets a person lend their subscription to its executors."""
    from tranibor_api.config import get_settings
    from tranibor_api.secret_store import reset_fake_store

    reset_fake_store()
    _serve(monkeypatch, True)
    yield
    monkeypatch.undo()
    get_settings.cache_clear()
    reset_fake_store()


async def _org_id(setup: Fixture) -> str:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        return str(project.org_id)


async def _lend(setup: Fixture, user_id: str, token: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store

    async with session_scope() as session:
        store: Any = get_secret_store()
        await store.put_lent_subscription(session, await _org_id(setup), user_id, "anthropic", token)


async def _withdraw(setup: Fixture, user_id: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store, lent_subscription_name

    async with session_scope() as session:
        name = lent_subscription_name(user_id, "anthropic")
        assert await get_secret_store().delete(session, await _org_id(setup), name)


async def test_a_lent_run_starts_on_the_platform_s_executor_on_its_work_owner_s_token(
    setup: Fixture, lending: None
) -> None:
    ids = await _scene(setup, ada_runner=None, personal_runner=SUBSCRIPTION_FIRST)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    await _lend(setup, ids["bob"], BOB_TOKEN)
    gateway = setup.adapters.gateway
    keys_before = dict(gateway.keys)

    run = await _prepared(setup)

    assert (run.executed_at, run.credential) == ("platform", "subscription")
    assert run.work_owner_user_id == ids["ada"]
    assert gateway.keys == keys_before, "prepared without a key of the organisation's gateway"
    assert ADA_TOKEN not in json.dumps(run.stage_input), "the token is in no payload"

    started = await _start(setup, run)

    assert started["kind"] == "fake" and "claim" not in started["capabilities"], started
    [spec] = setup.adapters.executor.started
    assert spec.lent_subscription == ("CLAUDE_CODE_OAUTH_TOKEN", ADA_TOKEN), "Ada's, never the initiator's"
    assert spec.placed_on_a_runner is False and spec.subscription_provider == "anthropic"
    assert spec.env["TRANIBOR_RUN_PLACE"] == "platform"
    assert spec.env["TRANIBOR_RUN_CREDENTIAL"] == "subscription"
    assert spec.env["TRANIBOR_RUN_PROVIDER"] == "anthropic"
    assert spec.gateway_key is None and gateway.keys == keys_before, "a key would outrank the subscription"
    assert spec.run_token, "the platform's executor claims nothing: the run's token is minted at its start"
    # Nowhere but the specification handed to the executor: not its dump, its variables or the run's row.
    assert ADA_TOKEN not in spec.model_dump_json() and ADA_TOKEN not in json.dumps(spec.env)
    stored = await _run(run.id)
    assert stored.status == "running" and stored.executor_kind == "fake"
    row = {column.name: getattr(stored, column.name) for column in stored.__table__.columns}
    assert ADA_TOKEN not in json.dumps(row, default=str) and BOB_TOKEN not in json.dumps(row, default=str)


async def test_a_lent_run_s_permissions_and_egress_name_its_provider_s_host(
    setup: Fixture, lending: None
) -> None:
    """ADR 0264 §9 holds on the platform too: the vendor's CLI reaches its provider itself, from the
    platform's pod, so the run's `Permissions` (the runner's CONNECT listener) and what the API derives
    for the run's egress both name the provider's host. Without it the tunnel is refused and the run fails
    after it started; the same policy with nothing lent stays on the gateway and gets no such host."""
    from tranibor_api.services.network import run_provider_hosts

    ids = await _scene(setup, ada_runner=None, personal_runner=SUBSCRIPTION_FIRST)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway")
    assert PROVIDER_HOST not in run.stage_input["permissions"]["allow_domains"]
    assert run_provider_hosts(await _run(run.id)) == ()

    await _reset(setup)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "subscription")
    permissions = run.stage_input["permissions"]
    assert PROVIDER_HOST in permissions["allow_domains"], permissions
    assert PROVIDER_HOST not in permissions["deny_domains"]
    assert run_provider_hosts(await _run(run.id)) == (PROVIDER_HOST,)


async def test_what_the_initiator_lent_is_never_read_for_another_person_s_run(
    setup: Fixture, lending: None
) -> None:
    """Bob started the work in Ada's space and lent his subscription; Ada lent none. The run is hers."""
    ids = await _scene(setup, ada_runner=None, personal_runner=SUBSCRIPTION_FIRST)
    await _lend(setup, ids["bob"], BOB_TOKEN)

    run = await _prepared(setup)
    await _start(setup, run)

    assert (run.executed_at, run.credential, run.work_owner_user_id) == ("platform", "gateway", ids["ada"])
    [spec] = setup.adapters.executor.started
    assert spec.lent_subscription is None and spec.gateway_key
    assert "TRANIBOR_RUN_CREDENTIAL" not in spec.env and "TRANIBOR_RUN_PLACE" not in spec.env


async def test_nothing_lent_and_no_gateway_listed_is_refused_at_placement(
    setup: Fixture, lending: None
) -> None:
    await _scene(setup, ada_runner=None, personal_runner=SUBSCRIPTION_ONLY)
    with pytest.raises(ApplicationError) as refused:
        await _prepared(setup)
    assert "`gateway_not_listed`" in str(refused.value) and "`no_lent_subscription`" in str(refused.value)


async def _choose(setup: Fixture, user_id: str, **choice: Any) -> None:
    """What the person chose in their account (`PATCH /me/lent-subscriptions/{provider}`), as it is stored."""
    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import session_scope

    org_id = await _org_id(setup)
    async with session_scope() as session:
        held = (
            await session.execute(select(LentAccount).where(LentAccount.user_id == user_id))
        ).scalar_one_or_none()
        if held is None:
            held = LentAccount(org_id=org_id, user_id=user_id, provider="anthropic", project_ids=[])
            session.add(held)
        for name, value in choice.items():
            setattr(held, name, value)


async def _account(user_id: str) -> Any:
    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return (await session.execute(select(LentAccount).where(LentAccount.user_id == user_id))).scalar_one()


async def test_past_what_the_person_keeps_for_themselves_their_next_run_is_the_organisation_s(
    setup: Fixture, lending: None
) -> None:
    """ADR 0304 §3: what the vendor said of the plan during one run places the next. Ada keeps 20 %, so her
    runs stop at 80 % until the window is reset, whatever she chose for a run that stops."""
    from datetime import timedelta

    from tranibor_core import utcnow

    ids = await _scene(setup, ada_runner=None, personal_runner=None)
    await _lend(setup, ids["ada"], ADA_TOKEN)

    async def placed(used: float, *, hours: int = 5) -> str:
        await _reset(setup)
        window = {"used": used, "resets_at": (utcnow() + timedelta(hours=hours)).isoformat()}
        usage = {"windows": {"seven_day": window}, "at": utcnow().isoformat()}
        await _choose(setup, ids["ada"], reserve_percent=20, on_stop="ask", plan_usage=usage)
        return str((await _prepared(setup)).credential)

    assert await placed(0.79) == "subscription"
    assert await placed(0.8) == "gateway"
    assert await placed(0.8, hours=-1) == "subscription", "the window was reset since"


@pytest.mark.parametrize("policy", [PREFERRED, GATEWAY_ONLY, None])
async def test_the_person_s_choice_serves_whatever_the_project_s_policy_lists(
    setup: Fixture, lending: None, policy: dict[str, Any] | None
) -> None:
    """No project's policy has to name it (ADR 0303 §2): the schema's default is the gateway alone, and a
    personal space has no page to write another."""
    ids = await _scene(setup, ada_runner=None, personal_runner=policy)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "subscription")


async def test_in_a_team_s_project_the_administrator_and_the_person_each_have_their_say(
    setup: Fixture, lending: None
) -> None:
    """Ada accepted the item of a team's project whose policy masks secrets, as every policy does by default.
    Her subscription serves it when the organisation allows it in every project and she chose this one."""
    ids = await _scene(setup, personal=False, ada_runner=None, bob_runner=None, llm_security_analyzer=True)
    await holds(setup.work_item_id, ids["ada"])
    await _lend(setup, ids["ada"], ADA_TOKEN)
    await _lend(setup, ids["bob"], BOB_TOKEN)
    await _choose(setup, ids["bob"], serves="all")

    async def placed(switch: Any, **choice: Any) -> str:
        await _reset(setup)
        await switch_project_subscriptions(setup, switch)
        await _choose(setup, ids["ada"], **choice)
        run = await _prepared(setup)
        assert (run.executed_at, run.work_owner_user_id) == ("platform", ids["ada"])
        return str(run.credential)

    named = {"serves": "projects", "project_ids": [setup.project_id]}
    assert await placed(None, serves="all") == "gateway", "off: no project"
    assert await placed("unmasked_projects", serves="all") == "gateway", "this project masks"
    assert await placed("every_project", serves="personal") == "gateway", "she did not choose it"
    assert await placed("every_project", serves="projects", project_ids=["another"]) == "gateway"
    assert await placed("every_project", **named) == "subscription"
    await _start(setup, await _run(_run_id(setup)))
    assert setup.adapters.executor.started[-1].lent_subscription == ("CLAUDE_CODE_OAUTH_TOKEN", ADA_TOKEN)


@pytest.mark.parametrize(
    ("ceiling", "masks"),
    [
        ({"guardrails": {"secret_masking": "required"}}, True),
        ({"content": {"secrets": "mask"}}, True),
        ({"content": {"pii": {"mode": "mask", "types": ["email"]}}}, False),
        ({"content": {"pii": {"mode": "block", "types": ["iban"]}}}, False),
    ],
)
async def test_what_the_organisation_s_ceiling_has_the_gateway_guard_wins_over_both(
    setup: Fixture, lending: None, ceiling: dict[str, Any], masks: bool
) -> None:
    """Secrets masked, personal data masked or blocked: a lent run's calls cross no gateway that does it."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    ids = await _scene(setup, ada_runner=None)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    async with session_scope() as session:
        org = await session.get(Organization, await _org_id(setup))
        assert org is not None
        org.settings = {**(org.settings or {}), "policy_ceiling": {"ceiling": ceiling}}
    await _scene_policy(setup, None, llm_security_analyzer=masks)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway"), "even in her own space"


async def test_a_model_her_provider_does_not_serve_stays_on_the_gateway(
    setup: Fixture, lending: None
) -> None:
    """Choosing "all my runs" never fails a step that worked: the project's profile names a model only the
    gateway can route."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    ids = await _scene(setup, ada_runner=None)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    await _choose(setup, ids["ada"], serves="all")
    routed = {"litellm_model": "openrouter/anthropic/claude-sonnet"}
    known = setup.adapters.gateway.models
    known.append(known[0].model_copy(update={"model_name": routed["litellm_model"], **routed}))
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        profiles = dict.fromkeys(("cheap", "standard", "strong"), routed)
        project.config = {**(project.config or {}), "models": {"profiles": profiles}}
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway")


@pytest.mark.parametrize("wrote", ["claude-code", "codex"])
async def test_a_review_the_policy_wants_from_another_backend_is_not_her_subscription_s(
    setup: Fixture, lending: None, wrote: str
) -> None:
    """`review.cross_backend` is the project's: Ada's choice does not have Claude review what Claude wrote.
    It may review what another wrote."""
    ids = await _scene(setup, ada_runner=None)
    await set_cross_backend(setup.project_id, True)
    await implemented_by(setup, wrote)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    prepared = await stage_activities.prepare_stage(stage_plan(setup, "review", backend="claude-code"))
    run = await _run(prepared["run_id"])
    assert run.credential == ("gateway" if wrote == "claude-code" else "subscription")


@pytest.mark.parametrize("on_stop", ["organisation", "ask"])
@pytest.mark.parametrize("stop", ["subscription_limit", "subscription_login_required"])
async def test_a_subscription_that_stops_a_run_hands_over_only_where_its_person_chose_it(
    setup: Fixture, lending: None, temporal_env: Any, worker_factory: Any, on_stop: str, stop: str
) -> None:
    """ADR 0303 §4. Ada's subscription stops the refinement. She chose the organisation's gateway: the stage
    runs again there at once, its attempt given back, and the account says what stopped it. She chose to be
    asked: one run, and the work item waits for her. The history is archived and replays."""
    from temporalio.worker import Replayer
    from tranibor_contracts import StageInput, StageResult, StageStatus
    from tranibor_orchestrator.extension_parts import all_workflows

    ids = await _scene(setup, ada_runner=None, bob_runner=None)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    await _choose(setup, ids["ada"], on_stop=on_stop)
    await use_workflow(setup)
    credentials: list[str] = []

    async def run(stage_input: StageInput) -> StageResult:
        credentials.append(str((await _run(stage_input.run_id)).credential))
        if credentials[-1] == "subscription":
            return StageResult(status=StageStatus.FAILED, reason=stop, summary="the vendor's CLI stopped")
        return refine_result("spec")

    setup.adapters.executor.handler = run
    hands_over = on_stop == "organisation"
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await wait_state(handle, "awaiting_spec_approval" if hands_over else "needs_human")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    assert credentials == (["subscription", "gateway"] if hands_over else ["subscription"])
    account = await _account(ids["ada"])
    assert account.stopped_reason == stop and account.stopped_at is not None
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    asked = "subscription-hands-over" in json.dumps(_patches(history))
    assert asked is hands_over, "a history without the answer never asks the marker"
    if hands_over and stop == "subscription_limit" and recording_history():
        target = HISTORIES / "wi-subscription-hands-over-S89-93.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


@pytest.mark.parametrize("lends", [False, True])
async def test_the_run_a_subscription_stopped_takes_no_attempt_of_the_stage(
    setup: Fixture, lending: None, temporal_env: Any, worker_factory: Any, lends: bool
) -> None:
    """The stage is tried on the gateway as many times as a stage that never was on Ada's subscription."""
    from tranibor_contracts import StageInput, StageResult, StageStatus

    ids = await _scene(setup, ada_runner=None, bob_runner=None)
    if lends:
        await _lend(setup, ids["ada"], ADA_TOKEN)
        await _choose(setup, ids["ada"], on_stop="organisation")
    await use_workflow(setup)
    credentials: list[str] = []

    async def run(stage_input: StageInput) -> StageResult:
        credentials.append(str((await _run(stage_input.run_id)).credential))
        if credentials[-1] == "subscription":
            return StageResult(status=StageStatus.FAILED, reason="subscription_limit", summary="at its limit")
        said = f"broken in its own way, number {len(credentials)}"
        return StageResult(status=StageStatus.FAILED, reason=f"broken_{len(credentials)}", summary=said)

    setup.adapters.executor.handler = run
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await wait_state(handle, "needs_human")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
    assert credentials == [*(["subscription"] if lends else []), "gateway", "gateway"]


ROUTED = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: routed, version: 1 }
initial: inbox
actors:
  sorter: { type: agent, role: refine, model: "profile:standard" }
  dev: { type: agent, role: implement, model: "profile:standard" }
  platform: { type: system }
  lead: { type: human, group: maintainers, sla_hours: 8 }
states:
  inbox: { display: To do }
  sorted: { display: Sorted }
  finished: { display: Finished, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
  abandoned: { display: Abandoned, terminal: true }
transitions:
  - { id: t-sort, from: inbox, to: sorted, by: sorter, outputs: [route] }
  - { id: t-deliver, from: sorted, to: finished, by: dev, when: { route: deliver } }
  - { id: t-person, from: sorted, to: needs_human, by: platform }
  - { id: t-abandon, from: needs_human, to: abandoned, by: lead }
defaults:
  from_any_agent_state: { on_question: needs_human }
  needs_human: { on_answer: resume, on_abandon: abandoned }
"""


async def test_the_stage_that_runs_again_is_the_one_that_was_stopped(
    setup: Fixture, lending: None, temporal_env: Any, worker_factory: Any
) -> None:
    """The step was chosen by what the sorter answered (`when`), and the stopped run answered nothing."""
    import asyncio

    from tranibor_contracts import StageInput, StageResult, StageStatus

    ids = await _scene(setup, ada_runner=None, bob_runner=None)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    await _choose(setup, ids["ada"], on_stop="organisation")
    await use_workflow(setup, ROUTED)
    ran: list[tuple[str, str]] = []

    async def run(stage_input: StageInput) -> StageResult:
        credential = str((await _run(stage_input.run_id)).credential)
        ran.append((stage_input.transition.id, credential))
        if stage_input.transition.id == "t-sort":
            return stage_result("sorted", outputs={"route": "deliver"})
        if credential == "subscription":
            return StageResult(status=StageStatus.FAILED, reason="subscription_limit", summary="at its limit")
        return stage_result("delivered")

    setup.adapters.executor.handler = run
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await start(temporal_env, setup)
            outcome = await asyncio.wait_for(handle.result(), timeout=60)
    assert ran == [("t-sort", "subscription"), ("t-deliver", "subscription"), ("t-deliver", "gateway")]
    assert outcome["state"] == "finished"


def _patches(history: Any) -> list[str]:
    """The patch ids a history's markers hold."""
    return [
        json.loads(base64.b64decode(payload["data"]))["id"]
        for event in json.loads(history.to_json())["events"]
        if event["eventType"] == "EVENT_TYPE_MARKER_RECORDED"
        for payload in event["markerRecordedEventAttributes"]["details"]
        .get("patch-data", {})
        .get("payloads", [])
    ]


async def test_a_token_lent_again_during_the_run_is_not_the_one_that_was_stopped(
    setup: Fixture, lending: None
) -> None:
    """Ada replaced her token while the run was on the old one: its stop is not written against the new one,
    and the stage may run again on it."""
    from datetime import timedelta

    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import lent_subscriptions
    from tranibor_core import utcnow

    ids = await _scene(setup, ada_runner=None)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    await _choose(setup, ids["ada"], on_stop="organisation")
    run_id = (await _prepared(setup)).id
    for started, recorded in ((-timedelta(hours=1), None), (timedelta(hours=1), "subscription_limit")):
        async with session_scope() as session:
            run = await session.get(Run, run_id)
            assert run is not None
            run.started_at = utcnow() + started
            run.result = {"reason": "subscription_limit", "status": "failed", "summary": "at its limit"}
            assert await lent_subscriptions.note_stop(session, await _org_id(setup), run) is True
        assert (await _account(ids["ada"])).stopped_reason == recorded


async def test_the_owner_s_runner_comes_first_and_the_lent_subscription_when_it_is_away(
    setup: Fixture, lending: None
) -> None:
    ids = await _scene(setup, ada_runner="offline", personal_runner=PREFERRED_THEN_LENT)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "subscription")


async def test_a_deployment_that_does_not_serve_it_places_every_run_as_before(setup: Fixture) -> None:
    """The store holds a token (lent while the switch was on): off, placement reads nothing of it."""
    from tranibor_api.secret_store import reset_fake_store

    reset_fake_store()
    ids = await _scene(setup, ada_runner=None, personal_runner=SUBSCRIPTION_FIRST)
    await _lend(setup, ids["ada"], ADA_TOKEN)

    run = await _prepared(setup)
    await _start(setup, run)

    assert (run.executed_at, run.credential) == ("platform", "gateway")
    [spec] = setup.adapters.executor.started
    assert spec.lent_subscription is None and spec.gateway_key
    reset_fake_store()


async def test_a_deployment_that_does_not_serve_it_says_nothing_of_a_lent_subscription(
    setup: Fixture,
) -> None:
    """A refusal reads as it did before this record: no remedy is named that the deployment does not offer."""
    await _scene(setup, ada_runner=None, personal_runner=SUBSCRIPTION_ONLY)
    with pytest.raises(ApplicationError) as refused:
        await _prepared(setup)
    assert "`gateway_not_listed`" in str(refused.value)
    assert "no_lent_subscription" not in str(refused.value) and "not on a lent" not in str(refused.value)


@pytest.mark.parametrize(
    ("gone", "code"),
    [("withdrawn", "lent_subscription_withdrawn"), ("switched_off", "lent_subscriptions_off")],
)
async def test_a_subscription_gone_since_the_placement_refuses_the_start_never_the_gateway(
    setup: Fixture, lending: None, monkeypatch: pytest.MonkeyPatch, gone: str, code: str
) -> None:
    ids = await _scene(setup, ada_runner=None, personal_runner=SUBSCRIPTION_FIRST)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    run = await _prepared(setup)
    assert run.credential == "subscription"
    gateway = setup.adapters.gateway
    keys_before = dict(gateway.keys)
    if gone == "withdrawn":
        await _withdraw(setup, ids["ada"])
    else:
        _serve(monkeypatch, False)

    with pytest.raises(ApplicationError) as refused:
        await _start(setup, run)

    assert refused.value.type == code and refused.value.non_retryable
    assert setup.adapters.executor.started == [], "nothing starts without its person's subscription"
    assert gateway.keys == keys_before, (
        "never moved to the organisation's gateway, which would change who pays"
    )
    closed = await _run(run.id)
    assert closed.status == "failed" and closed.result["reason"] == code


async def test_a_lent_run_is_never_offered_to_a_person_s_runner(setup: Fixture, lending: None) -> None:
    """Where the only executor offers its runs to a runner, a run placed on the platform has no place."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    ids = await _scene(setup, ada_runner=None, personal_runner=SUBSCRIPTION_FIRST)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    run = await _prepared(setup)
    offers = FakeRunOffers()
    setup.adapters.executor = OutpostRunExecutor(offers)

    with pytest.raises(ApplicationError) as refused:
        await _start(setup, run)

    assert refused.value.type == "placed_on_the_platform" and offers.asked == []


async def test_beside_the_outpost_s_executor_a_lent_run_goes_to_the_platform_s(
    setup: Fixture,
    hosted: None,
    lending: None,
) -> None:
    """A hosted deployment that serves personal runners too (S89-89): the run is the platform's to start."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.executor.placed import PlacedRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    ids = await _scene(setup, ada_runner="offline", personal_runner=PREFERRED_THEN_LENT)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    platform, offers = setup.adapters.executor, FakeRunOffers()
    setup.adapters.executor = PlacedRunExecutor(platform, OutpostRunExecutor(offers))

    run = await _prepared(setup)
    started = await _start(setup, run)

    assert started["kind"] == "fake" and offers.asked == []
    [spec] = platform.started
    assert spec.lent_subscription == ("CLAUDE_CODE_OAUTH_TOKEN", ADA_TOKEN)
    # Its pod is the platform's: it calls back at the cluster's own address, never at a runner's run door.
    assert spec.api_url == f"{CLUSTER}/api/v1/internal"
