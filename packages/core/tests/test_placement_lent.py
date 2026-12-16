"""A run that stays on the platform takes its work owner's lent subscription before the organisation's
gateway, when that person lent one and chose it for the project (S89-92, ADR 0297 §1-§2; S89-93, ADR 0303).

`decide` is given what the work owner lent and chose (`lent`), never anybody else's: the orchestrator reads
it for the run's work owner alone (`apps/orchestrator/tests/test_lent_subscription_runs.py`)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from tranibor_contracts.enums import RunCredential
from tranibor_core.domain import LENT_SUBSCRIPTION_ENV, StageJobSpec
from tranibor_core.lent_choice import REST, LentAccounts, LentChoice
from tranibor_core.placement import (
    GATEWAY_NOT_LISTED,
    LENT_AT_REST,
    LENT_MODEL_NOT_SERVED,
    LENT_NOT_FOR_THIS_PROJECT,
    LENT_RESERVED,
    LENT_REVIEWS_ITS_OWN,
    NO_LENT_SUBSCRIPTION,
    NO_PERSONAL_RUNNER,
    NO_WORK_OWNER,
    NOT_FOR_A_RUNNER,
    PLACED_ON_THE_PLATFORM,
    PLATFORM,
    PROJECT_SUBSCRIPTIONS_OFF,
    PROVIDER_HOST_DENIED,
    SUBSCRIPTION_NEEDS_PERSONAL_RUNNER,
    Placement,
    PlacementRefused,
    RunFacts,
    RunnerPolicy,
    RunnerSeen,
    decide,
    refusal_at_start,
)
from tranibor_core.subscription_stop import (
    LENT_SIGNED_OUT,
    SUBSCRIPTION_LOGIN_REQUIRED,
    subscription_question,
)
from tranibor_core.subscription_usage import WindowUse

CLAUDE = RunFacts(backend="claude-code")
NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def _lent(*providers: str, **choice: Any) -> LentAccounts:
    return LentAccounts(dict.fromkeys(providers, LentChoice(**choice)), "p1", NOW)


ANTHROPIC = _lent("anthropic")
SUBSCRIPTION_FIRST = ("subscription", "gateway")
GATEWAY_FIRST = ("gateway", "subscription")
ONLINE = RunnerSeen(outpost_id="op1", status="active", online=True)


def _decide(
    *,
    placement: str = "never",
    credential: tuple[str, ...] = SUBSCRIPTION_FIRST,
    lent: LentAccounts | None = ANTHROPIC,
    facts: RunFacts = CLAUDE,
    work_owner: str | None = "ada",
    runner: RunnerSeen | None = None,
    **more: Any,
) -> Placement:
    return decide(
        policy=RunnerPolicy(placement=placement, credential=credential),
        work_owner=work_owner,
        owner_name="Ada",
        runner=runner,
        facts=facts,
        lent=lent,
        **more,
    )


@pytest.mark.parametrize("placement", ["never", "preferred"])
@pytest.mark.parametrize("credential", [SUBSCRIPTION_FIRST, ("subscription",)])
def test_a_run_that_stays_on_the_platform_takes_the_lent_subscription(
    placement: str, credential: tuple[str, ...]
) -> None:
    placed = _decide(placement=placement, credential=credential)
    assert (placed.executed_at, placed.credential) == (PLATFORM, RunCredential.SUBSCRIPTION)
    assert placed.lent and placed.outpost_id is None and placed.mode is None
    assert placed.work_owner_user_id == "ada" and placed.provider is not None
    assert placed.provider.value == "anthropic"
    assert "lent" in placed.why
    line = placed.journal()
    assert line["executed_at"] == PLATFORM and line["credential"] == "subscription"


@pytest.mark.parametrize("credential", [GATEWAY_FIRST, ("gateway",)])
def test_the_person_s_choice_places_the_run_whatever_the_policy_lists(credential: tuple[str, ...]) -> None:
    """The policy's default is the gateway alone, in every project: what a person lent would never serve if a
    project's policy had to list it (ADR 0303 §2, amending ADR 0297 §1)."""
    assert _decide(credential=credential).lent


def test_a_gateway_policy_says_nothing_of_a_subscription_its_person_never_lent() -> None:
    placed = _decide(credential=("gateway",), lent=_lent())
    assert placed.credential is RunCredential.GATEWAY
    assert placed.passed_over == () and "lent" not in placed.why


@pytest.mark.parametrize(
    ("choice", "served"),
    [
        ({}, False),
        ({"serves": "projects", "project_ids": frozenset({"p2"})}, False),
        ({"serves": "projects", "project_ids": frozenset({"p1", "p2"})}, True),
        ({"serves": "all"}, True),
        # Ids kept beside another choice choose nothing.
        ({"serves": "personal", "project_ids": frozenset({"p1"})}, False),
    ],
)
def test_a_project_is_served_only_where_its_person_chose_it(choice: dict[str, Any], served: bool) -> None:
    lent = _lent("anthropic", **choice)
    placed = _decide(shared=True, project_subscriptions="every_project", lent=lent, credential=("gateway",))
    assert placed.lent is served
    assert (LENT_NOT_FOR_THIS_PROJECT in placed.passed_over) is not served
    assert _decide(lent=lent).lent, "their own space is always served"


@pytest.mark.parametrize(
    ("stopped", "on_stop", "ago", "rests"),
    [
        ("subscription_limit", "organisation", REST - timedelta(minutes=1), True),
        ("subscription_limit", "organisation", REST, False),
        ("subscription_login_required", "organisation", timedelta(days=30), True),
        ("subscription_limit", "ask", timedelta(0), False),
        ("subscription_login_required", "ask", timedelta(0), False),
        (None, "organisation", timedelta(0), False),
    ],
)
def test_an_account_that_stopped_a_run_rests_only_where_its_person_chose_the_gateway(
    stopped: str | None, on_stop: str, ago: timedelta, rests: bool
) -> None:
    at = NOW - ago if stopped else None
    placed = _decide(lent=_lent("anthropic", on_stop=on_stop, stopped_reason=stopped, stopped_at=at))
    assert placed.lent is not rests and (LENT_AT_REST in placed.passed_over) is rests


@pytest.mark.parametrize(
    ("shared", "switch", "required", "served"),
    [
        (False, None, False, True),
        (False, None, True, False),
        (True, "unmasked_projects", False, False),
        (True, "every_project", False, True),
        (True, "every_project", True, False),
    ],
)
def test_masking_yields_to_the_person_at_home_and_to_the_administrator_in_a_project_never_to_the_ceiling(
    shared: bool, switch: Any, required: bool, served: bool
) -> None:
    """`sandbox.llm_security_analyzer` is on by default, and no lent subscription's run crosses the gateway
    that masks (ADR 0303 §3)."""
    facts = RunFacts(backend="claude-code", llm_guard=True, guarded_calls=True, guard_required=required)
    lent = _lent("anthropic", serves="all")
    placed = _decide(facts=facts, shared=shared, project_subscriptions=switch, lent=lent)
    assert placed.lent is served
    if not served:
        assert NOT_FOR_A_RUNNER in placed.passed_over
        assert ("policy ceiling requires it" in placed.why) is required
        assert ("project_subscriptions: every_project" in placed.why) is not required


@pytest.mark.parametrize(
    ("asks", "code"),
    [
        (
            {"lent_model_refusal": "`bedrock/x` is not `anthropic`'s"},
            LENT_MODEL_NOT_SERVED,
        ),
        ({"reviews_its_own": True}, LENT_REVIEWS_ITS_OWN),
    ],
)
def test_what_the_gateway_gives_and_a_subscription_cannot_keeps_the_run_on_the_gateway(
    asks: dict[str, Any], code: str
) -> None:
    """A person's choice never fails a step that ran on the gateway, nor gives up the policy's review."""
    placed = _decide(facts=RunFacts(backend="claude-code", **asks), lent=_lent("anthropic", serves="all"))
    assert placed.credential is RunCredential.GATEWAY and code in placed.passed_over


def test_a_deployment_that_serves_none_places_every_run_as_before() -> None:
    """`lent=None`: nothing is read or said of a lent subscription, whatever the policy lists."""
    placed = _decide(lent=None)
    assert placed.credential is RunCredential.GATEWAY
    assert placed.passed_over == () and "lent" not in placed.why
    with pytest.raises(PlacementRefused) as refused:
        _decide(lent=None, credential=("subscription",), placement="preferred")
    assert refused.value.code == GATEWAY_NOT_LISTED and "not on a lent" not in str(refused.value)


def test_nothing_lent_falls_back_to_the_gateway_and_says_why() -> None:
    placed = _decide(lent=_lent())
    assert placed.credential is RunCredential.GATEWAY
    assert placed.passed_over == (NO_LENT_SUBSCRIPTION,)
    assert "Ada lent no `anthropic` subscription" in placed.why


def test_nothing_lent_and_no_gateway_listed_is_refused_never_run_on_the_gateway() -> None:
    with pytest.raises(PlacementRefused) as refused:
        _decide(lent=_lent(), credential=("subscription",))
    assert refused.value.code == GATEWAY_NOT_LISTED
    assert f"`{NO_LENT_SUBSCRIPTION}`" in str(refused.value)


def test_a_run_nobody_owns_is_on_nobody_s_subscription() -> None:
    placed = _decide(work_owner=None)
    assert placed.credential is RunCredential.GATEWAY and NO_WORK_OWNER in placed.passed_over


def test_a_project_that_is_not_a_personal_space_needs_the_organisation_s_switch() -> None:
    lent = _lent("anthropic", serves="all")
    kept = _decide(shared=True, lent=lent)
    assert kept.credential is RunCredential.GATEWAY
    assert kept.passed_over == (PROJECT_SUBSCRIPTIONS_OFF,)
    placed = _decide(shared=True, project_subscriptions="unmasked_projects", lent=lent)
    assert placed.lent


@pytest.mark.parametrize(
    ("facts", "named"),
    [
        (RunFacts(backend="gemini-cli"), "refused until a record decides"),
        (RunFacts(backend="codex"), "no vendor's own CLI"),
        (RunFacts(backend="prompt"), "no vendor's own CLI"),
        (RunFacts(backend="a2a", remote=True), "A2A"),
        (RunFacts(backend="hosted", hosted=True), "hosted agent"),
    ],
)
def test_a_step_no_subscription_can_carry_stays_on_the_gateway(facts: RunFacts, named: str) -> None:
    placed = _decide(facts=facts, lent=_lent("anthropic", "openai", "google"))
    assert placed.credential is RunCredential.GATEWAY
    assert NOT_FOR_A_RUNNER in placed.passed_over and named in placed.why


@pytest.mark.parametrize("runtime", ["gvisor", "kata"])
def test_a_runtime_class_does_not_keep_a_lent_run_off_the_platform_s_own_pods(runtime: str) -> None:
    """What a person's machine has not, a platform pod has (ADR 0262 §10 is about the machine)."""
    assert _decide(facts=RunFacts(backend="claude-code", runtime=runtime)).lent


def test_a_denied_provider_host_keeps_the_run_off_the_lent_subscription() -> None:
    placed = _decide(facts=RunFacts(backend="claude-code", denied_hosts=("*.anthropic.com",)))
    assert placed.credential is RunCredential.GATEWAY and PROVIDER_HOST_DENIED in placed.passed_over


def test_a_job_step_uses_no_subscription_lent_or_not() -> None:
    placed = _decide(facts=RunFacts(backend="job", job=True), credential=("subscription",))
    assert (placed.executed_at, placed.credential) == (PLATFORM, RunCredential.GATEWAY)


def test_the_owner_s_runner_comes_first_when_the_policy_prefers_it() -> None:
    placed = _decide(placement="preferred", runner=ONLINE)
    assert placed.executed_at == "outpost:op1" and not placed.lent


def test_required_is_never_moved_to_a_lent_subscription() -> None:
    """`required` asks for the person's machine: what they lent to the platform does not stand for it."""
    with pytest.raises(PlacementRefused) as refused:
        _decide(placement="required")
    assert refused.value.code == NO_PERSONAL_RUNNER


def test_a_preferred_run_keeps_what_kept_it_off_the_runner_and_goes_lent() -> None:
    placed = _decide(placement="preferred")
    assert placed.lent and placed.passed_over == (NO_PERSONAL_RUNNER,)


# ───────────────────────── at the start ─────────────────────────


def test_a_lent_run_starts_on_the_platform_s_executor_and_is_offered_to_no_runner() -> None:
    assert refusal_at_start(executed_at=PLATFORM, credential="subscription", claims=False) is None
    refused = refusal_at_start(executed_at=PLATFORM, credential="subscription", claims=True)
    assert refused is not None and refused[0] == PLACED_ON_THE_PLATFORM


def test_a_run_placed_on_a_runner_is_still_never_started_on_the_platform() -> None:
    for executed_at in ("outpost:op1", None):
        refused = refusal_at_start(executed_at=executed_at, credential="subscription", claims=False)
        assert refused is not None and refused[0] == SUBSCRIPTION_NEEDS_PERSONAL_RUNNER


# ───────────────────────── the specification ─────────────────────────

# gitleaks:allow
TOKEN = "sk-ant-oat01-" + "L" * 40


def _spec(**more: Any) -> StageJobSpec:
    return StageJobSpec(
        run_id="r1",
        project_slug="p",
        namespace="ns",
        runner_image="runner:1",
        api_url="http://api/api/v1/internal",
        run_token="t",
        **more,
    )


def test_the_lent_token_is_in_no_dump_and_no_print_of_the_specification() -> None:
    spec = _spec(subscription_token=TOKEN, subscription_provider="anthropic")
    assert spec.lent_subscription == (LENT_SUBSCRIPTION_ENV["anthropic"], TOKEN)
    assert TOKEN not in spec.model_dump_json() and "subscription_token" not in spec.model_dump()
    assert TOKEN not in repr(spec) and TOKEN not in str(spec)
    # What `start_run` does to it keeps the token: a copy is the same specification.
    assert spec.model_copy(update={"run_token": "u"}).lent_subscription == spec.lent_subscription


@pytest.mark.parametrize(
    "more",
    [
        {},
        {"subscription_provider": "anthropic"},
        {"subscription_token": TOKEN},
        {"subscription_token": TOKEN, "subscription_provider": "google"},
    ],
)
def test_no_variable_is_named_without_both_a_token_and_a_provider_that_has_one(more: dict[str, str]) -> None:
    assert _spec(**more).lent_subscription is None


# ───────────────────────── what its person is asked ─────────────────────────


def test_a_refused_lent_subscription_asks_its_person_to_lend_it_again_not_to_sign_in_on_a_runner() -> None:
    from tranibor_contracts import StageResult, StageStatus

    def asked(summary: str) -> str:
        result = StageResult(status=StageStatus.FAILED, summary=summary, reason=SUBSCRIPTION_LOGIN_REQUIRED)
        return subscription_question(result)

    lent = asked(f"{LENT_SIGNED_OUT} (Please run /login): lend it again from your account")
    assert "lend it again" in lent and "My AI accounts" in lent and "runner" not in lent
    assert "nor moved to the organisation's gateway" in lent
    at_a_runner = asked("the vendor's CLI is signed out of your subscription (Please run /login)")
    assert "on your runner" in at_a_runner and "lend" not in at_a_runner


# ───────────────────────── what its person keeps for themselves (ADR 0304 §3) ─────────────────────────


def _used(share: float, **choice: Any) -> LentAccounts:
    window = WindowUse(share, NOW + timedelta(days=3))
    return _lent("anthropic", windows={"seven_day": window}, **choice)


def test_past_the_reserve_the_next_run_goes_to_the_organisation_s_gateway_and_says_no_figure() -> None:
    placed = _decide(lent=_used(0.8, reserve_percent=20))
    assert (placed.credential, placed.lent) == (RunCredential.GATEWAY, False)
    assert LENT_RESERVED in placed.passed_over
    assert "for themselves until it is reset" in placed.why
    assert "80" not in placed.why and "20 %" not in placed.why, "the project's members read it"
    assert _decide(lent=_used(0.79, reserve_percent=20)).lent
    assert _decide(lent=_used(1.0)).lent, "its person keeps nothing for themselves"


def test_past_the_reserve_a_policy_without_the_gateway_is_refused_with_the_reason() -> None:
    with pytest.raises(PlacementRefused) as refused:
        _decide(credential=("subscription",), lent=_used(0.95, reserve_percent=10))
    assert LENT_RESERVED in str(refused.value)
