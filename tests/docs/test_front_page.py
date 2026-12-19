"""The repository's front page and community files lead a visitor somewhere that answers.

The README is the first page a visitor reads, and GitHub reads its community files (code of
conduct, issue forms) to say whether a project takes contributions. Until 2026-12-17 the README sent
readers to the repository's About panel for the website, whose address (GitHub Pages, switched off by
ADR 0229) answered 404, it named no first contribution, and the repository had neither a code of
conduct nor issue forms. These tests turn red if the README points back at the switched-off address,
stops linking the published documentation, the comparison, the good first issues or the plugins
repository, or if the community files go or name another contact than the publishing identity's.
"""

from __future__ import annotations

import json
import pathlib

import yaml
from tranibor_core.publishing import PUBLISHING

ROOT = pathlib.Path(__file__).resolve().parents[2]
IDENTITY = json.loads((ROOT / "packages/core/src/tranibor_core/publishing.json").read_text())
README = (ROOT / "README.md").read_text(encoding="utf-8")
FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"

#: The GitHub Pages address ADR 0229 switched off: it no longer answers.
SWITCHED_OFF = "graalsystems.github.io"


def test_the_readme_links_the_published_documentation_not_the_switched_off_pages() -> None:
    assert f"]({IDENTITY['documentation']})" in README
    assert SWITCHED_OFF not in README
    assert "About panel" not in README, "the About panel's link is a setting, outside the repository"


def test_the_readme_links_what_a_visitor_looks_for() -> None:
    for target in (
        "#-quick-start",
        "docs/positioning.md",
        IDENTITY["plugin_repository"],
        "LICENSE",
        "label%3A%22good+first+issue%22",
    ):
        assert target in README, f"the README lost its link to {target}"
    assert "\n## 🚀 Quick start\n" in README, "the top links #-quick-start"
    assert "Why Tranibor" in README


def test_the_code_of_conduct_is_there_and_names_the_publishing_identitys_contact() -> None:
    conduct = (ROOT / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    assert "Contributor Covenant" in conduct and "version 2.1" in conduct
    assert IDENTITY["security_contact"] in conduct
    assert "[INSERT CONTACT METHOD]" not in conduct
    assert "(CODE_OF_CONDUCT.md)" in README


def test_the_issue_forms_parse_and_send_a_vulnerability_elsewhere() -> None:
    forms = sorted(p for p in FORMS.glob("*.yml") if p.name != "config.yml")
    assert {p.stem for p in forms} >= {"bug", "feature", "question"}
    for path in forms:
        form = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert form["name"] and form["description"], path.name
        assert any(item.get("validations", {}).get("required") for item in form["body"]), path.name
    config = yaml.safe_load((FORMS / "config.yml").read_text(encoding="utf-8"))
    urls = {link["url"] for link in config["contact_links"]}
    assert f"{IDENTITY['source_repository']}/security/advisories/new" in urls
    assert IDENTITY["documentation"] in urls


#: The Homebrew tap (`<owner>/homebrew-tap`) installs the CLI from the release's own manifest.
BREW_INSTALL = f"brew install {PUBLISHING.owner}/tap/tranibor"


def test_the_readme_and_the_cli_reference_say_how_to_install_with_homebrew() -> None:
    assert BREW_INSTALL in README, "the README lost the Homebrew install line"
    cli = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
    assert BREW_INSTALL in cli, "docs/cli.md lost the Homebrew install line"
    assert f"https://github.com/{PUBLISHING.owner}/homebrew-tap" in cli
