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
- a deployment that does not serve it places every run as before, whatever is in the store."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError

from .conftest import Fixture
from .test_placement import (
    GATEWAY_ONLY,
    PREFERRED,
    PROVIDER_HOST,
    _prepared,
    _reset,
    _run,
    _scene,
    _start,
)

pytestmark = pytest.mark.asyncio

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


@pytest.mark.parametrize("policy", [PREFERRED, GATEWAY_ONLY])
async def test_the_gateway_listed_first_or_alone_never_spends_what_was_lent(
    setup: Fixture, lending: None, policy: dict[str, Any]
) -> None:
    ids = await _scene(setup, ada_runner=None, personal_runner=policy)
    await _lend(setup, ids["ada"], ADA_TOKEN)
    run = await _prepared(setup)
    assert (run.executed_at, run.credential) == ("platform", "gateway")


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
