# SPDX-License-Identifier: Apache-2.0
"""The one decision function over permission rules (ADR 0257 §3).

`decide(call, levels)` says `allow`, `ask` or `deny` for one call and names the rule, the level and the
source that decided. Inside a level `deny` beats `ask` beats `allow`, and a call that matches nothing gets the
level's `default`; across levels the strictest answer wins, so a level only tightens and an `allow` opens
nothing the others close. The lists a policy already carries (`scope.deny_paths`, `sandbox.deny_commands`)
compile into rules (`compile_legacy`) and go through the same function, marked `source: legacy`.

A rule with a condition on the arguments (`connector:argocd.sync(application=*-prod)`, or a `when` schema) is
settled only when the call carries its arguments: `arguments=None` matches no conditional rule, so a listing
that has no call yet leaves the tool in and the call itself is judged (ADR 0257 §5)."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from jsonschema import Draft202012Validator
from tranibor_contracts import Policy
from tranibor_contracts.permissions import (
    ParsedRule,
    PermissionRule,
    Permissions,
    RuleKind,
    RuleSyntaxError,
    RuleWithSchema,
    parse_rule,
    read_rule,
    rule_text,
)

from .gates import matches_any

Effect = Literal["allow", "ask", "deny"]
Source = Literal["rule", "default", "legacy"]
#: Strictest last.
_STRICTNESS: Final = {"allow": 0, "ask": 1, "deny": 2}


@dataclass(frozen=True)
class Call:
    """What is about to happen, in the vocabulary of the rules.

    `mcp`: `target` the server, `name` the tool (a catalogue or extension tool has no server: `target` is
    empty); `connector`: the type and the operation; the other kinds: `target` is the command, the path, the
    host or `<provider>/<id>`."""

    kind: RuleKind
    target: str
    name: str = ""
    arguments: dict[str, Any] | None = None


@dataclass(frozen=True)
class Level:
    """The permissions of one level (`ceiling`, `project`, `agent`), or what a legacy list compiled to."""

    name: str
    permissions: Permissions | None
    source: Source = "rule"


@dataclass(frozen=True)
class Decision:
    effect: Effect
    #: The rule that decided, as written; None when a level's `default` did, or no level had an opinion.
    rule: str | None = None
    level: str | None = None
    source: Source = "default"
    #: What each level said, in order: `(level, effect, rule)`.
    trail: tuple[tuple[str, Effect, str | None], ...] = field(default_factory=tuple)

    @property
    def allowed(self) -> bool:
        return self.effect == "allow"

    def sentence(self) -> str:
        if self.rule is None:
            return f"the {self.level} level's default is `{self.effect}`" if self.level else self.effect
        return f"`{self.rule}` ({self.level}{', from a legacy list' if self.source == 'legacy' else ''})"


def _glob(text: str, pattern: str) -> bool:
    return fnmatch.fnmatchcase(text, pattern)


def _target_matches(parsed: ParsedRule, call: Call) -> bool:
    if parsed.kind != call.kind:
        return False
    if parsed.kind == "mcp":
        # A tool with no server (the catalogue's) is reached only by a rule that names any server.
        server = call.target or ""
        server_ok = parsed.target == "*" if not server else _glob(server, parsed.target)
        return server_ok and _glob(call.name, parsed.name)
    if parsed.kind == "connector":
        return _glob(call.target, parsed.target) and _glob(call.name, parsed.name)
    if parsed.kind in ("read", "write"):
        return matches_any(call.target, [parsed.target])
    if parsed.kind == "egress":
        host = call.target.lower().rstrip(".")
        pattern = parsed.target.lower()
        return host == pattern or _glob(host, pattern)
    return _glob(call.target, parsed.target)


def _conditions_hold(parsed: ParsedRule, rule: PermissionRule, arguments: dict[str, Any] | None) -> bool:
    if isinstance(rule, RuleWithSchema):
        if arguments is None:
            return False
        return Draft202012Validator(rule.when).is_valid(arguments)
    if not parsed.conditions:
        return True
    if arguments is None:
        return False
    for test in parsed.conditions:
        value = arguments.get(test.argument)
        hit = value is not None and _glob(str(value), test.pattern)
        if hit == test.negated:
            return False
    return True


def _matches(rule: PermissionRule, call: Call) -> bool:
    try:
        parsed = read_rule(rule)
    except RuleSyntaxError:
        return False
    return _target_matches(parsed, call) and _conditions_hold(parsed, rule, call.arguments)


def _in_level(level: Level, call: Call) -> tuple[Effect, str | None, Source]:
    permissions = level.permissions
    if permissions is None:
        return "allow", None, "default"
    for effect in ("deny", "ask", "allow"):
        for rule in getattr(permissions, effect):
            if _matches(rule, call):
                return effect, rule_text(rule), level.source
    return permissions.default, None, "default"


def decide(call: Call, levels: list[Level]) -> Decision:
    """The decision for one call: the strictest of the levels, naming what decided it."""
    trail: list[tuple[str, Effect, str | None]] = []
    chosen: Decision | None = None
    for level in levels:
        effect, rule, source = _in_level(level, call)
        trail.append((level.name, effect, rule))
        if chosen is None or _STRICTNESS[effect] > _STRICTNESS[chosen.effect]:
            chosen = Decision(effect, rule, level.name, source)
    if chosen is None:
        return Decision("allow")
    return Decision(chosen.effect, chosen.rule, chosen.level, chosen.source, tuple(trail))


def model_refusal(levels: list[Level], model: str) -> str | None:
    """Why the model gateway may not serve `model` (`<provider>/<id>`): a sentence naming the rule, or None.
    `ask` refuses too: a model is chosen before a run, so nobody is there to answer it."""
    decision = decide(Call("model", model), levels)
    if decision.effect == "allow":
        return None
    how = (
        "forbidden"
        if decision.effect == "deny"
        else "held for an approval nobody can give at the start of a run"
    )
    return f"the model `{model}` is {how} by the permission rules: {decision.sentence()}"


def _legacy_rule(kind: str, text: str) -> str | None:
    rule = f"{kind}({text})"
    try:
        parse_rule(rule)
    except RuleSyntaxError:
        return None
    return rule


def compile_legacy(policy: Policy) -> Permissions:
    """The rules the policy's own lists mean: `scope.deny_paths` are `write(...)` denials and
    `sandbox.deny_commands` are `shell(...)` denials. A pattern the grammar cannot read (an absolute path)
    is left to the list that already enforces it."""
    paths = [r for p in policy.scope.deny_paths if (r := _legacy_rule("write", p))]
    commands = [r for c in policy.sandbox.deny_commands if (r := _legacy_rule("shell", c))]
    return Permissions(deny=list(dict.fromkeys([*paths, *commands])))


def levels_of(
    *,
    ceiling: Permissions | None,
    policy: Policy,
    agent: Permissions | None = None,
) -> list[Level]:
    """The levels in the order the trail reports them: the organisation's ceiling, the project's policy
    (its rules, then the lists it compiles from), the agent version."""
    return [
        Level("ceiling", ceiling),
        Level("project", policy.permissions),
        Level("project", compile_legacy(policy), "legacy"),
        Level("agent", agent),
    ]


def silent_rules(permissions: Permissions | None) -> list[str]:
    """Rules that decide nothing (a warning, never a refusal: ADR 0101 refuses the unwritable, this is the
    merely useless): an `ask` or `allow` rule that a `deny` rule of the same level already covers."""
    if permissions is None:
        return []
    denies = [rule_text(rule) for rule in permissions.deny if isinstance(rule, str)]
    return [
        f"`{effect}: {rule_text(rule)}` decides nothing: a `deny` rule of the same level covers it"
        for effect in ("ask", "allow")
        for rule in getattr(permissions, effect)
        if any(fnmatch.fnmatchcase(rule_text(rule), deny) for deny in denies)
    ]


__all__ = [
    "Call",
    "Decision",
    "Effect",
    "Level",
    "compile_legacy",
    "decide",
    "levels_of",
    "model_refusal",
    "silent_rules",
]
