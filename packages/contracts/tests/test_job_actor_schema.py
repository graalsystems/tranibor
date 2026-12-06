# SPDX-License-Identifier: Apache-2.0
"""ADR 0056 §4: a job reaches the outside only through the connector operations its actor names (`tools`).

The model accepted `tools` while the JSON Schema refused it (`additionalProperties: false`): a workflow
whose job polls a connector passed `tranibor workflow validate` and failed every validator that reads
the published schema. The schema and the model must accept and refuse the same job actors, and declare
the same fields, for every actor type.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
import tranibor_contracts as contracts
from tranibor_contracts import AgentActor, HumanActor, JobActor, SystemActor

from .test_contracts import _compare, _load
from .test_decision_contract import _both


def _workflow_with(actor: dict[str, Any]) -> dict[str, Any]:
    workflow = copy.deepcopy(_load("workflow.default-simple.json"))
    workflow["actors"]["waiter"] = actor
    return workflow


_JOB = {"type": "job", "role": "wait", "command": ["python3", "-c", "print(1)"], "max_minutes": 480}


@pytest.mark.parametrize(
    ("extra", "accepted"),
    [
        ({}, True),
        ({"tools": [{"connector": "compute", "tools": ["get_run"]}]}, True),
        (
            {
                "tools": [
                    {"connector": "feed", "tools": ["get_bars", "list_*"]},
                    {"connector": "x", "tools": ["*"]},
                ]
            },
            True,
        ),
        ({"tools": [{"connector": "compute", "tools": []}]}, False),
        ({"tools": [{"connector": "compute"}]}, False),
        ({"tools": [{"connector": "compute", "tools": ["get_run"], "other": 1}]}, False),
        ({"tools": [{"connector": f"c{i}", "tools": ["*"]} for i in range(17)]}, False),
    ],
)
def test_the_schema_and_the_model_agree_on_a_jobs_tools(extra: dict[str, Any], accepted: bool) -> None:
    assert _both(_workflow_with({**_JOB, **extra})) == (accepted, accepted)


@pytest.mark.parametrize(
    ("definition", "model"),
    [
        ("agentActor", AgentActor),
        ("humanActor", HumanActor),
        ("systemActor", SystemActor),
        ("jobActor", JobActor),
    ],
)
def test_every_actor_declares_the_same_fields_in_the_schema_and_the_model(
    definition: str, model: type
) -> None:
    gaps: list[str] = []
    node = contracts.load_schema("workflow.schema.json")["$defs"][definition]
    _compare(f"workflow.{definition}", node, model, gaps)
    assert not gaps, "\n".join(gaps)
