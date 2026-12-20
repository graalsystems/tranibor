# SPDX-License-Identifier: Apache-2.0
"""A `needs_human` result writes the decision it asks for in `questions` (LEARNING-173).

On the prod tenant, on 2026-12-20, LEARNING-173's implementation ended `needs_human` with a long summary that
told a real choice (grant a scope change on five test files, or not) and `questions: []`. The request the
platform opened carried the summary alone: no option, no recommendation, no reason. Such a result is now
asked again while repairs are left, exactly like a choice without its recommendation (LEARNING-49), and then
kept as it is: the step never fails for it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tranibor_contracts import StageInput, StageStatus
from tranibor_runner.exits import Exit
from tranibor_runner.result import load_result, repair_prompt

from .conftest import valid_result
from .test_runner_flow import execute

SUMMARY = "Implemented, but five test files need a scope change: grant it, or keep the old player tests."

QUESTION = {
    "text": "Grant the scope change on the five test files?",
    "options": ["Grant the scope change", "Keep the old tests and abandon the change"],
    "recommended": "Grant the scope change",
    "reason": "the tests guard the old same-origin player that the approved design removes",
}


def _write(tmp_path: Path, **document: Any) -> Path:
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"status": "needs_human", "summary": SUMMARY, **document}), encoding="utf-8")
    return path


def test_a_needs_human_result_without_a_question_is_asked_for_it_but_stays_usable(tmp_path: Path) -> None:
    path = _write(tmp_path, questions=[])
    loaded = load_result(path)
    assert loaded.ok and loaded.error is None, "the result stays usable"
    assert loaded.nudge is not None
    for words in ("`needs_human`", "`questions`", "`options`", "`recommended`", "`reason`", "free-text"):
        assert words in loaded.nudge, words
    asked = repair_prompt(loaded, path)
    assert "is usable" in asked and loaded.nudge in asked


def test_a_needs_human_result_with_its_question_is_not_asked_again(tmp_path: Path) -> None:
    loaded = load_result(_write(tmp_path, questions=[QUESTION]))
    assert loaded.ok and loaded.nudge is None, loaded.nudge
    open_question = load_result(_write(tmp_path, questions=[{"text": "Which host name should it use?"}]))
    assert open_question.nudge is None, "a question for a free-text answer needs no option"


def test_a_step_that_waits_for_its_proposed_actions_asks_nothing_more(tmp_path: Path) -> None:
    """Its question is answered by the platform once the actions settle (ADR 0251 §3)."""
    assert load_result(_write(tmp_path, awaits_actions=["01a2-action"])).nudge is None


def test_a_finished_or_failed_step_is_never_asked_for_a_question(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    for status in ("done", "failed", "blocked"):
        path.write_text(json.dumps({"status": status, "summary": "over"}), encoding="utf-8")
        assert load_result(path).nudge is None, status


async def test_the_runner_asks_once_and_keeps_the_question_the_agent_writes(
    stage_input: StageInput, runner_settings: Any
) -> None:
    unasked = valid_result(SUMMARY, status="needs_human", questions=[])
    outcome, client = await execute(
        stage_input,
        runner_settings,
        {"turns": [{"result": unasked}, {"result": {**unasked, "questions": [QUESTION]}}]},
    )
    assert outcome.exit_code is Exit.OK
    assert outcome.result is not None and outcome.result.status is StageStatus.NEEDS_HUMAN
    assert [q.recommended for q in outcome.result.questions] == ["Grant the scope change"]
    assert outcome.result.diagnostics.result_repairs == 1
    repairs = [e for e in client.events if e["type"] == "result.repair"]
    assert len(repairs) == 1 and "`questions` is empty" in json.dumps(repairs[0])


async def test_an_agent_that_never_writes_the_question_keeps_its_result(
    stage_input: StageInput, runner_settings: Any
) -> None:
    unasked = valid_result(SUMMARY, status="needs_human", questions=[])
    turns = [{"result": unasked} for _ in range(3)]
    outcome, _client = await execute(stage_input, runner_settings, {"turns": turns})
    assert outcome.exit_code is Exit.OK
    assert outcome.result is not None and outcome.result.status is StageStatus.NEEDS_HUMAN
    assert outcome.result.summary.startswith(SUMMARY) and outcome.result.questions == []
