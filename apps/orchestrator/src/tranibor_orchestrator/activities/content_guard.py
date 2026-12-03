# SPDX-License-Identifier: Apache-2.0
"""The content guards of the orchestrator's run point (ADR 0257 §7, S91-26).

Three moments: what an agent is about to read (`guard_input`: personal data, moderation, denied topics),
what it answered (`guard_output`: those, plus grounding), and the key its calls go through (the gateway
masks or blocks personal data for that key, `pii_metadata`). Each check that found something is a security
event, never carrying the text. A `block` fails the step without a retry; a `warn` goes on.
"""

from __future__ import annotations

import os
from typing import Any

import structlog
from sqlalchemy import select
from tranibor_api.db.models import Event
from tranibor_api.services import persist_event
from tranibor_contracts import EventType
from tranibor_contracts.permissions import ContentPolicy
from tranibor_core.content_guard import (
    ContentJudge,
    JudgeUnavailable,
    Outcome,
    merge_content,
    pii_metadata,
    run_checks,
)
from tranibor_core.llm_guardrail import PII_METADATA_KEY

from .base import db

log = structlog.get_logger()

JUDGE_VARIABLE = "TRANIBOR_CONTENT_JUDGE"
#: The type of the row `remember_passages` writes: what a run's `knowledge_search` returned, for grounding.
PASSAGES_EVENT = "tranibor.run.knowledge_passages"
_override: list[ContentJudge | None] = [None]


def set_judge(judge: ContentJudge | None) -> None:
    _override[0] = judge


def judge_from_environment() -> ContentJudge | None:
    """The configured judge, `None` when off. A setting that cannot be honoured raises `JudgeUnavailable`:
    a judge that was asked for and cannot answer is not one that is silently off."""
    if _override[0] is not None:
        return _override[0]
    from tranibor_adapters.content_judge import DEFAULT_PATH, DEFAULT_TIMEOUT_S, HttpContentJudge
    from tranibor_adapters.fakes.content_judge import FakeContentJudge
    from tranibor_core.production import FAKES_VARIABLE, fakes_on

    env = os.environ
    kind = env.get(JUDGE_VARIABLE, "off").strip().lower() or "off"
    if kind == "off":
        return None
    if kind == "fake":
        if not fakes_on(env.get(FAKES_VARIABLE)):
            raise JudgeUnavailable(f"{JUDGE_VARIABLE}=fake needs TRANIBOR_FAKES")
        return FakeContentJudge()
    if kind == "http":
        url = env.get(f"{JUDGE_VARIABLE}_URL", "").strip()
        if not url:
            raise JudgeUnavailable(f"{JUDGE_VARIABLE}=http needs {JUDGE_VARIABLE}_URL")
        try:
            return HttpContentJudge(
                url,
                token=env.get(f"{JUDGE_VARIABLE}_TOKEN") or None,
                path=env.get(f"{JUDGE_VARIABLE}_PATH", DEFAULT_PATH),
                timeout_s=float(env.get(f"{JUDGE_VARIABLE}_TIMEOUT_S", DEFAULT_TIMEOUT_S)),
            )
        except ValueError as exc:
            raise JudgeUnavailable(f"{JUDGE_VARIABLE}_*: a number was expected") from exc
    raise JudgeUnavailable(f"{JUDGE_VARIABLE}={kind!r}: expected off, http or fake")


def effective_content(bundle: Any, agent: Any | None = None) -> ContentPolicy:
    """The floors that hold for a run: the organisation's, the project's (the bundle's policy is already
    clamped to the ceiling) and the agent version's, each only raising the last."""
    spec = getattr(agent, "spec", None)
    return merge_content(getattr(bundle.policy, "content", None), getattr(spec, "content", None))


def with_pii_metadata(metadata: dict[str, Any], content: ContentPolicy) -> dict[str, Any]:
    value = pii_metadata(content)
    return {**metadata, PII_METADATA_KEY: value} if value else metadata


async def _checked(content: ContentPolicy, text: str, passages: list[str] | None) -> Outcome:
    """The checks over `text`; a judge that is misconfigured answers as one that is down."""
    try:
        judge = judge_from_environment()
    except JudgeUnavailable as exc:
        log.warning("content_judge_misconfigured", reason=str(exc))
        judge = _Down(str(exc))
    return await run_checks(content, text, judge=judge, passages=passages)


class _Down:
    def __init__(self, reason: str) -> None:
        self.reason = reason

    async def judge(self, text: str, *, categories: list[str], threshold: float, topics: list[str]) -> Any:
        raise JudgeUnavailable(self.reason)


async def _record(
    bundle: Any, item: Any, run_id: str, stage: str, point: str, source: str, outcome: Outcome
) -> None:
    if not outcome.noteworthy:
        return
    # Its own transaction: a block raises right after and the step's session is rolled back with it.
    async with db() as journal:
        await persist_event(
            journal,
            EventType.SECURITY_CONTENT_CHECKED,
            project_id=bundle.project.id,
            work_item_id=item.id,
            project_slug=bundle.slug,
            subject=item.tracker_key,
            run_id=run_id,
            stage=stage,
            point=point,
            where=source,
            checks=[c.to_dict() for c in outcome.noteworthy],
        )


def _stop(point: str, outcome: Outcome) -> Exception:
    from temporalio.exceptions import ApplicationError

    what = ", ".join(f"{c.guard}" for c in outcome.checks if c.outcome == "blocked")
    return ApplicationError(
        f"content guard blocked the {point} ({what}) — policy content: block; "
        "read the work item's security events",
        type="content_blocked",
        non_retryable=True,
    )


async def guard_input(
    bundle: Any, item: Any, run_id: str, stage: str, agent: Any, sources: dict[str, str]
) -> None:
    """What the agent is about to read, under the floors. Masking is the gateway's (it sees the request
    that really leaves); here a `block` stops the step before any run and a `warn` is recorded."""
    content = effective_content(bundle, agent)
    if not (content.pii or content.moderation or content.denied_topics):
        return
    for name, text in sources.items():
        if not text:
            continue
        # `mask` is not applied here: the text is judged, not rewritten.
        probe = content.model_copy(update={"grounding": None})
        if probe.pii is not None and probe.pii.mode == "mask":
            probe = probe.model_copy(update={"pii": probe.pii.model_copy(update={"mode": "off"})})
        outcome = await _checked(probe, text, None)
        await _record(bundle, item, run_id, stage, "orchestrator.input", name, outcome)
        if outcome.blocked:
            raise _stop("input", outcome)


async def passages_of(session: Any, run_id: str) -> list[str] | None:
    """What the run's `knowledge_search` returned, `None` when it never searched."""
    rows = (
        (await session.execute(select(Event).where(Event.type == PASSAGES_EVENT, Event.subject == run_id)))
        .scalars()
        .all()
    )
    if not rows:
        return None
    return [str(p) for row in rows for p in (row.payload or {}).get("passages", [])]


async def guard_output(
    session: Any, bundle: Any, item: Any, run: Any, agent: Any, text: str
) -> tuple[str, bool, str | None]:
    """The answer, under the floors: `(text, blocked, why)`. Personal data is masked in the returned text
    under `mask`; a block says which guard. Grounding is asked only when the agent searched."""
    content = effective_content(bundle, agent)
    if not (content.pii or content.moderation or content.denied_topics or content.grounding):
        return text, False, None
    outcome = await _checked(content, text, await passages_of(session, run.id))
    await _record(bundle, item, run.id, run.stage_role, "orchestrator.output", "answer", outcome)
    if outcome.blocked:
        return text, True, ", ".join(c.guard for c in outcome.checks if c.outcome == "blocked")
    return outcome.text, False, None
