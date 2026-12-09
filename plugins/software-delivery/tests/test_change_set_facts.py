# SPDX-License-Identifier: Apache-2.0
"""The facts of a change set of several repositories, combined from each member's (S58-13, ADR 0275 §6):
the rules `combine` holds, without a forge."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts.delivery import RepoConfig
from tranibor_core.repositories import Target
from tranibor_software_delivery.facts import ChangeSetMember, combine, member_annotations
from tranibor_software_delivery.gates import DeliveryFacts


def _member(name: str, *, pr: bool = True) -> ChangeSetMember:
    repo = RepoConfig(url=f"https://github.com/acme/{name}.git", default_branch="main")
    return ChangeSetMember(
        Target(name, repo), "work/1", f"https://fake.scm/acme/{name}/pull/1" if pr else None
    )


def _combined(*facts: tuple[str, DeliveryFacts], no_pr: tuple[str, ...] = ()) -> DeliveryFacts:
    return combine([(_member(name, pr=name not in no_pr), each) for name, each in facts])


@pytest.mark.parametrize(
    ("lead", "second", "worst"),
    [
        ("success", "failure", "failure"),
        ("pending", "failure", "failure"),
        ("success", "pending", "pending"),
        ("success", None, "pending"),
        (None, None, None),
        ("neutral", "success", "success"),
        ("success", "success", "success"),
    ],
)
def test_the_ci_is_the_worst_member_s(lead: str | None, second: str | None, worst: str | None) -> None:
    combined = _combined(("api", DeliveryFacts(ci_status=lead)), ("web", DeliveryFacts(ci_status=second)))
    assert combined.ci_status == worst


@pytest.mark.parametrize(
    ("lead", "second", "worst"),
    [
        ("approved", None, None),
        ("approved", "commented", "commented"),
        ("commented", "changes_requested", "changes_requested"),
        ("approved", "approved", "approved"),
    ],
)
def test_the_review_is_the_worst_member_s(lead: str | None, second: str | None, worst: str | None) -> None:
    combined = _combined(
        ("api", DeliveryFacts(review_state=lead)), ("web", DeliveryFacts(review_state=second))
    )
    assert combined.review_state == worst


def test_a_member_without_a_pull_request_says_nothing_of_checks_or_review() -> None:
    combined = _combined(
        ("api", DeliveryFacts(ci_status="success", review_state="approved", signed=True)),
        ("docs", DeliveryFacts(changed_files=["a.md"])),
        no_pr=("docs",),
    )
    assert (combined.ci_status, combined.review_state, combined.signed) == ("success", "approved", True)
    assert combined.changed_files == ["docs/a.md"], "its diff is still part of the change"


def test_a_scanner_a_finished_member_never_ran_is_missing_and_one_still_running_is_pending() -> None:
    ok = {"semgrep": "ok", "trivy": "ok"}
    finished = _combined(
        ("api", DeliveryFacts(ci_status="success", scans=ok)),
        ("web", DeliveryFacts(ci_status="success", scans={"semgrep": "ok"})),
    )
    assert finished.scans == {"semgrep": "ok", "trivy": "missing"}
    running = _combined(
        ("api", DeliveryFacts(ci_status="success", scans=ok)),
        ("web", DeliveryFacts(ci_status="pending", scans={"semgrep": "failed"})),
    )
    assert running.scans == {"semgrep": "failed"}, "trivy waits for the member whose CI runs"


def test_the_diff_is_one_change_with_prefixed_paths() -> None:
    combined = _combined(
        (
            "api",
            DeliveryFacts(
                changed_files=["Makefile", "src/a.py"],
                run_changed_files=["src/a.py"],
                additions=3,
                deletions=1,
                added_text={"src/a.py": "x"},
                default_branch_files=["docs/adr/0001-a.md"],
                secrets_found=["AWS key"],
                head_sha="aaa",
                repository="acme/api",
                branch="work/1",
                allowed_paths=["api/src/**", "web/src/**"],
            ),
        ),
        (
            "web",
            DeliveryFacts(
                changed_files=["src/b.ts"],
                run_changed_files=[],
                additions=2,
                default_branch_files=[],
                head_sha="bbb",
            ),
        ),
    )
    assert combined.changed_files == ["api/Makefile", "api/src/a.py", "web/src/b.ts"]
    assert combined.run_changed_files == ["api/src/a.py"], "what the run wrote, in each member"
    assert (combined.additions, combined.deletions) == (5, 1)
    assert combined.added_text == {"api/src/a.py": "x"}
    assert combined.default_branch_files == ["api/docs/adr/0001-a.md"]
    assert combined.secrets_found == ["AWS key"]
    assert (combined.head_sha, combined.repository, combined.branch) == ("aaa", "acme/api", "work/1")
    assert [(m["name"], m["head_sha"]) for m in combined.members] == [("api", "aaa"), ("web", "bbb")]


def test_one_member_unread_makes_the_whole_diff_unavailable() -> None:
    combined = _combined(("api", DeliveryFacts()), ("web", DeliveryFacts(diff_available=False)))
    assert not combined.diff_available
    unmeasured = _combined(("api", DeliveryFacts(run_changed_files=["a"])), ("web", DeliveryFacts()))
    assert unmeasured.run_changed_files is None, "a member the run does not report: the whole diff holds"
    unlisted = _combined(("api", DeliveryFacts(default_branch_files=["x.md"])), ("web", DeliveryFacts()))
    assert unlisted.default_branch_files == ["api/x.md"], "one unread member hides nothing the others listed"
    assert [m["listed"] for m in unlisted.members] == [True, False], "and is said unread, by name"


def _members(*names: str) -> DeliveryFacts:
    return DeliveryFacts(members=[{"name": name, "pr_url": "u"} for name in names])


def test_a_pattern_written_for_one_repository_matches_inside_each_member() -> None:
    d = _members("api", "client")
    assert d.matches("client/docs/x.md", ["docs/**"]), "`docs/**` holds inside each member"
    assert d.matches("api/docs/x.md", ["docs/**"])
    assert d.matches("client/docs/x.md", ["client/docs/**"]), "the combined path, as written"
    assert not d.matches("api/docs/x.md", ["client/docs/**"]), "a pattern naming a member is that member's"
    assert not d.matches("api/client/docs/x.md", ["client/docs/**"])
    assert not DeliveryFacts().matches("client/docs/x.md", ["docs/**"]), "one repository: as before"


def test_a_colliding_record_fails_in_its_own_member_only() -> None:
    from tranibor_core.gates import evaluate
    from tranibor_software_delivery.gates import delivery_context

    def judged(on_default: list[str]) -> Any:
        facts = DeliveryFacts(
            changed_files=["client/docs/adr/0004-cache.md", "api/src/a.py"],
            default_branch_files=on_default,
            members=[{"name": "api", "listed": True}, {"name": "client", "listed": True}],
        )
        return evaluate("adr_number_free", delivery_context(facts))

    assert judged(["api/docs/adr/0004-other.md"]).passed, "a number taken in another repository is free"
    collided = judged(["api/docs/adr/0004-other.md", "client/docs/adr/0004-old.md"])
    assert not collided.passed and collided.annotations == ["client/docs/adr/0004-cache.md"]
    assert "default branch of `client`" in collided.detail
    assert "next free number in `client`: 0005" in collided.detail


@pytest.mark.parametrize(
    ("pushed", "worst"), [([False, True], True), ([False, None], None), ([False, False], False)]
)
def test_a_branch_pushed_anywhere_is_pushed(pushed: list[bool | None], worst: bool | None) -> None:
    combined = _combined(
        *((name, DeliveryFacts(branch_pushed=p)) for name, p in zip("ab", pushed, strict=True))
    )
    assert combined.branch_pushed is worst


def test_the_members_go_through_the_activity_boundary_and_one_repository_has_none() -> None:
    combined = _combined(("api", DeliveryFacts()), ("web", DeliveryFacts()))
    assert DeliveryFacts.from_mapping(combined.as_mapping()) == combined
    assert "members" not in DeliveryFacts().as_mapping()


def test_a_member_s_check_run_carries_its_own_files_as_it_names_them() -> None:
    names = {"api", "web"}
    annotations: list[Any] = ["api/src/a.py", "web/deploy/prod.yaml", "AWS key"]
    assert member_annotations(annotations, "web", names) == ["deploy/prod.yaml", "AWS key"]
    assert member_annotations(annotations, "api", names) == ["src/a.py", "AWS key"]
