# SPDX-License-Identifier: Apache-2.0
"""A question that offers a choice says which option the agent picks, and why (LEARNING-49).

The contract leaves `recommended` optional, so a result stored before it was added still reads; a NEW
result that lays out two options or more without it is asked again while repairs are left, and then kept as
it is: an agent whose instructions predate the field still gets its question to the person."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tranibor_runner.result import load_result, repair_prompt


def _write(tmp_path: Path, question: dict[str, Any]) -> Path:
    path = tmp_path / "result.json"
    document = {"status": "needs_human", "summary": "asked", "questions": [question]}
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_a_choice_without_a_recommendation_is_asked_again_but_never_fails(tmp_path: Path) -> None:
    path = _write(tmp_path, {"text": "Which?", "options": ["A (default)", "B"]})
    loaded = load_result(path)
    assert loaded.ok and loaded.error is None, "the result stays usable"
    assert loaded.nudge is not None
    assert "`questions.0`" in loaded.nudge and "`recommended`" in loaded.nudge and "`reason`" in loaded.nudge
    asked = repair_prompt(loaded, path)
    assert "is usable" in asked and loaded.nudge in asked


def test_a_justified_recommendation_is_accepted(tmp_path: Path) -> None:
    question = {
        "text": "Which?",
        "options": ["A", "B"],
        "recommended": "B",
        "reason": "A's module is not on main",
    }
    loaded = load_result(_write(tmp_path, question))
    assert loaded.ok and loaded.nudge is None, loaded.error
    assert loaded.result is not None and loaded.result.questions[0].recommended == "B"


def test_an_open_question_or_a_single_option_needs_none(tmp_path: Path) -> None:
    assert load_result(_write(tmp_path, {"text": "Which table?"})).nudge is None
    assert load_result(_write(tmp_path, {"text": "Go ahead?", "options": ["yes"]})).nudge is None
