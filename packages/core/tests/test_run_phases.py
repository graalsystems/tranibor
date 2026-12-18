"""S101-01 (ADR 0326): a run's duration is cut into its phases, so the wait for a slot reads apart from the
work.

Measured on 2026-12-17: a release-notes step "lasted" 15.6 min for five model calls, fifteen runs of the
project sharing three slots. Its `started_at` was its creation, so nothing in the record told its wait from
its work.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tranibor_core.domain import ExecStatus
from tranibor_core.run_phases import RunPhases, admission_of, phases_of

T0 = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)


def _at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def test_the_four_phases_of_a_run_that_waited_for_a_slot() -> None:
    phases = phases_of(T0, _at(12 * 60), _at(12 * 60 + 20), _at(15.6 * 60), _at(15.6 * 60 + 45))
    assert phases == RunPhases(waited_s=720.0, start_s=20.0, work_s=196.0, settle_s=45.0)
    assert phases.as_dict() == {"waited_s": 720.0, "start_s": 20.0, "work_s": 196.0, "settle_s": 45.0}


def test_a_phase_whose_ends_are_not_both_known_is_unknown_not_zero() -> None:
    assert phases_of(T0, None, None, _at(60), None) == RunPhases()
    phases = phases_of(T0, T0, _at(3), None, None)
    assert phases.waited_s == 0.0 and phases.start_s == 3.0 and phases.work_s is None
    assert phases.settle_s is None


def test_an_admission_read_after_the_runner_called_is_moved_back_to_that_call() -> None:
    """The orchestrator polls every few seconds: a run can be ready before its admission is read. No phase is
    negative, and none starts before the run was created (the executor's clock is not the platform's)."""
    late = phases_of(T0, _at(30), _at(10), _at(70), _at(71))
    assert late.waited_s == 10.0 and late.start_s == 0.0 and late.work_s == 60.0
    early = phases_of(T0, _at(-2), _at(5), _at(9), _at(8))
    assert early.waited_s == 0.0 and early.start_s == 5.0 and early.settle_s == 0.0


def test_naive_instants_from_sqlite_are_read_as_utc() -> None:
    naive = T0.replace(tzinfo=None)
    assert phases_of(naive, _at(5), None, None, None).waited_s == 5.0


def test_an_admission_is_the_executor_s_own_instant_first() -> None:
    now = _at(100)
    said = ExecStatus(state="pending", admitted_at=_at(40))
    assert admission_of(said, now) == _at(40)
    assert admission_of(ExecStatus(state="running", started_at=_at(50)), now) == _at(50)
    assert admission_of(ExecStatus(state="succeeded"), now) == now
    assert admission_of(ExecStatus(state="pending"), now) == now, "a claim not bound yet holds its slot"


def test_a_run_that_says_why_it_waits_is_not_admitted() -> None:
    now = _at(100)
    assert admission_of(ExecStatus(state="pending", message="waiting for a slot (cap 3)"), now) is None
    assert admission_of(ExecStatus(state="unknown"), now) is None
