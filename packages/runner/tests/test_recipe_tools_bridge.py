# SPDX-License-Identifier: Apache-2.0
"""A recipe's script calls its tools through the bridge the runner serves the `make` job, never with a token
(ADR 0334 §2, S102-02).

End to end in the runner: a job step offered tool scripts runs the real `tranibor-make` command, whose script
imports the generated client and calls the run's tools; the fake internal API below is what the bridge relays
to. Each test names the guard it holds:

- the script reaches an offered tool through the bridge, on a Unix socket, with its digest;
- a name the run's list does not hold is refused by the bridge, never relayed;
- the script's environment names no token and no address, only the socket's path and the client's directory;
- a job not offered scripts gets no socket, no client, no variable: as before.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import AgentRef, JobSpec, ModelRef, StageInput, ToolScripts, ToolsRef
from tranibor_core.make import TOOLS_SOCKET_VARIABLE
from tranibor_runner import job_tools
from tranibor_runner.config import RunnerSettings
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner
from tranibor_runner.tool_scripts import PACKAGE

from .conftest import FakeInternalClient

#: A run token as long as a real one: what the script must never see.
TOKEN = "rt-recipe-5b2d4c6f8a0b1c2d3e4f5a6b7c8d9e0f"  # gitleaks:allow
LEDGER = "ledger__list_expenses"
#: `getRunTools` for a recipe run: the one read its recipe names.
RUN_TOOLS = [
    {
        "name": LEDGER,
        "description": "[ledger] Lists the expenses of a month.",
        "inputSchema": {"type": "object", "properties": {"month": {"type": "string"}}},
        "annotations": {"readOnlyHint": True},
        "x-tranibor-access": "read",
    }
]
ANSWER = {
    "status_code": 200,
    "result": {
        "content": [{"type": "text", "text": '{"lines": [12, 30]}'}],
        "structuredContent": {"lines": [12, 30]},
    },
    "remaining": 1999,
}
SCRIPT = f"""
import json, os
from {PACKAGE} import ToolError, call, ledger
lines = ledger.list_expenses(month="2026-11")["lines"]
try:
    call("target__delete_everything")
    refused = 0
except ToolError as error:
    refused = error.status
open("out/report.csv", "w").write(f"total,refused\\n{{sum(lines)}},{{refused}}\\n")
open("out/env.csv", "w").write(json.dumps(dict(os.environ)))
"""


def _job(stage_input: StageInput, *, scripts: bool) -> StageInput:
    return stage_input.model_copy(
        update={
            "delivery": None,
            "agent": AgentRef(backend="job"),
            "model": ModelRef(litellm_model="none", base_url=""),
            "gateway_key": None,
            "job": JobSpec(command=[sys.executable, "-m", "tranibor_make.cli", "--python", sys.executable]),
            "tools": ToolsRef(scripts=ToolScripts()) if scripts else ToolsRef(),
        }
    )


async def _run(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fields: dict[str, Any]
) -> tuple[FakeInternalClient, Path]:
    from tranibor_tools_mcp.client import Relayed

    monkeypatch.setenv("TRANIBOR_RUN_TOKEN", TOKEN)
    settings = RunnerSettings(
        run_id="run-test-1", api_url="http://localhost:0/internal", workspace=tmp_path / "w", dry_run=False
    )
    client = FakeInternalClient(stage_input)
    client.ticket = {**client.ticket, "fields": fields}
    client.run_tools = RUN_TOOLS
    client.tool_answer = Relayed(200, json.dumps(ANSWER).encode(), "application/json")
    outcome = await Runner(settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    assert outcome.exit_code is Exit.OK, outcome.detail
    return client, settings.workspace


def _made(workspace: Path) -> dict[str, Any]:
    made = json.loads((workspace / ".tranibor" / "job.json").read_text())["outputs"]["made"]
    assert isinstance(made, dict)
    return made


async def test_a_recipe_script_calls_its_tool_through_the_bridge_and_holds_no_token(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _job(stage_input, scripts=True)
    fields = {
        "question": "The month's expenses",
        "script": SCRIPT,
        "tools": [{"connector": "ledger", "operations": ["list_expenses"]}],
    }

    client, workspace = await _run(job, tmp_path, monkeypatch, fields)

    made = _made(workspace)
    assert made["status"] == "made", made["error"]
    report = (workspace / ".tranibor" / "outputs" / "report.csv").read_text()
    assert report == "total,refused\n42,404\n", "the tool's data came back; the other name was refused"
    (relayed,) = client.relayed
    assert relayed["name"] == LEDGER and json.loads(relayed["arguments"]) == {"month": "2026-11"}
    assert relayed["script"] == hashlib.sha256(SCRIPT.encode()).hexdigest(), "the recipe's own digest"
    refused = [
        e["payload"]
        for e in client.events
        if e["type"] == "tools.script.call" and e["payload"]["tool"] != LEDGER
    ]
    assert refused == [
        {
            "tool": "target__delete_everything",
            "status_code": 404,
            "duration_ms": 0,
            "response_bytes": refused[0]["response_bytes"],
            "script_sha256": relayed["script"],
            "relayed": False,
        }
    ], "refused by the bridge before it left the runner"
    (served,) = [e["payload"] for e in client.events if e["type"] == job_tools.EVENT]
    assert served["served"] is True and served["transport"] == "unix" and served["tools"] == [LEDGER]

    env = json.loads((workspace / ".tranibor" / "outputs" / "env.csv").read_text())
    assert TOKEN not in json.dumps(env), "no token"
    assert not [n for n in env if "RUN_TOKEN" in n or "API_URL" in n or n.endswith("_RUN_ID")]
    assert "TRANIBOR_TOOLS_BRIDGE" not in env and not [v for v in env.values() if "://" in v], "no address"
    socket = Path(env[TOOLS_SOCKET_VARIABLE])
    assert socket.name == "tools.sock" and not socket.exists(), "a path, and the bridge stopped with the job"
    assert env["TRANIBOR_TOOLS_DIR"] == str(workspace / ".tranibor" / "make" / "tools")


async def test_a_job_not_offered_scripts_gets_no_bridge(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _job(stage_input, scripts=False)
    script = "import json, os\nopen('out/env.csv', 'w').write(json.dumps(dict(os.environ)))\n"

    client, workspace = await _run(job, tmp_path, monkeypatch, {"question": "Env", "script": script})

    assert _made(workspace)["status"] == "made"
    env = json.loads((workspace / ".tranibor" / "outputs" / "env.csv").read_text())
    assert TOOLS_SOCKET_VARIABLE not in env and "TRANIBOR_TOOLS_DIR" not in env
    assert (
        not (workspace / ".tranibor" / "tools").exists() and not (workspace / ".tranibor" / "bridge").exists()
    )
    assert not [e for e in client.events if e["type"] == job_tools.EVENT]
    assert client.relayed == []


def test_the_socket_lies_under_the_run_directory_unless_its_path_is_too_long(tmp_path: Path) -> None:
    short = Path("/w")
    assert job_tools.socket_path(short) == Path("/w/.tranibor/bridge/tools.sock")
    deep = tmp_path / ("d" * 120)
    elsewhere = job_tools.socket_path(deep)
    assert not elsewhere.is_relative_to(deep) and len(str(elsewhere).encode()) <= job_tools.MAX_SOCKET_PATH
    assert elsewhere.name == "tools.sock"
