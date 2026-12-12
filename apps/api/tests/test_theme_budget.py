"""The contrast budget of a served theme: `budget.json` of the graal design system, evaluated in the API."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from tranibor_api.theme import (
    DEFAULT_THEME,
    MODES,
    check_theme,
    contrast_ratio,
    effective_tokens,
    evaluate_budget,
    load_defaults,
    themable_roles,
    validate_theme,
)

from .theme_fixtures import SAMPLE_THEME


def _messages(theme: dict[str, Any]) -> str:
    return " | ".join(str(v) for v in validate_theme(theme))


def _ids(theme: dict[str, Any]) -> set[str]:
    return {v.id for v in validate_theme(theme)}


def _with(mode: str, **tokens: str) -> dict[str, Any]:
    theme = copy.deepcopy(DEFAULT_THEME)
    theme["tokens"][mode] = {k.replace("_", "-"): v for k, v in tokens.items()}
    return theme


def test_the_defaults_have_101_roles_and_pass_their_own_budget() -> None:
    assert len(themable_roles()) == 101
    for mode in MODES:
        assert set(load_defaults()[mode]) == set(themable_roles())
    assert evaluate_budget(DEFAULT_THEME) == []
    assert validate_theme(DEFAULT_THEME) == []


def test_the_defaults_are_the_design_systems_not_a_stub() -> None:
    defaults = load_defaults()
    assert defaults["dark"]["background"] == "#0c0d10"
    assert effective_tokens(DEFAULT_THEME, "dark") == defaults["dark"]
    assert effective_tokens(DEFAULT_THEME, "light") == defaults["light"]


def test_a_neutral_sample_palette_passes_in_both_modes() -> None:
    assert validate_theme(SAMPLE_THEME) == []


def test_ink_that_is_too_hard_is_refused() -> None:
    theme = _with("light", foreground="#000000", background="#ffffff", **{"surface-1": "#ffffff"})
    assert "budget.ink.max" in _ids(theme)


def test_ink_that_is_too_soft_is_refused() -> None:
    assert "budget.ink.min" in _ids(_with("light", foreground="#9a9a9a"))


def test_text_on_a_primary_fill_needs_aa() -> None:
    assert "budget.solid.primary" in _ids(_with("light", primary="#ffcc00", primary_foreground="#ffffff"))


def test_a_tone_text_must_read_on_its_own_subtle_fill() -> None:
    assert "budget.tone.text-on-subtle" in _ids(_with("dark", danger_text="#222222"))


def test_a_categorical_hue_and_the_info_tone_must_read_too() -> None:
    """ADR 0120: a brand theme may recolour the hues that orient, under the same budget."""
    assert "budget.identity.text-on-surface" in _ids(_with("light", cat_3_text="#ffe9a0"))
    assert "budget.tone.text-on-surface" in _ids(_with("dark", info_text="#0d2847"))
    assert validate_theme(_with("dark", cat_1_text="#9eb1ff")) == []


def test_a_control_border_that_vanishes_is_refused() -> None:
    assert "budget.nontext.input" in _ids(_with("light", input="#f0f0f0"))


def test_the_hairline_floor_is_1_2_and_not_the_former_1_3() -> None:
    """D-1: the Graphite palette measures 1.26 to 1.27; the former tranibor floor of 1.3 refused it."""
    defaults = load_defaults()["dark"]
    assert contrast_ratio(defaults["border"], defaults["background"]) > 1.2


def test_the_sidebar_must_be_darker_than_the_page() -> None:
    assert "budget.sidebar.darker" in _ids(_with("dark", sidebar="#ffffff"))


def test_the_focus_ring_must_be_visible() -> None:
    assert "budget.nontext.ring" in _ids(_with("light", ring="#fcfcfd"))


def test_a_light_override_does_not_alter_the_dark_mode() -> None:
    theme = _with("light", foreground="#000000")
    assert effective_tokens(theme, "dark") == load_defaults()["dark"]
    assert "[light mode]" in _messages(theme)
    assert "[dark mode]" not in _messages(theme)


def test_a_derived_role_follows_its_base_colour() -> None:
    """`primary-subtle` is a mix of `primary` and `background`: overriding the base moves it."""
    base = effective_tokens(DEFAULT_THEME, "dark")
    moved = effective_tokens(_with("dark", primary="#ff0000"), "dark")
    assert moved["primary"] == "#ff0000" and moved["primary-subtle"] != base["primary-subtle"]
    assert moved["primary-text"] == base["primary-text"]  # a literal of the defaults: not derived


@pytest.mark.parametrize("bad", ["#fff", "red", "var(--x)", "#12345g", "rgb(0,0,0)", "#ffffff80", ""])
def test_a_colour_that_is_not_hex_or_oklch_is_refused(bad: str) -> None:
    assert validate_theme(_with("dark", primary=bad)) != []


def test_oklch_is_accepted_and_measured_and_must_stay_in_gamut() -> None:
    assert validate_theme(_with("dark", primary="oklch(0.55 0.2 275)")) == []
    assert "budget.gamut.srgb" in _ids(_with("dark", primary="oklch(0.6 0.4 145)"))


def test_a_trailing_newline_does_not_slip_past_a_pattern() -> None:
    """Python's `$` matches before a final newline; the schema's does not."""
    assert validate_theme(_with("dark", primary="#665edf\n")) != []
    assert validate_theme({**DEFAULT_THEME, "logo": "/api/v1/logo.svg\n"}) != []


def test_an_unknown_role_is_refused_by_name() -> None:
    assert "tokens.dark.shadow-raised" in _messages(_with("dark", **{"shadow-raised": "#000000"}))
    assert "schema.propertyNames" in _ids(_with("dark", shadow="#000000"))  # not an overridable role


def test_upper_case_hex_is_accepted_and_measured() -> None:
    assert validate_theme(_with("dark", primary="#1F7A5A", primary_hover="#18654A")) == []


def test_the_ratio_is_the_wcag_one() -> None:
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21)
    assert contrast_ratio("#767676", "#ffffff") == pytest.approx(4.54, abs=0.01)


def test_chart_colours_that_cannot_be_told_apart_are_a_warning_not_a_refusal() -> None:
    theme = _with("dark", **{f"chart-{n}": "#4d8dff" for n in range(1, 6)})
    findings = [v for v in check_theme(theme) if v.id == "budget.cvd.series"]
    assert findings and findings[0].severity == "warning"
    assert "budget.cvd.series" not in _ids(theme)
    assert "budget.cvd.series" in {v.id for v in validate_theme_strict(theme)}


def validate_theme_strict(theme: dict[str, Any]) -> list[Any]:
    return [v for v in check_theme(theme, strict=True) if v.severity == "error"]
