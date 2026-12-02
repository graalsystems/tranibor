# SPDX-License-Identifier: Apache-2.0
"""S92-00: the desk-work plan and the backlog describe the same stories, in an order that can run.

`docs/plan/PLAN-2026-12-02-desk-work.md` is handed to parallel workers one story block at a time, and its
waves are only safe if every story's dependencies are done before it starts. Four properties: every `S92`
story heading of the plan is a backlog story, the backlog holds no `S92` story the plan does not describe,
every dependency inside the stream comes before its story, and every dependency outside the stream (S92-03
waits for S50-01 and S50-02) is a backlog story. "Before" is the backlog's own order: a lower `sprint` (the
plan's wave), or the same wave and a lower `priority`, since stories of one wave and one stream are
sequential.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLAN = ROOT / "docs" / "plan" / "PLAN-2026-12-02-desk-work.md"
BACKLOG = ROOT / "docs" / "plan" / "08-backlog.yaml"
STREAM = "S92"
#: `### S92-01 · feat(contracts,api,web): …`
HEADING = re.compile(rf"^### ({STREAM}-\d+[a-z]?) ·", re.M)


def _plan_stories() -> list[str]:
    return HEADING.findall(PLAN.read_text("utf-8"))


def _all_stories() -> dict[str, dict[str, Any]]:
    data = yaml.safe_load(BACKLOG.read_text("utf-8"))
    return {story["id"]: story for story in data["stories"]}


def _backlog_stories() -> dict[str, dict[str, Any]]:
    return {sid: story for sid, story in _all_stories().items() if story["stream"] == STREAM}


def _order(story: dict[str, Any]) -> tuple[int, int]:
    return int(story["sprint"]), int(story["priority"])


def test_every_plan_story_is_in_the_backlog() -> None:
    plan, backlog = _plan_stories(), _backlog_stories()
    assert plan, "no story heading found in the plan: the test checks nothing"
    assert len(plan) == len(set(plan)), "a story heading appears twice in the plan"
    missing = sorted(set(plan) - set(backlog))
    assert not missing, f"plan stories missing from 08-backlog.yaml: {missing}"


def test_the_backlog_has_no_story_the_plan_lacks() -> None:
    extra = sorted(set(_backlog_stories()) - set(_plan_stories()))
    assert not extra, f"backlog stories of stream {STREAM} the plan does not describe: {extra}"


def test_every_dependency_comes_before_its_story() -> None:
    every, backlog = _all_stories(), _backlog_stories()
    late = []
    for sid, story in backlog.items():
        for dep in story["depends_on"]:
            assert dep in every, f"{sid} depends on {dep}, which is not a backlog story"
            if dep in backlog and _order(backlog[dep]) >= _order(story):
                late.append(f"{sid} {_order(story)} is not after {dep} {_order(backlog[dep])}")
    assert not late, f"dependencies that do not come before their story (wave, priority): {late}"
