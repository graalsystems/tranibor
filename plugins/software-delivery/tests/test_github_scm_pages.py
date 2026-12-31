"""The CI guarantee reads every check run and every commit status of the head commit."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from tranibor_adapters.errors import UpstreamError
from tranibor_adapters.fakes.wire import Reply, Wire, paged
from tranibor_core.domain import CheckRun, PrRef
from tranibor_software_delivery.facts import _pull_request_state

from .test_github_scm import REPO, scm

SHA = "c" * 40
RUNS = f"/repos/{REPO}/commits/{SHA}/check-runs"
STATUS = f"/repos/{REPO}/commits/{SHA}/status"
PULL = f"/repos/{REPO}/pulls/7"


def _run(i: int, status: str = "completed", conclusion: str | None = "success") -> dict[str, Any]:
    return {"name": f"job-{i}", "status": status, "conclusion": conclusion}


def _runs(n: int, **at: dict[str, Any]) -> list[dict[str, Any]]:
    """`n` successful runs; `at` replaces the 1-based item (`at35=...`)."""
    return [at.get(f"at{i + 1}", _run(i)) for i in range(n)]


def _state(n: int, state: str = "success", **at: str) -> list[dict[str, Any]]:
    return [{"context": f"ci-{i}", "state": at.get(f"at{i + 1}", state)} for i in range(n)]


def _wire(
    runs: Reply | Any = None, statuses: Reply | Any = None, extra: dict[tuple[str, str], Any] | None = None
) -> Wire:
    routes: dict[tuple[str, str], Any] = {
        ("GET", PULL): (200, {"head": {"sha": SHA, "ref": "f"}, "base": {"ref": "main"}}),
        ("GET", RUNS): runs if runs is not None else paged("check_runs", []),
        ("GET", STATUS): statuses if statuses is not None else paged("statuses", []),
        ("GET", f"{PULL}/reviews"): (200, []),
        ("GET", f"{PULL}/files"): (200, []),
    }
    routes.update(extra or {})
    return Wire(routes)


async def _checks(wire: Wire) -> list[CheckRun]:
    return (await scm(wire).get_pr(PrRef(repo=REPO, number=7))).checks


async def _conclusion(wire: Wire) -> str | None:
    return (await scm(wire).get_pr(PrRef(repo=REPO, number=7))).checks_conclusion()


def _requests(wire: Wire, path: str) -> list[tuple[str, str]]:
    return [(r.url.params["page"], r.url.params["per_page"]) for r in wire.requests if r.url.path == path]


def _unread(checks: list[CheckRun]) -> list[str]:
    return [c.details for c in checks if c.name == "checks not fully read"]


async def test_37_check_runs_are_read_on_two_pages() -> None:
    wire = _wire(paged("check_runs", _runs(37), max_per_page=30))
    assert len(await _checks(wire)) == 37
    assert _requests(wire, RUNS) == [("1", "100"), ("2", "100")]
    assert await _conclusion(wire) == "success"


async def test_a_running_check_run_on_page_two_keeps_the_ci_pending() -> None:
    runs = _runs(37, at35=_run(34, "in_progress", None))
    wire = _wire(paged("check_runs", runs, max_per_page=30))
    checks = await _checks(wire)
    assert checks[34].status == "in_progress"
    assert await _conclusion(wire) == "pending"


@pytest.mark.parametrize("at", [31, 35, 37])
async def test_a_failed_check_run_on_page_two_fails_the_ci(at: int) -> None:
    runs = _runs(37, **{f"at{at}": _run(at, "completed", "failure")})
    assert await _conclusion(_wire(paged("check_runs", runs, max_per_page=30))) == "failure"


@pytest.mark.parametrize(
    ("state", "expected"),
    [("pending", "pending"), ("failure", "failure"), ("error", "failure"), ("success", "success")],
)
async def test_the_35th_commit_status_decides(state: str, expected: str) -> None:
    wire = _wire(statuses=paged("statuses", _state(37, at35=state), max_per_page=30))
    assert len(await _checks(wire)) == 37
    assert await _conclusion(wire) == expected


async def test_check_runs_short_of_the_announced_count_stay_pending() -> None:
    wire = _wire(paged("check_runs", _runs(30), total_count=37, max_per_page=30))
    checks = await _checks(wire)
    assert _unread(checks) == ["read 30 of 37 check runs"]
    assert checks[-1].status == "in_progress"
    assert await _conclusion(wire) == "pending"


async def test_statuses_short_of_the_announced_count_stay_pending() -> None:
    wire = _wire(statuses=paged("statuses", _state(30), total_count=37, max_per_page=30))
    assert _unread(await _checks(wire)) == ["read 30 of 37 statuses"]
    assert await _conclusion(wire) == "pending"


async def test_both_lists_incomplete_give_two_checks_after_the_real_ones() -> None:
    wire = _wire(
        paged("check_runs", _runs(3), total_count=5),
        paged("statuses", _state(2), total_count=4),
    )
    checks = await _checks(wire)
    assert _unread(checks) == ["read 3 of 5 check runs", "read 2 of 4 statuses"]
    assert [c.name for c in checks[:3]] == ["job-0", "job-1", "job-2"]
    assert [c.name for c in checks[3:]] == ["checks not fully read", "ci-0", "ci-1", "checks not fully read"]


async def test_the_page_bound_ends_the_read_as_an_incomplete_one() -> None:
    def endless(request: httpx.Request) -> Reply:  # hand-written: pages stay non-empty, 6000 announced
        return 200, {"check_runs": _runs(100), "total_count": 6000}

    wire = _wire(endless)
    assert _unread(await _checks(wire)) == ["read 5000 of 6000 check runs"]
    assert len(_requests(wire, RUNS)) == 50


async def test_an_incomplete_read_leaves_project_ci_pending() -> None:
    wire = _wire(paged("check_runs", _runs(30), total_count=37, max_per_page=30))
    real = scm(wire)

    class Fake:
        get_pr = real.get_pr

    _, _, _, _, project_ci = await _pull_request_state(Fake(), REPO, f"https://x/{REPO}/pull/7", SHA)
    assert project_ci == "pending"


async def test_30_checks_or_fewer_behave_as_before() -> None:
    wire = _wire(paged("check_runs", _runs(30)), paged("statuses", _state(2)))
    checks = await _checks(wire)
    assert [c.name for c in checks] == [f"job-{i}" for i in range(30)] + ["ci-0", "ci-1"]
    assert _requests(wire, RUNS) == [("1", "100")]
    assert _requests(wire, STATUS) == [("1", "100")]
    assert await _conclusion(wire) == "success"


async def test_no_check_at_all_has_no_conclusion() -> None:
    wire = _wire()
    assert await _checks(wire) == []
    assert len(_requests(wire, RUNS)) == 1
    assert await _conclusion(wire) is None


async def test_exactly_100_checks_send_no_second_request_and_101_read_a_second_page() -> None:
    wire = _wire(paged("check_runs", _runs(100)))
    assert len(await _checks(wire)) == 100
    assert len(_requests(wire, RUNS)) == 1
    wire = _wire(paged("check_runs", _runs(101)))
    assert len(await _checks(wire)) == 101
    assert len(_requests(wire, RUNS)) == 2


async def test_without_an_announced_count_the_first_short_page_ends_the_read() -> None:
    # Nothing is announced, so there is nothing to compare: items 31-37 are left out on purpose.
    wire = _wire(paged("check_runs", _runs(37), announce=False, max_per_page=30))
    checks = await _checks(wire)
    assert len(checks) == 30
    assert _unread(checks) == []


@pytest.mark.parametrize("status", [403, 404])
async def test_no_statuses_endpoint_leaves_the_check_runs_to_decide(status: int) -> None:
    wire = _wire(paged("check_runs", _runs(3)), (status, {"message": "no"}))
    assert len(await _checks(wire)) == 3
    assert await _conclusion(wire) == "success"


async def test_a_refusal_on_page_two_of_the_statuses_is_raised() -> None:
    replies: list[Reply] = [
        (200, {"statuses": _state(100), "total_count": 150}),
        (403, {"message": "no"}),
    ]
    with pytest.raises(UpstreamError):
        await _checks(_wire(statuses=replies))
