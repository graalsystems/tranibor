"""`docs/CONTRIBUTING.md` says the whole English rule, not half of it (#1055).

Its Languages paragraph described only the diff mode of `tools/check_english.py` (French refused in the
lines a change adds) and still said older code was French. The full-repo ratchet (`--all`, ADR 0098) is
the other half: a file's French count cannot rise, and every baseline is at zero. A contributor who reads
only this page must meet it, with the way to the page that explains it.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
CONTRIBUTING = ROOT / "docs" / "CONTRIBUTING.md"
DEVELOPMENT = ROOT / "docs" / "development.md"


def _languages() -> str:
    text = CONTRIBUTING.read_text(encoding="utf-8")
    section = re.search(r"^## Languages\n(.*?)(?=^## )", text, re.M | re.S)
    assert section, "docs/CONTRIBUTING.md has no `## Languages` section any more"
    return section.group(1)


def test_the_languages_paragraph_names_both_modes_of_the_english_check() -> None:
    languages = _languages()
    assert "the lines a change adds" in languages, "the diff mode is no longer described"
    assert "make english-ratchet" in languages and "check_english.py --all" in languages, (
        "the full-repo ratchet (ADR 0098) is not named"
    )
    assert "renamed package by package" not in languages, "the ratchet is at zero: no French code is left"


def test_it_links_to_the_section_that_explains_the_ratchet() -> None:
    assert "](development.md#the-english-ratchet)" in _languages()
    assert re.search(r"^## The English ratchet$", DEVELOPMENT.read_text(encoding="utf-8"), re.M)
