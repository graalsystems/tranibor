# SPDX-License-Identifier: Apache-2.0
"""Which step outputs the templates of a governed action read (ADR 0380).

An action's title, justification and parameters read an output by its name, `{{ outputs.post }}`. The names
are read from the template's syntax tree, before anything is rendered: the validator refuses one no step
produces, and the platform loads those and no other."""

from __future__ import annotations

from typing import Any

from jinja2 import TemplateSyntaxError, nodes
from jinja2.sandbox import SandboxedEnvironment

ROOT = "outputs"


class UnnamedOutput(ValueError):  # noqa: N818 - a refusal, told to the workflow's author
    """The template reads `outputs` without naming one (`{{ outputs }}`, `{{ outputs[params.x] }}`)."""


def outputs_read(value: Any) -> set[str]:
    """The outputs the strings of `value` read, at any depth. A template Jinja cannot parse reads none: its
    rendering says what is wrong with it."""
    if isinstance(value, dict):
        return set().union(*(outputs_read(v) for v in value.values()))
    if isinstance(value, list | tuple):
        return set().union(*(outputs_read(v) for v in value))
    if not isinstance(value, str) or ROOT not in value or ("{{" not in value and "{%" not in value):
        return set()
    try:
        tree = SandboxedEnvironment().parse(value)
    except TemplateSyntaxError:
        return set()
    names: set[str] = set()
    named = 0
    for attribute in tree.find_all(nodes.Getattr):
        if isinstance(attribute.node, nodes.Name) and attribute.node.name == ROOT:
            names.add(attribute.attr)
            named += 1
    for item in tree.find_all(nodes.Getitem):
        if not isinstance(item.node, nodes.Name) or item.node.name != ROOT:
            continue
        if isinstance(item.arg, nodes.Const) and isinstance(item.arg.value, str):
            names.add(item.arg.value)
            named += 1
    if sum(1 for node in tree.find_all(nodes.Name) if node.name == ROOT) > named:
        raise UnnamedOutput(
            f"`{value.strip()[:120]}` reads `{ROOT}` without naming one: write `{ROOT}.<name>`"
        )
    return names
