# SPDX-License-Identifier: Apache-2.0
"""What an action's effects send, for the person who decides it (S100-14, extends ADR 0380).

An effect is kept as its template and rendered when it runs. The action's page showed the template: whoever
approved a post read `{{ params.text }}`. These are the same strings through the same renderer
(`effects.render`), with the parameters the action recorded and the results of the effects that ran. A value
an earlier effect has not returned yet is written `‹connector/operation: path›`; a string that computes with
such a value, or that the renderer refuses, keeps its template: nobody can say yet what it will send.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NoReturn

from jinja2 import TemplateRuntimeError

from ..db.models import ActionEffect
from ..effects import EffectRefused, render

#: The states of an effect that ran, whatever became of it afterwards: its row holds what it returned.
RAN = frozenset({"done", "compensated", "compensation_failed"})


class NotYet:
    """A value that an effect to come will return: it can be written in a text, and nothing else."""

    def __init__(self, source: str, path: str = "") -> None:
        self._source, self._path = source, path

    def __getattr__(self, name: str) -> NotYet:
        if name.startswith("_"):
            raise AttributeError(name)
        return NotYet(self._source, f"{self._path}.{name}" if self._path else name)

    def __getitem__(self, key: object) -> NotYet:
        return NotYet(self._source, f"{self._path}[{key}]" if isinstance(key, int) else f"{self._path}.{key}")

    def __str__(self) -> str:
        return f"‹{self._source}: {self._path}›" if self._path else f"‹{self._source}›"

    def _unknown(self, *_: object) -> NoReturn:
        raise TemplateRuntimeError(f"{self} is not known yet")

    # A condition, a loop, a length or a comparison would need the value itself.
    __iter__ = __bool__ = __len__ = __eq__ = _unknown
    __hash__ = None  # type: ignore[assignment]


def _named(spec: dict[str, Any]) -> str:
    """How the page names the effect: the operation it calls rather than `connector.call`."""
    call = spec.get("with") or {}
    if spec.get("effect") == "connector.call" and call.get("connector") and call.get("operation"):
        return f"{call['connector']}/{call['operation']}"
    return str(spec.get("effect"))


def _filled(value: Any, context: dict[str, Any]) -> Any:
    """`render`, string by string: one that cannot be rendered yet does not hide the others."""
    if isinstance(value, dict):
        return {key: _filled(v, context) for key, v in value.items()}
    if isinstance(value, list):
        return [_filled(v, context) for v in value]
    try:
        return render(value, context)
    except (EffectRefused, TypeError, ValueError, ArithmeticError):
        return value


def sent_by(
    effects: Sequence[dict[str, Any]], params: dict[str, Any], journal: Sequence[ActionEffect]
) -> list[dict[str, Any]]:
    """The `with` of each effect as it leaves, in the order of `effects`."""
    returned = {e.position: e.result or {} for e in journal if e.status in RAN}
    results = [returned.get(n, NotYet(_named(spec))) for n, spec in enumerate(effects)]
    return [
        _filled(dict(spec.get("with") or {}), {"params": params, "effects": results[:n]})
        for n, spec in enumerate(effects)
    ]
