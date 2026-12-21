"""The reducer of a run's `gate.outcome` lines, read by the orchestrator and by the handoff (S104-03)."""

from __future__ import annotations

from tranibor_core.gate_verdicts import refusals


def _line(name: str, *, passed: bool = False, pending: bool = False, **extra: object) -> dict[str, object]:
    return {"name": name, "passed": passed, "pending": pending, **extra}


def test_a_guarantee_is_read_at_its_last_line() -> None:
    lines = [_line("lint", detail="bad"), _line("tests", detail="2 failed"), _line("lint", passed=True)]
    assert [r.name for r in refusals(lines)] == ["tests"]


def test_a_pending_verdict_is_no_refusal_and_junk_is_skipped() -> None:
    assert refusals([_line("ci", pending=True), "x", None, {"detail": "no name"}]) == []


def test_detail_and_annotations_are_bounded() -> None:
    (refusal,) = refusals([_line("g", detail="x" * 5_000, annotations=[f"f{n}" for n in range(50)])])
    assert len(refusal.detail) == 1_000 and len(refusal.annotations) == 20
    (short,) = refusals([_line("g", detail="abcdef")], detail_max=3)
    assert short.detail == "abc"
