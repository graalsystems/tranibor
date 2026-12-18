# SPDX-License-Identifier: Apache-2.0
"""`diff_size_max` reads the bound for the work item's size, leaves generated files out of the count, and
says the bound, where it comes from and what it left out.

Found in production: a work item approved at size L implemented its specification fully and was refused
at "3244 lines changed > 3000", 202 of them a regenerated `uv.lock`; raising the policy's bound changed
nothing, because the workflow's declaration wrote its own numbers and the verdict did not say so."""

from __future__ import annotations

from typing import Any

from tranibor_core import evaluate
from tranibor_software_delivery.gates import DeliveryFacts, delivery_context, excluded

#: The change of the production case: the code, and a regenerated lock file.
CHANGE: dict[str, int] = {"src/billing/total.py": 1900, "tests/test_total.py": 1080, "uv.lock": 202}


def _facts(**overrides: Any) -> DeliveryFacts:
    values: dict[str, Any] = {
        "changed_files": list(CHANGE),
        "additions": sum(CHANGE.values()),
        "deletions": 0,
        "file_lines": dict(CHANGE),
        "max_diff": (60, 3000),
        "size": "L",
        **overrides,
    }
    return DeliveryFacts(**values)


def test_a_lock_file_counts_neither_in_files_nor_in_lines() -> None:
    out = evaluate("diff_size_max", delivery_context(_facts()), {})

    assert out.passed, out.detail
    assert out.detail == (
        "2 files ≤ 60 / 2980 lines ≤ 3000 for size L (the policy's bound); "
        "202 lines of 1 generated file not counted: uv.lock"
    )


def test_a_policy_that_excludes_nothing_counts_the_lock_file() -> None:
    out = evaluate("diff_size_max", delivery_context(_facts(diff_exclude=[])), {})

    assert not out.passed
    assert out.detail == "3182 lines changed > 3000 for size L (the policy's bound)"


def test_the_workflow_s_numbers_win_and_the_verdict_names_them_and_the_policy_s() -> None:
    """The policy says 4000 for size L; the declaration writes 3000: the declaration holds, and the
    verdict says so, with the policy's bound beside it."""
    facts = _facts(max_diff=(60, 4000), file_lines={**CHANGE, "src/billing/total.py": 2100})
    facts = DeliveryFacts(**{**facts.as_mapping(), "additions": 3382})

    out = evaluate("diff_size_max", delivery_context(facts), {"files": 60, "lines": 3000})

    assert not out.passed
    assert out.detail == (
        "3180 lines changed > 3000 for size L (the workflow's declaration; the policy says 60 files / "
        "4000 lines); 202 lines of 1 generated file not counted: uv.lock"
    )
    assert evaluate("diff_size_max", delivery_context(facts), {}).passed, "the policy's 4000 when it governs"


def test_a_declaration_may_bound_by_size() -> None:
    params = {"files": 60, "lines": {"S": 800, "L": 4000}}
    assert evaluate("diff_size_max", delivery_context(_facts()), params).passed
    small = evaluate("diff_size_max", delivery_context(_facts(size="S")), params)
    assert not small.passed and small.detail.startswith("2980 lines changed > 800 for size S")


def test_mixed_sources_are_named_each() -> None:
    out = evaluate("diff_size_max", delivery_context(_facts(size=None)), {"lines": 5000})
    assert out.passed and out.detail.startswith(
        "2 files ≤ 60 / 2980 lines ≤ 5000 (files from the policy, lines from the workflow's declaration; "
        "the policy says 60 files / 3000 lines)"
    )


def test_a_change_that_touches_nothing_else_passes_a_no_change_bound_only_if_it_holds_no_file() -> None:
    """`files: 0` (an audit step) still refuses any file a person reads; only generated files are left out."""
    only_lock = _facts(changed_files=["uv.lock"], additions=202, file_lines={"uv.lock": 202})
    assert evaluate("diff_size_max", delivery_context(only_lock), {"files": 0}).passed
    assert not evaluate("diff_size_max", delivery_context(_facts()), {"files": 0}).passed


def test_the_default_patterns_match_at_the_root_and_in_a_folder() -> None:
    from tranibor_contracts.delivery import DEFAULT_DIFF_EXCLUDE

    patterns = list(DEFAULT_DIFF_EXCLUDE)
    for path in ("uv.lock", "api/uv.lock", "web/package-lock.json", "pnpm-lock.yaml", "svc/go.sum"):
        assert excluded(path, patterns), path
    for path in ("src/lock.py", "docs/uv.lock.md", "package.json"):
        assert not excluded(path, patterns), path


def test_facts_read_before_the_fields_existed_count_as_before() -> None:
    """A mapping without `file_lines` or `size` (a provider of an older worker): the lock file is still
    left out of the files, its lines cannot be, and no size is named."""
    raw = {"changed_files": ["a.py", "uv.lock"], "additions": 10, "deletions": 0, "max_diff": [60, 3000]}
    out = evaluate("diff_size_max", delivery_context(DeliveryFacts.from_mapping(raw)), {})
    assert out.passed and out.detail.startswith("1 files ≤ 60 / 10 lines ≤ 3000 (the policy's bound)")
