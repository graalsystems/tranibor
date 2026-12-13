"""The documentation site (Docusaurus) is on the graal design system: Infima reads the `--g-*` roles."""

from __future__ import annotations

import json
import pathlib
import re

WEBSITE = pathlib.Path(__file__).resolve().parents[2] / "website"
CUSTOM_CSS = WEBSITE / "src" / "css" / "custom.css"
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(", re.IGNORECASE)
# What Infima needs to look like the product in both modes.
REQUIRED = (
    "--ifm-color-primary",
    "--ifm-background-color",
    "--ifm-background-surface-color",
    "--ifm-font-color-base",
    "--ifm-link-color",
    "--ifm-font-family-base",
    "--ifm-navbar-background-color",
    "--ifm-footer-background-color",
)


def _declarations() -> dict[str, str]:
    css = re.sub(r"/\*.*?\*/", "", CUSTOM_CSS.read_text("utf-8"), flags=re.DOTALL)
    return dict(re.findall(r"(--ifm-[\w-]+)\s*:\s*([^;]+);", css))


def test_infima_variables_are_mapped_to_the_design_system_roles() -> None:
    declared = _declarations()
    for name in REQUIRED:
        assert name in declared, f"custom.css must map {name}"
        assert "var(--g-" in declared[name], f"{name} must read a --g-* role, not {declared[name]!r}"


def test_the_site_holds_no_colour_literal() -> None:
    assert not COLOUR.findall(CUSTOM_CSS.read_text("utf-8"))


def test_the_stylesheet_imports_the_tokens_and_the_fonts() -> None:
    css = CUSTOM_CSS.read_text("utf-8")
    assert '@import "@graalsystems/tokens/tokens.css"' in css
    assert '@import "@graalsystems/fonts/fonts.css"' in css
    dependencies = json.loads((WEBSITE / "package.json").read_text("utf-8"))["dependencies"]
    assert dependencies["@graalsystems/tokens"] == "0.1.0" == dependencies["@graalsystems/fonts"]


def test_the_config_loads_it_and_mirrors_the_colour_mode() -> None:
    """Docusaurus's `data-theme` becomes the design system's `data-mode`, or the tokens never switch."""
    config = (WEBSITE / "docusaurus.config.ts").read_text("utf-8")
    assert "customCss: './src/css/custom.css'" in config
    assert 'setAttribute("data-mode"' in config and 'attributeFilter:["data-theme"]' in config
