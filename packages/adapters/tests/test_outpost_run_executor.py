"""S89-17 (ADR 0262 §6): the outpost executor offers a run to its work owner's runner, maps the offer to a
run's status, withdraws it on cancel, points its logs at the run's journal, and mints nothing."""

from __future__ import annotations

import json
from typing import Any

import pytest
import structlog
import tranibor_contracts
from tranibor_adapters import build
from tranibor_adapters.base import CLAIM, EXECUTOR_CAPABILITIES
from tranibor_adapters.errors import AdapterError, AgentIsolationRefusedError
from tranibor_adapters.executor.isolation import declared_capabilities
from tranibor_adapters.executor.outpost_runs import (
    NO_RUNNER,
    NO_WORK_OWNER,
    NOT_FOR_A_RUNNER,
    RUNNER_LEASE_LOST,
    OutpostRunExecutor,
    RunNotOffered,
    status_of,
)
from tranibor_adapters.executor.routing import RoutingExecutor
from tranibor_adapters.fakes.executor import FakeExecutor
from tranibor_adapters.fakes.outpost_runs import FakeRunOffers
from tranibor_contracts import ExecutorKind, StageInput
from tranibor_core.agent_isolation import SEPARATE_AGENT
from tranibor_core.domain import QUEUE_TIMEOUT, AgentContainer, ExecRef, StageJobSpec

ADA = "user-ada"
RUN = "personal-ada-7-t-implement-1"
#: What a caller might hand over by mistake: the executor carries it nowhere.
STRAY_TOKEN = "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJydW4ifQ.c2lnbmF0dXJl"


def _step(run_id: str = RUN, **changes: Any) -> StageInput:
    example = tranibor_contracts.schemas_dir() / "examples" / "stage-input.example.json"
    step = {**json.loads(example.read_text(encoding="utf-8")), "run_id": run_id}
    return StageInput.model_validate(step | changes)


def _with_agent_image() -> StageInput:
    """A step whose agent is written in code, in an image the operator named (ADR 0063)."""
    agent = _step().agent.model_dump(mode="json", exclude_none=True)
    return _step(agent={**agent, "image": "registry.example/code-agent:1"})


def _a_job(image: str | None = None) -> StageInput:
    """A job's step (ADR 0056): an operator's command, which calls no model, in its own image or the
    runner's."""
    return _step(job={"image": image, "command": ["make", "report"]})


def _spec(**changes: Any) -> StageJobSpec:
    fields: dict[str, Any] = {
        "run_id": RUN,
        "project_slug": "personal-ada",
        "namespace": "tranibor",
        "runner_image": "registry.example/tranibor-runner:1.0",
        "api_url": "http://127.0.0.1:8000",
        "run_token": "",
        "stage_input": _step(),
        "environment": "personal",
        "agent_isolation": "container",
        "work_owner_user_id": ADA,
        "queue_timeout_minutes": 360,
        "env": {"HTTPS_PROXY": "http://tranibor-egress.proj-x.svc:3128", "TRANIBOR_ENV": "personal"},
    }
    return StageJobSpec(**(fields | changes))


async def _offered(**changes: Any) -> tuple[OutpostRunExecutor, FakeRunOffers, ExecRef]:
    offers = FakeRunOffers(names={ADA: "Ada Lovelace"})
    executor = OutpostRunExecutor(offers)
    ref = await executor.start(_spec(**changes))
    return executor, offers, ref


async def test_start_offers_the_run_and_carries_no_token() -> None:
    executor, offers, ref = await _offered(run_token=STRAY_TOKEN, gateway_key="sk-virtual-key-of-the-run")
    [offer] = offers.asked
    assert (offer.run_id, offer.work_owner_user_id, offer.isolation) == (RUN, ADA, "container")
    assert offer.max_minutes == _step().budget.max_minutes and offer.queue_minutes == 360
    assert offer.provider == "anthropic"
    # Where the run runs, and nothing of the platform's environment: its proxy is the cluster's.
    assert dict(offer.env) == {"TRANIBOR_ENV": "personal"}
    assert STRAY_TOKEN not in repr(offer) and "sk-virtual-key" not in repr(offer)
    assert (ref.kind, ref.name, ref.run_id) == (ExecutorKind.OUTPOST, f"personal-{ADA}/{RUN}", RUN)
    assert (await executor.status(ref)).message == "waiting for Ada Lovelace's runner"


async def test_a_second_start_meets_the_first_offer() -> None:
    executor, offers, ref = await _offered()
    offers.claim(RUN)
    again = await executor.start(_spec())
    assert again == ref and len(offers.offers) == 1
    assert (await executor.status(again)).state == "running"


@pytest.mark.parametrize(
    ("move", "state", "exit_code", "reason", "message"),
    [
        (None, "pending", None, None, "waiting for Ada Lovelace's runner"),
        (("claim",), "running", None, None, "on Ada Lovelace's runner"),
        (("end", 0), "succeeded", 0, None, ""),
        (("end", 3), "failed", 3, None, "Ada Lovelace's runner ended the run with exit code 3"),
        (("end", None), "failed", None, None, "Ada Lovelace's runner ended the run with no exit code"),
        (("lose",), "failed", None, RUNNER_LEASE_LOST, "Ada Lovelace's runner lost the run"),
        (("expire",), "failed", None, QUEUE_TIMEOUT, "never admitted"),
        (("withdraw",), "cancelled", None, None, "the offer was withdrawn"),
    ],
)
async def test_status_maps_the_offer(
    move: tuple[Any, ...] | None, state: str, exit_code: int | None, reason: str | None, message: str
) -> None:
    executor, offers, ref = await _offered()
    if move is not None:
        name, *arguments = move
        if name == "withdraw":
            await executor.cancel(ref)
        else:
            if name in {"end", "lose"}:
                offers.claim(RUN)
            getattr(offers, name)(RUN, *arguments)
    status = await executor.status(ref)
    assert (status.state, status.exit_code, status.reason) == (state, exit_code, reason)
    assert status.message.startswith(message)
    if state in {"running", "succeeded"} or reason == RUNNER_LEASE_LOST:
        assert status.started_at is not None
    assert status.finished == (state in {"succeeded", "failed", "cancelled"})


async def test_a_run_the_port_does_not_know_is_unknown() -> None:
    executor = OutpostRunExecutor(FakeRunOffers())
    assert status_of(None).state == "unknown"
    gone = ExecRef(kind=ExecutorKind.OUTPOST, name=f"personal-{ADA}/{RUN}", run_id=RUN)
    assert (await executor.status(gone)).state == "unknown"
    nowhere = ExecRef(kind=ExecutorKind.OUTPOST, name=RUN, run_id=RUN)
    assert (await executor.status(nowhere)).state == "unknown"


async def test_cancel_withdraws_the_offer_claimed_or_not() -> None:
    executor, offers, ref = await _offered()
    offers.claim(RUN)
    await executor.cancel(ref)
    assert offers.withdrawn == [RUN] and offers.offers[RUN].state == "cancelled"
    # A run that ended stays what it is.
    executor, offers, ref = await _offered()
    offers.claim(RUN)
    offers.end(RUN, 0)
    await executor.cancel(ref)
    assert offers.offers[RUN].state == "ended"


async def test_logs_point_to_the_runs_journal() -> None:
    executor, _, ref = await _offered()
    lines = [line async for line in executor.logs(ref)]
    assert len(lines) == 1 and f"GET /api/v1/runs/{RUN}/events" in lines[0]


#: A hosted agent's container (ADR 0080), as the orchestrator gives one: pinned by digest.
HOSTED = AgentContainer(image="registry.example/hosted-agent@sha256:" + "0" * 64)


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"work_owner_user_id": None}, NO_WORK_OWNER),
        ({"stage_input": None}, NOT_FOR_A_RUNNER),
        ({"remote_token": "a-remote-agent-s-token"}, NOT_FOR_A_RUNNER),
        # A hosted agent's container runs beside the platform's runner only (ADR 0080).
        ({"agent_container": HOSTED}, NOT_FOR_A_RUNNER),
        # A job calls no model, and a runner runs subscription runs only: its command would run beside the
        # person's sign-in (ADR 0262 §9). Nor can an offer carry the image it names.
        ({"stage_input": _a_job()}, NOT_FOR_A_RUNNER),
        ({"stage_input": _a_job("registry.example/a-job:1")}, NOT_FOR_A_RUNNER),
        # An image the offer cannot carry: the daemon would run the agent in its own runner image.
        ({"stage_input": _with_agent_image()}, NOT_FOR_A_RUNNER),
        ({"agent_image": "registry.example/code-agent:1"}, NOT_FOR_A_RUNNER),
        # A runtime the policy requires, which a person's machine has no class for (ADR 0262 §10).
        ({"sandbox_runtime": "gvisor"}, NOT_FOR_A_RUNNER),
        ({"sandbox_runtime": "kata"}, NOT_FOR_A_RUNNER),
        # Native mode (the agent beside the runner) waits for S89-51: docker only, whatever the deployment.
        ({"agent_isolation": "process", "environment": "dev"}, NOT_FOR_A_RUNNER),
    ],
)
async def test_start_refuses_what_a_runner_does_not_take(changes: dict[str, Any], code: str) -> None:
    offers = FakeRunOffers()
    with pytest.raises(RunNotOffered) as refused:
        await OutpostRunExecutor(offers).start(_spec(**changes))
    assert refused.value.code == code and offers.asked == []


async def test_a_deployment_s_runtime_class_is_not_the_policy_s() -> None:
    """The deployment's class (`TRANIBOR_RUNNER_RUNTIME_CLASS`) is what its pods run under; a person's
    machine is no pod, and only the policy's `sandbox.runtime` asks something of the place that runs it."""
    _, offers, _ = await _offered(runtime_class="gvisor", sandbox_runtime="default")
    assert len(offers.asked) == 1


async def test_a_person_without_a_runner_is_refused() -> None:
    """The fake says what the platform's port says (`DatabaseRunOffers`, ADR 0005)."""
    offers = FakeRunOffers(runners={})
    with pytest.raises(RunNotOffered) as refused:
        await OutpostRunExecutor(offers).start(_spec())
    assert refused.value.code == NO_RUNNER


async def test_the_deployment_s_opt_out_never_offers_a_native_run() -> None:
    """ADR 0222's variable accepts the platform's own executors, never a member's laptop: the opt-out of a
    runner's native mode is the organisation's policy, placed by S89-51 (ADR 0262 §10, its amended ADR 0222
    §2) and carried as `native_accepted`. A run whose agent would share the runner's container, without that,
    is offered nowhere, and no line says it was accepted."""
    offers = FakeRunOffers()
    with structlog.testing.capture_logs() as logs, pytest.raises((RunNotOffered, AgentIsolationRefusedError)):
        await OutpostRunExecutor(offers).start(
            _spec(agent_isolation="process", agent_isolation_accepted=True, environment="prod")
        )
    assert offers.asked == []
    assert not [log for log in logs if log["event"] == "agent_isolation.none_accepted"], (
        "the deployment's opt-out was read as a laptop's"
    )


async def test_a_run_placed_natively_under_the_policy_is_offered_as_a_process_and_logged() -> None:
    """The organisation's `native: accepted` is the opt-out, carried as `native_accepted` by the placement:
    the run is offered to a native runner (`process`), in production too, and the acceptance is logged with
    the outpost that took the offer."""
    offers = FakeRunOffers()
    with structlog.testing.capture_logs() as logs:
        await OutpostRunExecutor(offers).start(
            _spec(agent_isolation="process", native_accepted=True, environment="prod")
        )
    [offer] = offers.asked
    assert offer.isolation == "process"
    [line] = [log for log in logs if log["event"] == "agent_isolation.none_accepted"]
    assert line["run_id"] == RUN and line["setting"] == "sandbox.personal_runner.native=accepted"


async def test_native_accepted_does_not_turn_a_docker_run_native_and_logs_nothing() -> None:
    offers = FakeRunOffers()
    with structlog.testing.capture_logs() as logs:
        await OutpostRunExecutor(offers).start(_spec(agent_isolation="container", native_accepted=True))
    assert [offer.isolation for offer in offers.asked] == ["container"]
    assert not [log for log in logs if log["event"] == "agent_isolation.none_accepted"]


async def test_an_unisolated_agent_in_production_is_refused_before_anything_is_offered() -> None:
    offers = FakeRunOffers()
    with pytest.raises(AgentIsolationRefusedError):
        await OutpostRunExecutor(offers).start(_spec(agent_isolation="process"))
    assert offers.asked == []


def test_it_declares_queue_claim_and_separate_agent() -> None:
    assert frozenset({"queue", CLAIM, SEPARATE_AGENT}) == OutpostRunExecutor.capabilities
    assert OutpostRunExecutor.capabilities <= EXECUTOR_CAPABILITIES
    assert declared_capabilities("outpost", agent_isolation="container") == OutpostRunExecutor.capabilities


def test_the_adapters_alone_build_it_only_over_a_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """A runtime type of the registry, whose own factory builds nothing without the port the platform hands
    it (the platform registers its factory in place of this one, `adapter_wiring.attach_outposts`)."""
    from tranibor_adapters.builtins import _outpost_run_executor

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    assert isinstance(build("runtime", "outpost", {"offers": FakeRunOffers()}), OutpostRunExecutor)
    assert isinstance(_outpost_run_executor({"offers": FakeRunOffers()}), OutpostRunExecutor)
    with pytest.raises(AdapterError, match="runs lane only the platform holds"):
        _outpost_run_executor({})
    with pytest.raises(AdapterError):
        _outpost_run_executor({"offers": "a stored connector's field"})


class _Jobs(FakeExecutor):
    kind = ExecutorKind.K8S_JOB


async def test_behind_a_routing_executor_its_runs_are_routed_by_kind() -> None:
    offers = FakeRunOffers(names={ADA: "Ada"})
    outpost = OutpostRunExecutor(offers)
    jobs = _Jobs(capabilities=frozenset({"queue", "renew"}))
    routing = RoutingExecutor(outpost, jobs, "registry.example/tranibor-runner:1.0")
    # What decides whether a token is minted at the start: the executor that would take THIS run.
    assert CLAIM in routing.capabilities_to_start(_spec())
    assert CLAIM not in routing.capabilities_to_start(_spec(runner_image="registry.example/own-image:2"))
    ref = await routing.start(_spec())
    assert ref.kind == ExecutorKind.OUTPOST and jobs.started == []
    assert CLAIM in routing.capabilities_for(ref)
    assert (await routing.status(ref)).message == "waiting for Ada's runner"
    await routing.cancel(ref)
    assert offers.withdrawn == [RUN] and jobs.cancelled == []
