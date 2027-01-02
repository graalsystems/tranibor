"""The request of a pull request approval says what the steps answered (S101-06, ADR 0331 §5): the risk
and the size, each step's verdict, and the `## Suggestions` of each review, read from the work item's
artifacts.

Here, how a review's suggestions are read. A pull request approval follows a step that opened it
(`does: open_pr`, the `software-delivery` plugin's step effect, ADR 0181 round D): which request carries
the brief is proven in the plugin's suite (its `tests/orchestrator/test_change_brief.py`).
"""

from __future__ import annotations

import pytest
from tranibor_orchestrator.activities.change_brief import (
    MAX_SUGGESTIONS,
    approves_a_pull_request,
    judged_for,
    recommendation,
    suggestions_of,
)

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


def test_a_title_in_bold_alone_opens_the_section() -> None:
    """The shape the specification reviewers write on an operator's production instance."""
    review = (
        "**You can approve: nothing blocks.**\n\n**Non-blocking remarks**\n\n"
        "1. **Say it** in the docs.\n\n**Checked**\n\nAll."
    )
    assert suggestions_of(review) == "1. **Say it** in the docs."
    assert suggestions_of("You can approve.\n\nNon-blocking remarks:\n\n- Say it: in the docs.") == (
        "- Say it: in the docs."
    )


def _judgement(value: str, reason: str = "why", by: str = "reviewer") -> dict[str, str]:
    return {"step": "t-" + by, "by": by, "output": "verdict", "value": value, "reason": reason}


def test_the_judges_recommend_with_a_reason_or_not_at_all() -> None:
    passed = recommendation([_judgement("approve", "fine"), _judgement("Approve", "safe", "security")])
    assert passed == {"decision": "approve", "by": "security", "step": "t-security", "reason": "safe"}
    held = recommendation([_judgement("changes_requested", "a 500 is left"), _judgement("approve", "safe")])
    assert held is not None and (held["decision"], held["reason"]) == ("send_back", "a 500 is left")
    assert recommendation([]) is None
    assert recommendation([_judgement("approve", "")]) is None, "never without its reason"
    assert recommendation([_judgement("approve"), _judgement("comment")]) is None, "a word it does not know"


SPECIFIED = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: judged, version: 1 }
initial: measured
defaults: { needs_human: { on_abandon: abandoned } }
actors:
  reviewer: { type: agent, role: review, model: "profile:standard" }
  writer: { type: agent, role: refine, model: "profile:standard" }
  owners: { type: human, group: product }
states:
  measured: { display: Measured }
  corrected: { display: Corrected }
  awaiting: { display: Specification to approve, kind: wait }
  approved: { display: Approved, terminal: true }
  needs_human: { display: Needs a person, kind: wait }
  abandoned: { display: Abandoned, terminal: true, outcome: cancelled }
transitions:
  - id: t-review-spec
    from: measured
    to: awaiting
    by: reviewer
    outputs: [spec_review_markdown, spec_verdict]
    gates: [{ name: outputs_in, params: { values: { spec_verdict: [approve] } } }]
    on_changes_requested: { to: corrected, max_attempts: 1, escalate_to: needs_human }
  - id: t-second-review
    from: corrected
    to: awaiting
    by: reviewer
    outputs: [spec_review_markdown, spec_verdict]
  - { id: t-approve-spec, from: awaiting, to: approved, by: owners }
  - { id: t-abandon, from: needs_human, to: abandoned, by: owners }
"""


def test_the_approval_of_what_a_step_judged_carries_what_it_answered() -> None:
    from tranibor_core.dsl import parse_workflow

    workflow, _ = parse_workflow(SPECIFIED)
    assert judged_for(workflow, "t-approve-spec") == {"spec_review_markdown", "spec_verdict"}
    assert not approves_a_pull_request(workflow, "t-approve-spec")
    assert judged_for(workflow, "t-abandon") == set(), "abandoning is no answer to a review"
    assert judged_for(workflow, "t-second-review") == set(), "an agent's step asks nobody"
    assert judged_for(workflow, None) == set()
