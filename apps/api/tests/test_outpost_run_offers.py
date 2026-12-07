"""The outpost executor over the platform's port (S89-17, ADR 0262 §6, §8): `DatabaseRunOffers` places a run's
offer on its work owner's runner and on no one else's, reads it back as the door moves it, and withdraws it.

The executor is the adapters' (`OutpostRunExecutor`); the door, the daemons and the run are the runs lane's
kit (S89-16). Here the executor starts the run, one of the owner's machines claims it, and the token is minted
at that claim only."""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_contracts.enums import RunCredential, SubscriptionProvider

from .conftest import login
from .kits import outpost_daemon as daemon_kit
from .kits import outpost_runs as runs_kit
from .kits import outposts as kit
from .kits.outpost_runs import ADA, API_URL, BOB


@pytest.fixture(autouse=True)
def door(monkeypatch: pytest.MonkeyPatch) -> kit.Door:
    """Outposts and personal runners on, the door given its origin and its key."""
    daemon_kit.key_wrapper(monkeypatch)
    door = kit.switch_on(monkeypatch)
    kit.configure(monkeypatch, personal_runners="on")
    return door


@pytest.fixture
async def ada(client: AsyncClient, org: str) -> str:
    await login(client, ADA)
    return ADA


def _spec(run: runs_kit.PersonalRun, owner_id: str | None = None, api_url: str = API_URL) -> Any:
    import tranibor_contracts
    from tranibor_contracts import StageInput
    from tranibor_core.domain import StageJobSpec

    example = tranibor_contracts.schemas_dir() / "examples" / "stage-input.example.json"
    step = StageInput.model_validate({**json.loads(example.read_text(encoding="utf-8")), "run_id": run.id})
    return StageJobSpec(
        run_id=run.id,
        project_slug=run.project_slug,
        namespace="tranibor",
        runner_image="registry.example/tranibor-runner:1.0",
        api_url=api_url,
        run_token="",
        stage_input=step,
        environment="test",
        agent_isolation="container",
        work_owner_user_id=owner_id or run.owner_id,
        queue_timeout_minutes=30,
    )


def _executor() -> Any:
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers

    return OutpostRunExecutor(DatabaseRunOffers())


async def test_the_executor_offers_and_one_of_the_owner_s_machines_claims(
    client: AsyncClient, ada: str
) -> None:
    """Started by the executor, the run waits for Ada's runner, under her name; her machine claims it at its
    next poll and gets the token then, sealed; the executor then reads it running, then ended."""
    from tranibor_contracts import ExecutorKind

    daemon = await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    runner = await runs_kit.runner_of(run.owner_id)
    executor = _executor()

    ref = await executor.start(_spec(run))
    assert (ref.kind, ref.name) == (ExecutorKind.OUTPOST, f"{runner.id}/{run.id}")
    assert (await executor.start(_spec(run))) == ref, "a replayed start meets the first offer"
    waiting = await executor.status(ref)
    assert (waiting.state, waiting.message) == ("pending", "waiting for ada's runner")
    row = await runs_kit.offer_row(run.id, run.owner_id)
    assert (row.state, row.credential, row.provider, row.isolation) == (
        "offered",
        "subscription",
        "anthropic",
        "container",
    )
    assert row.env == {"TRANIBOR_ENV": "test"} and row.max_minutes > 0

    (element,) = (await runs_kit.handed(daemon, client))["runs"]
    assert runs_kit.opened(daemon, element)["run_token"], "minted at the claim, sealed to the machine"
    assert (await executor.status(ref)).state == "running"
    await runs_kit.handed(daemon, client, runs_ended=[{"id": run.id, "exit_code": 0}])
    ended = await executor.status(ref)
    assert (ended.state, ended.exit_code) == ("succeeded", 0)


async def test_cancel_withdraws_and_the_claiming_machine_is_told(client: AsyncClient, ada: str) -> None:
    daemon = await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    executor = _executor()
    ref = await executor.start(_spec(run))
    await runs_kit.handed(daemon, client)
    await executor.cancel(ref)
    assert (await executor.status(ref)).state == "cancelled"
    answer = await runs_kit.handed(daemon, client, runs_running=[run.id])
    assert answer["cancel_runs"] == [run.id]


async def test_never_another_person_s_runner(client: AsyncClient, org: str) -> None:
    """Bob has a runner and Ada has none: Ada's run is refused, never offered to Bob's machine; and the
    service refuses an offer whose work owner is not the runner's owner (ADR 0262 §8)."""
    from tranibor_adapters.executor import outpost_runs as outpost_executor
    from tranibor_adapters.executor.outpost_runs import RunNotOffered
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import outpost_runs
    from tranibor_api.services.outpost_run_offers import NO_RUNNER
    from tranibor_contracts.enums import RunCredential, SubscriptionProvider

    await login(client, ADA)
    await login(client, BOB)
    await runs_kit.runner_daemon(client)
    adas = await runs_kit.a_run_of(ADA)
    bobs_runner = await runs_kit.runner_of((await runs_kit.a_run_of(BOB)).owner_id)

    with pytest.raises(RunNotOffered) as refused:
        await _executor().start(_spec(adas))
    assert refused.value.code == NO_RUNNER and "ada has no runner" in str(refused.value)
    assert NO_RUNNER == outpost_executor.NO_RUNNER, "the fake's word is the platform's (ADR 0005)"
    async with session_scope(orgs="*") as session:
        with pytest.raises(outpost_runs.NotOffered) as not_offered:
            await outpost_runs.offer_run(
                session,
                bobs_runner,
                offer_id=adas.id,
                work_owner_user_id=adas.owner_id,
                project_slug=adas.project_slug,
                work_item_key=adas.work_item_key,
                api_url=API_URL,
                credential=RunCredential.SUBSCRIPTION,
                provider=SubscriptionProvider.ANTHROPIC,
                isolation="container",
                max_minutes=30,
            )
    assert not_offered.value.reason == outpost_runs.NOT_WORK_OWNER


async def test_a_shared_projects_run_is_offered_to_the_runner_of_the_person_it_names_only(
    client: AsyncClient, org: str
) -> None:
    """S89-82 (ADR 0248 §4): a run of a project that is not a personal space is offered to the runner of the
    person it recorded as its work owner, the item's accepted responsible person, and to no other: not to
    a runner whose owner is not named, not for a run that names nobody, not for a personal space that is
    another person's."""
    from tranibor_api.services import outpost_runs

    await login(client, ADA)
    await runs_kit.runner_daemon(client)
    await login(client, BOB)
    await runs_kit.runner_daemon(client)
    ada = (await runs_kit.a_run_of(ADA)).owner_id
    bob = (await runs_kit.a_run_of(BOB)).owner_id
    bobs_runner = await runs_kit.runner_of(bob)
    adas_runner = await runs_kit.runner_of(ada)
    at_adas = {"executed_at": f"outpost:{adas_runner.id}", "credential": "subscription"}
    named = await runs_kit.a_team_run(ADA, work_owner=ADA, **at_adas)
    nobody = await runs_kit.a_team_run(ADA)
    # The platform's fallback records the work owner too: placed on the platform, not at a runner.
    on_the_platform = await runs_kit.a_team_run(
        ADA, work_owner=ADA, executed_at="platform", credential="gateway"
    )
    # Placed at another runner than the one offered.
    elsewhere = await runs_kit.a_team_run(
        ADA, work_owner=ADA, executed_at=f"outpost:{bobs_runner.id}", credential="subscription"
    )

    offer = await runs_kit.offer(named)
    assert offer.created, "Ada accepted the item and the run names her: offered at her runner"

    for run, runner in (
        (nobody, None),
        (named, bobs_runner),
        (on_the_platform, adas_runner),
        (elsewhere, adas_runner),
    ):
        with pytest.raises(outpost_runs.NotOffered) as refusal:
            if runner is None:
                await runs_kit.offer(nobody)
            else:
                from tranibor_api.db.session import session_scope

                async with session_scope(orgs="*") as session:
                    await outpost_runs.offer_run(
                        session,
                        runner,
                        offer_id=run.id,
                        work_owner_user_id=ada if runner is adas_runner else bob,
                        project_id=run.project_id,
                        project_slug=run.project_slug,
                        work_item_key=run.work_item_key,
                        api_url=API_URL,
                        credential=RunCredential.SUBSCRIPTION,
                        provider=SubscriptionProvider.ANTHROPIC,
                        isolation="container",
                        max_minutes=30,
                    )
        assert refusal.value.reason == outpost_runs.NOT_WORK_OWNER, (run.id, refusal.value)
    assert ada != bob


@pytest.mark.parametrize(
    ("api_url", "doors", "environment", "refused"),
    [
        # The cluster's own address, the chart's default callback: no run door, and in the clear.
        ("http://tranibor-api:8000/api/v1/internal", [], "prod", True),
        ("https://tranibor-api.tranibor.svc/api/v1/internal", [], "prod", True),
        # A run door over TLS, named or under a wildcard.
        ("https://runs.example.com/api/v1/internal", ["runs.example.com"], "prod", False),
        ("https://eu.runs.example.com/api/v1/internal", ["*.runs.example.com"], "prod", False),
        ("https://RUNS.example.com./api/v1/internal", ["runs.example.com"], "staging", False),
        # A run door in the clear: only on a personal installation's `runs` network, one machine's.
        ("http://runs.example.com/api/v1/internal", ["runs.example.com"], "prod", True),
        ("http://edge:8080/api/v1/internal", ["127.0.0.1", "localhost", "edge"], "personal", False),
        ("http://edge:8080/api/v1/internal", ["127.0.0.1", "localhost"], "personal", True),
        # The runner's own machine: no network carries the token.
        ("http://127.0.0.1:8700/api/v1/internal", [], "prod", False),
        ("http://localhost:8000/api/v1/internal", [], "test", False),
        ("http://[::1]:8000/api/v1/internal", [], "test", False),
        # Not an address a runner calls at all.
        ("ftp://runs.example.com/", ["runs.example.com"], "prod", True),
    ],
)
def test_a_runner_is_sent_to_a_run_door_only(
    api_url: str, doors: list[str], environment: str, refused: bool
) -> None:
    """ADR 0262 §12: a person's runner calls the run's API at a run door (`TRANIBOR_RUN_DOOR_HOSTS`), never at
    the cluster's own address, which a laptop's network may resolve to anyone; over TLS, but on a personal
    installation's `runs` network or the runner's own loopback, where no network carries the run token."""
    from tranibor_api.services.outpost_runs import run_door_refusal

    said = run_door_refusal(api_url, doors=doors, environment=environment)
    assert (said is not None) == refused, said


async def test_an_offer_to_the_cluster_s_own_address_is_never_placed(
    client: AsyncClient, ada: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The callback a hosted deployment gives its pods (`http://tranibor-api:8000`) is not offered to a
    laptop: the run token minted at the claim would go there in the clear. The run is refused, nothing is
    written; a run door named by the deployment is offered."""
    from tranibor_adapters.executor.outpost_runs import RunNotOffered
    from tranibor_api.db.models import OutpostRun
    from tranibor_api.services.outpost_runs import NO_RUN_DOOR

    await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    with pytest.raises(RunNotOffered) as refused:
        await _executor().start(_spec(run, api_url="http://tranibor-api:8000/api/v1/internal"))
    assert refused.value.code == NO_RUN_DOOR and "TRANIBOR_RUN_DOOR_HOSTS" in str(refused.value)
    runner = await runs_kit.runner_of(run.owner_id)
    assert await kit.rows_of(runner.slug, OutpostRun) == [], "nothing is written for a laptop to claim"

    kit.configure(monkeypatch, run_door_hosts='["runs.example.com"]')
    await _executor().start(_spec(run, api_url="https://runs.example.com/api/v1/internal"))
    assert (
        await runs_kit.offer_row(run.id, run.owner_id)
    ).api_url == "https://runs.example.com/api/v1/internal"


def test_the_platform_builds_the_executor_over_its_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """The platform registers its own factory for the `outpost` runtime: over the door's runs lane, whatever
    a configuration says."""
    from tranibor_adapters import build
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_api.adapter_wiring import attach_outposts
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    attach_outposts()
    built = build("runtime", "outpost", {"offers": "a stored connector's field"})
    assert isinstance(built, OutpostRunExecutor) and isinstance(built.offers, DatabaseRunOffers)


async def test_a_run_placed_for_a_holder_who_since_handed_the_item_over_is_not_offered(
    client: AsyncClient, org: str
) -> None:
    """The window of a hand-over (ADR 0248 §8): the run was placed for Ada while she held the item, and the
    item changed hands before the offer. Her runner is not offered it, though the run still names her."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import outpost_runs

    await login(client, ADA)
    await runs_kit.runner_daemon(client)
    await login(client, BOB)
    ada = (await runs_kit.a_run_of(ADA)).owner_id
    bob = (await runs_kit.a_run_of(BOB)).owner_id
    adas_runner = await runs_kit.runner_of(ada)
    at_adas = {"executed_at": f"outpost:{adas_runner.id}", "credential": "subscription"}
    run = await runs_kit.a_team_run(ADA, work_owner=ADA, **at_adas)
    async with session_scope(orgs="*") as session:
        item = (
            await session.execute(select(WorkItem).where(WorkItem.tracker_key == run.work_item_key))
        ).scalar_one()
        item.responsible_user_id = bob

    with pytest.raises(outpost_runs.NotOffered) as refusal:
        await runs_kit.offer(run)
    assert refusal.value.reason == outpost_runs.NOT_WORK_OWNER and "changed hands" in str(refusal.value)
