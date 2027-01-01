# SPDX-License-Identifier: Apache-2.0
"""What an action's effects send, for the person who decides it (S100-14, extends ADR 0380).

An effect is kept as its template and rendered when it runs. The action's page showed the template: whoever
approved a post read `{{ params.text }}`. Here the templates are filled in with the parameters the action
recorded and the results of the effects that ran.

Whoever proposes the action writes these templates, an agent included, and the approver believes the page. So
a text is filled in only when it is certain to be the one that leaves; otherwise it keeps its template, which
the page presents as a text not known yet. Certain is read on the template's tree, never on a value: a
template can recognise a stand-in for a result to come, and would then show one text and send another.

- Only the constructs listed here are filled in: what is not listed, a call by its address or a random choice
  among them, keeps its template.
- While an effect before it has not returned, a text may cite the effects by plain outputs alone,
  `{{ effects[0].article.url }}`: a result to come is then written `‹connector/operation: article.url›`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from copy import deepcopy
from typing import Any, Final

from jinja2 import StrictUndefined, TemplateError, Undefined, nodes
from jinja2.sandbox import SandboxedEnvironment

from ..db.models import ActionEffect

#: The states of an effect that ran, whatever became of it afterwards: its row holds what it returned.
RAN: Final = frozenset({"done", "compensated", "compensation_failed"})

_NODES: Final = (
    *(
        nodes.Template,
        nodes.Output,
        nodes.TemplateData,
        nodes.Const,
        nodes.Name,
        nodes.Getattr,
        nodes.Getitem,
    ),
    *(nodes.Slice, nodes.List, nodes.Tuple, nodes.Dict, nodes.Pair, nodes.Keyword, nodes.Call, nodes.Filter),
    *(nodes.Test, nodes.Compare, nodes.Operand, nodes.And, nodes.Or, nodes.Not, nodes.Concat, nodes.Add),
    *(nodes.Sub, nodes.Neg, nodes.CondExpr, nodes.If, nodes.For, nodes.Assign),
)
_FILTERS: Final = frozenset(
    {
        "trim",
        "lower",
        "upper",
        "title",
        "capitalize",
        "replace",
        "join",
        "length",
        "count",
        "default",
        "d",
        "first",
        "last",
        "int",
        "float",
        "round",
        "string",
        "truncate",
        "wordcount",
        "tojson",
        "urlencode",
        "sort",
        "dictsort",
        "sum",
        "min",
        "max",
        "abs",
    }
)
_TESTS: Final = frozenset(
    {
        "defined",
        "undefined",
        "none",
        "string",
        "number",
        "mapping",
        "sequence",
        "iterable",
        "boolean",
        "true",
        "false",
        "integer",
        "float",
        "odd",
        "even",
        "divisibleby",
        "in",
        "eq",
        "equalto",
        "ne",
        "lt",
        "lessthan",
        "le",
        "gt",
        "greaterthan",
        "ge",
        "lower",
        "upper",
    }
)
#: The methods a template may call. None changes the object it is called on.
_METHODS: Final = frozenset(
    {
        "split",
        "rsplit",
        "splitlines",
        "strip",
        "lstrip",
        "rstrip",
        "startswith",
        "endswith",
        "replace",
        "lower",
        "upper",
        "title",
        "capitalize",
        "join",
        "get",
        "items",
        "keys",
        "values",
    }
)


class UncertainError(TemplateError):
    """The text may not be the one that leaves."""


class _Certain(SandboxedEnvironment):
    """The run's environment, which also refuses a method read and not called: written, it is an address, and
    the address is another one in the process that runs the effect."""

    #: The methods this template calls (`_refuse_the_uncertain`): each is called wherever it is read.
    called: frozenset[str] = frozenset()

    def getattr(self, obj: Any, attribute: str) -> Any:
        value = super().getattr(obj, attribute)
        if callable(value) and not isinstance(value, Undefined) and attribute not in self.called:
            raise UncertainError(attribute)
        return value

    def getitem(self, obj: Any, argument: Any) -> Any:
        value = super().getitem(obj, argument)
        if callable(value) and not isinstance(value, Undefined):
            raise UncertainError(str(argument))
        return value


def _path(node: nodes.Node) -> tuple[int, str] | None:
    """`effects[<whole number>].a.b[0]`: the effect it reads and what of it, or nothing for anything else."""
    steps: list[str] = []
    while isinstance(node, nodes.Getattr | nodes.Getitem):
        if isinstance(node, nodes.Getattr):
            steps.append(f".{node.attr}")
        elif not isinstance(node.arg, nodes.Const) or type(node.arg.value) not in {int, str}:
            return None
        elif isinstance(node.node, nodes.Name) and node.node.name == "effects":
            position = node.arg.value
            if type(position) is not int or position < 0:
                return None
            return position, "".join(reversed(steps)).lstrip(".")
        else:
            key = node.arg.value
            steps.append(f"[{key}]" if type(key) is int else f".{key}")
        node = node.node
    return None


def _refuse_the_uncertain(tree: nodes.Template) -> frozenset[str]:
    """Raises on whatever the lists above do not hold, and answers the methods the template calls."""
    callees = [call.node for call in tree.find_all(nodes.Call) if isinstance(call.node, nodes.Getattr)]
    called, methods = {id(node) for node in callees}, frozenset(node.attr for node in callees)
    names = list(tree.find_all(nodes.Name))
    local = {name.name for name in names if name.ctx != "load"}
    if local & {"params", "effects"}:
        raise UncertainError("a name given to something else")
    for name in names:
        if name.ctx == "load" and name.name not in {"params", "effects", *local}:
            raise UncertainError(name.name)

    def check(node: nodes.Node) -> None:
        known = isinstance(node, _NODES)
        if isinstance(node, nodes.Filter):
            known = node.name in _FILTERS and node.node is not None
        elif isinstance(node, nodes.Test):
            known = node.name in _TESTS
        elif isinstance(node, nodes.Call):
            known = isinstance(node.node, nodes.Getattr) and node.node.attr in _METHODS
            known = known and node.dyn_args is None and node.dyn_kwargs is None
        elif isinstance(node, nodes.Getattr):
            known = node.attr not in methods or id(node) in called
        if not known:
            raise UncertainError(type(node).__name__)
        for child in node.iter_child_nodes():
            check(child)

    check(tree)
    return methods


def _cite(tree: nodes.Template, stand_in: Callable[[int, str], str | None]) -> None:
    """Each plain output of an effect to come becomes what stands for it; any other use of one raises."""
    plain = 0
    if not all(isinstance(part, nodes.Output) for part in tree.body):
        raise UncertainError("a statement beside a result to come")
    for output in tree.find_all(nodes.Output):
        for n, node in enumerate(output.nodes):
            if (path := _path(node)) is None:
                continue
            if (text := stand_in(*path)) is None:
                plain += 1
            else:
                output.nodes[n] = nodes.Const(text, lineno=node.lineno)
    if plain != sum(name.name == "effects" for name in tree.find_all(nodes.Name)):
        raise UncertainError("a result to come, used other than written")


def _named(spec: dict[str, Any]) -> str:
    """How the page names the effect: the operation it calls rather than `connector.call`."""
    call = spec.get("with") or {}
    if spec.get("effect") == "connector.call" and call.get("connector") and call.get("operation"):
        return f"{call['connector']}/{call['operation']}"
    return str(spec.get("effect"))


def _is_template(text: str) -> bool:
    """What `effects.render` fills in; it leaves any other string as it is."""
    return "{{" in text or "{%" in text


def _text(
    template: str, params: dict[str, Any], results: list[dict[str, Any] | None], names: list[str]
) -> str:
    """The text that leaves, or the template itself when nothing says for certain which it is."""
    if not _is_template(template):
        return template

    def stand_in(position: int, path: str) -> str | None:
        if position >= len(results):
            raise UncertainError("an effect that does not come before")
        if results[position] is not None:
            return None
        return f"‹{names[position]}: {path}›" if path else f"‹{names[position]}›"

    environment = _Certain(undefined=StrictUndefined)
    try:
        tree = environment.parse(template)
        environment.called = _refuse_the_uncertain(tree)
        if None in results and any(name.name == "effects" for name in tree.find_all(nodes.Name)):
            _cite(tree, stand_in)
        # What a template changes stays its own, as in the run (`effects.render`).
        context = deepcopy({"params": params, "effects": [result or {} for result in results]})
        return str(environment.from_string(tree).render(**context))
    except (
        TemplateError,
        TypeError,
        ValueError,
        ArithmeticError,
        LookupError,
        AttributeError,
        RecursionError,
    ):
        return template


def cites_a_result(value: Any) -> bool:
    """Whether a value reads what an effect returned (`effects`, or `result` in a compensation), so that
    nobody can tell it before that effect ran. A template that does not parse is refused when rendered."""
    if isinstance(value, dict):
        return any(cites_a_result(v) for v in value.values())
    if isinstance(value, list):
        return any(cites_a_result(v) for v in value)
    if not isinstance(value, str) or not _is_template(value):
        return False
    try:
        tree = _Certain().parse(value)
    except TemplateError:
        return False
    return any(name.name in {"effects", "result", "self"} for name in tree.find_all(nodes.Name))


def certain_text(template: str, params: dict[str, Any]) -> str | None:
    """What a string gives whatever the effects return, or None when that is not certain."""
    if not _is_template(template):
        return template
    if cites_a_result(template):
        return None
    text = _text(template, params, [], [])
    return None if text == template else text


def sent_by(
    effects: Sequence[dict[str, Any]], params: dict[str, Any], journal: Sequence[ActionEffect]
) -> list[dict[str, Any]]:
    """The `with` of each effect as it leaves, in the order of `effects`."""
    from ..effects import FILES, is_as_written

    returned = {e.position: dict(e.result or {}) for e in journal if e.status in RAN}
    results = [returned.get(n) for n in range(len(effects))]
    names = [_named(spec) for spec in effects]

    def filled(value: Any, position: int) -> Any:
        if isinstance(value, str):
            return _text(value, params, results[:position], names)
        if isinstance(value, dict):
            return {key: filled(v, position) for key, v in value.items()}
        if isinstance(value, list):
            return [filled(v, position) for v in value]
        return value

    def one(spec: dict[str, Any], position: int) -> dict[str, Any]:
        held = dict(spec.get("with") or {})
        if is_as_written(spec):
            return held
        sent = filled(held, position)
        # A resolved file is data: shown as it is stored (ADR 0395).
        for name in spec.get(FILES) or []:
            sent["arguments"][name] = held["arguments"][name]
        return dict(sent)

    return [one(spec, n) for n, spec in enumerate(effects)]
