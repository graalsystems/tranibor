# SPDX-License-Identifier: Apache-2.0
"""The specification is read by another agent before a person approves it (`dev-feature`, `dev-complex`).

Two steps of the loop are jobs, without a model: what is already open and which numbers are free, then
what code can measure on the specification. Both are played here as the runner plays them: the command of
the workflow's own text, in a repository, with the inputs where the runner lays them."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import AgentActor, HumanActor, JobActor, Workflow
from tranibor_core.dsl import load_template
from tranibor_testkit.templates import workflows

ROOT = Path(__file__).resolve().parents[4]
LOOP = (
    "t-survey",
    "t-specify",
    "t-check-spec",
    "t-review-spec",
    "t-correct-spec",
    "t-recheck-spec",
    "t-second-review",
)


def _dev_complex() -> Workflow:
    found = workflows(ROOT / "templates" / "github-software-delivery" / "manifest.yaml")
    return next(w for w in found if w.metadata.name == "dev-complex")


def _shipped() -> list[Workflow]:
    return [load_template("dev-feature"), _dev_complex()]


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository with two numbered folders, and one whose numbers are names."""
    for path in (
        "docs/adr/README.md",
        "docs/adr/0001-first.md",
        "docs/adr/0002-second.md",
        "migrations/001_start.sql",
        "migrations/002_more.sql",
        "models/8200-switch.yaml",
        "models/9300-switch.yaml",
        "src/app.py",
    ):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("x\n", encoding="utf-8")
    for command in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *command], cwd=tmp_path, check=True)
    return tmp_path


def _play(actor: str, repository: Path, inputs: dict[str, str] | None = None) -> dict[str, Any]:
    job = load_template("dev-feature").actors[actor]
    assert isinstance(job, JobActor)
    folder = repository / ".tranibor" / "inputs"
    folder.mkdir(parents=True, exist_ok=True)
    for name, value in (inputs or {}).items():
        (folder / f"{name}.md").write_text(value, encoding="utf-8")
    subprocess.run([sys.executable, *job.command[1:]], cwd=repository, check=True, capture_output=True)
    written: dict[str, Any] = json.loads((repository / ".tranibor" / "job.json").read_text("utf-8"))
    return written["outputs"]  # type: ignore[no-any-return]


def test_both_workflows_carry_the_same_loop() -> None:
    first, second = _shipped()
    for name in ("surveyor", "spec_writer", "spec_checker", "spec_reviewer", "spec_second_reviewer"):
        assert first.actors[name] == second.actors[name], name
    for one in LOOP:
        steps = [next(t for t in w.transitions if t.id == one) for w in (first, second)]
        assert steps[0] == steps[1], one


@pytest.mark.parametrize("workflow", _shipped(), ids=lambda w: w.metadata.name)
def test_a_person_decides_after_at_most_one_correction(workflow: Workflow) -> None:
    """Every way out of a review leads to the person, or through one correction whose review has no
    guarantee; no arrow comes back to the first review."""
    steps = {t.id: t for t in workflow.transitions}
    review = steps["t-review-spec"]
    assert review.to == "awaiting_spec_approval"
    assert review.on_changes_requested is not None
    assert review.on_changes_requested.escalate_to == "awaiting_spec_approval"
    assert review.on_changes_requested.to == steps["t-correct-spec"].from_
    assert steps["t-second-review"].to == "awaiting_spec_approval"
    assert not steps["t-second-review"].gates
    into_the_first = {t.id for t in workflow.transitions if t.to == review.from_}
    assert into_the_first == {"t-check-spec"}
    assert isinstance(workflow.actors[steps["t-approve-spec"].by], HumanActor)


@pytest.mark.parametrize("workflow", _shipped(), ids=lambda w: w.metadata.name)
def test_the_second_reader_is_another_actor_on_the_same_agent(workflow: Workflow) -> None:
    """An actor that comes back is handed its former answer: it would only check its own remarks."""
    first, second = workflow.actors["spec_reviewer"], workflow.actors["spec_second_reviewer"]
    assert isinstance(first, AgentActor) and isinstance(second, AgentActor)
    assert first.agent == second.agent == "spec-reviewer"
    assert first.fresh_context and second.fresh_context
    by = {t.id: t.by for t in workflow.transitions}
    assert (by["t-review-spec"], by["t-second-review"]) == ("spec_reviewer", "spec_second_reviewer")


def test_the_survey_gives_the_next_free_numbers_and_says_what_it_did_not_read(repository: Path) -> None:
    outputs = _play("surveyor", repository)
    seen = json.loads(outputs["open_pull_requests"])
    assert seen["free"] == {"docs/adr/": "0003", "migrations/": "003"}, "a model number is not a series"
    assert "were not read" in outputs["work_in_progress"], "no forge: said, never a silent empty list"


def test_the_survey_prefers_the_work_items_key_where_the_repository_already_uses_it(
    repository: Path,
) -> None:
    """Two specifications written the same day took the same free number: a key cannot collide."""
    keyed = "also holds files named by their work item's key"
    first = _play("surveyor", repository)["work_in_progress"]
    assert keyed not in first and "is not reserved" in first
    (repository / "docs/adr/BILL-9-credit-notes.md").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repository, check=True)
    said = _play("surveyor", repository)["work_in_progress"]
    assert f"`docs/adr/` {keyed}" in said and f"`migrations/` {keyed}" not in said


def test_the_check_names_what_would_stop_the_agents(repository: Path) -> None:
    seen = {
        "free": {"docs/adr/": "0004"},
        "series": {"docs/adr/": {"0001": "main", "0002": "main", "0003": "#12"}},
        "prs": [{"number": 12, "files": ["src/app.py", "docs/adr/0003-other.md"]}],
    }
    findings = _play(
        "spec_checker",
        repository,
        {
            "spec_markdown": "## Problem\nThe implementer picks the retry count.",
            "allowed_paths": json.dumps(["docs/adr/0003-mine.md", "src/**", "nowhere/new.py"]),
            "open_pull_requests": json.dumps(seen),
        },
    )["spec_findings"]
    assert "Number `0003` of `docs/adr/` is already taken by #12; the next free one is `0004`" in findings
    assert "its index `docs/adr/README.md` is not an allowed path" in findings
    assert "The implementer picks the retry count" in findings
    assert "`nowhere/new.py`" in findings
    assert "Open pull request #12 also changes: `src/app.py`" in findings


@pytest.mark.parametrize("record", ["0003-credit-notes.md", "BILL-12-credit-notes.md"])
def test_the_check_has_nothing_to_say_on_a_sound_specification(repository: Path, record: str) -> None:
    """A record named by its work item takes no number: a repository may choose that rule."""
    findings = _play(
        "spec_checker",
        repository,
        {
            "spec_markdown": "## Problem\nThe total ignores credit notes.",
            "allowed_paths": json.dumps(["src/**", f"docs/adr/{record}", "docs/adr/README.md"]),
            "open_pull_requests": _play("surveyor", repository)["open_pull_requests"],
        },
    )["spec_findings"]
    assert "Nothing found." in findings
