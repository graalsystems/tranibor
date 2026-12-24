# SPDX-License-Identifier: Apache-2.0
"""A discussion about a project is paid by its person and counted for the project (S105-11, ADR 0348 §11).

A discussion stays in its owner's space and under their cap: its ledger lines are the space's. They also name
the project the discussion is about (its scope, ADR 0230: the project, or a work item's project), so that the
project's report shows *Discussions about this project* as one amount and a count, never a title or a word. A
discussion about the organisation adds nothing to any project.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import as_user
from .kits.assistant_door import offline  # noqa: F401
from .kits.mcp_assistants import _call
from .kits.mcp_two_organisations import _item
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_mcp_assistants import installed  # noqa: F401

ASSISTANT = "northwind:investment-assistant"
#: What a project's report must never carry of a discussion: what it is called or what was said in it.
WORDS = {"title", "content", "message", "messages", "text", "scope_name", "summary"}


async def _ask(client: AsyncClient, token: str, about: str | None) -> str:
    arguments = {"assistant": ASSISTANT, "message": "How late is the supplier?"}
    asked = await _call(client, token, "ask_assistant", arguments | ({"about": about} if about else {}))
    return str(asked["conversation_id"])


async def _lines(conversation_id: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(select(CostLedger).where(CostLedger.session_id == conversation_id))
        return list(found.scalars())


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


async def test_a_discussion_about_a_project_is_counted_in_its_report_as_an_amount_and_a_count(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    await _item(project["id"], "BIL-7", "Late supplier", waiting=False)
    upstream.model.say("It is late.")
    about_project = await _ask(client, installed, "northwind:billing-api")
    upstream.model.say("Two weeks.")
    about_item = await _ask(client, installed, "BIL-7")
    upstream.model.say("Everything is fine.")
    about_everything = await _ask(client, installed, None)

    project_lines = await _lines(about_project) + await _lines(about_item)
    assert project_lines, "the turns were booked"
    # The lines stay in the person's space, and name the project the discussion is about.
    assert {line.project_id for line in project_lines} != {project["id"]}
    assert {line.subject_project_id for line in project_lines} == {project["id"]}
    everything = await _lines(about_everything)
    assert everything and {line.subject_project_id for line in everything} == {None}
    spent = round(sum(line.cost_usd for line in project_lines), 6)
    assert spent > 0

    await as_user(client, "admin@northwind.dev")
    report = await client.get(f"/api/v1/projects/{project['id']}/costs", params={"group_by": "assistant"})
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["discussions_about"] == {"spent_usd": spent, "count": 2}
    # An amount and a count: no title, no word of the discussions, and nothing of them in the project's rows.
    assert not _keys(body) & WORDS, _keys(body) & WORDS
    assert body["rows"] == [] and body["total"]["cost_usd"] == 0
    # The organisation's report does not carry it: it is a project's.
    org_report = (await client.get("/api/v1/orgs/northwind/costs")).json()
    assert "discussions_about" not in org_report


async def test_a_project_nobody_discussed_counts_nothing(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    upstream.model.say("Everything is fine.")
    await _ask(client, installed, None)
    await as_user(client, "admin@northwind.dev")
    body = (await client.get(f"/api/v1/projects/{project['id']}/costs")).json()
    assert body["discussions_about"] == {"spent_usd": 0.0, "count": 0}


async def test_a_job_a_discussion_started_is_counted_with_its_discussion(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    """The lines of a Research job (ADR 0239) carry the discussion's subject, and count as that discussion."""
    from tranibor_api.db.models import AgentSessionRecord, CostLedger, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.costs import task_attribution
    from tranibor_core import utcnow

    upstream.model.say("It is late.")
    conversation = await _ask(client, installed, "northwind:billing-api")
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        job = WorkItem(
            project_id=record.project_id,
            tracker_key="ME-1",
            title="Research",
            state="running",
            documents={"task": {"installation_id": record.installation_id, "conversation_id": conversation}},
        )
        session.add(job)
        await session.flush()
        attribution = await task_attribution(session, job)
        assert attribution["subject_project_id"] == project["id"]
        assert attribution["installation_id"] == record.installation_id
        session.add(
            CostLedger(
                project_id=record.project_id,
                work_item_id=job.id,
                ts=utcnow(),
                kind="model",
                cost_usd=0.5,
                **attribution,
            )
        )
    await as_user(client, "admin@northwind.dev")
    body = (await client.get(f"/api/v1/projects/{project['id']}/costs")).json()
    turns = round(sum(line.cost_usd for line in await _lines(conversation)), 6)
    assert body["discussions_about"] == {"spent_usd": round(turns + 0.5, 6), "count": 1}


async def test_a_space_s_row_names_the_project_its_discussions_are_all_about(
    client: AsyncClient,
    installed: str,
    project: dict[str, Any],
    upstream: Upstream,
) -> None:
    """In the report of a space (read by its owner), a row whose discussion lines are all about one project
    names it by its slug; once a discussion about something else joins the row, it names none."""
    from tranibor_api.db.models import AgentSessionRecord, CostLedger
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers.costs import _report

    upstream.model.say("It is late.")
    conversation = await _ask(client, installed, "northwind:billing-api")

    async def rows() -> list[dict[str, Any]]:
        async with session_scope(orgs="*") as session:
            record = await session.get(AgentSessionRecord, conversation)
            assert record is not None
            where = [CostLedger.project_id == record.project_id]
            report = await _report(session, where=where, group_by="assistant", subjects=True)
            unnamed = await _report(session, where=where, group_by="assistant")
            assert all("subject_project" not in r for r in unnamed.model_dump(mode="json")["rows"])
            return list(report.model_dump(mode="json")["rows"])

    assert [row.get("subject_project") for row in await rows()] == ["billing-api"]
    upstream.model.say("Everything is fine.")
    await _ask(client, installed, None)
    assert [row.get("subject_project") for row in await rows()] == [None]
