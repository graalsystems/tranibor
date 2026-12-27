# SPDX-License-Identifier: Apache-2.0
# lang: fr-ok-file - the words of the console in French are what is checked
"""The names the documentation uses, as a console in French shows them (`tools/console_names.py`, S63-182)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from tools.console_names import CATALOGUES, catalogue, names

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "site"


def test_the_catalogues_are_read_whole() -> None:
    """A catalogue written another way would empty the map without a word: nearly every key is read."""
    for locale in ("en", "fr"):
        files = [CATALOGUES / f"{locale}.ts", *(CATALOGUES / "messages").glob(f"*.{locale}.ts")]
        written = sum(len(re.findall(r'^  "[^"]+":', f.read_text(encoding="utf-8"), re.M)) for f in files)
        assert len(files) > 5 and len(catalogue(locale)) >= 0.99 * written > 5_000


def test_a_name_that_differs_is_given_and_the_menu_s_word_comes_first() -> None:
    found = names("Open **Ask**, press **Reassign**, then **Start**.")
    assert found["Reassign"] == ["Réattribuer"] and "Démarrer" in found["Start"]  # lang: fr-ok
    assert found["Ask"][0] == "Ask", "the page, not the button of the same word"
    assert "Inbox" not in found, "only what the documentation names"


def test_the_file_the_image_carries_is_read_by_the_door(tmp_path: Path) -> None:
    from tranibor_api.mcp import docs

    (tmp_path / "use").mkdir()
    page = "# Decisions\n\nOpen **Admin › Members**, press **Reassign**.\n"
    (tmp_path / "use" / "decisions.md").write_text(page, encoding="utf-8")
    out = tmp_path / docs.CONSOLE_NAMES
    script = [
        sys.executable,
        str(ROOT / "tools" / "console_names.py"),
        "--docs",
        str(DOCS),
        "--out",
        str(out),
    ]
    subprocess.run(script, check=True, capture_output=True)
    index = docs.build(tmp_path)
    assert list(index.pages) == ["use/decisions"], "the file of names is no page"
    said = index.names.said_after(index.pages["use/decisions"].markdown)
    assert said.startswith("[Names on a console in French: Admin = Administration; Members = Membres")
    assert "Reassign = Réattribuer" in said  # lang: fr-ok (the console in French)
    assert len(json.loads(out.read_text(encoding="utf-8"))["names"]) > 500


def test_a_build_without_the_file_serves_its_pages(tmp_path: Path) -> None:
    from tranibor_api.mcp import docs

    (tmp_path / "a.md").write_text("# A\n\nPress **Reassign**.\n", encoding="utf-8")
    assert docs.build(tmp_path).names.said_after("Press **Reassign**.") == ""
    (tmp_path / docs.CONSOLE_NAMES).write_text("[]", encoding="utf-8")
    assert docs.build(tmp_path).names.said_after("Press **Reassign**.") == ""
