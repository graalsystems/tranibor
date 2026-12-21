# SPDX-License-Identifier: Apache-2.0
"""A work item and a run of it, as the handoff tests and the MCP door's handoff tests make them (S104-12)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import AsyncClient


async def _born(client: AsyncClient, project: dict[str, Any]) -> str:
    pid = project["id"]
    await client.put(f"/api/v1/projects/{pid}/connectors/tracker", json={"type": "internal", "config": {}})
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items", json={"title": "Renew the lease", "start": False}
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


def _message(text: str, seq: int) -> dict[str, Any]:
    return {
        "type": "session/update",
        "payload": {
            "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}
        },
        "seq": seq,
    }


async def _run(
    item: str,
    project: dict[str, Any],
    *,
    messages: list[str] | None = None,
    gates: list[dict[str, Any]] | None = None,
    work_branch: str | None = "tranibor/renew",
    run_id: str = "run-1",
) -> None:
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    now = utcnow()
    async with session_scope() as session:
        session.add(
            Run(
                id=run_id,
                work_item_id=item,
                project_id=project["id"],
                stage_role="implement",
                status="failed",
                started_at=now - timedelta(minutes=5),
                ended_at=now,
                stage_input={
                    "delivery": {
                        "repo": {
                            "url": "https://github.com/northwind/x.git",
                            "base_branch": "main",
                            **({"work_branch": work_branch} if work_branch else {}),
                        }
                    }
                },
            )
        )
        await session.flush()
        seq = 0
        for text in messages or []:
            seq += 1
            event = _message(text, seq)
            session.add(
                RunEvent(run_id=run_id, seq=seq, type=event["type"], payload=event["payload"], ts=now)
            )
        for gate in gates or []:
            seq += 1
            session.add(RunEvent(run_id=run_id, seq=seq, type="gate.outcome", payload=gate, ts=now))
