"""The plan of apps, its briefs and the backlog name the same stories, in an order that can be executed.

Each brief of `docs/plan/s112/` is handed to one agent, side by side with the others of its wave: a story
whose dependency sits in its own wave would start before what it needs.
"""

from __future__ import annotations

import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLAN = ROOT / "docs" / "plan" / "PLAN-2026-12-28-apps.md"
BRIEFS = ROOT / "docs" / "plan" / "s112"
SECTIONS = ("## Goal", "## Owns", "## Done when")


def _backlog() -> dict[str, dict[str, object]]:
    data = yaml.safe_load((ROOT / "docs" / "plan" / "08-backlog.yaml").read_text("utf-8"))
    return {story["id"]: story for story in data["stories"]}


def _briefs() -> dict[str, str]:
    return {path.stem: path.read_text("utf-8") for path in sorted(BRIEFS.glob("S112-*.md"))}


def test_the_plan_the_briefs_and_the_backlog_name_the_same_stories() -> None:
    briefs = set(_briefs())
    assert briefs, "no brief found: the test checks nothing"
    assert {sid for sid in _backlog() if sid.startswith("S112-")} == briefs
    assert set(re.findall(r"^\| \[(S112-\d+)\]\(s112/", PLAN.read_text("utf-8"), re.M)) == briefs


def test_every_dependency_is_in_an_earlier_wave() -> None:
    backlog = _backlog()
    late = [
        f"{sid} after {dep}"
        for sid, story in backlog.items()
        if sid.startswith("S112-")
        for dep in story["depends_on"]  # type: ignore[attr-defined]
        if backlog[dep]["sprint"] >= story["sprint"]  # type: ignore[operator]
    ]
    assert not late, f"dependencies that are not in an earlier wave: {late}"


def test_every_brief_says_what_it_owns_and_when_it_is_done() -> None:
    missing = [f"{sid}: {part}" for sid, text in _briefs().items() for part in SECTIONS if part not in text]
    assert not missing, missing
