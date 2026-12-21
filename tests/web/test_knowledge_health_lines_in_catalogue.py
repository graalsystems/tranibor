"""S88-10: the console's catalogue names every line of a knowledge base's health report, in both languages.

The API sends each line with a stable code (`key`) and an English `label`
(`apps/api/src/tranibor_api/knowledge/health.py`, one `Line("<code>", ...)` each). The console's health card
renders `partsA.knowledgeHealth.line.<code>` for a code it knows (`LINES` in `knowledge-health.tsx`) and
falls back on the API's English for one it does not. A line the API adds without its entries would therefore
stay English for a French reader. This guard reads both sides and fails:
- for a code missing from the card's set or from either catalogue;
- for an entry that no code names any more.
"""

from __future__ import annotations

import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
HEALTH = ROOT / "apps" / "api" / "src" / "tranibor_api" / "knowledge" / "health.py"
CARD = ROOT / "apps" / "web" / "src" / "components" / "knowledge-health.tsx"
MESSAGES = ROOT / "apps" / "web" / "src" / "lib" / "i18n" / "messages"
PREFIX = "partsA.knowledgeHealth.line."


def api_codes() -> set[str]:
    """The first argument of every `Line(...)` the API's report builds."""
    tree = ast.parse(HEALTH.read_text(encoding="utf-8"))
    codes = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Line"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }
    assert codes, f"no Line(...) found in {HEALTH}: the guard reads nothing"
    return codes


def card_codes() -> set[str]:
    source = CARD.read_text(encoding="utf-8")
    block = re.search(r"const LINES: ReadonlySet<string> = new Set\(\[(.*?)\]\)", source, re.S)
    assert block, f"the set LINES is not where this guard reads it, in {CARD}"
    return set(re.findall(r'"([a-z_]+)"', block.group(1)))


def catalogue_codes(language: str) -> set[str]:
    source = (MESSAGES / f"partsA.{language}.ts").read_text(encoding="utf-8")
    return set(re.findall(rf'"{re.escape(PREFIX)}([a-z_]+)"', source))


def test_every_line_of_the_report_is_known_to_the_card() -> None:
    assert card_codes() == api_codes()


def test_every_line_of_the_report_has_its_label_in_both_languages() -> None:
    codes = api_codes()
    for language in ("en", "fr"):
        assert catalogue_codes(language) == codes, language
