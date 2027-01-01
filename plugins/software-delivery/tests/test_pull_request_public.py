"""What a pull request in a public repository carries (TRANIBOR-21, ADR 0402): the pure body choice.

Every document holds a distinct sentinel, so a body that lets one through is seen."""

from __future__ import annotations

import itertools
from types import SimpleNamespace
from typing import Any

import pytest
from tranibor_core.dsl.flow import PULL_REQUEST_SECTIONS
from tranibor_core.restricted import WITHHELD
from tranibor_software_delivery.source_control import (
    _body_for,
    _cross_links,
    _pr_body,
    _short_pr_body,
    _withheld_pr_body,
)

CONSOLE = "https://console.test"
SENTINELS = {
    "spec_markdown": "SENTINEL-SPEC",
    "plan_markdown": "SENTINEL-PLAN",
    "review_markdown": "SENTINEL-REVIEW",
    "docs_report": "SENTINEL-DOCS",
}
NOTES = "SENTINEL-NOTES"
SNAPSHOT = "SENTINEL-SNAPSHOT"
DOCUMENTS = {**SENTINELS, "release_notes_markdown": NOTES}


def _item(*, restricted: list[str] | None = None, withhold: bool = False) -> Any:
    return SimpleNamespace(
        id="7f1c",
        tracker_key="northwind/billing-api#7",
        title="Credits reduce the total",
        body_snapshot=SNAPSHOT,
        restricted_knowledge=restricted,
        withhold_in_public=withhold,
    )


def _body(visibility: Any, setting: str, item: Any, documents: dict[str, Any] | None = None) -> str:
    return _body_for(
        item,
        DOCUMENTS if documents is None else documents,
        visibility=visibility,
        setting=setting,
        project_slug="billing",
        console=CONSOLE,
    )


def test_the_short_body_carries_the_key_the_summary_the_notes_and_the_link() -> None:
    body = _short_pr_body(_item(), {**DOCUMENTS, "public_summary": "SENTINEL-SUMMARY"}, "billing", CONSOLE)
    assert body.startswith("Work item: northwind/billing-api#7\n\nSENTINEL-SUMMARY\n")
    assert f"## Release notes\n{NOTES}" in body
    assert f"{CONSOLE}/p/billing/items/7f1c" in body
    assert "readable only by the people of the project" in body
    assert "Opened by Tranibor" in body


def test_the_short_body_holds_no_document_but_the_summary_and_the_notes() -> None:
    body = _short_pr_body(_item(), {**DOCUMENTS, "public_summary": "SENTINEL-SUMMARY"}, "billing", CONSOLE)
    for sentinel in (*SENTINELS.values(), SNAPSHOT):
        assert sentinel not in body
    assert "## Plan" not in body and "## Agent review" not in body and "## Documentation" not in body


def test_without_a_public_summary_the_title_stands_in_and_the_snapshot_does_not() -> None:
    body = _short_pr_body(_item(), DOCUMENTS, "billing", CONSOLE)
    assert "Work item: northwind/billing-api#7\n\nCredits reduce the total\n" in body
    assert SNAPSHOT not in body
    assert SNAPSHOT not in _short_pr_body(_item(), {}, "billing", CONSOLE)


def test_no_release_notes_leaves_no_section() -> None:
    assert "## Release notes" not in _short_pr_body(_item(), {}, "billing", CONSOLE)


def test_the_short_body_reads_the_sections_the_core_lists() -> None:
    """The release notes section is found by the core's list, not restated: renamed there, renamed here."""
    titles = dict(PULL_REQUEST_SECTIONS)
    body = _short_pr_body(_item(), DOCUMENTS, "billing", CONSOLE)
    assert f"## {titles['release_notes_markdown']}\n{NOTES}" in body


def test_a_private_repository_gets_exactly_todays_body() -> None:
    item = _item()
    assert _body("private", "short", item) == _pr_body(item, DOCUMENTS)
    assert _body("private", "full", item) == _pr_body(item, DOCUMENTS)
    assert SENTINELS["spec_markdown"] in _body("private", "short", item)


def test_the_full_body_is_unchanged_by_the_refactor() -> None:
    body = _pr_body(_item(), {"spec_markdown": "S", "plan_markdown": "P", "release_notes_markdown": "R"})
    assert body == (
        "Work item: northwind/billing-api#7\n\nS\n\n## Plan\nP\n\n## Release notes\nR\n\n---\n"
        "_Opened by Tranibor; the cost and the evidence are on the work item._"
    )


# The 3 (visibility) x 2 (setting) x 2 (mark) table, the restricted mark on its own below.
@pytest.mark.parametrize(
    ("visibility", "setting", "withhold"),
    itertools.product(["public", "private", None], ["short", "full"], [False, True]),
)
def test_the_body_of_every_combination(visibility: Any, setting: str, withhold: bool) -> None:
    item = _item(withhold=withhold)
    body = _body(visibility, setting, item)
    if visibility == "private":
        assert body == _pr_body(item, DOCUMENTS), "the mark alone changes nothing for a private repository"
    elif withhold:
        assert body == _withheld_pr_body(item, "billing", CONSOLE)
        assert WITHHELD in body and NOTES not in body and item.title not in body
    elif setting == "full":
        assert body == _pr_body(item, DOCUMENTS)
    else:
        assert body == _short_pr_body(item, DOCUMENTS, "billing", CONSOLE)
        assert all(s not in body for s in (*SENTINELS.values(), SNAPSHOT))


@pytest.mark.parametrize("visibility", ["public", "private", None])
@pytest.mark.parametrize("setting", ["short", "full"])
@pytest.mark.parametrize("withhold", [False, True])
def test_a_restricted_work_item_is_withheld_everywhere(visibility: Any, setting: str, withhold: bool) -> None:
    item = _item(restricted=["hr"], withhold=withhold)
    assert _body(visibility, setting, item) == _withheld_pr_body(item, "billing", CONSOLE)


def test_unreadable_is_handled_as_public() -> None:
    assert _body(None, "short", _item()) == _body("public", "short", _item())


# ───────────────────────── cross-links ─────────────────────────


def _rows(*names: str) -> list[Any]:
    return [
        SimpleNamespace(repository=n, state="open", pr_url=f"https://forge.test/{n}/pull/1", branch="b")
        for n in names
    ]


def _members(*names: str) -> list[Any]:
    return [SimpleNamespace(name=n) for n in names]


def test_a_public_members_links_name_only_public_members() -> None:
    members, rows = _members("web", "core", "docs"), _rows("web", "core", "docs")
    links = _cross_links(members, rows, "web", frozenset({"web", "docs"}))
    assert "`web` (this pull request)" in links and "`docs`" in links
    assert "core" not in links


def test_a_private_members_links_name_all_of_them() -> None:
    members, rows = _members("web", "core", "docs"), _rows("web", "core", "docs")
    assert _cross_links(members, rows, "core", frozenset({"web", "docs"})) == _cross_links(
        members, rows, "core"
    )
    assert all(
        f"`{n}`" in _cross_links(members, rows, "core", frozenset({"web", "docs"}))
        for n in ("web", "core", "docs")
    )


def test_a_public_member_alone_among_private_ones_has_no_section() -> None:
    members, rows = _members("web", "core"), _rows("web", "core")
    assert _cross_links(members, rows, "web", frozenset({"web"})) == ""
