"""The request of a pull request approval says what the steps answered (S101-06, ADR 0331 §5): the risk
and the size, each step's verdict, and the `## Suggestions` of each review, read from the work item's
artifacts."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_orchestrator.activities.change_brief import (
    BRIEF_KEY,
    MAX_SUGGESTIONS,
    approves_a_pull_request,
    suggestions_of,
)

from .conftest import Fixture

DELIVERY = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: brief, version: 1 }
initial: inbox
actors:
  triager: { type: agent, role: triage, model: "profile:cheap" }
  reviewer: { type: agent, role: review, model: "profile:standard" }
  security_reviewer: { type: agent, role: review, model: "profile:standard" }
  platform: { type: system }
  maintainers: { type: human, group: maintainers }
  product_owners: { type: human, group: product }
states:
  inbox: { display: To triage }
  triaged: { display: Triaged }
  spec_ok: { display: Specified }
  reviewed: { display: Reviewed }
  secured: { display: Secured }
  awaiting_pr_approval: { display: Pull request to approve, kind: wait }
  pr_approved: { display: Approved }
  integrated: { display: Merged, terminal: true }
transitions:
  - { id: t-triage, from: inbox, to: triaged, by: triager, outputs: [size, risk] }
  - { id: t-approve-spec, from: triaged, to: spec_ok, by: product_owners }
  - { id: t-review, from: spec_ok, to: reviewed, by: reviewer, outputs: [review_markdown, verdict] }
  - id: t-security-review
    from: reviewed
    to: secured
    by: security_reviewer
    outputs: [security_review_markdown, verdict]
  - { id: t-open-pr, from: secured, to: awaiting_pr_approval, by: platform, does: open_pr }
  - { id: t-approve-pr, from: awaiting_pr_approval, to: pr_approved, by: maintainers }
  - { id: t-merge, from: pr_approved, to: integrated, by: platform, does: merge_pr, gates: [no_secrets] }
"""

REVIEW = """# Review

The change does what the ticket asks.

## Blocking

None.

## Suggestions

- Name the retry constant.
- ```
  # not a heading: inside a fence
  ```

## Verdict

approve
"""


def test_the_suggestions_are_the_section_up_to_the_next_heading_of_its_level() -> None:
    text = suggestions_of(REVIEW)
    assert text is not None
    assert text.startswith("- Name the retry constant.")
    assert "# not a heading: inside a fence" in text
    assert "approve" not in text


@pytest.mark.parametrize(
    "markdown",
    ["# Review\n\nFine.", "## Suggestions\n\n## Verdict\napprove", "### Suggestions:\n   \n"],
)
def test_a_review_without_suggestions_has_none(markdown: str) -> None:
    assert suggestions_of(markdown) is None


def test_a_long_suggestions_section_is_cut() -> None:
    text = suggestions_of("### Suggestions\n" + "x" * (MAX_SUGGESTIONS * 2) + "\n#### deeper is kept")
    assert text is not None and len(text) == MAX_SUGGESTIONS and text.endswith("…")


def test_only_the_step_after_an_opened_pull_request_approves_one() -> None:
    from tranibor_core.dsl import parse_workflow

    workflow, _ = parse_workflow(DELIVERY)
    assert approves_a_pull_request(workflow, "t-approve-pr")
    assert not approves_a_pull_request(workflow, "t-approve-spec")
    assert not approves_a_pull_request(workflow, "t-gone")
    assert not approves_a_pull_request(workflow, None)


async def _scene(setup: Fixture) -> None:
    """The workflow pinned, and what its steps wrote: a triage, a review in two rounds, a security review."""
    from tranibor_api.db.models import ArtifactRecord, Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_contracts import artifact_digest, inline_bytes
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert project is not None and item is not None
        item.workflow_def_id = (await publish_workflow(session, SYSTEM, project, DELIVERY)).id
        versions: dict[str, int] = {}

        async def wrote(step: str, agent: str, outputs: dict[str, Any]) -> None:
            run = Run(
                work_item_id=item.id,
                project_id=project.id,
                transition_id=step,
                stage_role="review",
                attempt=1,
                status="succeeded",
                ended_at=utcnow(),
                result={"status": "done", "summary": step, "outputs": outputs},
            )
            session.add(run)
            await session.flush()
            for name, content in outputs.items():
                versions[name] = versions.get(name, 0) + 1
                data = inline_bytes(content)
                session.add(
                    ArtifactRecord(
                        org_id=project.org_id,
                        work_item_id=item.id,
                        name=name,
                        version=versions[name],
                        type="markdown",
                        kind="inline",
                        media_type="text/markdown",
                        digest=artifact_digest(data),
                        size=len(data),
                        content=content,
                        run_id=run.id,
                        agent_slug=agent,
                    )
                )
                await session.flush()

        await wrote("t-triage", "triager", {"risk": "low", "size": "S"})
        await wrote("t-review", "reviewer", {"verdict": "changes_requested", "review_markdown": "# Fix it"})
        await wrote("t-review", "reviewer", {"verdict": "approve", "review_markdown": REVIEW})
        await wrote(
            "t-security-review",
            "security-reviewer",
            {"verdict": "approve", "security_review_markdown": "## Suggestions\n\nPin the image digest."},
        )


async def _request(setup: Fixture, step: str, kind: str = "approval") -> dict[str, Any]:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.tracker import create_human_request

    created = await create_human_request(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": step,
            "kind": kind,
            "payload": {"summary": "Approve the move to Pull request approved?"},
        }
    )
    async with session_scope(orgs="*") as session:
        row = await session.get(HumanRequest, created["request_id"])
        assert row is not None
        return dict(row.payload)


async def test_a_pull_request_approval_carries_the_brief(setup: Fixture) -> None:
    await _scene(setup)
    payload = await _request(setup, "t-approve-pr")
    assert payload["summary"] == "Approve the move to Pull request approved?"
    brief = payload[BRIEF_KEY]
    assert (brief["risk"], brief["size"]) == ("low", "S")
    assert [(v["step"], v["by"], v["value"]) for v in brief["verdicts"]] == [
        ("t-review", "reviewer", "approve"),  # the second round's, not the first
        ("t-security-review", "security-reviewer", "approve"),
    ]
    assert [(s["output"], s["by"]) for s in brief["suggestions"]] == [
        ("review_markdown", "reviewer"),
        ("security_review_markdown", "security-reviewer"),
    ]
    assert brief["suggestions"][0]["text"].startswith("- Name the retry constant.")
    assert brief["suggestions"][1]["text"] == "Pin the image digest."

    tracker: Any = setup.adapters.tracker
    comments = [comment.body for item in tracker.items.values() for comment in item.comments]
    assert comments and not any("retry constant" in body for body in comments), "the tracker gets no review"


async def test_another_approval_carries_none(setup: Fixture) -> None:
    await _scene(setup)
    assert BRIEF_KEY not in await _request(setup, "t-approve-spec")


async def test_a_pull_request_approval_asked_as_a_task_carries_the_brief(setup: Fixture) -> None:
    """A human step with a form asks a task, not an approval: LEARNING-187's `t-approve-pr` (maintainers, a
    form and an attestation) carried no brief while only an approval's was read."""
    await _scene(setup)
    brief = (await _request(setup, "t-approve-pr", kind="task"))[BRIEF_KEY]
    assert (brief["risk"], brief["size"]) == ("low", "S")
    assert [v["value"] for v in brief["verdicts"]] == ["approve", "approve"]
    assert len(brief["suggestions"]) == 2


async def test_a_question_on_the_pull_request_step_carries_none(setup: Fixture) -> None:
    await _scene(setup)
    assert BRIEF_KEY not in await _request(setup, "t-approve-pr", kind="question")
