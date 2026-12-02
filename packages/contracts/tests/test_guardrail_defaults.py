"""S91-07: the injection check blocks and the gateway masks secrets, unless the project says otherwise."""

from __future__ import annotations

from tranibor_adapters.base import llm_guard_plan
from tranibor_contracts import SandboxPolicy
from tranibor_core import parse_policy

HEAD = "apiVersion: tranibor/v1\nkind: Policy\nmetadata:\n  name: t\n  version: 1\n"


class _Guarded:
    capabilities = frozenset({"llm_guard"})


class _Unguarded:
    capabilities = frozenset()


def test_the_defaults_block_and_mask() -> None:
    sandbox = SandboxPolicy()
    assert sandbox.prompt_injection == "block"
    assert sandbox.llm_security_analyzer is True


def test_a_project_without_the_keys_gets_block_and_masking() -> None:
    sandbox = parse_policy(HEAD + "sandbox:\n  runtime: default\n").sandbox
    assert sandbox.prompt_injection == "block"
    assert sandbox.llm_security_analyzer is True
    assert llm_guard_plan(sandbox, _Guarded()) == (True, None)


def test_a_project_that_set_a_value_keeps_it() -> None:
    sandbox = parse_policy(
        HEAD + "sandbox:\n  prompt_injection: warn\n  llm_security_analyzer: false\n"
    ).sandbox
    assert sandbox.prompt_injection == "warn"
    assert llm_guard_plan(sandbox, _Guarded()) == (False, None)


def test_a_gateway_without_the_guard_degrades_when_the_value_is_the_default() -> None:
    mask, reason = llm_guard_plan(SandboxPolicy(), _Unguarded())
    assert mask is False and reason is not None


def test_a_gateway_without_the_guard_refuses_when_the_value_was_written() -> None:
    sandbox = parse_policy(HEAD + "sandbox:\n  llm_security_analyzer: true\n").sandbox
    mask, reason = llm_guard_plan(sandbox, _Unguarded())
    assert mask is True and reason is not None
