"""The shape of a theme: what the contract refuses before any colour is measured."""

from __future__ import annotations

from typing import Any

import pytest
import tranibor_contracts as contracts
from tranibor_api.theme import DEFAULT_THEME, validate_theme

from .theme_fixtures import sample


def _refused(theme: dict[str, Any]) -> str:
    violations = validate_theme(theme)
    assert violations, "this theme must be refused"
    return " | ".join(str(v) for v in violations)


def _font(family: str) -> dict[str, Any]:
    return {"title": {"family": family, "weight": 300, "faces": []}}


def test_a_font_family_cannot_close_the_css_rule() -> None:
    assert "fonts.title.family" in _refused(sample(fonts=_font('Geist";}body{')))


@pytest.mark.parametrize(
    "src",
    [
        "https://evil.example/x.woff2",
        "//evil.example/x.woff2",
        "/api/v1/../x.woff2",
        "/other/x.woff2",
        "/api/v1/x woff2",
        "/api/v1/a);}body{",
    ],
)
def test_an_asset_must_be_on_the_api_of_the_same_origin(src: str) -> None:
    face = {"src": src, "weight": 300, "style": "normal"}
    assert _refused(sample(fonts={"title": {"family": "F", "weight": 300, "faces": [face]}}))
    assert _refused(sample(logo=src))


def test_the_footer_is_at_most_200_characters() -> None:
    assert "footer.text" in _refused(sample(footer={"text": "x" * 201}))


def test_the_product_name_is_1_to_40_characters() -> None:
    assert _refused(sample(product_name=""))
    assert _refused(sample(product_name="x" * 41))


def test_radii_are_bounded() -> None:
    assert _refused(sample(radius={"control": 9}))
    assert _refused(sample(radius={"surface": 13}))
    assert _refused(sample(radius={"control": -1}))
    assert _refused(sample(radius={"pill": 1000}))
    assert _refused(sample(radius={"pill": -1}))
    assert _refused(sample(radius={"pill": 2.5}))


def test_a_pill_radius_of_zero_is_a_valid_square_and_none_leaves_it_round() -> None:
    assert validate_theme(sample(radius={"pill": 0})) == []
    assert validate_theme(sample(radius={"pill": 999})) == []
    assert validate_theme(sample(radius={"control": 2})) == []  # pill absent: unchanged


def test_the_python_model_and_the_openapi_agree_on_the_radii() -> None:
    from tranibor_api.theme import ThemeRadius

    props = contracts.load_openapi()["components"]["schemas"]["Theme"]["properties"]["radius"]["properties"]
    assert set(props) == set(ThemeRadius.model_fields)
    for name, field in ThemeRadius.model_fields.items():
        bounds = {type(m).__name__: m for m in field.metadata}
        assert props[name]["maximum"] == bounds["Le"].le and props[name]["minimum"] == bounds["Ge"].ge


def test_unknown_fields_and_a_missing_mode_are_refused() -> None:
    assert _refused({**sample(), "script": "alert(1)"})
    assert _refused(sample(tokens={"dark": {}}))
    assert _refused(sample(default_mode="sepia"))
    assert validate_theme("not an object")[0].path == "theme"


def test_the_python_model_and_the_openapi_agree_on_the_role_names() -> None:
    from tranibor_api.theme import themable_roles

    schema = contracts.load_openapi()["components"]["schemas"]["ThemeTokens"]
    assert tuple(sorted(schema["properties"])) == tuple(sorted(themable_roles()))


def test_the_default_theme_is_valid() -> None:
    assert validate_theme(DEFAULT_THEME) == []


def test_the_roles_of_the_default_are_the_design_systems_101() -> None:
    from tranibor_api.theme import themable_roles

    assert len(themable_roles()) == 101 and "primary" in themable_roles() and "accent" not in themable_roles()


def test_a_theme_resolved_by_the_design_system_is_servable() -> None:
    """The fixture the contract tests share (`packages/contracts/fixtures/theme/acme.resolved.json`)."""
    import json
    from pathlib import Path

    path = Path(contracts.__file__).parent / "fixtures" / "theme" / "acme.resolved.json"
    if not path.exists():  # the fixture lives beside the package sources, not in the wheel
        path = (
            Path(__file__).parents[3] / "packages" / "contracts" / "fixtures" / "theme" / "acme.resolved.json"
        )
    theme = json.loads(path.read_text("utf-8"))
    refused = [v for v in validate_theme(theme) if v.id != "asset.prefix"]
    assert refused == []


def test_a_file_must_be_under_the_api_even_though_the_design_system_allows_any_absolute_path() -> None:
    ids = {v.id for v in validate_theme(sample(logo="/elsewhere/logo.svg"))}
    assert ids == {"asset.prefix"}
    assert validate_theme(sample(logo="/api/v1/theme-assets/logo.svg")) == []


def test_a_schema_version_other_than_1_is_refused() -> None:
    assert {v.id for v in validate_theme(sample(schema_version=2))} == {"schema.const"}


def test_the_former_names_are_refused_since_0_35_0() -> None:
    """ADR 0299 §6: the former `--tranibor-*` names were read and warned about until 0.35.0; the API now
    refuses them, by name, so a provider's or a deployment's theme in them falls back to the default."""
    from tranibor_api.theme import check_theme

    legacy = {"id": "old", "product_name": "Old", "default_mode": "dark",
              "tokens": {"dark": {"accent": "#665edf", "ink": "#EDEEF1"}, "light": {}}}  # fmt: skip
    found = validate_theme(legacy)
    assert {v.id for v in found} == {"legacy.renamed"} and all(v.severity == "error" for v in found)
    assert {v.path for v in found} == {"tokens.dark.accent", "tokens.dark.ink"}
    assert all("0.35.0" in v.message for v in found)
    # A source theme in the former names is refused the same way.
    assert {v.id for v in validate_theme({**legacy, "extends": "graal"})} >= {"legacy.renamed"}
    # With `schema_version` the names are graal's and `accent` is not a role any more.
    assert {v.id for v in validate_theme({**legacy, "schema_version": 1})} == {"schema.propertyNames"}
    assert check_theme(sample()) == []


def test_the_enterprise_edition_no_longer_reads_the_core_s_table() -> None:
    """`LEGACY_ROLES` was public for the enterprise edition to tell the two vocabularies apart; it keeps its
    own table since tranibor-ee#179, and the core's is private."""
    import tranibor_api.theme as theme_module

    assert not hasattr(theme_module, "LEGACY_ROLES")
    assert not hasattr(theme_module, "LEGACY_NAMES_UNTIL")


def test_normalising_twice_never_moves_a_colour() -> None:
    """`danger`, `info`: legacy text names AND graal solid roles; a legacy-only name makes it legacy."""
    from tranibor_api.theme import _LEGACY_ROLES, normalise_legacy

    graal_only = {"id": "g", "tokens": {"dark": {"danger": "#ff6363", "info": "#60a5fa"}, "light": {}}}
    once, found = normalise_legacy(graal_only)
    assert once["tokens"]["dark"] == {"danger": "#ff6363", "info": "#60a5fa"} and found == []
    legacy = {"id": "l", "tokens": {"dark": {"danger": "#ff6363", "ok": "#35d399"}, "light": {}}}
    first, _ = normalise_legacy(legacy)
    assert first["tokens"]["dark"] == {"danger-text": "#ff6363", "success-text": "#35d399"}
    second, again = normalise_legacy(first)  # still without schema_version: now graal-only names
    assert second == first and again == []
    assert list(_LEGACY_ROLES)[:2] == ["surface", "raised"]  # roles.json order


def test_a_graal_name_set_explicitly_beats_its_legacy_alias() -> None:
    from tranibor_api.theme import normalise_legacy

    doc = {"id": "x", "tokens": {"dark": {"accent": "#111111", "primary": "#222222"}, "light": {}}}
    out, found = normalise_legacy(doc)
    assert out["tokens"]["dark"]["primary"] == "#222222"
    assert {v.id for v in found} == {"legacy.renamed", "legacy.conflict"}


def test_a_theme_with_a_shipped_parent_and_a_hashed_asset_url_is_accepted() -> None:
    face = {"src": "/api/v1/theme/assets/" + "a" * 64 + ".woff2", "weight": 400, "style": "normal"}
    theme = sample(extends="graal", fonts={"sans": {"family": "Acme", "weight": 400, "faces": [face]}})
    assert validate_theme(theme) == []
