# SPDX-License-Identifier: Apache-2.0
"""`docs_search` finds the page that answers, for the queries a model sends (S63-182).

The documentation is in English and matched by words (ADR 0150): the tool asks the model for English keywords
whatever the language of the question. On 2026-12-27 the page that answers was among the first five for 63 of
the 68 queries, and among the first three for 62. The floors leave room for pages to be rewritten; a page that
moves is changed in the file of the queries.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from tranibor_api.mcp.docs import Index, build
from tranibor_api.mcp.tools import docs_tools

from .site_pages import SITE

QUERIES: list[dict[str, Any]] = yaml.safe_load(
    (Path(__file__).parent / "fixtures" / "docs_queries.yaml").read_text(encoding="utf-8")
)["queries"]


@pytest.fixture(scope="module")
def index() -> Index:
    return build(SITE)


def _found(index: Index, query: dict[str, Any], among: int) -> bool:
    return bool({hit.page.slug for hit in index.search(query["query"], among)} & set(query["pages"]))


def test_the_queries_name_pages_that_exist(index: Index) -> None:
    named = {slug for query in QUERIES for slug in query["pages"]}
    assert named <= set(index.pages), "a page moved: change it in fixtures/docs_queries.yaml"


@pytest.mark.parametrize(("among", "floor"), [(3, 58), (5, 60)])
def test_the_page_that_answers_is_among_the_first(index: Index, among: int, floor: int) -> None:
    missed = [query["query"] for query in QUERIES if not _found(index, query, among)]
    assert len(QUERIES) - len(missed) >= floor, missed


def test_no_language_is_left_behind(index: Index) -> None:
    """Ten languages, the queries always in English: at most two misses in each."""
    languages = {query["asked_in"] for query in QUERIES}
    assert len(languages) == 10
    for language in languages:
        missed = [q["query"] for q in QUERIES if q["asked_in"] == language and not _found(index, q, 5)]
        assert len(missed) <= 2, (language, missed)


def test_the_tool_asks_for_english_keywords_whatever_the_language() -> None:
    """Without this sentence a model searches in the language of the question, and finds a third as much."""
    (search,) = [tool for tool in docs_tools() if tool.name == "docs_search"]
    assert "whatever the language of the question" in search.description
    assert "English keywords" in search.description


def test_the_page_of_automations_says_how_to_pause_one(index: Index) -> None:
    """The **Pause** button is on another page of the console. While the page of automations did not name it,
    Ask read that page and answered that there was no such button (2026-12-28)."""
    found = [hit.page.slug for hit in index.search("pause automation schedule", 3)]
    assert "use/automations" in found
    page = (SITE / "use" / "automations.md").read_text(encoding="utf-8")
    assert "press **Pause**" in page and "press **Resume**" in page
    assert "(my-space.md#what-runs-in-your-name)" in page
    # A pause keeps the discussion (ADR 0356, amendment of 2026-12-29): the page must not say the opposite.
    assert "While it is paused, its discussion is kept" in " ".join(page.split())
