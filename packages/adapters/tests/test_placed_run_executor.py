"""S89-89 (ADR 0262 §6, amended 2026-12-13): on a hosted deployment that serves personal runners, the outpost
executor stands beside the platform's, and a run starts where it was placed: on its work owner's runner, or
on the platform, never the other."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
import tranibor_contracts
from tranibor_adapters import registry
from tranibor_adapters.base import CLAIM
from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
from tranibor_adapters.executor.placed import PlacedRunExecutor
from tranibor_adapters.executor.routing import RoutingExecutor
from tranibor_adapters.fakes.executor import FakeExecutor
from tranibor_adapters.fakes.outpost_runs import FakeRunOffers
from tranibor_adapters.registry import with_personal_runner_executor
from tranibor_contracts import ExecutorKind, StageInput
from tranibor_core.agent_isolation import SEPARATE_AGENT
from tranibor_core.domain import ExecStatus, StageJobSpec

ADA = "user-ada"
POOL = "registry.example/tranibor-runner:1.0"
RUN_DOOR = "https://runs.example.com/api/v1/internal"


class _Sandbox(FakeExecutor):
    kind = ExecutorKind.AGENT_SANDBOX


class _Jobs(FakeExecutor):
    kind = ExecutorKind.K8S_JOB


def _step(run_id: str) -> StageInput:
    example = tranibor_contracts.schemas_dir() / "examples" / "stage-input.example.json"
    return StageInput.model_validate({**json.loads(example.read_text(encoding="utf-8")), "run_id": run_id})


def _on_the_platform(run_id: str, **changes: Any) -> StageJobSpec:
    fields: dict[str, Any] = {
        "run_id": run_id,
        "project_slug": "demo",
        "namespace": "tranibor",
        "runner_image": POOL,
        "api_url": "http://tranibor-api:8000/api/v1/internal",
        "run_token": "token",
        "stage_input": _step(run_id),
        "environment": "prod",
    }
    return StageJobSpec(**(fields | changes))


def _on_ada_s_runner(run_id: str, **changes: Any) -> StageJobSpec:
    """A run as `start_run` builds it from a placement on Ada's runner (`start_facts`)."""
    placed: dict[str, Any] = {
        "api_url": RUN_DOOR,
        "run_token": "",
        "agent_isolation": "container",
        "work_owner_user_id": ADA,
        "placed_on_a_runner": True,
        "subscription_provider": "anthropic",
        "queue_timeout_minutes": 30,
    }
    return _on_the_platform(run_id, **(placed | changes))


def _placed() -> tuple[PlacedRunExecutor, _Sandbox, FakeRunOffers]:
    sandbox = _Sandbox(capabilities=frozenset({"queue", "suspend", "resume", "renew"}))
    offers = FakeRunOffers(names={ADA: "Ada Lovelace"})
    return PlacedRunExecutor(sandbox, OutpostRunExecutor(offers)), sandbox, offers


async def test_a_run_placed_on_a_runner_is_offered_there_and_every_other_starts_on_the_platform() -> None:
    placed, sandbox, offers = _placed()

    runner_ref = await placed.start(_on_ada_s_runner("r-runner"))
    platform_ref = await placed.start(_on_the_platform("r-platform"))

    assert [offer.run_id for offer in offers.asked] == ["r-runner"]
    assert [spec.run_id for spec in sandbox.started] == ["r-platform"]
    assert str(runner_ref.kind) == "outpost" and str(platform_ref.kind) == "agent_sandbox"
    [offer] = offers.asked
    assert offer.work_owner_user_id == ADA and offer.api_url == RUN_DOOR


async def test_only_the_placement_sends_a_run_to_a_runner() -> None:
    """Nothing else of a spec does: a work owner, a provider, the agent's own container or an empty run token
    on a run that was not placed on a runner leaves it on the platform's executor."""
    placed, sandbox, offers = _placed()

    await placed.start(
        _on_ada_s_runner("r-looks-like-one", placed_on_a_runner=False, agent_isolation="process")
    )

    assert offers.asked == []
    assert [spec.run_id for spec in sandbox.started] == ["r-looks-like-one"]


def test_what_the_taker_can_do_is_asked_before_the_start() -> None:
    """`start_run` reads it to mint no token and no key for a run a machine claims (ADR 0262 §4), and to
    refuse a run its placement does not send there (`refusal_at_start`)."""
    placed, _, _ = _placed()

    assert CLAIM in placed.capabilities_to_start(_on_ada_s_runner("r-runner"))
    assert CLAIM not in placed.capabilities_to_start(_on_the_platform("r-platform"))
    assert placed.capabilities_to_start(_on_the_platform("r-platform")) == {
        "queue",
        "suspend",
        "resume",
        "renew",
    }
    assert placed.capabilities == {"queue", "suspend", "resume", "renew"}, "the deployment's default"
    assert str(placed.kind) == "agent_sandbox"


async def test_what_follows_start_reaches_the_executor_that_started_the_run() -> None:
    placed, sandbox, offers = _placed()
    runner_ref = await placed.start(_on_ada_s_runner("r-runner"))
    platform_ref = await placed.start(_on_the_platform("r-platform"))
    sandbox.statuses["r-platform"] = ExecStatus(state="running")

    assert (await placed.status(platform_ref)).state == "running"
    waiting = await placed.status(runner_ref)
    assert waiting.state == "pending" and waiting.message == "waiting for Ada Lovelace's runner"
    assert placed.capabilities_for(runner_ref) == {"queue", CLAIM, SEPARATE_AGENT}
    assert placed.capabilities_for(platform_ref) == {"queue", "suspend", "resume", "renew"}
    [line] = [line async for line in placed.logs(runner_ref)]
    assert "runs on a person's own runner" in line
    assert [line async for line in placed.logs(platform_ref)] == sandbox.log_lines

    await placed.cancel(runner_ref)
    assert offers.withdrawn == ["r-runner"] and not sandbox.cancelled
    await placed.cancel(platform_ref)
    assert sandbox.cancelled


async def test_a_run_on_a_runner_is_neither_renewed_nor_suspended_nor_fetched() -> None:
    """The outpost executor has none of the three: a token is minted at the claim, a laptop keeps no sandbox
    for the platform, and its runner posts its result to the run's journal."""
    placed, sandbox, _ = _placed()
    runner_ref = await placed.start(_on_ada_s_runner("r-runner"))
    platform_ref = await placed.start(_on_the_platform("r-platform"))
    until = datetime(2026, 12, 13, tzinfo=UTC)

    await placed.renew(runner_ref, "token")
    assert await placed.suspend(runner_ref, until) is False
    assert await placed.resume(runner_ref, "token", until) is False
    assert await placed.fetch_result(runner_ref) is None
    assert not sandbox.suspended

    assert await placed.suspend(platform_ref, until) is True
    assert [run_id for run_id, _ in sandbox.suspended] == ["r-platform"]
    published = await placed.fetch_result(platform_ref)
    assert published is not None and published is sandbox.results["r-platform"]


async def test_the_platform_s_own_routing_still_chooses_among_its_executors() -> None:
    """The platform's executor may itself route (ADR 0072): a step with its own image goes to its second
    executor, a run placed on a runner to neither."""
    sandbox = _Sandbox(capabilities=frozenset({"queue", "suspend", "resume"}))
    jobs = _Jobs(capabilities=frozenset({"queue"}))
    offers = FakeRunOffers()
    placed = PlacedRunExecutor(RoutingExecutor(sandbox, jobs, POOL), OutpostRunExecutor(offers))
    custom = _on_the_platform("r-custom", runner_image="registry.example/agent-tools:3")

    assert placed.capabilities_to_start(custom) == {"queue"}
    custom_ref = await placed.start(custom)
    runner_ref = await placed.start(_on_ada_s_runner("r-runner"))

    assert [spec.run_id for spec in jobs.started] == ["r-custom"] and sandbox.started == []
    assert str(custom_ref.kind) == "k8s_job" and str(runner_ref.kind) == "outpost"
    assert placed.capabilities_for(custom_ref) == {"queue"}
    assert [offer.run_id for offer in offers.asked] == ["r-runner"]


def test_the_wiring_puts_the_outpost_executor_beside_the_platform_s_only_where_runners_are_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sandbox = _Sandbox()
    runner = OutpostRunExecutor(FakeRunOffers())
    built: list[tuple[str, str]] = []

    def build(kind: str, type_name: str, config: dict[str, Any] | None = None) -> Any:
        built.append((kind, type_name))
        return runner

    monkeypatch.setattr(registry, "build", build)

    for off in (None, "", "false", "0"):
        if off is None:
            monkeypatch.delenv("TRANIBOR_PERSONAL_RUNNERS", raising=False)
        else:
            monkeypatch.setenv("TRANIBOR_PERSONAL_RUNNERS", off)
        assert with_personal_runner_executor(sandbox) is sandbox, f"off ({off!r}): the executor is left"
    assert built == []

    monkeypatch.setenv("TRANIBOR_PERSONAL_RUNNERS", "true")
    wrapped = with_personal_runner_executor(sandbox)
    assert isinstance(wrapped, PlacedRunExecutor)
    assert wrapped.platform is sandbox and wrapped.runner is runner
    assert built == [("runtime", "outpost")]
    # A personal installation's executor, or a project's `runtime: outpost`: nothing stands beside it.
    assert with_personal_runner_executor(runner) is runner
    assert built == [("runtime", "outpost")]
