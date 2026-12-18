# SPDX-License-Identifier: Apache-2.0
"""What a maintainer reads before approving a pull request (S101-06, ADR 0324 §5).

On 2026-12-17 the longest wait of a production work item was its maintainer's pull request approval, 60
minutes of 157. Its card said "Approve the move to Pull request approved?" and nothing of what the agents
had found: the reader opened the triage, the review and the security review one by one. The request of an
approval that follows the opening of a pull request now carries, under `change_brief`, what its work item's
steps already answered: the risk and the size, the verdict of each step that gave one, and the
`## Suggestions` of each review. Read from the work item's artifacts, at the moment the request is made; no
agent is asked for a new output, and a work item whose steps wrote none of them gets no brief.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from tranibor_api.db.models import ArtifactRecord, Run, WorkItem
from tranibor_api.services import work_item_workflow, workflow_model
from tranibor_contracts import Workflow, artifact_digest, inline_bytes
from tranibor_contracts.workflow import transition_effect

from .interpretation import step_values

#: The payload key of the brief, beside `summary`.
BRIEF_KEY = "change_brief"
#: The section of a review that holds what it suggests without blocking (Diametral's reviewer writes it).
SUGGESTIONS = "suggestions"
#: The longest suggestions text carried for one review: past it, the card points to the review itself.
MAX_SUGGESTIONS = 4000
#: The longest verdict carried: a verdict is a word (`approve`, `changes_requested`), never a document.
MAX_VERDICT = 64

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
#: A fence opens a line, or a list item's first line.
_FENCE = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)])\s+)?(```|~~~)")


def is_a_verdict(name: str) -> bool:
    return name == "verdict" or name.endswith("_verdict")


def is_a_review(name: str) -> bool:
    return name == "review_markdown" or name.endswith("_review_markdown")


def suggestions_of(markdown: str) -> str | None:
    """The body of a review's `Suggestions` section, up to the next heading of its level or above; `None`
    when the review has none, or an empty one. A heading inside a fenced block is text, not a section."""
    body: list[str] | None = None
    level = 0
    fenced = False
    for line in markdown.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        heading = None if fenced else _HEADING.match(line)
        if body is None:
            if heading and heading.group(2).strip().rstrip(":").casefold() == SUGGESTIONS:
                body, level = [], len(heading.group(1))
            continue
        if heading and len(heading.group(1)) <= level:
            break
        body.append(line)
    text = "\n".join(body or []).strip()
    if not text:
        return None
    return text if len(text) <= MAX_SUGGESTIONS else text[: MAX_SUGGESTIONS - 1].rstrip() + "…"


def approves_a_pull_request(workflow: Workflow, transition_id: str | None) -> bool:
    """The step leaves a state a pull request was opened into (`does: open_pr`, or a stored workflow's `pr_`
    state): its person approves the change, not another move."""
    step = next((t for t in workflow.transitions if t.key == transition_id), None) if transition_id else None
    if step is None:
        return False
    return any(t.to == step.from_ and transition_effect(t) == "open_pr" for t in workflow.transitions)


async def change_brief(session: Any, item: WorkItem, transition_id: str | None) -> dict[str, Any] | None:
    """The brief of a pull request approval, or `None` for any other step or when the steps wrote nothing."""
    workflow = workflow_model(await work_item_workflow(session, item))
    if not approves_a_pull_request(workflow, transition_id):
        return None
    actors = {t.key: t.by for t in workflow.transitions}
    levels = await step_values(session, item.id, ["risk", "size"], since=item.recurred_at)
    brief: dict[str, Any] = {}
    for name in ("risk", "size"):
        value = levels.get(name) or getattr(item, name, None)
        if isinstance(value, str) and value:
            brief[name] = value
    verdicts: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []
    for row, step in await _latest_by_step(session, item):
        who = {"step": step, "by": row.agent_slug or actors.get(step or "") or row.stage, "output": row.name}
        if is_a_verdict(row.name) and isinstance(row.content, str) and 0 < len(row.content) <= MAX_VERDICT:
            verdicts.append({**who, "value": row.content.strip()})
        elif is_a_review(row.name) and isinstance(row.content, str):
            text = suggestions_of(row.content)
            if text is not None:
                suggestions.append({**who, "text": text})
    if verdicts:
        brief["verdicts"] = verdicts
    if suggestions:
        brief["suggestions"] = suggestions
    return brief or None


async def _latest_by_step(session: Any, item: WorkItem) -> list[tuple[ArtifactRecord, str | None]]:
    """The latest inline revision of each verdict and review, per step that produced it, in the order the
    steps first produced them; a revision whose bytes no longer hash to its digest is left out."""
    query = (
        select(ArtifactRecord, Run.transition_id)
        .join(Run, Run.id == ArtifactRecord.run_id)
        .where(
            ArtifactRecord.work_item_id == item.id,
            ArtifactRecord.storage_key.is_(None),
            Run.work_item_id == item.id,
        )
        .order_by(ArtifactRecord.created_at, ArtifactRecord.version)
    )
    if item.recurred_at is not None:
        query = query.where(ArtifactRecord.created_at >= item.recurred_at)
    latest: dict[tuple[str, str | None], ArtifactRecord] = {}
    for row, step in (await session.execute(query)).all():
        if not (is_a_verdict(row.name) or is_a_review(row.name)):
            continue
        if artifact_digest(inline_bytes(row.content)) != row.digest:
            continue
        key = (row.name, step)
        if key in latest and latest[key].version > row.version:
            continue
        latest[key] = row  # dict order keeps the first appearance; the value moves to the latest
    return [(row, step) for (_, step), row in latest.items()]
