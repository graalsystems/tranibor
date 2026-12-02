# SPDX-License-Identifier: Apache-2.0
"""Permission rules, content guardrails and capability requests (ADR 0256, ADR 0257)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from tranibor_contracts import (
    CapabilityDecision,
    CapabilityRequest,
    ContentPolicy,
    Policy,
    RuleSyntaxError,
    parse_rule,
)
from tranibor_contracts.enums import HumanRequestKind
from tranibor_contracts.events import HumanDecision
from tranibor_contracts.permissions import Permissions

GOOD = [
    ("mcp:github/delete_*", "mcp", "github", "delete_*"),
    ("connector:argocd.sync", "connector", "argocd", "sync"),
    ("shell(terraform apply*)", "shell", "terraform apply*", ""),
    ("read(secrets/**)", "read", "secrets/**", ""),
    ("write(.github/workflows/**)", "write", ".github/workflows/**", ""),
    ("egress(*.example.com)", "egress", "*.example.com", ""),
    ("model(openai/*)", "model", "openai/*", ""),
]


@pytest.mark.parametrize(("text", "kind", "target", "name"), GOOD)
def test_every_form_reads(text: str, kind: str, target: str, name: str) -> None:
    parsed = parse_rule(text)
    assert (parsed.kind, parsed.target, parsed.name) == (kind, target, name)


def test_a_connector_condition_is_read() -> None:
    parsed = parse_rule("connector:argocd.sync(application=*-prod, environment!=staging)")
    assert [(c.argument, c.negated, c.pattern) for c in parsed.conditions] == [
        ("application", False, "*-prod"),
        ("environment", True, "staging"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "",
        " shell(ls)",
        "tool:x",
        "mcp:github",
        "connector:argocd",
        "connector:a.b(x)",
        "connector:a.b(x=1",
        "shell()",
        "read(/etc/passwd)",
        "write(../x)",
        "egress(not a host)",
        "model(openai)",
    ],
)
def test_a_malformed_rule_is_refused_with_its_position(text: str) -> None:
    with pytest.raises(RuleSyntaxError) as error:
        parse_rule(text)
    assert "at character" in str(error.value)


def test_a_refused_rule_names_the_list_and_the_index() -> None:
    with pytest.raises(ValidationError, match=r"deny\[1\]"):
        Permissions(deny=["shell(ls)", "bogus"])


def test_a_person_cannot_be_asked_about_a_shell_command() -> None:
    with pytest.raises(ValidationError, match="cannot ask a person"):
        Permissions(ask=["shell(rm *)"])
    Permissions(ask=["mcp:github/merge", "connector:argocd.sync", "write(infra/**)"])


def test_an_allow_under_default_allow_decides_nothing() -> None:
    with pytest.raises(ValidationError, match="decides nothing"):
        Permissions(allow=["mcp:github/*"])
    Permissions(allow=["mcp:github/*"], default="deny")


def test_a_rule_written_twice_is_refused() -> None:
    with pytest.raises(ValidationError, match="already written"):
        Permissions(deny=["shell(rm *)", "shell(rm *)"])


def test_a_rule_with_a_schema_is_read() -> None:
    ok = Permissions(
        deny=[
            {"match": "connector:argocd.sync", "when": {"properties": {"application": {"pattern": "-prod$"}}}}
        ]
    )
    assert ok.rules()[0][0] == "deny"
    with pytest.raises(ValidationError, match=r"only a `connector:` or `mcp:`"):
        Permissions(deny=[{"match": "shell(ls)", "when": {}}])
    with pytest.raises(ValidationError, match=r"\$ref"):
        Permissions(deny=[{"match": "mcp:a/b", "when": {"$ref": "#/x"}}])


def test_policy_and_ceiling_say_nothing_by_default() -> None:
    policy = Policy.model_validate(
        {"apiVersion": "tranibor/v1", "kind": "Policy", "metadata": {"name": "p", "version": 1}}
    )
    assert policy.permissions is None
    assert policy.content is None


def test_content_injection_and_the_sandbox_setting_are_one() -> None:
    base = {"apiVersion": "tranibor/v1", "kind": "Policy", "metadata": {"name": "p", "version": 1}}
    Policy.model_validate(
        {**base, "content": {"injection": "block"}, "sandbox": {"prompt_injection": "block"}}
    )
    with pytest.raises(ValidationError, match="one setting"):
        Policy.model_validate(
            {**base, "content": {"injection": "block"}, "sandbox": {"prompt_injection": "warn"}}
        )
    with pytest.raises(ValidationError, match="one setting"):
        Policy.model_validate(
            {**base, "content": {"secrets": "mask"}, "sandbox": {"llm_security_analyzer": False}}
        )


def test_content_floors_are_bounded() -> None:
    ContentPolicy(pii={"mode": "mask", "types": ["email"]}, grounding={"mode": "warn", "min_score": 0.7})
    with pytest.raises(ValidationError):
        ContentPolicy(grounding={"mode": "warn", "min_score": 2})


def test_a_capability_request_fits_its_kind() -> None:
    CapabilityRequest(kind="tool", name="github/create_issue", reason="file the follow-up")
    CapabilityRequest(
        kind="operation", name="connector:argocd.sync", reason="deploy", arguments={"properties": {}}
    )
    CapabilityRequest(kind="host", name="api.example.com", reason="fetch the spec")
    CapabilityRequest(kind="scope", name="docs/**", reason="update the docs")
    for bad in (
        {"kind": "operation", "name": "connector:argocd.*", "reason": "x"},
        {"kind": "operation", "name": "argocd.sync", "reason": "x"},
        {"kind": "host", "name": "not a host", "reason": "x"},
        {"kind": "scope", "name": "/etc/**", "reason": "x"},
        {"kind": "tool", "name": "a/b", "reason": "x", "arguments": {}},
        {"kind": "tool", "name": "a/b", "reason": "   "},
        {"kind": "tool", "name": "a/b", "reason": "x" * 501},
        {"kind": "other", "name": "a", "reason": "x"},
    ):
        with pytest.raises(ValidationError):
            CapabilityRequest.model_validate(bad)


def test_only_a_grant_expires() -> None:
    CapabilityDecision(decision="granted", reason="read-only", expires="run")
    CapabilityDecision(decision="pending", reason="asked the responsible person")
    with pytest.raises(ValidationError):
        CapabilityDecision(decision="granted", reason="x")
    with pytest.raises(ValidationError):
        CapabilityDecision(decision="refused", reason="x", expires="run")


def test_a_human_decision_can_answer_a_capability_request() -> None:
    decision = HumanDecision(kind=HumanRequestKind.CAPABILITY, approved=True, decided_by="vincent")
    assert decision.kind == "capability"
