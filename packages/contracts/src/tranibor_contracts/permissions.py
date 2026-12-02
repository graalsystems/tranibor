# SPDX-License-Identifier: Apache-2.0
"""Permission rules, content guardrails and capability requests (ADR 0256, ADR 0257).

A permission is a **rule a person can read**: one string in one of seven forms,

    mcp:<server>/<tool>                       mcp:github/delete_*
    connector:<type>.<operation>[(<cond>)]    connector:argocd.sync(application=*-prod)
    shell(<pattern>)                          shell(terraform apply*)
    read(<glob>) / write(<glob>)              write(.github/workflows/**)
    egress(<host>)                            egress(*.example.com)
    model(<provider>/<id>)                    model(openai/*)

in `permissions: {deny, ask, allow, default}` at the organisation's ceiling, the project's policy and an
agent version. This module owns the grammar and what can be refused **when a rule is written** (ADR 0101):
the malformed, the unknown form, an `ask` where no person can be asked, an `allow` that decides nothing, a
rule written twice. The decision function (deny over ask over allow, the strictest of the levels) is
`tranibor_core.permissions`, story S91-19; the rules a level may not loosen against another level are checked
where the levels meet, not here.

It also owns the `content` block (floors a lower level only raises) and the capability request an agent
makes with `request_capability` (ADR 0256).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal

from pydantic import Field, field_validator, model_validator

from .workflow import Strict

#: The seven forms of a rule.
RuleKind = Literal["mcp", "connector", "shell", "read", "write", "egress", "model"]
#: The three lists, strictest first (ADR 0257 §3).
RuleList = Literal["deny", "ask", "allow"]
#: A rule that creates an approval where a person can be asked: a tool call or an operation (ADR 0035), a
#: write outside the granted scope (a capability request, ADR 0256). A run cannot pause on the others.
ASKABLE: Final[frozenset[str]] = frozenset({"mcp", "connector", "write"})
#: The most a `when` schema may hold (ADR 0250 §1).
MAX_WHEN_BYTES: Final = 8 * 1024
#: Keywords a `when` schema may not use: validating it reads nothing but the schema and the arguments.
FORBIDDEN_WHEN_KEYWORDS: Final = frozenset({"$ref", "$dynamicRef", "$id", "$anchor", "$dynamicAnchor"})

_NAME = r"[A-Za-z0-9_.*-]+"
_MCP = re.compile(rf"^mcp:(?P<server>{_NAME})/(?P<tool>{_NAME})$")
_CONNECTOR = re.compile(r"^connector:(?P<type>[A-Za-z0-9_*-]+)\.(?P<operation>[A-Za-z0-9_.*-]+)$")
_HOST = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$|^\*$")
_MODEL = re.compile(r"^[A-Za-z0-9_.:*-]+/[A-Za-z0-9_.:*/-]+$")
_ARGUMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_CALLED = re.compile(r"^(?P<form>shell|read|write|egress|model)\((?P<body>.*)\)$", re.DOTALL)


class RuleSyntaxError(ValueError):
    """A rule that does not follow the grammar, with the 0-based character it fails at."""

    def __init__(self, message: str, position: int = 0) -> None:
        super().__init__(f"{message} (at character {position})")
        self.reason = message
        self.position = position


@dataclass(frozen=True)
class ArgumentTest:
    """One term of a condition: `application=*-prod` or `environment!=staging`."""

    argument: str
    negated: bool
    pattern: str


@dataclass(frozen=True)
class ParsedRule:
    """A rule read: its form, what it names and, for a `connector:` rule, the call's conditions."""

    kind: RuleKind
    #: `mcp`: the server; `connector`: the type; the others: the pattern, glob, host or model.
    target: str
    #: `mcp`: the tool; `connector`: the operation; empty for the others.
    name: str = ""
    conditions: tuple[ArgumentTest, ...] = ()


def _conditions(text: str, offset: int) -> tuple[ArgumentTest, ...]:
    tests: list[ArgumentTest] = []
    cursor = offset
    for term in text.split(","):
        stripped = term.strip()
        if not stripped:
            raise RuleSyntaxError("an empty condition: write `argument=pattern`", cursor)
        negated = "!=" in stripped
        argument, separator, pattern = stripped.partition("!=" if negated else "=")
        argument, pattern = argument.strip(), pattern.strip()
        if not separator or not pattern:
            raise RuleSyntaxError(f"`{stripped}` is not `argument=pattern` or `argument!=pattern`", cursor)
        if not _ARGUMENT.fullmatch(argument):
            raise RuleSyntaxError(f"`{argument}` is not an argument name", cursor)
        tests.append(ArgumentTest(argument, negated, pattern))
        cursor += len(term) + 1
    return tuple(tests)


def _path_glob(body: str, offset: int) -> str:
    if not body.strip():
        raise RuleSyntaxError("a path glob is expected between the parentheses", offset)
    if body.startswith("/") or re.match(r"^[A-Za-z]:", body):
        raise RuleSyntaxError("a path is relative to the run's workspace, never absolute", offset)
    if ".." in body.split("/"):
        raise RuleSyntaxError("a path may not contain a `..` segment", offset + body.index(".."))
    return body


def parse_rule(text: str, *, conditions: bool = True) -> ParsedRule:
    """Reads one rule; raises `RuleSyntaxError` naming the character it fails at.

    `conditions=False` reads the `match` of an object rule, where the condition is the `when` schema."""
    if text != text.strip() or not text:
        raise RuleSyntaxError("a rule has no leading or trailing space and is not empty", 0)
    if text.startswith("mcp:"):
        found = _MCP.match(text)
        if not found:
            raise RuleSyntaxError(
                "`mcp:` is followed by `<server>/<tool>`, each made of letters, digits, `_.-*`", 4
            )
        return ParsedRule("mcp", found["server"], found["tool"])
    if text.startswith("connector:"):
        head, opening, tail = text.partition("(")
        found = _CONNECTOR.match(head)
        if not found:
            raise RuleSyntaxError("`connector:` is followed by `<type>.<operation>`", 10)
        if not opening:
            return ParsedRule("connector", found["type"], found["operation"])
        if not conditions:
            raise RuleSyntaxError("this rule's condition is its `when` schema: no `(...)` here", len(head))
        if not tail.endswith(")"):
            raise RuleSyntaxError("the condition is not closed by `)`", len(text))
        return ParsedRule(
            "connector", found["type"], found["operation"], _conditions(tail[:-1], len(head) + 1)
        )
    called = _CALLED.match(text)
    if not called:
        raise RuleSyntaxError(
            "unknown form: a rule starts with `mcp:`, `connector:`, `shell(`, `read(`, `write(`, "
            "`egress(` or `model(`",
            0,
        )
    return _parse_called(called["form"], called["body"], len(called["form"]) + 1)


def _parse_called(form: str, body: str, offset: int) -> ParsedRule:
    """The five forms written `form(body)`."""
    if form == "shell":
        if not body.strip():
            raise RuleSyntaxError("a command pattern is expected between the parentheses", offset)
        return ParsedRule("shell", body)
    if form in ("read", "write"):
        return ParsedRule(form, _path_glob(body, offset))  # type: ignore[arg-type]
    if form == "egress":
        host = body.lower()
        if not _HOST.match(host):
            raise RuleSyntaxError(
                "a host is exact or `*.` followed by a domain, as ADR 0066 writes it", offset
            )
        return ParsedRule("egress", host)
    if not _MODEL.match(body):
        raise RuleSyntaxError("a model is `<provider>/<id>`, `*` allowed", offset)
    return ParsedRule("model", body)


def _when_problem(schema: Any) -> str | None:
    """Why a `when` schema is refused, or None (ADR 0250 §1: draft 2020-12, no reference, 8 KiB)."""
    if not isinstance(schema, dict):
        return "`when` is a JSON Schema object"
    if len(json.dumps(schema, separators=(",", ":")).encode()) > MAX_WHEN_BYTES:
        return f"`when` is larger than {MAX_WHEN_BYTES // 1024} KiB"
    stack: list[Any] = [schema]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if banned := FORBIDDEN_WHEN_KEYWORDS & node.keys():
                return f"`when` may not use `{sorted(banned)[0]}`"
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return None


class RuleWithSchema(Strict):
    """A rule whose condition is a JSON Schema on the call's arguments, as ADR 0250's `approval_when`."""

    match: str
    when: dict[str, Any]


PermissionRule = str | RuleWithSchema


def rule_text(rule: PermissionRule) -> str:
    """The pattern of a rule, whichever way it is written."""
    return rule if isinstance(rule, str) else rule.match


def read_rule(rule: PermissionRule) -> ParsedRule:
    """A rule read, whichever way it is written."""
    if isinstance(rule, str):
        return parse_rule(rule)
    parsed = parse_rule(rule.match, conditions=False)
    if parsed.kind not in ("connector", "mcp"):
        raise RuleSyntaxError("only a `connector:` or `mcp:` rule takes a `when` schema", 0)
    if problem := _when_problem(rule.when):
        raise RuleSyntaxError(problem, 0)
    return parsed


class Permissions(Strict):
    """`deny`, `ask` and `allow` lists and what a call that matches none gets (ADR 0257 §3).

    `default` is `allow` unless a level says otherwise, and `allow` means "no opinion": what the version's
    closed set, the operation's policy and the egress lists decide stands. An `allow` rule opens nothing; it
    is how an allow-list is written, under `default: ask` or `deny`."""

    deny: list[PermissionRule] = Field(default_factory=list, max_length=500)
    ask: list[PermissionRule] = Field(default_factory=list, max_length=500)
    allow: list[PermissionRule] = Field(default_factory=list, max_length=500)
    default: Literal["allow", "ask", "deny"] = "allow"

    @model_validator(mode="after")
    def _written_to_decide(self) -> Permissions:
        seen: dict[str, str] = {}
        problems: list[str] = []
        for name in ("deny", "ask", "allow"):
            for index, rule in enumerate(getattr(self, name)):
                where = f"{name}[{index}]"
                try:
                    parsed = read_rule(rule)
                except RuleSyntaxError as error:
                    problems.append(f"{where}: {error}")
                    continue
                if name == "ask" and parsed.kind not in ASKABLE:
                    problems.append(
                        f"{where}: a `{parsed.kind}` rule cannot ask a person (a run cannot pause on it): "
                        "write it under `deny` or `allow`"
                    )
                key = json.dumps(
                    [rule_text(rule), rule.when if isinstance(rule, RuleWithSchema) else None], sort_keys=True
                )
                if key in seen:
                    problems.append(f"{where}: already written in `{seen[key]}`, so it decides nothing more")
                else:
                    seen[key] = where
        if self.allow and self.default == "allow":
            problems.append(
                "allow: with `default: allow` an `allow` rule decides nothing: set `default` to `ask` or "
                "`deny` "
                "to write an allow-list, or remove the rules"
            )
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def rules(self) -> list[tuple[RuleList, PermissionRule]]:
        """Every rule with the list it is in, strictest list first."""
        return [(name, rule) for name in ("deny", "ask", "allow") for rule in getattr(self, name)]


# ── Content guardrails (ADR 0257 §7) ───────────────────────────────────────────────────────────

PiiType = Literal["email", "phone", "iban", "card", "national_id", "address", "name"]
GuardMode = Literal["off", "warn", "block"]
#: Strictness of each mode, for a floor a lower level may only raise.
MODE_ORDER: Final = {"off": 0, "mask": 1, "ignore": 0, "warn": 1, "block": 2}


class PiiGuard(Strict):
    """Personal data: `mask` replaces a value by `[PII:type]`, `block` refuses the call or stops the stage."""

    mode: Literal["off", "mask", "block"] = "off"
    types: list[PiiType] = Field(default_factory=list)


class ModerationGuard(Strict):
    mode: GuardMode = "off"
    categories: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=32
    )
    #: Lower is stricter: a level may only lower it.
    threshold: float = Field(default=0.5, ge=0, le=1)


class DeniedTopicsGuard(Strict):
    mode: GuardMode = "off"
    #: Topics written as sentences, judged by a small model; shown to that model, never to the agent.
    topics: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=50
    )


class GroundingGuard(Strict):
    """The answer is checked against the passages the run's `knowledge_search` returned."""

    mode: GuardMode = "off"
    #: Higher is stricter: a level may only raise it.
    min_score: float = Field(default=0.5, ge=0, le=1)


class ContentPolicy(Strict):
    """Content guardrails, at the three levels. Each key is a **floor**: a lower level only raises it (the
    strictest mode wins, lists are united, a threshold only goes the stricter way); a key left out says
    nothing.

    `injection` and `secrets` are the readable names of `sandbox.prompt_injection` and
    `sandbox.llm_security_analyzer`; a policy that sets both differently is refused."""

    injection: Literal["ignore", "warn", "block"] | None = None
    secrets: Literal["off", "mask"] | None = None
    pii: PiiGuard | None = None
    moderation: ModerationGuard | None = None
    denied_topics: DeniedTopicsGuard | None = None
    grounding: GroundingGuard | None = None


# ── A capability request (ADR 0256) ────────────────────────────────────────────────────────────

CapabilityKind = Literal["tool", "operation", "host", "scope"]
CapabilityVerdict = Literal["granted", "pending", "refused"]
#: At most this many requests per run (ADR 0256 §8); the policy's
#: `capabilities.max_requests_per_run` lowers it.
MAX_CAPABILITY_REQUESTS_PER_RUN: Final = 10
MAX_PENDING_CAPABILITY_REQUESTS: Final = 3
MAX_CAPABILITY_REASON: Final = 500


class CapabilityRequest(Strict):
    """The input of the frame tool `request_capability`: one capability, with the reason a person will read.

    `name` is a tool (a catalogue, extension or script tool, or `<server>/<tool>`), an operation
    (`connector:<type>.<operation>`), an egress host (ADR 0066's syntax) or a workspace path glob."""

    kind: CapabilityKind
    name: str = Field(min_length=1, max_length=300)
    reason: str = Field(min_length=1, max_length=MAX_CAPABILITY_REASON)
    #: An `operation` the agent asks for less of than the whole: ADR 0128's constraint on the call's
    #: arguments.
    arguments: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _the_name_fits_the_kind(self) -> CapabilityRequest:
        if self.name != self.name.strip():
            raise ValueError("`name` has no leading or trailing space")
        if self.arguments is not None and self.kind != "operation":
            raise ValueError("`arguments` constrain an `operation` request only")
        try:
            if self.kind == "operation":
                parsed = parse_rule(self.name, conditions=False)
                if parsed.kind != "connector" or "*" in parsed.name or "*" in parsed.target:
                    raise RuleSyntaxError("an `operation` is exactly `connector:<type>.<operation>`", 0)
                if self.arguments is not None and (problem := _when_problem(self.arguments)):
                    raise RuleSyntaxError(problem.replace("`when`", "`arguments`"), 0)
            elif self.kind == "host":
                parse_rule(f"egress({self.name})")
            elif self.kind == "scope":
                parse_rule(f"write({self.name})")
        except RuleSyntaxError as error:
            raise ValueError(f"{self.kind} `{self.name}`: {error}") from error
        return self

    @field_validator("reason")
    @classmethod
    def _a_reason_says_something(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("`reason` says why the capability is needed")
        return value


class CapabilityDecision(Strict):
    """What `request_capability` answers at once (ADR 0256 §2)."""

    decision: CapabilityVerdict
    #: Told to the model: why, and for `pending`, who was asked and what to do meanwhile.
    reason: str
    #: A grant ends with the run: `run`. Absent unless granted.
    expires: Literal["run"] | None = None
    request_id: str | None = None

    @model_validator(mode="after")
    def _only_a_grant_expires(self) -> CapabilityDecision:
        if (self.expires is not None) != (self.decision == "granted"):
            raise ValueError("`expires` is set when the request is granted, and only then")
        return self
