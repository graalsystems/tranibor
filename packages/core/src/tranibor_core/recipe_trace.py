# SPDX-License-Identifier: Apache-2.0
"""A recipe's run keeps its trace (ADR 0341 §1, S102-16): what the API, the job and the house assistant share.

A recipe's run (ADR 0334) keeps, beside its outputs and under their access and retention:

- **each tool call's result**, as the API answered the script through the tool bridge: the operation, its
  arguments and its result, masked (`masked`), at most `MAX_CALL_BYTES` of a call's result and
  `MAX_RUN_BYTES` of a run's, a result over either kept as its beginning (a call) or not kept (a run), and
  said so (`CUT_CALL`, `CUT_RUN`). The API writes one entry per call (`trace_entry`);
- **the lines its script printed**, whether it succeeded or failed: the tail of its standard output, at most
  `PRINTED_CHARS` characters, as the job already kept the tail of a failed script's output;
- **its figures**, when the script writes `out/figures.json` (`FIGURES_FILE`): one entry per figure its
  document shows, `{"<name>": {"value": ..., "unit": "...", "from": [...]}}`, the inputs it was computed from
  in `from` (a call's position in the trace, or a sentence that names a file, a column, a parameter). It is
  not a file the make delivers: never a version of the person's artifact. A file that is not that shape is
  refused with a sentence (`figures_problem`), and the run is not failed for it.

The job (`tranibor_make`, which imports nothing of the workspace) checks the figures by the same rules and the
same bounds (its tests hold the two to agree); the API reads them back through `figures_of`, never trusting
the job's word for their shape.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Any, Final, Literal

from .redaction import REDACTED, redact

#: The file of `out/` a script writes its figures in.
FIGURES_FILE: Final = "figures.json"
#: The bounds of `figures.json`: its size, its figures, a name, a text value, a unit, the inputs of one.
MAX_FIGURES_BYTES: Final = 64 * 1024
MAX_FIGURES: Final = 100
MAX_FIGURE_NAME: Final = 128
MAX_FIGURE_TEXT: Final = 200
MAX_UNIT: Final = 32
MAX_FROM: Final = 20
MAX_FROM_TEXT: Final = 300
#: The most of a script's standard output a run keeps, its tail: what the job kept of a failed one's.
PRINTED_CHARS: Final = 2_000
#: The name the trace's entries are kept under among the run's outputs (one revision per call, in order).
TRACE: Final = "trace"
#: The most of one call's result the trace keeps, and of all the results of one run.
MAX_CALL_BYTES: Final = 64 * 1024
MAX_RUN_BYTES: Final = 4 * 1024 * 1024
#: Why an entry's result is not kept whole: over the call's bound (its beginning kept), over the run's (not
#: kept).
CUT_CALL: Final = "call"
CUT_RUN: Final = "run"
Cut = Literal["call", "run"]

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SECRET_KEY = re.compile(
    r"(?i)(?:token|secret|password|passwd|pwd|api[_-]?key|access[_-]?key|private[_-]?key|authorization"
    r"|credentials?)$"
)


def figures_problem(value: Any) -> str | None:
    """Why `value` (`figures.json`, parsed) is not a script's figures, in a sentence that names the figure and
    the field; `None` when it is."""
    if not isinstance(value, dict):
        return "it is a JSON object, one entry per figure"
    if len(value) > MAX_FIGURES:
        return f"it holds {len(value)} figures, and at most {MAX_FIGURES}"
    for name, figure in value.items():
        if not isinstance(name, str) or not 1 <= len(name) <= MAX_FIGURE_NAME or _CONTROL.search(name):
            return f"a figure's name is 1 to {MAX_FIGURE_NAME} characters, with no control character"
        said = _figure_problem(figure)
        if said is not None:
            return f"the figure `{name}` {said}"
    return None


def _figure_problem(figure: Any) -> str | None:
    if not isinstance(figure, dict):
        return 'is an object: {"value": ..., "unit": "...", "from": [...]}'
    extra = sorted(set(figure) - {"value", "unit", "from"})
    if extra:
        return f"has `{extra[0]}`, and a figure has only `value`, `unit` and `from`"
    if "value" not in figure:
        return "has no `value`"
    value = figure["value"]
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return "has a `value` that is neither a number nor a text"
    if isinstance(value, float) and not math.isfinite(value):
        return "has a `value` that is not a finite number"
    if isinstance(value, str) and len(value) > MAX_FIGURE_TEXT:
        return f"has a text `value` of more than {MAX_FIGURE_TEXT} characters"
    unit = figure.get("unit")
    if unit is not None and (not isinstance(unit, str) or len(unit) > MAX_UNIT):
        return f"has a `unit` that is not a text of at most {MAX_UNIT} characters"
    sources = figure.get("from")
    if sources is None:
        return None
    if not isinstance(sources, list) or len(sources) > MAX_FROM:
        return f"has a `from` that is not a list of at most {MAX_FROM} inputs"
    for source in sources:
        if isinstance(source, bool) or not isinstance(source, int | str):
            return "names an input in `from` that is neither a call's position nor a text"
        if isinstance(source, int) and source < 1:
            return "names a call in `from` by a position under 1"
        if isinstance(source, str) and not 1 <= len(source) <= MAX_FROM_TEXT:
            return f"names an input in `from` by a text of more than {MAX_FROM_TEXT} characters"
    return None


@dataclass(frozen=True, slots=True)
class Figure:
    """One figure a run computed, as its owner and the house assistant read it: masked."""

    name: str
    value: float | int | str
    unit: str | None
    sources: list[int | str]


def figures_of(made: dict[str, Any]) -> tuple[list[Figure], str | None]:
    """The figures a run's `made` document holds, in its order, masked, and why they were refused when they
    were: what the job said, or what these rules say of what it kept."""
    refused = made.get("figures_refused")
    raw = made.get("figures")
    if raw is None:
        return [], str(refused) if refused else None
    problem = figures_problem(raw)
    if problem is not None:
        return [], f"`{FIGURES_FILE}` is refused: {problem}"
    figures: list[Figure] = []
    for name, figure in raw.items():
        value = figure["value"]
        sources = [redact(s) if isinstance(s, str) else s for s in figure.get("from") or []]
        figures.append(
            Figure(
                name=redact(name),
                value=redact(value) if isinstance(value, str) else value,
                unit=redact(figure["unit"]) if isinstance(figure.get("unit"), str) else None,
                sources=sources,
            )
        )
    return figures, None


def printed_lines(made: dict[str, Any], *, most: int) -> list[str]:
    """The last `most` lines a run's script printed, each masked: its standard output whether it succeeded or
    failed (`printed`)."""
    printed = str(made.get("printed") or "")
    return [redact(line) for line in printed.splitlines()[-most:]]


def masked(value: Any) -> Any:
    """`value` with every string masked (`redact`), and the value of a key that names a secret replaced: what
    a trace keeps of a call's arguments and result."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [masked(item) for item in value]
    if isinstance(value, dict):
        return {
            key: (
                REDACTED
                if isinstance(key, str) and _SECRET_KEY.search(key) and isinstance(item, str | int | float)
                else masked(item)
            )
            for key, item in value.items()
        }
    return value


def canonical(value: Any) -> str:
    """The canonical JSON of a value: what a trace measures and what a call's arguments are matched by."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def arguments_digest(arguments: dict[str, Any]) -> str:
    """The SHA-256 of a call's arguments as the script sent them, unmasked: what a replay matches a call by
    (ADR 0341 §3), never what is shown."""
    return hashlib.sha256(canonical(arguments).encode("utf-8")).hexdigest()


def trace_entry(
    *,
    tool: str,
    access: Literal["read", "write"],
    arguments: dict[str, Any],
    status_code: int,
    result: Any,
    kept_bytes: int,
    at: str,
) -> dict[str, Any]:
    """One call of a run, as its trace keeps it: masked, its result within the call's bound and the run's
    (`kept_bytes`: what the run's earlier entries hold), and why it was cut when it was."""
    shown = masked(result)
    text = canonical(shown)
    size = len(text.encode("utf-8"))
    entry: dict[str, Any] = {
        "tool": tool,
        "access": access,
        "arguments": masked(arguments),
        "arguments_sha256": arguments_digest(arguments),
        "status_code": status_code,
        "bytes": size,
        "at": at,
        "result": None,
        "cut": None,
        "head": None,
    }
    if kept_bytes + min(size, MAX_CALL_BYTES) > MAX_RUN_BYTES:
        entry["cut"] = CUT_RUN
    elif size > MAX_CALL_BYTES:
        entry["cut"] = CUT_CALL
        entry["head"] = text.encode("utf-8")[:MAX_CALL_BYTES].decode("utf-8", "ignore")
    else:
        entry["result"] = shown
    return entry


def cut_sentence(cut: str | None) -> str | None:
    """What a reader is told of an entry whose result was cut."""
    if cut == CUT_CALL:
        return (
            f"its result is more than {MAX_CALL_BYTES // 1024} KiB: the trace keeps its first "
            f"{MAX_CALL_BYTES // 1024} KiB as text"
        )
    if cut == CUT_RUN:
        return (
            f"the run's trace had reached {MAX_RUN_BYTES // (1024 * 1024)} MiB of results: this result is "
            "not kept"
        )
    return None


__all__ = [
    "CUT_CALL",
    "CUT_RUN",
    "FIGURES_FILE",
    "MAX_CALL_BYTES",
    "MAX_FIGURES",
    "MAX_FIGURES_BYTES",
    "MAX_FIGURE_NAME",
    "MAX_FIGURE_TEXT",
    "MAX_FROM",
    "MAX_FROM_TEXT",
    "MAX_RUN_BYTES",
    "MAX_UNIT",
    "PRINTED_CHARS",
    "TRACE",
    "Cut",
    "Figure",
    "arguments_digest",
    "canonical",
    "cut_sentence",
    "figures_of",
    "figures_problem",
    "masked",
    "printed_lines",
    "trace_entry",
]
