# SPDX-License-Identifier: Apache-2.0
"""What the tests of a recipe's run trace and of its replay share (ADR 0341 §1, §3; S102-16, S102-18): a run
that read the invented supplier twice and wrote its figures, its trace's rows, and the house assistant's
`read_run_trace`."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .make_jobs import PAGE, _deliver, _job, _revisions
from .recipe_tools import INTERNAL, READ
from .write_batches import _run

API = "/api/v1"
SECRET = "sk-live-0123456789abcdefghij"  # gitleaks:allow - an invented key a source answered
ANSWER = '{"order": "N-7731", "status": "shipped", "amount": 1150, "note": "API_KEY=' + SECRET + '"}'
FIGURES = {
    "total": {"value": 1150, "unit": "EUR", "from": [1]},
    "orders": {"value": 2, "from": [1, 2]},
}
PRINTED = f"read 2 orders\ntoken={SECRET}\ntotal 1150"


async def _traced(
    client: AsyncClient, conversation: str, source: Any, *, trace: dict[str, Any] | None = None
) -> tuple[str, str]:
    """A recipe's run that read the supplier twice and ended with what its script printed and its figures:
    (the artifact, the run's work item)."""
    source.answers["suivi_commande"] = ANSWER
    item_id, run_id, auth = await _run(client, conversation)
    for order in ("N-7731", "N-7732"):
        read = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": order}, headers=auth)
        assert read.status_code == 200 and read.json()["status_code"] == 200, read.text
    made = {"printed": PRINTED, "figures": FIGURES, "figures_refused": None} if trace is None else trace
    await _job(item_id, {"totals.html": ("html", PAGE)}, trace=made)
    await _deliver()
    await _deliver()
    (artifact,) = {str(r.head_id) for r in (await _revisions(conversation)).values()}
    return artifact, item_id


async def _trace_rows(item_id: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list(
            (
                await session.execute(
                    select(ArtifactRecord)
                    .where(ArtifactRecord.work_item_id == item_id, ArtifactRecord.name == "trace")
                    .order_by(ArtifactRecord.version)
                )
            ).scalars()
        )
        for row in rows:
            session.expunge(row)
        return rows


async def _record(conversation: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        session.expunge(record)
        return record


async def _read_trace(conversation: str, arguments: dict[str, Any]) -> tuple[str, Any]:
    """The house assistant calls `read_run_trace` in `conversation`: what it reads, and the discussion
    after."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import conversation_run_traces

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        offered = await conversation_run_traces.offered(session, record)
        assert set(offered) == {"read_run_trace"}, "offered to the house assistant's discussion"
        text = await conversation_run_traces.call(session, record, arguments)
    return text, await _record(conversation)
