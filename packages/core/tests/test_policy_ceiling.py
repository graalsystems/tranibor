"""The organisation's policy ceiling (S27-05): a project policy may only tighten it."""

from __future__ import annotations

from tranibor_core.policy import PolicyEngine, load_preset
from tranibor_core.policy_ceiling import PolicyCeiling, clamp, widenings

CEILING = PolicyCeiling.model_validate(
    {
        "budgets": {
            "ticket_usd": {"M": 20},
            "stage_usd": {"default": {"M": 6}, "implement": {"M": 10}},
            "max_turns": {"default": 60},
            "max_minutes": {"implement": 45},
            "tool_calls_per_run": 50,
            "daily_project_usd": 100,
        },
        "attempts": {"default_max": 2, "by_role": {"implement": 2}},
        "delivery": {"scope": {"max_diff_lines": 2000}},
        "findings": {"max_per_run": 3},
    }
)


def test_each_widened_field_is_named() -> None:
    solo = load_preset("solo")  # ticket M 25, stage implement M 12, review M 6, max_turns implement 120…
    found = widenings(solo, CEILING)
    assert "budgets.ticket_usd.M: 25 exceeds the organisation's ceiling of 20" in found
    assert "budgets.stage_usd.implement.M: 12 exceeds the organisation's ceiling of 10" in found
    assert "budgets.stage_usd.default.M: 8 exceeds the organisation's ceiling of 6" in found
    assert "budgets.stage_usd.review.M: 6 exceeds the organisation's ceiling of 6" not in found
    assert "budgets.max_turns.implement: 120 exceeds the organisation's ceiling of 60" in found
    assert "budgets.max_minutes.implement: 90 exceeds the organisation's ceiling of 45" in found
    assert "budgets.tool_calls_per_run: unlimited exceeds the organisation's ceiling of 50" in found
    assert "budgets.daily_project_usd: 150 exceeds the organisation's ceiling of 100" in found
    assert "attempts.by_role.implement: 3 exceeds the organisation's ceiling of 2" in found
    assert "delivery.scope.max_diff_lines: 3000 exceeds the organisation's ceiling of 2000" in found
    assert "findings.max_per_run: 5 exceeds the organisation's ceiling of 3" in found


def test_a_policy_within_the_ceiling_widens_nothing() -> None:
    clamped, said = clamp(load_preset("solo"), CEILING)
    assert said, "the preset is above this ceiling"
    assert widenings(clamped, CEILING) == [], "clamped, it is within"
    engine = PolicyEngine(clamped)
    assert engine.budget_ticket("M") == 20 and engine.budget_ticket("L") == 60, "only the capped size moves"
    assert engine.stage_usd("implement", "M") == 10 and engine.stage_usd("implement", "L") == 25
    assert engine.stage_usd("review", "M") == 6 and engine.stage_usd("refine", "M") == 4
    assert engine.max_turns("implement") == 60 and engine.max_turns("triage") == 10
    assert engine.attempts_for("implement") == 2 and engine.max_tool_calls_per_run() == 50


def test_defaults_the_policy_does_not_write_are_compared_too() -> None:
    bare = load_preset("solo").model_copy(deep=True)
    bare.budgets.ticket_usd = {}
    assert "budgets.ticket_usd.M: 25 exceeds the organisation's ceiling of 20" in widenings(bare, CEILING)


def test_no_ceiling_no_limit() -> None:
    assert widenings(load_preset("solo"), None) == []
    assert clamp(load_preset("solo"), None)[1] == []


# ── tool scripts (S57-05, ADR 0122 §6): the ceiling can only forbid them ──


def _offering(**tools: object) -> object:
    from tranibor_contracts import Policy

    solo = load_preset("solo")
    return Policy.model_validate(solo.model_dump(mode="json") | {"tools": tools})


def test_a_ceiling_that_forbids_tool_scripts_refuses_each_offer() -> None:
    from tranibor_contracts import Policy

    ceiling = PolicyCeiling.model_validate({"tools": {"scripts": "off"}})
    policy = _offering(
        scripts="offer", per_role={"review": {"scripts": "off"}, "triage": {"scripts": "offer"}}
    )
    assert isinstance(policy, Policy)
    found = widenings(policy, ceiling)
    assert found == [
        "tools.scripts: `offer` is refused, the organisation forbids tool scripts",
        "tools.per_role.triage.scripts: `offer` is refused, the organisation forbids tool scripts",
    ]
    clamped, said = clamp(policy, ceiling)
    assert said == found
    assert [clamped.tools.for_role(role) for role in ("implement", "review", "triage")] == [None] * 3
    assert policy.tools.scripts == "offer", "the written policy is left as written"


def test_a_policy_that_does_not_offer_scripts_is_within_a_forbidding_ceiling() -> None:
    ceiling = PolicyCeiling.model_validate({"tools": {"scripts": "off"}})
    assert widenings(load_preset("solo"), ceiling) == []
    off = _offering(scripts="off", max_concurrent_calls=8, per_role={"review": {"max_concurrent_calls": 2}})
    assert widenings(off, ceiling) == []  # type: ignore[arg-type]


def test_a_ceiling_that_allows_or_omits_scripts_leaves_the_project_free() -> None:
    offering = _offering(scripts="offer")
    for ceiling in ({}, {"tools": {}}, {"tools": {"scripts": "offer"}}, {"tools": {"scripts": None}}):
        assert widenings(offering, PolicyCeiling.model_validate(ceiling)) == [], ceiling  # type: ignore[arg-type]


def test_the_diff_bounds_are_the_plugin_s_section_of_the_ceiling() -> None:
    """S83-13 (ADR 0181): the ceiling caps the diff bounds in its `delivery` section, the software-delivery
    plugin's, and clamps the policy's section of the same name; the former place is refused, naming it."""
    import pytest
    from pydantic import ValidationError
    from tranibor_contracts.delivery import PLUGIN, CeilingDelivery

    assert CEILING.delivery.scope.max_diff_lines == 2000 and CeilingDelivery.__plugin__ == PLUGIN
    clamped, said = clamp(load_preset("solo"), CEILING)
    assert clamped.delivery.scope.max_diff_lines == 2000 and clamped.delivery.scope.max_diff_files == 60
    assert any(line.startswith("delivery.scope.max_diff_lines") for line in said)
    capped = PolicyCeiling.model_validate({"delivery": {"scope": {"max_diff_files": 10}}})
    assert "delivery.scope.max_diff_files: 60 exceeds the organisation's ceiling of 10" in widenings(
        load_preset("solo"), capped
    )
    for former in ("max_diff_files", "max_diff_lines"):
        with pytest.raises(ValidationError, match=f"`scope.{former}` moved to the `delivery` section"):
            PolicyCeiling.model_validate({"scope": {former: 10}})
    assert "max_diff_files" not in PolicyCeiling.model_json_schema()["$defs"]["CeilingScope"]["properties"]


def test_the_ceiling_content_floors_hold_under_the_project() -> None:
    from tranibor_contracts.permissions import ContentPolicy, PiiGuard

    ceiling = PolicyCeiling(
        content=ContentPolicy(injection="block", secrets="mask", pii=PiiGuard(mode="mask", types=["email"]))
    )
    policy = load_preset("solo").model_copy(deep=True)
    policy.sandbox.prompt_injection = "warn"
    policy.sandbox.llm_security_analyzer = False
    policy.content = ContentPolicy(pii=PiiGuard(mode="block", types=["iban"]))
    clamped, _ = clamp(policy, ceiling)
    assert clamped.content is not None and clamped.content.pii is not None
    assert (clamped.content.pii.mode, clamped.content.pii.types) == ("block", ["email", "iban"])
    assert clamped.sandbox.prompt_injection == "block" and clamped.sandbox.llm_security_analyzer is True
    assert policy.sandbox.prompt_injection == "warn", "the project's own policy is untouched"


def test_the_regulated_ceiling_preset_forbids_loosening_and_masks_what_a_pattern_finds() -> None:
    from tranibor_core.policy_ceiling import ceiling_preset

    ceiling = ceiling_preset("regulated")
    assert ceiling.guardrails.prompt_injection == "block" and ceiling.guardrails.secret_masking == "required"
    assert ceiling.content is not None and ceiling.content.pii is not None
    assert ceiling.content.pii.mode == "mask" and "iban" in ceiling.content.pii.types
    import pytest

    with pytest.raises(ValueError, match="unknown ceiling preset"):
        ceiling_preset("nope")


def test_a_bound_by_size_is_capped_size_by_size() -> None:
    """A policy's diff bound by size (`{S: 800, L: 4000}`) is held to the ceiling's number at each size: the
    size over it is named and lowered, the sizes under it are kept."""
    from tranibor_contracts import Policy

    policy = Policy.model_validate(
        {
            "metadata": {"name": "sized", "version": 1},
            "delivery": {"scope": {"max_diff_lines": {"S": 800, "L": 4000}}},
        }
    )
    said = widenings(policy, CEILING)
    assert "delivery.scope.max_diff_lines.L: 4000 exceeds the organisation's ceiling of 2000" in said
    assert not any(line.startswith("delivery.scope.max_diff_lines.S") for line in said)
    clamped, _ = clamp(policy, CEILING)
    assert clamped.delivery.scope.max_diff_lines == {"S": 800, "L": 2000}
