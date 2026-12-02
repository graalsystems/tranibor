"""One decision function over the rules and the lists a policy already has (S91-19, ADR 0257 §3)."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts.permissions import Permissions
from tranibor_core import load_preset
from tranibor_core.permissions import Call, Level, compile_legacy, decide, levels_of, silent_rules


def _p(**lists: Any) -> Permissions:
    return Permissions.model_validate(lists)


GITHUB_DELETE = Call("mcp", "github", "delete_repo")
SYNC_PROD = Call("connector", "argocd", "sync", {"application": "billing-prod"})
SYNC_DEV = Call("connector", "argocd", "sync", {"application": "billing-dev"})

#: (permissions of one level, call, effect, the rule that decided)
CASES: list[tuple[Permissions, Call, str, str | None]] = [
    (_p(deny=["mcp:github/delete_*"]), GITHUB_DELETE, "deny", "mcp:github/delete_*"),
    (_p(deny=["mcp:github/delete_*"]), Call("mcp", "github", "get_repo"), "allow", None),
    (_p(deny=["mcp:github/delete_*"]), Call("mcp", "gitlab", "delete_repo"), "allow", None),
    (_p(ask=["mcp:github/delete_*"]), GITHUB_DELETE, "ask", "mcp:github/delete_*"),
    (_p(ask=["mcp:github/*"], deny=["mcp:github/delete_*"]), GITHUB_DELETE, "deny", "mcp:github/delete_*"),
    (
        _p(allow=["mcp:github/get_*"], default="deny"),
        Call("mcp", "github", "get_repo"),
        "allow",
        "mcp:github/get_*",
    ),
    (_p(allow=["mcp:github/get_*"], default="deny"), GITHUB_DELETE, "deny", None),
    (_p(default="ask"), GITHUB_DELETE, "ask", None),
    (_p(deny=["mcp:*/delete_*"]), Call("mcp", "", "delete_all"), "deny", "mcp:*/delete_*"),
    (_p(deny=["mcp:github/delete_*"]), Call("mcp", "", "delete_all"), "allow", None),
    (
        _p(ask=["connector:argocd.sync(application=*-prod)"]),
        SYNC_PROD,
        "ask",
        "connector:argocd.sync(application=*-prod)",
    ),
    (_p(ask=["connector:argocd.sync(application=*-prod)"]), SYNC_DEV, "allow", None),
    (
        _p(deny=["connector:argocd.sync(application!=*-dev)"]),
        SYNC_PROD,
        "deny",
        "connector:argocd.sync(application!=*-dev)",
    ),
    (_p(deny=["connector:argocd.sync(application!=*-dev)"]), SYNC_DEV, "allow", None),
    # No arguments yet (a listing): a conditional rule is settled by the call itself.
    (
        _p(deny=["connector:argocd.sync(application=*-prod)"]),
        Call("connector", "argocd", "sync"),
        "allow",
        None,
    ),
    (_p(deny=["connector:argocd.*"]), Call("connector", "argocd", "sync"), "deny", "connector:argocd.*"),
    (
        _p(deny=["shell(terraform apply*)"]),
        Call("shell", "terraform apply -auto-approve"),
        "deny",
        "shell(terraform apply*)",
    ),
    (_p(deny=["shell(terraform apply*)"]), Call("shell", "terraform plan"), "allow", None),
    (
        _p(deny=["write(.github/workflows/**)"]),
        Call("write", ".github/workflows/ci.yml"),
        "deny",
        "write(.github/workflows/**)",
    ),
    (_p(deny=["write(.github/workflows/**)"]), Call("write", "src/ci.yml"), "allow", None),
    (_p(deny=["read(secrets/**)"]), Call("read", "secrets/a/b.txt"), "deny", "read(secrets/**)"),
    (_p(deny=["egress(*.example.com)"]), Call("egress", "api.example.com"), "deny", "egress(*.example.com)"),
    (_p(deny=["egress(*.example.com)"]), Call("egress", "example.org"), "allow", None),
    (_p(deny=["model(openai/*)"]), Call("model", "openai/gpt-4o"), "deny", "model(openai/*)"),
    (_p(deny=["model(openai/*)"]), Call("model", "anthropic/claude"), "allow", None),
]


@pytest.mark.parametrize(("permissions", "call", "effect", "rule"), CASES)
def test_a_rule_and_a_call_give_an_effect_and_name_the_rule(
    permissions: Permissions, call: Call, effect: str, rule: str | None
) -> None:
    decision = decide(call, [Level("project", permissions)])
    assert (decision.effect, decision.rule) == (effect, rule)


def test_a_when_schema_is_the_condition_of_an_object_rule() -> None:
    permissions = _p(
        deny=[
            {
                "match": "connector:argocd.sync",
                "when": {"properties": {"application": {"pattern": "-prod$"}}, "required": ["application"]},
            }
        ]
    )
    assert decide(SYNC_PROD, [Level("project", permissions)]).effect == "deny"
    assert decide(SYNC_DEV, [Level("project", permissions)]).effect == "allow"


def test_the_strictest_level_wins_and_an_allow_opens_nothing() -> None:
    ceiling = Level("ceiling", _p(deny=["mcp:github/delete_*"]))
    project = Level("project", _p(allow=["mcp:github/delete_*"], default="deny"))
    agent = Level("agent", _p(ask=["mcp:github/*"]))
    decision = decide(GITHUB_DELETE, [ceiling, project, agent])
    assert (decision.effect, decision.level, decision.rule) == ("deny", "ceiling", "mcp:github/delete_*")
    assert decision.trail == (
        ("ceiling", "deny", "mcp:github/delete_*"),
        ("project", "allow", "mcp:github/delete_*"),
        ("agent", "ask", "mcp:github/*"),
    )
    # Without the ceiling's rule the agent's `ask` is the strictest left.
    assert decide(GITHUB_DELETE, [project, agent]).effect == "ask"


def test_no_rule_anywhere_allows_and_says_so() -> None:
    decision = decide(GITHUB_DELETE, [Level("ceiling", None), Level("project", None), Level("agent", None)])
    assert decision.effect == "allow" and decision.rule is None and decision.allowed


def test_the_lists_a_policy_has_compile_into_rules_marked_legacy() -> None:
    policy = load_preset("team").model_copy(deep=True)  # the preset is cached: never mutate it
    policy.scope.deny_paths = [".github/workflows/**", "secrets/**"]
    policy.sandbox.deny_commands = ["rm -rf *"]
    compiled = compile_legacy(policy)
    assert compiled.deny == ["write(.github/workflows/**)", "write(secrets/**)", "shell(rm -rf *)"]

    levels = levels_of(ceiling=None, policy=policy)
    refused = decide(Call("write", "secrets/key.pem"), levels)
    assert (refused.effect, refused.source, refused.rule) == ("deny", "legacy", "write(secrets/**)")
    assert decide(Call("shell", "rm -rf /"), levels).source == "legacy"
    assert decide(Call("write", "src/a.py"), levels).effect == "allow"


def test_a_legacy_pattern_the_grammar_cannot_read_is_left_to_its_own_list() -> None:
    policy = load_preset("team").model_copy(deep=True)  # the preset is cached: never mutate it
    policy.scope.deny_paths = ["/etc/**", "src/../x"]
    policy.sandbox.deny_commands = []
    assert compile_legacy(policy).deny == []


def test_a_rule_that_decides_nothing_is_reported() -> None:
    permissions = _p(deny=["mcp:github/*"], ask=["mcp:github/delete_*"])
    assert silent_rules(permissions) == [
        "`ask: mcp:github/delete_*` decides nothing: a `deny` rule of the same level covers it"
    ]
    assert silent_rules(_p(ask=["mcp:github/delete_*"])) == []
    assert silent_rules(None) == []
