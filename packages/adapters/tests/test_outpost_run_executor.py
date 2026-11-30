"""S89-17 (ADR 0240 §6): the outpost executor offers a run to its work owner's runner, maps the offer to a
run's status, withdraws it on cancel, points its logs at the run's journal, and mints nothing."""

from __future__ import annotations

import json
from typing import Any

import pytest
import tranibor_contracts
from tranibor_adapters import build
from tranibor_adapters.base import CLAIM, EXECUTOR_CAPABILITIES
from tranibor_adapters.errors import AdapterError, AgentIsolationRefusedError
from tranibor_adapters.executor.isolation import declared_capabilities
from tranibor_adapters.executor.outpost_runs import (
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
from tranibor_core.domain import QUEUE_TIMEOUT, ExecRef, StageJobSpec

ADA = "user-ada"
RUN = "personal-ada-7-t-implement-1"
#: What a caller might hand over by mistake: the executor carries it nowhere.
STRAY_TOKEN = "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJydW4ifQ.c2lnbmF0dXJl"


def _step(run_id: str = RUN) -> StageInput:
    example = tranibor_contracts.schemas_dir() / "examples" / "stage-input.example.json"
    return StageInput.model_validate({**json.loads(example.read_text(encoding="utf-8")), "run_id": run_id})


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


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"work_owner_user_id": None}, NO_WORK_OWNER),
        ({"stage_input": None}, NOT_FOR_A_RUNNER),
        ({"remote_token": "a-remote-agent-s-token"}, NOT_FOR_A_RUNNER),
    ],
)
async def test_start_refuses_what_a_runner_does_not_take(changes: dict[str, Any], code: str) -> None:
    offers = FakeRunOffers()
    with pytest.raises(RunNotOffered) as refused:
        await OutpostRunExecutor(offers).start(_spec(**changes))
    assert refused.value.code == code and offers.asked == []


async def test_a_person_without_a_runner_is_refused() -> None:
    offers = FakeRunOffers(runners={})
    with pytest.raises(RunNotOffered):
        await OutpostRunExecutor(offers).start(_spec())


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
