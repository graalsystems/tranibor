# SPDX-License-Identifier: Apache-2.0
"""Where a transition's `when` reads its values (S101-06, ADR 0331).

ADR 0106 had `when` read the outputs of the work item's last stage only. A workflow could not route its
pull request on the triage's `risk` once the review had run after it. A `when` now reads, for each name:

1. **the last stage's answer**, for a name its step declares (`outputs`, or a decision's questions) or that
   it wrote: a step that declares an output and stays silent still takes the default, never a branch an
   earlier answer of the same name would choose (ADR 0106 §3);
2. otherwise **the work item's value**: the latest revision of the output of that name a step of the work
   item produced in its current pass, when it is a single value (text, number, boolean);
3. a name found in neither never matches, as before.

Pure functions: the interpreter asks for the work item's values only when (2) has a name to read, so a
workflow whose `when` reads only its last stage's answer selects exactly as before, with no new command.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from tranibor_contracts import Transition

#: The longest text a `when` reads from the work item's values: a level, a verdict, a size. A longer text
#: (a review, a specification) is not a value a transition chooses on, and is never carried.
MAX_TEXT_VALUE = 200


def when_names(transitions: Iterable[Transition]) -> list[str]:
    """The output names the `when` of these transitions read, in order, each once."""
    return list(dict.fromkeys(name for t in transitions for name in t.when or {}))


def item_values_needed(
    transitions: Iterable[Transition],
    declared: Collection[str],
    last_outputs: Mapping[str, Any] | None,
) -> list[str]:
    """The names a `when` of these transitions reads that the last stage's answer does not hold: neither
    declared by its step nor written by it. Empty when every name is the last stage's (ADR 0106)."""
    written = last_outputs or {}
    return [name for name in when_names(transitions) if name not in declared and name not in written]


def when_values(
    last_outputs: Mapping[str, Any] | None, item_values: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    """The values a `when` reads: the work item's, under the last stage's answer, which wins on a name both
    hold. The caller asks the work item only for names the last stage does not declare."""
    values = {name: value for name, value in (item_values or {}).items() if is_a_when_value(value)}
    values.update(last_outputs or {})
    return values or None


def is_a_when_value(value: Any) -> bool:
    """A value a `when` compares: a boolean, a finite number, or a short text (`MAX_TEXT_VALUE`)."""
    if isinstance(value, bool):
        return True
    if isinstance(value, int | float):
        return math.isfinite(value)
    return isinstance(value, str) and 0 < len(value.strip()) <= MAX_TEXT_VALUE
