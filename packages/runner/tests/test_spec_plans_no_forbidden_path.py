# SPDX-License-Identifier: Apache-2.0
"""A specification never plans a path the project's policy forbids (LEARNING-184).

On an operator's production instance (2026-12-20), the specification of LEARNING-177 listed
`deploy/app/templates/secrets-check.yaml` in its `allowed_paths` while the policy denies `**/secrets*.yaml`.
The forbidden paths were in the step's task, the spec was approved anyway, the implementation wrote the file,
the runner reverted it, and the step asked a person for a scope change no one could grant. A `done` result
that plans such a path now goes back to the agent while it has repairs left, as a missing output does.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tranibor_contracts import StageInput, StageStatus
from tranibor_runner.exits import Exit
from tranibor_runner.result import load_result, repair_prompt

from .conftest import valid_result
from .test_runner_flow import execute

DENIED = ["**/secrets*.yaml", ".diametral/**"]


def _write(tmp_path: Path, document: dict[str, Any]) -> Path:
    path = tmp_path / "result.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _spec(*paths: str, status: str = "done") -> dict[str, Any]:
    return {"status": status, "summary": "spec written", "outputs": {"allowed_paths": list(paths)}}


def test_a_planned_path_the_policy_forbids_goes_back_to_the_agent(tmp_path: Path) -> None:
    path = _write(tmp_path, _spec("backend/app.py", "deploy/app/templates/secrets-check.yaml"))
    loaded = load_result(path, denied=DENIED)
    assert not loaded.ok
    assert loaded.error is not None
    assert "`deploy/app/templates/secrets-check.yaml` (forbidden by `**/secrets*.yaml`)" in loaded.error
    assert "backend/app.py" not in loaded.error, "only the forbidden entries are named"
    assert "needs_human" in loaded.error, "the agent is told what to do when it truly needs the file"
    assert loaded.error in repair_prompt(loaded, path)


def test_a_pattern_under_a_forbidden_tree_is_named_too(tmp_path: Path) -> None:
    loaded = load_result(_write(tmp_path, _spec(".diametral/apps/learning.yaml")), denied=DENIED)
    assert loaded.error is not None and "`.diametral/**`" in loaded.error


def test_a_scope_clear_of_the_policy_is_accepted(tmp_path: Path) -> None:
    document = _spec("deploy/app/templates/keys-check.yaml", "deploy/**", "backend/**")
    loaded = load_result(_write(tmp_path, document), denied=DENIED)
    assert loaded.ok and loaded.nudge is None, loaded.error
    assert loaded.result is not None and loaded.result.status is StageStatus.DONE


def test_without_a_policy_or_a_finished_step_nothing_is_judged(tmp_path: Path) -> None:
    forbidden = "deploy/app/templates/secrets-check.yaml"
    assert load_result(_write(tmp_path, _spec(forbidden))).ok, "no deny list, no judgement"
    asked = _spec(forbidden, status="needs_human")
    asked["questions"] = [{"text": "May the policy allow this file?"}]
    assert load_result(_write(tmp_path, asked), denied=DENIED).ok, "a question is not a plan yet"


async def test_the_runner_asks_the_agent_to_rename_the_file(
    stage_input: StageInput, runner_settings: Any
) -> None:
    stage_input = stage_input.model_copy(
        update={"permissions": stage_input.permissions.model_copy(update={"deny_paths": DENIED})}
    )
    planned = {"allowed_paths": ["src/orders.py", "deploy/app/templates/secrets-check.yaml"]}
    renamed = {"allowed_paths": ["src/orders.py", "deploy/app/templates/keys-check.yaml"]}
    outcome, client = await execute(
        stage_input,
        runner_settings,
        {
            "turns": [
                {"result": valid_result("planned", outputs=planned)},
                {"result": valid_result("renamed", outputs=renamed)},
            ]
        },
    )
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert outcome.result is not None and outcome.result.summary == "renamed"
    assert outcome.result.outputs.allowed_paths == renamed["allowed_paths"]
    (repair,) = [e for e in client.events if e["type"] == "result.repair"]
    assert "secrets-check.yaml" in repair["payload"]["error"]
