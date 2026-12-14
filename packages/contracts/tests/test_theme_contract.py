"""The `Theme` schema of the OpenAPI speaks the graal design system's role names.

A theme resolved by `@graalsystems/theme` (`fixtures/theme/acme.resolved.json`: the design system's example,
`acme.resolved.json`, with its files under `/api/v1/`, the prefix the console's CSP allows) must
validate against the contract; an unknown role or a bad colour must not.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "theme" / "acme.resolved.json"


def _validator() -> Draft202012Validator:
    spec = contracts.load_openapi()
    return Draft202012Validator({"$ref": "#/components/schemas/Theme", "components": spec["components"]})


def _resolved() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _errors(theme: dict[str, Any]) -> list[str]:
    return [e.message for e in _validator().iter_errors(theme)]


def test_a_theme_resolved_by_the_design_system_validates() -> None:
    assert _errors(_resolved()) == []


def test_the_tokens_schema_lists_the_101_graal_roles_in_alphabetical_order() -> None:
    props = list(contracts.load_openapi()["components"]["schemas"]["ThemeTokens"]["properties"])
    assert len(props) == 101
    assert props == sorted(props)
    assert not any(name.startswith("tranibor-") for name in props)
    assert {"background", "surface-1", "primary", "primary-text", "ansi-bright-white"} <= set(props)


def test_every_role_accepts_a_hex_and_an_oklch_colour() -> None:
    roles = list(contracts.load_openapi()["components"]["schemas"]["ThemeTokens"]["properties"])
    theme = _resolved()
    theme["tokens"] = {
        "dark": dict.fromkeys(roles, "#0a0b0c"),
        "light": dict.fromkeys(roles, "oklch(0.62 0.19 259.5)"),
    }
    assert _errors(theme) == []


@pytest.mark.parametrize("role", ["tranibor-accent", "accent", "surface", "--g-primary", "Primary", ""])
def test_an_unknown_or_legacy_role_is_refused(role: str) -> None:
    theme = _resolved()
    theme["tokens"]["dark"][role] = "#123456"
    assert _errors(theme)


@pytest.mark.parametrize(
    "colour",
    [
        "red",
        "#fff",
        "#12345678",
        "var(--x)",
        "rgb(1 2 3)",
        "oklch(1.2 0.1 10)",
        "oklch(0.5 0.1 361)",
        "oklch(0.5 0.1 10 / 0.5)",
        "oklch(0.5,0.1,10)",
        "oklch(0.5 0.1 10);}body{",
    ],
)
def test_a_bad_colour_is_refused(colour: str) -> None:
    theme = _resolved()
    theme["tokens"]["light"]["primary"] = colour
    assert _errors(theme)


def test_the_rest_of_the_theme_is_still_closed() -> None:
    for broken in (
        {"script": "alert(1)"},
        {"schema_version": 2},
        {"logo": "/other/../x.svg"},
        {"radius": {"control": 9}},
        {"default_mode": "sepia"},
    ):
        assert _errors({**copy.deepcopy(_resolved()), **broken}), broken
