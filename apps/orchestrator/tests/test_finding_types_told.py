"""A step is told the finding types its work item's workflow declares (ADR 0217, amendment of 2026-12-20).

`prepare_stage` writes in the stage input every type the workflow allows (`finding_types`: the core's and the
plugins', then the workflow's own with their title, description and severities), and the output contract of
the step's prompt names them. A workflow that declares none leaves the stage input and the prompt as they
were: no `finding_types` key (a runner one version behind still reads it), the default type line.

Not proved here: the sidecar's listing (packages/tools-mcp's `test_finding_types_offered.py`) and a real
agent filing such a finding end to end.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Fixture
from .test_several_repositories import _plan, _scene

pytestmark = pytest.mark.asyncio

WORKFLOW = """
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: atlas-upkeep
  version: 1
  finding_types:
    - name: dependency
      title: Outdated dependency
      severities: [low, medium]
      description: A library the project pins has a newer release.
initial: ready
actors:
  dev: { type: agent, role: implement }
states:
  ready: { display: Ready }
  done: { display: Done, terminal: true }
transitions:
  - { id: t-implement, from: ready, to: done, by: dev }
"""

DEFAULT_LINE = '"type": "bug | perf | security | tech-debt | docs | flaky-test | ux | platform",'


async def _prepared(setup: Fixture) -> dict[str, Any]:
    from tranibor_orchestrator.activities.stage import prepare_stage

    return dict((await prepare_stage(_plan(setup)))["stage_input"])


async def test_the_workflows_own_types_are_in_the_stage_input_and_the_prompt(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_core import parse_workflow
    from tranibor_core.finding_types import allowed
    from tranibor_orchestrator.activities import stage_findings

    workflow = parse_workflow(WORKFLOW, strict=False)[0]

    async def declared(session: Any, item: Any) -> Any:
        return workflow

    monkeypatch.setattr(stage_findings, "work_item_workflow", declared)
    await _scene(setup, repositories=[])
    stage_input = await _prepared(setup)

    told = stage_input["finding_types"]
    assert [t["name"] for t in told] == list(allowed(workflow)), "the registry's types, then the workflow's"
    assert told[-1] == {
        "name": "dependency",
        "title": "Outdated dependency",
        "description": "A library the project pins has a newer release.",
        "severities": ["low", "medium"],
    }
    assert {"security", "platform"} <= {t["name"] for t in told}
    assert all(set(t) == {"name"} for t in told[:-1]), "a core or plugin type is told by its name alone"

    prompt = stage_input["playbook"]["prompt"]
    assert DEFAULT_LINE not in prompt
    assert f'"type": "{" | ".join(t["name"] for t in told)}",' in prompt
    assert "- `dependency` (Outdated dependency): A library the project pins has a newer release." in prompt
    assert "severity `low` or `medium` only" in prompt


async def test_a_workflow_without_types_of_its_own_leaves_the_stage_input_as_it_was(setup: Fixture) -> None:
    await _scene(setup, repositories=[])
    stage_input = await _prepared(setup)
    assert "finding_types" not in stage_input
    assert DEFAULT_LINE in stage_input["playbook"]["prompt"]
