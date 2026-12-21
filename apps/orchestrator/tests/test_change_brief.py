"""The request of a pull request approval says what the steps answered (S101-06, ADR 0331 §5): the risk
and the size, each step's verdict, and the `## Suggestions` of each review, read from the work item's
artifacts.

Here, how a review's suggestions are read. A pull request approval follows a step that opened it
(`does: open_pr`, the `software-delivery` plugin's step effect, ADR 0181 round D): which request carries
the brief is proven in the plugin's suite (its `tests/orchestrator/test_change_brief.py`).
"""

from __future__ import annotations

import pytest
from tranibor_orchestrator.activities.change_brief import MAX_SUGGESTIONS, suggestions_of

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
