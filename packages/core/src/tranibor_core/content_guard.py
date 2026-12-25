# SPDX-License-Identifier: Apache-2.0
"""Content guardrails that read text (ADR 0257 section 7, S91-26): personal data, moderation, denied
topics, grounding.

The contract (`tranibor_contracts.permissions.ContentPolicy`) says what a person wrote; this module is the
checks. Pure and stdlib only, so the gateway's copy, the API and the orchestrator run the same code.

- `merge_content` puts the three levels together: every key is a floor, the strictest mode wins, lists are
  united, a moderation threshold goes down and a grounding score goes up.
- `detect_pii` / `mask_pii` read text for the types that have a checkable shape: an email, a phone number, an
  IBAN (mod 97), a card number (Luhn), a French social security number (its key) or a US one. `address` and
  `name` have no shape a pattern can tell from prose: they are **not detected here**, and `undetectable`
  says so, so the console can warn instead of promising.
- `grounding_score` is lexical: the share of an answer's content words that a returned passage holds. It
  catches an answer that says what no passage says; it does not understand a paraphrase.
- `ContentJudge` is the port of the small model that judges moderation and denied topics. Without one a
  `block` fails closed and a `warn` fails open and says so (ADR 0257 section 7): every text would be stopped,
  or none, so the API refuses to store such a check (`unjudged`, section 8).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final, Protocol

from tranibor_contracts.permissions import (
    MODE_ORDER,
    ContentPolicy,
    DeniedTopicsGuard,
    GroundingGuard,
    ModerationGuard,
    PiiGuard,
)

from tranibor_core.llm_guardrail import DETECTABLE, UNDETECTABLE, PiiFinding, detect_pii, mask_pii
from tranibor_core.production import FAKES_VARIABLE, fakes_on

__all__ = ["DETECTABLE", "UNDETECTABLE", "PiiFinding", "detect_pii", "mask_pii"]


def undetectable(types: Iterable[str]) -> list[str]:
    return [t for t in types if t in UNDETECTABLE]


# ── merging the levels ─────────────────────────────────────────────────────────────────────────


def _stricter(a: str | None, b: str | None) -> str | None:
    if a is None or b is None:
        return a if b is None else b
    return a if MODE_ORDER[a] >= MODE_ORDER[b] else b


def _united(a: Iterable[str], b: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for item in [*a, *b]:
        seen.setdefault(item, None)
    return list(seen)


def _merge_two(low: ContentPolicy | None, high: ContentPolicy | None) -> ContentPolicy | None:
    """`low` is a level below `high`: it can only raise what `high` already says."""
    if low is None or high is None:
        return low or high
    pii = high.pii
    if low.pii is not None:
        pii = (
            low.pii
            if pii is None
            else PiiGuard(
                mode=_stricter(pii.mode, low.pii.mode),
                types=_united(pii.types, low.pii.types),
            )
        )
    moderation = high.moderation
    if low.moderation is not None:
        moderation = (
            low.moderation
            if moderation is None
            else ModerationGuard(
                mode=_stricter(moderation.mode, low.moderation.mode),
                categories=_united(moderation.categories, low.moderation.categories),
                threshold=min(moderation.threshold, low.moderation.threshold),
            )
        )
    topics = high.denied_topics
    if low.denied_topics is not None:
        topics = (
            low.denied_topics
            if topics is None
            else DeniedTopicsGuard(
                mode=_stricter(topics.mode, low.denied_topics.mode),
                topics=_united(topics.topics, low.denied_topics.topics),
            )
        )
    grounding = high.grounding
    if low.grounding is not None:
        grounding = (
            low.grounding
            if grounding is None
            else GroundingGuard(
                mode=_stricter(grounding.mode, low.grounding.mode),
                min_score=max(grounding.min_score, low.grounding.min_score),
            )
        )
    return ContentPolicy(
        injection=_stricter(high.injection, low.injection),
        secrets=_stricter(high.secrets, low.secrets),
        pii=pii,
        moderation=moderation,
        denied_topics=topics,
        grounding=grounding,
    )


def merge_content(*levels: ContentPolicy | None) -> ContentPolicy:
    """The organisation's ceiling first, then the project, then the agent: each only raises."""
    merged: ContentPolicy | None = None
    for level in levels:
        merged = _merge_two(level, merged)
    return merged or ContentPolicy()


# ── grounding ──────────────────────────────────────────────────────────────────────────────────

_WORD = re.compile(r"[^\W_]{4,}", re.UNICODE)


def grounding_score(answer: str, passages: Iterable[str]) -> float | None:
    """The share of the answer's content words (4 letters or more) that some passage holds, in [0, 1].
    `None` when the answer has none to check (a greeting, a number)."""
    words = {w.lower() for w in _WORD.findall(answer)}
    if not words:
        return None
    held = {w.lower() for passage in passages for w in _WORD.findall(passage)}
    return len(words & held) / len(words)


# ── the judging model ──────────────────────────────────────────────────────────────────────────


class JudgeUnavailable(Exception):  # noqa: N818 - a named refusal, handled by the guard
    """The judging model could not answer: under `block` the request stops, under `warn` it goes on."""


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the judge found in one text: the moderation categories above the threshold, the denied topics
    the text is about."""

    categories: tuple[str, ...] = ()
    topics: tuple[str, ...] = ()


class ContentJudge(Protocol):
    async def judge(
        self, text: str, *, categories: list[str], threshold: float, topics: list[str]
    ) -> Verdict: ...


#: The deployment's judge: `off` (the default), `http` with `<name>_URL`, or `fake` under the fakes.
JUDGE_VARIABLE: Final = "TRANIBOR_CONTENT_JUDGE"


def judge_is_set(env: Mapping[str, str]) -> bool:
    """Whether the deployment names a judge that can be called. An incomplete setting is not one: a call
    through it is `JudgeUnavailable`."""
    kind = env.get(JUDGE_VARIABLE, "").strip().lower()
    if kind == "http":
        return bool(env.get(f"{JUDGE_VARIABLE}_URL", "").strip())
    return kind == "fake" and fakes_on(env.get(FAKES_VARIABLE))


def _asks_moderation(content: ContentPolicy) -> bool:
    m = content.moderation
    return m is not None and m.mode not in (None, "off") and bool(m.categories)


def _asks_topics(content: ContentPolicy) -> bool:
    t = content.denied_topics
    return t is not None and t.mode not in (None, "off") and bool(t.topics)


def unjudged(content: ContentPolicy | None, env: Mapping[str, str]) -> list[str]:
    """The checks of `content` that need a judge this deployment does not have. Written anyway, `block`
    would stop every text and `warn` would flag every text."""
    if content is None or judge_is_set(env):
        return []
    asked = {"moderation": _asks_moderation(content), "denied_topics": _asks_topics(content)}
    return [name for name, on in asked.items() if on]


def pii_metadata(content: ContentPolicy) -> str | None:
    """The gateway key's `choregos_llm_pii` value for this policy, `None` when it asks for none."""
    pii = content.pii
    if pii is None or pii.mode == "off":
        return None
    types = [t for t in pii.types if t in DETECTABLE]
    return f"{pii.mode}:{','.join(types)}" if types else None


# ── running the checks ─────────────────────────────────────────────────────────────────────────

#: Where a check runs (ADR 0257 §7): the model gateway, the orchestrator, the API's tool results.
POINTS: Final = ("gateway", "orchestrator", "api")


@dataclass(frozen=True, slots=True)
class Check:
    """One guard that looked at one text: the security event's content. Never the text itself."""

    guard: str  # pii | moderation | denied_topics | grounding
    outcome: str  # ok | masked | warned | blocked
    detail: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return {"guard": self.guard, "outcome": self.outcome, **self.detail}


@dataclass(frozen=True, slots=True)
class Outcome:
    text: str
    checks: tuple[Check, ...]

    @property
    def blocked(self) -> bool:
        return any(c.outcome == "blocked" for c in self.checks)

    @property
    def noteworthy(self) -> tuple[Check, ...]:
        """What is worth an event: everything but a guard that found nothing."""
        return tuple(c for c in self.checks if c.outcome != "ok")


async def run_checks(
    policy: ContentPolicy, text: str, *, judge: ContentJudge | None, passages: list[str] | None = None
) -> Outcome:
    """The text-reading guards of `policy` over `text`.

    `passages` is what the run's `knowledge_search` returned: given (even empty) it asks for the grounding
    check, `None` skips it. A `block` fails closed when the judge is absent or down; a `warn` fails open
    and says so."""
    checks: list[Check] = []
    pii = policy.pii
    if pii is not None and pii.mode != "off" and pii.types:
        blind = undetectable(pii.types)
        extra: dict[str, object] = {"not_detected": blind} if blind else {}
        found = detect_pii(text, pii.types)
        if not found:
            checks.append(Check("pii", "ok", extra))
        elif pii.mode == "mask":
            text, counts = mask_pii(text, pii.types)
            checks.append(Check("pii", "masked", {"found": counts, **extra}))
        else:
            counts = {}
            for f in found:
                counts[f.type] = counts.get(f.type, 0) + 1
            checks.append(Check("pii", "blocked", {"found": counts, **extra}))
    checks += await _judged(policy, text, judge)
    g = policy.grounding
    if g is not None and g.mode != "off" and passages is not None:
        score = grounding_score(text, passages)
        if score is None or score >= g.min_score:
            checks.append(Check("grounding", "ok", {"score": score}))
        else:
            checks.append(
                Check(
                    "grounding",
                    "blocked" if g.mode == "block" else "warned",
                    {"score": round(score, 2), "min": g.min_score},
                )
            )
    return Outcome(text, tuple(checks))


async def _judged(policy: ContentPolicy, text: str, judge: ContentJudge | None) -> list[Check]:
    m, t = policy.moderation, policy.denied_topics
    asked_m, asked_t = _asks_moderation(policy), _asks_topics(policy)
    if not (asked_m or asked_t):
        return []
    assert m is not None or t is not None
    verdict: Verdict | None = None
    why = f"no judge is configured ({JUDGE_VARIABLE})"
    if judge is not None:
        try:
            verdict = await judge.judge(
                text,
                categories=list(m.categories) if m is not None and asked_m else [],
                threshold=m.threshold if m is not None else 0.5,
                topics=list(t.topics) if t is not None and asked_t else [],
            )
        except JudgeUnavailable as exc:
            why = str(exc)
    checks: list[Check] = []
    for guard, mode, asked, hits in (
        ("moderation", m.mode if m else "off", asked_m, verdict.categories if verdict else ()),
        ("denied_topics", t.mode if t else "off", asked_t, verdict.topics if verdict else ()),
    ):
        if not asked:
            continue
        if verdict is None:
            # Fail closed under block, open under warn: either way it is said.
            checks.append(
                Check(guard, "blocked" if mode == "block" else "warned", {"judge_unavailable": why})
            )
        elif hits:
            checks.append(Check(guard, "blocked" if mode == "block" else "warned", {"hits": list(hits)}))
        else:
            checks.append(Check(guard, "ok", {}))
    return checks
