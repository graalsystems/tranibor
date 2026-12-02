# SPDX-License-Identifier: Apache-2.0
"""How a reasoning effort reaches a provider (ADR 0255).

The scale is the platform's (`auto`, `low`, `medium`, `high`, `max`); the provider's parameter is
found here and nowhere else. Every number below is a starting point, tuned in this file and not in the
ADR. A call is written by `apply_to_body`, which says what it sent so that the run can record it.

The wire is the shape of the request the gateway receives, not the provider behind it: the runner's tool
loop speaks `chat`, a hosted container or a coding agent may speak any of the four.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

Wire = Literal["chat", "responses", "messages", "gemini"]

LEVELS: tuple[str, ...] = ("low", "medium", "high", "max")

#: ADR 0255 §5: the output tokens a reservation expects per turn, times this factor, so a stage asked to
#: think harder is not started with a key that cannot pay for it. Not measured yet (see the status row).
BUDGET_FACTORS: dict[str, float] = {"low": 1.0, "medium": 1.5, "high": 2.5, "max": 4.0}

#: Anthropic models before the 4.6 generation: `thinking.budget_tokens` (always below `max_tokens`).
ANTHROPIC_BUDGET_TOKENS: dict[str, int] = {"low": 1_024, "medium": 4_096, "high": 16_384, "max": 32_768}
#: Anthropic refuses a budget below this.
ANTHROPIC_MIN_BUDGET = 1_024

#: Gemini 2.5 (and any model that takes a budget): `thinkingConfig.thinkingBudget`. `max` is the
#: model's maximum, 32,768 for a `pro` and 24,576 for the others.
GEMINI_BUDGET_TOKENS: dict[str, int] = {"low": 1_024, "medium": 8_192, "high": 24_576}
GEMINI_MAX_BUDGET = {"pro": 32_768, "other": 24_576}
#: Gemini 3: `thinkingConfig.thinkingLevel`. A `pro` takes `low` and `high` only, so `medium` is `high`.
GEMINI_LEVELS_FLASH: dict[str, str] = {"low": "low", "medium": "medium", "high": "high", "max": "high"}
GEMINI_LEVELS_PRO: dict[str, str] = {"low": "low", "medium": "high", "high": "high", "max": "high"}

#: What a provider that has no level above `high` gets for `max`.
HIGHEST_COMMON: dict[str, str] = {"low": "low", "medium": "medium", "high": "high", "max": "high"}

#: OpenAI models that take `xhigh` (GPT-5.2 and later, the codex-max line).
_XHIGH = re.compile(r"gpt-5\.(?:[2-9]|\d{2,})|codex-max")
#: `claude-<family>-<major>-<minor>` or `claude-<family>-<major>`, with or without a date or a vendor prefix.
_CLAUDE = re.compile(r"claude-(?:opus|sonnet|haiku)-(\d+)(?:-(\d{1,2})(?!\d))?")
#: Claude's older naming (`claude-3-5-sonnet`): a budget model.
_CLAUDE_OLD = re.compile(r"claude-(?:\d)")

NOTE_NO_REASONING = "model_without_reasoning"
NOTE_NO_BACKEND = "backend_without_effort"


@dataclass(frozen=True, slots=True)
class EffortDecision:
    """What a run asked for and what it applies: `applied` is `auto` when the model cannot reason."""

    requested: str
    applied: str
    note: str | None = None


def resolve(requested: str | None, *, supports_reasoning: bool | None) -> EffortDecision:
    """ADR 0255 §2 and §4. A model the gateway says does not reason runs at `auto`, and says why; an
    unknown (`None`) is not held against the request."""
    wanted = requested or "auto"
    if wanted == "auto":
        return EffortDecision("auto", "auto")
    if supports_reasoning is False:
        return EffortDecision(wanted, "auto", NOTE_NO_REASONING)
    return EffortDecision(wanted, wanted)


def inherit(step: str | None, version: str | None) -> str | None:
    """The step's effort wins over the agent version's; absent on both is `auto` (ADR 0255 §2)."""
    return step or version


def family(model: str) -> str:
    """`openai`, `anthropic`, `gemini`, `openrouter` or `other`, from the model's name."""
    name = model.lower()
    if name.startswith("openrouter/"):
        return "openrouter"
    if "claude" in name or name.startswith("anthropic/"):
        return "anthropic"
    if "gemini" in name or name.startswith(("vertex_ai/", "google/")):
        return "gemini"
    if name.startswith(("openai/", "azure/", "o1", "o3", "o4")) or "gpt-" in name:
        return "openai"
    return "other"


def _claude_takes_a_level(model: str) -> bool:
    """Claude 4.6 and later take `output_config.effort` with adaptive thinking; before, a token budget. A
    name that cannot be read is taken as current, the family's default (ADR 0255 §3)."""
    name = model.lower()
    if _CLAUDE_OLD.search(name):
        return False
    found = _CLAUDE.search(name)
    if found is None:
        return True
    major, minor = int(found.group(1)), int(found.group(2) or 0)
    return (major, minor) >= (4, 6)


def apply_to_body(body: dict[str, Any], effort: str | None, model: str, wire: Wire) -> str | None:
    """Writes the provider's parameter for `effort` into the request `body`. Returns what was sent
    (`reasoning_effort=high`, `thinking.budget_tokens=16384`), or `None` when nothing was: `auto`, or
    a wire the provider family has no parameter for. The caller's own value is replaced: the run's
    effort is the platform's decision."""
    if effort not in LEVELS:
        return None
    fam = family(model)
    if wire == "gemini":
        return _gemini(body, effort, model)
    if wire == "messages":
        return _messages(body, effort, model)
    if wire == "responses":
        held = body.get("reasoning")
        reasoning: dict[str, Any] = held if isinstance(held, dict) else {}
        level = openai_level(effort, model)
        body["reasoning"] = {**reasoning, "effort": level}
        return f"reasoning.effort={level}"
    # chat completions
    if fam == "openrouter":
        level = HIGHEST_COMMON[effort]
        body["reasoning"] = {"effort": level}
        return f"reasoning.effort={level}"
    level = openai_level(effort, model) if fam in ("openai", "other") else HIGHEST_COMMON[effort]
    body["reasoning_effort"] = level
    return f"reasoning_effort={level}"


def openai_level(effort: str, model: str) -> str:
    if effort == "max":
        return "xhigh" if _XHIGH.search(model.lower()) else "high"
    return effort


def _messages(body: dict[str, Any], effort: str, model: str) -> str | None:
    if family(model) == "anthropic" and _claude_takes_a_level(model):
        held = body.get("output_config")
        config: dict[str, Any] = held if isinstance(held, dict) else {}
        body["output_config"] = {**config, "effort": effort}
        body["thinking"] = {"type": "adaptive"}
        return f"output_config.effort={effort}"
    budget = ANTHROPIC_BUDGET_TOKENS[effort]
    limit = body.get("max_tokens")
    if isinstance(limit, int):
        budget = min(budget, limit - 1)
    if budget < ANTHROPIC_MIN_BUDGET:
        return None  # `max_tokens` leaves no room for a thinking budget: the call keeps its own
    body["thinking"] = {"type": "enabled", "budget_tokens": budget}
    # Anthropic refuses sampling parameters other than the default while it thinks.
    for sampling in ("temperature", "top_p", "top_k"):
        body.pop(sampling, None)
    return f"thinking.budget_tokens={budget}"


def _gemini(body: dict[str, Any], effort: str, model: str) -> str:
    name = model.lower()
    generation = body.get("generationConfig")
    config = generation if isinstance(generation, dict) else {}
    thinking = config.get("thinkingConfig")
    thinking = dict(thinking) if isinstance(thinking, dict) else {}
    pro = "pro" in name
    if "gemini-3" in name:
        level = (GEMINI_LEVELS_PRO if pro else GEMINI_LEVELS_FLASH)[effort]
        thinking.pop("thinkingBudget", None)
        thinking["thinkingLevel"] = level
        sent = f"thinkingConfig.thinkingLevel={level}"
    else:
        budget = (
            GEMINI_MAX_BUDGET["pro" if pro else "other"] if effort == "max" else GEMINI_BUDGET_TOKENS[effort]
        )
        thinking.pop("thinkingLevel", None)
        thinking["thinkingBudget"] = budget
        sent = f"thinkingConfig.thinkingBudget={budget}"
    body["generationConfig"] = {**config, "thinkingConfig": thinking}
    return sent
