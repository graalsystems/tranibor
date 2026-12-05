"""A native runner is placed only under `sandbox.personal_runner.native: accepted` (S89-51, ADR 0240 §10)."""

from __future__ import annotations

import pytest
from tranibor_core.placement import (
    NATIVE_NOT_ACCEPTED,
    PlacementRefused,
    RunFacts,
    RunnerPolicy,
    RunnerSeen,
    decide,
)

FACTS = RunFacts(backend="claude-code")


def _decide(*, modes: tuple[str, ...], native: str, placement: str = "required") -> object:
    return decide(
        policy=RunnerPolicy(placement=placement, credential=("subscription", "gateway"), native=native),
        work_owner="ada",
        owner_name="Ada",
        runner=RunnerSeen(outpost_id="op1", status="active", online=True, modes=modes),
        facts=FACTS,
    )


def test_a_native_runner_is_refused_without_the_organisation_s_acceptance() -> None:
    with pytest.raises(PlacementRefused) as refused:
        _decide(modes=("native",), native="refused")
    assert refused.value.code == NATIVE_NOT_ACCEPTED
    assert "sandbox.personal_runner.native" in str(refused.value)


def test_preferred_keeps_a_refused_native_run_on_the_platform_never_on_the_runner() -> None:
    placed = _decide(modes=("native",), native="refused", placement="preferred")
    assert placed.executed_at == "platform"  # type: ignore[attr-defined]
    assert placed.passed_over == (NATIVE_NOT_ACCEPTED,)  # type: ignore[attr-defined]


def test_accepted_places_a_native_run_and_journals_the_opt_out() -> None:
    placed = _decide(modes=("native",), native="accepted")
    assert placed.mode == "native" and placed.isolation == "process"  # type: ignore[attr-defined]
    line = placed.journal()  # type: ignore[attr-defined]
    assert line["agent_isolation"] == {
        "isolation": "process",
        "none_accepted": True,
        "accepted_by": "sandbox.personal_runner.native",
        "egress": "not observed",
    }


@pytest.mark.parametrize("modes", [("docker",), (), ("docker", "native")])
@pytest.mark.parametrize("native", ["refused", "accepted"])
def test_a_runner_that_runs_docker_is_placed_in_docker_whatever_the_policy_says(
    modes: tuple[str, ...], native: str
) -> None:
    placed = _decide(modes=modes, native=native)
    assert placed.mode == "docker" and placed.isolation == "container"  # type: ignore[attr-defined]
    assert "agent_isolation" not in placed.journal()  # type: ignore[attr-defined]
