# SPDX-License-Identifier: Apache-2.0
"""The outputs the platform measures on a step, which a transition's `when` reads (ADR 0329 §1).

ADR 0106 lets a workflow choose its next step from what an agent answered. Some answers must not be the
agent's word: which kinds of file its own commits changed. The runner measures them from git and writes
them as measured facts (`evidence.facts`, named in `evidence.measured`, ADR 0045); this module hands them to
`when` as outputs of the step, beside the ones the agent wrote. A value an agent wrote under one of these
names is dropped, and a fact the runner did not mark as measured is not read: an agent can neither forge
nor suppress them. A step without a repository, or run by a runner older than ADR 0329, measures nothing,
and a `when` on them never matches: the work item takes the default transition.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from tranibor_contracts import StageResult
from tranibor_contracts.delivery import CHANGED_OUTPUTS

#: The outputs of a step that only the platform writes (ADR 0329 §1).
MEASURED_OUTPUTS: tuple[str, ...] = CHANGED_OUTPUTS


def outputs_with_measured(
    outputs: Mapping[str, Any] | None,
    facts: Mapping[str, Any] | None,
    measured: Iterable[str] | None,
) -> dict[str, Any] | None:
    """The outputs a transition's `when` reads: what the agent wrote, without the measured names, plus the
    measured facts of those names that the runner marked as measured. `None` when nothing is left."""
    kept = {name: value for name, value in (outputs or {}).items() if value is not None}
    for name in MEASURED_OUTPUTS:
        kept.pop(name, None)
    marked = set(measured or ())
    for name in MEASURED_OUTPUTS:
        value = (facts or {}).get(name)
        if f"facts.{name}" in marked and isinstance(value, bool):
            kept[name] = value
    return kept or None


def stage_outputs(result: StageResult) -> dict[str, Any] | None:
    """`outputs_with_measured` for a stage's result."""
    return outputs_with_measured(
        result.outputs.model_dump(mode="json", exclude_none=True),
        result.evidence.facts,
        result.evidence.measured,
    )


def stored_outputs(result: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """`outputs_with_measured` for a result as a run's row stores it (`Run.result`, a JSON document)."""
    if not isinstance(result, Mapping):
        return None
    outputs = result.get("outputs")
    evidence = result.get("evidence")
    evidence = evidence if isinstance(evidence, Mapping) else {}
    facts = evidence.get("facts")
    measured = evidence.get("measured")
    return outputs_with_measured(
        outputs if isinstance(outputs, Mapping) else None,
        facts if isinstance(facts, Mapping) else None,
        [str(name) for name in measured] if isinstance(measured, list) else None,
    )


def carries_measured_outputs(result: StageResult) -> bool:
    """Whether a result names a measured output at all: measured by the runner, or written by its agent.
    Only such a result is read differently from before ADR 0329 (the interpreter's marker)."""
    written = result.outputs.model_dump(exclude_none=True)
    return any(name in written or result.evidence.is_measured(name) for name in MEASURED_OUTPUTS)


__all__ = [
    "MEASURED_OUTPUTS",
    "carries_measured_outputs",
    "outputs_with_measured",
    "stage_outputs",
    "stored_outputs",
]
