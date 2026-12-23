# SPDX-License-Identifier: Apache-2.0
"""An ended run's journal, compacted, reads the same (ADR 0358)."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from httpx import AsyncClient
from tranibor_api.db.models import Run, RunEvent
from tranibor_api.db.session import session_scope
from tranibor_api.services import run_compaction
from tranibor_api.services.data_retention import DataPruner
from tranibor_cli.run_steps import RunSteps
from tranibor_core import utcnow
from tranibor_core.agent_tree import agent_nodes
from tranibor_core.recap import build_recap

from .kits.closed_runs import a_run


def update(what: str, /, **fields: Any) -> tuple[str, dict[str, Any]]:
    return "session/update", {"sessionId": "s", "update": {"sessionUpdate": what, **fields}}


def said(text: str, kind: str = "agent_message_chunk") -> tuple[str, dict[str, Any]]:
    return update(kind, content={"type": "text", "text": text})


def commands(*names: str) -> tuple[str, dict[str, Any]]:
    return update("available_commands_update", availableCommands=[{"name": n} for n in names])


def tool(call: str, told: str = "tool_call_update", /, **fields: Any) -> tuple[str, dict[str, Any]]:
    return update(told, toolCallId=call, **fields)


#: One run: fragments, a tool call told over several updates, the commands repeated, and between two
#: messages a line that goes (its boundary must stay).
JOURNAL = [
    commands("a"),
    said("I am ", "agent_thought_chunk"),
    said("thinking.", "agent_thought_chunk"),
    said("Reading "),
    said("the "),
    said("file."),
    tool("t1", "tool_call", title="Read", kind="read", status="pending", rawInput={}),
    tool("t1", rawInput={"path": "src/a.py"}),
    tool("t1", status="in_progress"),
    tool("t1", status="completed", content=[{"type": "content", "content": {"type": "text", "text": "x"}}]),
    tool("t2", "tool_call", title="ask_human", status="pending", rawInput={}),
    tool("t2", rawInput={"question": "Which currency?"}),
    tool("t2", status="completed"),
    said("Done, "),
    commands("a", "b"),
    said("and more."),
    ("session/request_permission", {"allowed": False, "target": "rm", "reason": "no"}),
    said("Stopping."),
    commands("a", "b", "c"),
]


def the_reading(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """What the readers of a journal make of it."""
    updates = [r["payload"]["update"] for r in rows if r["type"] == "session/update"]
    steps = RunSteps.of(rows)
    return {
        "text": "".join(u["content"]["text"] for u in updates if u["sessionUpdate"].endswith("_chunk")),
        "recap": build_recap(rows, stage="implement", task=None).text,
        "steps": [(s.id, s.title, s.kind, s.status, s.started_at, s.ended_at) for s in steps.steps.values()],
        "agents": agent_nodes("claude_code", rows, root_id="run"),
        "commands": [u for u in updates if u["sessionUpdate"] == "available_commands_update"][-1],
    }


async def a_journaled_run(project: dict[str, Any], **columns: Any) -> str:
    end = utcnow() - timedelta(days=2)
    run_id = await a_run(project, **{"status": "succeeded", "ended_at": end, **columns})
    async with session_scope(orgs="*") as session:
        for seq, (kind, payload) in enumerate(JOURNAL, start=1):
            session.add(
                RunEvent(run_id=run_id, seq=seq, type=kind, payload=payload, ts=end + timedelta(seconds=seq))
            )
    return run_id


async def transcript(client: AsyncClient, run_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/v1/runs/{run_id}/transcript")
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.json()["inline"].splitlines()]


def pruner(**kwargs: Any) -> DataPruner:
    return DataPruner({}, compact=True, pause_s=0, **kwargs)


async def test_the_transcript_reads_the_same_after(client: AsyncClient, project: dict[str, Any]) -> None:
    run_id = await a_journaled_run(project)
    before = await transcript(client, run_id)
    result = await pruner().run_pass()
    after = await transcript(client, run_id)

    assert result.rows["compaction"] == len(before) - len(after) > 0
    assert the_reading(after) == the_reading(before)
    assert [r["seq"] for r in after] == sorted(r["seq"] for r in after)
    assert {r["seq"] for r in after} <= {r["seq"] for r in before}
    kinds = [r["payload"].get("update", {}).get("sessionUpdate") for r in after]
    assert kinds.count("agent_thought_chunk") == 1
    assert kinds.count("tool_call") == 2 and kinds.count("tool_call_update") == 2

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None and run.compacted_at is not None
        rows = [run_compaction.Line(str(r["seq"]), r["type"], r["payload"]) for r in after]
    # Applying it again changes nothing.
    again = run_compaction.plan(rows)
    assert again.deletes == [] and all(
        line.payload == again.rewrites[line.id] for line in rows if line.id in again.rewrites
    )
    assert (await pruner().run_pass()).rows["compaction"] == 0


async def test_a_live_or_just_ended_run_is_not_touched(client: AsyncClient, project: dict[str, Any]) -> None:
    live = await a_journaled_run(project, status="running", ended_at=None)
    fresh = await a_journaled_run(project, ended_at=utcnow() - timedelta(hours=1))
    assert (await pruner().run_pass()).rows["compaction"] == 0
    for run_id in (live, fresh):
        assert len(await transcript(client, run_id)) == len(JOURNAL)


async def test_off_by_default(client: AsyncClient, project: dict[str, Any]) -> None:
    run_id = await a_journaled_run(project)
    await DataPruner({}).run_pass()
    assert len(await transcript(client, run_id)) == len(JOURNAL)
