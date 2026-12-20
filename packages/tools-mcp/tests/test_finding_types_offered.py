"""`report_finding` offers the finding types the run's workflow allows (ADR 0217, amendment of 2026-12-20).

The tool's `type` was a fixed enumeration, so an agent was never offered a type its work item's workflow
declares in `metadata.finding_types`, though the API accepts one. The run's input now carries the allowed
types when the workflow declares some, and the listing builds the enumeration from them; told none, or
unable to read the input, it offers the default list, as before.

Not proved here: a real model choosing the workflow's type (an agent run end to end).
"""

from __future__ import annotations

import json
from typing import Any

import tranibor_contracts
from tranibor_contracts import Finding, StageInput
from tranibor_core import parse_workflow
from tranibor_core.finding_types import offered, refusal
from tranibor_tools_mcp import McpServer
from tranibor_tools_mcp.tools import TOOL_SCHEMAS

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
initial: open
actors:
  keeper: { type: agent, role: upkeep }
states:
  open: { display: Open }
  done: { display: Done, terminal: true }
transitions:
  - { id: t-upkeep, from: open, to: done, by: keeper }
"""


#: What `report_finding` offered before the amendment, and still offers a run told no type.
DEFAULT_FINDING_TYPES = ["perf", "bug", "security", "tech-debt", "docs", "flaky-test", "ux", "platform"]


def _example() -> dict[str, Any]:
    path = tranibor_contracts.schemas_dir() / "examples" / "stage-input.example.json"
    return dict(json.loads(path.read_text(encoding="utf-8")))


class Client:
    """The internal API as the sidecar sees it: the run's input and the finding route."""

    def __init__(self, stage_input: dict[str, Any] | None) -> None:
        self.stage_input = stage_input
        self.findings: list[Finding] = []

    async def fetch_input(self) -> StageInput:
        if self.stage_input is None:
            raise ConnectionError("the API is unreachable")
        return StageInput.model_validate(self.stage_input)

    async def fetch_tools(self) -> list[dict[str, Any]]:
        return []

    async def report_finding(self, finding: Finding) -> dict[str, Any]:
        self.findings.append(finding)
        return {"accepted": True, "finding_id": "f1", "remaining": 4}


def _workflow() -> Any:
    return parse_workflow(WORKFLOW, strict=False)[0]


def _told() -> dict[str, Any]:
    """The example input, with what the orchestrator writes for a run of `atlas-upkeep`."""
    told = [t.model_dump(mode="json") for t in offered(_workflow())]
    return {**_example(), "finding_types": told}


async def _report_finding(client: Client) -> dict[str, Any]:
    listed = await McpServer(client).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})  # type: ignore[arg-type]
    assert listed is not None
    return next(t for t in listed["result"]["tools"] if t["name"] == "report_finding")


async def test_a_type_the_workflow_declares_is_offered() -> None:
    tool = await _report_finding(Client(_told()))
    enum = tool["inputSchema"]["properties"]["type"]["enum"]
    assert "dependency" in enum
    assert enum == [t.name for t in offered(_workflow())], "exactly what the workflow allows"
    assert "`dependency` (Outdated dependency)" in tool["description"]
    assert "severity `low` or `medium` only" in tool["description"]
    # The static schema is left as it was: the next run starts from the default list.
    static = next(t for t in TOOL_SCHEMAS if t["name"] == "report_finding")
    assert static["inputSchema"]["properties"]["type"]["enum"] == DEFAULT_FINDING_TYPES


async def test_without_types_in_the_input_the_default_list_is_offered() -> None:
    assert "finding_types" not in _example()
    tool = await _report_finding(Client(_example()))
    assert tool["inputSchema"]["properties"]["type"]["enum"] == DEFAULT_FINDING_TYPES
    assert "declares types of its own" not in tool["description"]


async def test_an_unreadable_input_offers_the_default_list() -> None:
    tool = await _report_finding(Client(None))
    assert tool["inputSchema"]["properties"]["type"]["enum"] == DEFAULT_FINDING_TYPES


async def test_a_finding_of_the_workflows_type_is_sent_and_accepted_for_that_workflow() -> None:
    client = Client(_told())
    server = McpServer(client)  # type: ignore[arg-type]
    answer = await server.call(
        "report_finding",
        {
            "title": "The HTTP client is two majors behind",
            "type": "dependency",
            "severity": "medium",
            "evidence": "pyproject.toml:14",
        },
    )
    assert not answer.get("isError"), answer
    [sent] = client.findings
    assert sent.type == "dependency"
    # What the API's `postRunFinding` asks before writing anything: accepted for this workflow alone.
    assert refusal(_workflow(), sent.type, str(sent.severity)) is None
    assert refusal(None, sent.type, str(sent.severity)) is not None
