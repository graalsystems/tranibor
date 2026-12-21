# SPDX-License-Identifier: Apache-2.0
"""What a run's `gate.outcome` journal lines say of the guarantees that refused it.

One pure reducer, read by the orchestrator (what the next attempt must change, ADR 0329) and by the API
(what a person taking a work item over must know, ADR 0344 §8), so that both read the same verdicts
without the API importing the orchestrator.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

#: The most `detail` characters of one refusal.
DETAIL_MAX_CHARS = 1_000
#: The most annotations of one refusal.
ANNOTATIONS_MAX = 20


@dataclass(frozen=True, slots=True)
class Refusal:
    """A guarantee whose last verdict on the run was a refusal."""

    name: str
    detail: str
    annotations: list[str]


def refusals(
    payloads: Iterable[Any], *, detail_max: int = DETAIL_MAX_CHARS, annotations_max: int = ANNOTATIONS_MAX
) -> list[Refusal]:
    """The guarantees whose last verdict was a refusal, from the payloads of the run's `gate.outcome`
    lines, oldest first.

    A guarantee judged again once a pending one resolved is read at its last line; a pending verdict is no
    refusal. A payload that is not a mapping or names no guarantee is skipped."""
    last: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        if isinstance(payload, dict) and payload.get("name"):
            last[str(payload["name"])] = payload
    return [
        Refusal(
            name=name,
            detail=str(payload.get("detail") or "")[:detail_max],
            annotations=[str(a) for a in (payload.get("annotations") or [])][:annotations_max],
        )
        for name, payload in last.items()
        if not payload.get("passed") and not payload.get("pending")
    ]


__all__ = ["ANNOTATIONS_MAX", "DETAIL_MAX_CHARS", "Refusal", "refusals"]
