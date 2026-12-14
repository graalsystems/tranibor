"""A work item proposed in a discussion is marked with the restricted bases the discussion READ (S63-142,
ADR 0114), never with one its person could have read. Found in production on 2026-12-14: an administrator who
reads the payslips had every ticket proposed by Ask marked with them, whatever it was about.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from .kits.assistant_install import offline  # noqa: F401
from .kits.conversation_proposals import FORM, _confirm, _conversation, _propose, _set_up
from .kits.conversations import _say, taint
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

PROPOSAL = FORM | {"fields": {"supplier": "Acme"}}


async def _ask(
    client: AsyncClient, project: dict[str, Any], offline: Path, monkeypatch: pytest.MonkeyPatch
) -> str:
    """An assistant that owns no restricted base and reads what its person may read; the organisation holds
    the restricted `payslips` (files) and `salaries` (files). The id of `payslips`' document."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import assistants

    await _set_up(client, project, offline)

    async def declared(session: object, row: object) -> dict[str, Any]:
        return {"knowledge": [{"reach": "person"}]}

    monkeypatch.setattr(assistants, "manifest", declared)
    async with session_scope(orgs="*") as session:
        await session.execute(update(KnowledgeBase).values(restricted=False))
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        found = {}
        for slug, name in (("payslips", "Payslips"), ("salaries", "Salaries")):
            base = KnowledgeBase(
                org_id=org.id, slug=slug, name=name, scope="org", restricted=True, serving_mode="files"
            )
            session.add(base)
            await session.flush()
            document = KnowledgeDocument(
                org_id=org.id, knowledge_base_id=base.id, filename="a.md", title="November",
                mime="text/markdown", size_bytes=1, digest=f"sha256:{slug}", markdown="Net: 1.",
                status="ready", source_version="v1",
            )  # fmt: skip
            session.add(document)
            await session.flush()
            found[slug] = document.id
        return found["payslips"]


async def _marked_item(project: dict[str, Any], slugs: list[str]) -> tuple[str, str]:
    """A work item marked with `slugs`, and a run of it."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(project_id=project["id"], tracker_key="PAY-1", title="Pay", state="review")
        item.restricted_knowledge = slugs
        session.add(item)
        await session.flush()
        run = Run(project_id=project["id"], work_item_id=item.id, stage_role="plan", status="succeeded")
        session.add(run)
        await session.flush()
        return item.id, run.id


async def _mark_of(client: AsyncClient, conversation: str, action: dict[str, Any]) -> list[str]:
    """The mark of the work item a confirmation creates."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    done = await _confirm(client, conversation, action)
    assert done.status_code == 200, done.text
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, done.json()["result"]["work_item_id"])
        assert row is not None
        return list(row.restricted_knowledge or [])


async def _context_of(conversation: str) -> dict[str, Any]:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        return dict(record.context or {})


async def test_a_restricted_base_that_was_not_read_marks_nothing(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _ask(client, project, offline, monkeypatch)
    await _marked_item(project, ["payslips"])
    conversation = await _conversation()
    # What the discussion of 2026-12-14 did: it looked at the projects and the tickets' titles.
    upstream.model.call("platform_list_projects", {}).call("platform_search_work_items", {}).say("Seen.")
    assert (await _say(client, conversation, "What is there?")).status_code == 200
    (action,) = await _propose(client, upstream, conversation, "propose_work_item", PROPOSAL)
    (_, sent) = upstream.model.requests[-1]
    assert "payslips" in str(sent["tools"]), "the base is offered: the person may read it"
    assert action["target"]["restricted_knowledge"] == []
    assert action["preview"]["restricted"] is False and action["preview"]["warnings"] == []
    assert await _mark_of(client, conversation, action) == []


@pytest.mark.parametrize("read", ["document", "listing", "item", "run", "changes", "legacy"])
async def test_what_the_discussion_read_marks_what_it_proposes(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
    read: str,
) -> None:
    document = await _ask(client, project, offline, monkeypatch)
    conversation = await _conversation()
    expected = ["payslips"]
    if read == "legacy":  # tainted by a version that did not record by what: every offered base, as before
        await taint(conversation)
        expected = ["payslips", "salaries"]
    else:
        item, run = await _marked_item(project, ["payslips"]) if read in ("item", "run") else ("", "")
        if read == "changes":
            item = await _changed_item(client, project)
        name, arguments = {
            "document": ("knowledge_get", {"base": "payslips", "document_id": document}),
            "listing": ("knowledge_list", {"base": "payslips"}),
            "item": ("platform_get_work_item", {"work_item": item}),
            "run": ("platform_summarize_run", {"run": run}),
            "changes": ("platform_whats_changed", {"since": "2020-01-01T00:00:00Z"}),
        }[read]
        upstream.model.call(name, arguments).say("Read.")
        assert (await _say(client, conversation, "Read it.")).status_code == 200
        # A direct read withdraws the web (ADR 0238); titles and lists only mark what is proposed next.
        tainted = bool((await _context_of(conversation)).get("tainted_restricted"))
        assert tainted is (read in ("document", "item", "run"))
    (action,) = await _propose(client, upstream, conversation, "propose_work_item", PROPOSAL)
    assert action["target"]["restricted_knowledge"] == expected
    assert action["target"]["restricted_names"] == [s.capitalize() for s in expected]
    assert action["preview"]["restricted"] is True
    assert await _mark_of(client, conversation, action) == expected


async def _changed_item(client: AsyncClient, project: dict[str, Any]) -> str:
    """A work item filed through the API (it has an event), then marked."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    made = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Pay", "fields": {"supplier": "Acme"}}
    )
    assert made.status_code == 201, made.text
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, made.json()["id"])
        assert row is not None
        row.restricted_knowledge = ["payslips"]
    return str(made.json()["id"])


async def test_a_discussion_about_a_marked_work_item_marks_what_it_proposes(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its card is in every call to the model, without a tool call to read it."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _ask(client, project, offline, monkeypatch)
    item, _ = await _marked_item(project, ["payslips"])
    conversation = await _conversation()
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.scope_kind, record.scope_ref = "work_item", item
    (action,) = await _propose(client, upstream, conversation, "propose_work_item", PROPOSAL)
    assert action["target"]["restricted_knowledge"] == ["payslips"]


async def test_a_base_read_after_the_proposal_does_not_mark_it(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The work item gets the mark its card announced."""
    document = await _ask(client, project, offline, monkeypatch)
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation, "propose_work_item", PROPOSAL)
    upstream.model.call("knowledge_get", {"base": "payslips", "document_id": document}).say("Read.")
    assert (await _say(client, conversation, "And my payslip?")).status_code == 200
    assert (await _context_of(conversation))["restricted_read"] == ["payslips"]
    assert await _mark_of(client, conversation, action) == []
    later = await _propose(client, upstream, conversation, "propose_work_item", PROPOSAL)
    (again,) = [a for a in later if a["status"] == "proposed"]
    assert again["target"]["restricted_knowledge"] == ["payslips"]


async def test_reads_add_up_and_an_unknown_past_stays_unknown() -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_web import (
        is_tainted,
        note_restricted_read,
        restricted_read,
        taint,
    )

    record = AgentSessionRecord(context=None)
    assert restricted_read(record) == []
    note_restricted_read(record, ["b"])
    assert restricted_read(record) == ["b"] and not is_tainted(record)
    taint(record, "restricted_passage", ["a"])
    assert taint(record, "marked_work_item", ["c"]) is False, "the first reason stays, the bases add up"
    assert restricted_read(record) == ["a", "b", "c"]

    attached = AgentSessionRecord(context=None)
    taint(attached, "discussion_file", ())
    assert restricted_read(attached) == [], "the person's own file names no base"

    old = AgentSessionRecord(context={"tainted_restricted": True, "tainted_by": "restricted_passage"})
    note_restricted_read(old, ["a"])
    assert restricted_read(old) is None
