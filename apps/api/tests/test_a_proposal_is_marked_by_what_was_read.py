# SPDX-License-Identifier: Apache-2.0
"""A work item a discussion proposes is marked by the restricted bases the discussion READ (ADR 0114).

Found in production on 2026-12-14: the house assistant reaches every base its person reads (S63-71), and the
proposal was marked with all the restricted ones. An administrator asked for a change of an API; the issue
was filed as "Restricted work item", its body withheld, because of a base that held no document.

Each way a discussion is served restricted content has its case here: without it, the mark is lost.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from tranibor_api.db.models import AgentSessionRecord
from tranibor_core import utcnow

from .kits.assistant_install import offline  # noqa: F401
from .kits.conversation_proposals import ADMIN, FORM, ME, _confirm, _conversation, _propose
from .kits.conversation_proposals import _set_up as _install
from .kits.conversations import _open, _record, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

ASKED = FORM | {"fields": {"supplier": "Acme"}}


@pytest.fixture(autouse=True)
def reach_person(monkeypatch: pytest.MonkeyPatch) -> None:
    """The assistant reads every base its person may read, as the house assistant does (ADR 0238)."""
    from tranibor_api.services import conversation_knowledge

    monkeypatch.setattr(conversation_knowledge, "declares_person_reach", lambda document: True)


async def _set_up(client: AsyncClient, project: dict[str, Any], offline: Path) -> None:
    """The assistant installed, its own base open: an assistant's own restricted base always marks
    (`test_conversation_proposals.py`)."""
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    await _install(client, project, offline)
    async with session_scope(orgs="*") as session:
        await session.execute(update(KnowledgeBase).values(restricted=False))


async def _restricted(slug: str, *, text: str | None, mode: str = "files") -> str | None:
    """A restricted base its person reads, and the id of its one document (`text` None: it has none)."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import index_document

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        base = KnowledgeBase(
            org_id=org.id, slug=slug, name=f"The {slug}", scope="org", restricted=True,
            serving_mode=mode,
        )  # fmt: skip
        session.add(base)
        await session.flush()
        if text is None:
            return None
        document = KnowledgeDocument(
            org_id=org.id, knowledge_base_id=base.id, filename=f"{slug}.md", title=slug,
            mime="text/markdown", size_bytes=1, digest=f"sha256:{slug}", markdown=text, status="ready",
        )  # fmt: skip
        session.add(document)
        await session.flush()
        found = document.id
    if mode == "index":
        await index_document("northwind", found)
    return found


async def _marked_item(project_id: str, marks: list[str]) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(project_id=project_id, tracker_key="REC-13", title="Late supplier", state="review")
        item.restricted_knowledge = marks
        session.add(item)
        await session.flush()
        return item.id


async def _run_of(item_id: str, project_id: str) -> str:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        result = {"status": "done", "summary": "The merger is in May."}
        session.add(
            Run(id="run-13", work_item_id=item_id, project_id=project_id, stage_role="review", attempt=1,
                status="succeeded", transition_id="t", result=result)
        )  # fmt: skip
    return "run-13"


async def _filed(client: AsyncClient, upstream: Upstream, conversation: str) -> tuple[dict[str, Any], Any]:
    """The proposal, and the mark of the work item its confirmation files."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    (action,) = await _propose(client, upstream, conversation, "propose_work_item", ASKED)
    done = await _confirm(client, conversation, action)
    assert done.status_code == 200, done.text
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, done.json()["result"]["work_item_id"])
        assert item is not None
        return action, item.restricted_knowledge


async def test_a_base_the_discussion_could_read_and_did_not_marks_nothing(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    await _restricted("hr-files", text=None)
    await _restricted("board-notes", text="The merger.")
    conversation = await _conversation()
    # It looked at the empty one: nothing was served, so nothing is marked.
    upstream.model.call("knowledge_list", {"base": "hr-files"}).say("Nothing there.")
    assert (await _say(client, conversation, "Any file?")).status_code == 200

    action, marks = await _filed(client, upstream, conversation)
    assert action["target"]["restricted_knowledge"] == [] and not marks
    assert action["preview"]["restricted"] is False and not action["preview"]["warnings"]


@pytest.mark.parametrize("how", ["get", "search", "list"])
async def test_the_one_base_that_was_read_marks_the_work_item_and_the_others_do_not(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, how: str
) -> None:
    await _set_up(client, project, offline)
    document = await _restricted(
        "board-notes", text="The merger.", mode="index" if how == "search" else "files"
    )
    await _restricted("hr-files", text="Band E4.")
    conversation = await _conversation()
    tool, arguments = {
        "get": ("knowledge_get", {"base": "board-notes", "document_id": document}),
        "search": ("knowledge_search", {"base": "board-notes", "query": "merger"}),
        "list": ("knowledge_list", {"base": "board-notes"}),
    }[how]
    upstream.model.call(tool, arguments).say("Read.")
    assert (await _say(client, conversation, "What do the notes say?")).status_code == 200

    action, marks = await _filed(client, upstream, conversation)
    assert action["target"]["restricted_knowledge"] == ["board-notes"] == marks
    assert action["target"]["restricted_names"] == ["The board-notes"]


@pytest.mark.parametrize("how", ["ticket", "run", "changes"])
async def test_a_marked_work_item_that_was_read_hands_its_mark_over(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, how: str
) -> None:
    await _set_up(client, project, offline)
    await _restricted("hr-files", text="Band E4.")
    item = await _marked_item(project["id"], ["hr"])
    run = await _run_of(item, project["id"])
    conversation = await _conversation()
    tool, arguments = {
        "ticket": ("platform_get_work_item", {"work_item": item}),
        "run": ("platform_summarize_run", {"run": run}),
        "changes": ("platform_whats_changed", {"work_item": item, "since": "2020-01-01T00:00:00Z"}),
    }[how]
    upstream.model.call(tool, arguments).say("Read.")
    assert (await _say(client, conversation, "Where is it?")).status_code == 200
    (_, last) = upstream.model.requests[-1]
    served = " ".join(str(m["content"]) for m in last["messages"] if m["role"] == "tool")
    assert ("Late supplier" if how == "ticket" else "The merger is in May.") in served, "it was really served"

    _, marks = await _filed(client, upstream, conversation)
    assert marks == ["hr"]


@pytest.mark.parametrize("question", ["Is band E4 right?", None])
async def test_what_waits_hands_a_mark_over_only_when_it_quotes_the_question(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, question: str | None
) -> None:
    """Without a question the list says the title, which every list says (ADR 0114, point B)."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    await _set_up(client, project, offline)
    item = await _marked_item(project["id"], ["hr"])
    async with session_scope(orgs="*") as session:
        session.add(
            HumanRequest(work_item_id=item, project_id=project["id"], kind="approval",
                         requested_at=utcnow(), payload={"question": question} if question else {})
        )  # fmt: skip
    conversation = await _conversation()
    upstream.model.call("platform_whats_waiting", {}).say("One thing.")
    assert (await _say(client, conversation, "What waits for me?")).status_code == 200
    (_, last) = upstream.model.requests[-1]
    served = " ".join(str(m["content"]) for m in last["messages"] if m["role"] == "tool")
    assert (question or "Late supplier") in served, served

    _, marks = await _filed(client, upstream, conversation)
    assert (marks or []) == (["hr"] if question else [])


async def test_a_base_read_after_the_proposal_does_not_mark_it(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """The work item gets the mark its card announced."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _set_up(client, project, offline)
    document = await _restricted("board-notes", text="The merger.")
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation, "propose_work_item", ASKED)
    upstream.model.call("knowledge_get", {"base": "board-notes", "document_id": document}).say("Read.")
    assert (await _say(client, conversation, "And the notes?")).status_code == 200
    assert (await _record(conversation)).context["restricted_bases_read"] == ["board-notes"]
    done = await _confirm(client, conversation, action)
    assert done.status_code == 200, done.text
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, done.json()["result"]["work_item_id"])
        assert item is not None and not item.restricted_knowledge


async def test_a_discussion_about_a_marked_work_item_hands_its_mark_over_without_a_read(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """Its card, with the last events, is in every turn: no tool is called to read it."""
    from .kits.assistant_launches import installation_id

    await _set_up(client, project, offline)
    item = await _marked_item(project["id"], ["hr"])
    await _conversation()  # the person joins the audience
    conversation = await _open(
        "northwind", ADMIN, installation_id=await installation_id(), scope=("work_item", item)
    )
    _, marks = await _filed(client, upstream, conversation)
    assert marks == ["hr"]


async def test_the_report_of_a_marked_task_hands_its_mark_over(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import (
        AgentSessionRecord,
        ArtifactRecord,
        AssistantInstallation,
        User,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.task_delivery import _tell_the_conversation

    await _set_up(client, project, offline)
    item = await _marked_item(project["id"], ["hr"])
    conversation = await _conversation()
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        row = await session.get(AssistantInstallation, record.installation_id)
        user = await session.get(User, record.user_id)
        task = await session.get(WorkItem, item)
        assert row is not None and user is not None and task is not None
        report = ArtifactRecord(name="report", version=1, content="## Summary\nBand E4.")
        told = {"task": "research", "conversation_id": conversation}
        await _tell_the_conversation(session, row, user, task, report, told)
    assert (await _record(conversation)).context["tainted_by"] == "marked_work_item"
    _, marks = await _filed(client, upstream, conversation)
    assert marks == ["hr"]


async def test_a_discussion_marked_before_the_bases_were_recorded_keeps_the_wide_mark(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """Which base it read is unknown: every restricted base it reaches, as before, even after a new read."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _set_up(client, project, offline)
    document = await _restricted("board-notes", text="The merger.")
    await _restricted("hr-files", text="Band E4.")
    conversation = await _conversation()
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.context = {
            **(record.context or {}), "tainted_restricted": True, "tainted_by": "restricted_passage",
        }  # fmt: skip
    upstream.model.call("knowledge_get", {"base": "board-notes", "document_id": document}).say("Read.")
    assert (await _say(client, conversation, "What do the notes say?")).status_code == 200

    _, marks = await _filed(client, upstream, conversation)
    assert marks == ["board-notes", "hr-files"]
    assert (await client.get(f"{ME}/{conversation}")).status_code == 200


async def test_the_ticket_says_what_was_asked_in_words(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _set_up(client, project, offline)
    conversation = await _conversation()
    # Filled in another order than the workflow declares them: the ticket follows the workflow. PostgreSQL's
    # `jsonb` gives them back sorted by length of name whatever the model sent.
    asked = FORM | {"fields": {"days": 3, "supplier": "Acme is late:\n\n- twice in May;\n- once in June."}}
    (action,) = await _propose(client, upstream, conversation, "propose_work_item", asked)
    done = await _confirm(client, conversation, action)
    assert done.status_code == 200, done.text
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, done.json()["result"]["work_item_id"])
        assert item is not None
        assert item.body_snapshot == (
            "**Supplier**\n\nAcme is late:\n\n- twice in May;\n- once in June.\n\n**Days**\n\n3\n\n"
            f"Proposed in the discussion {conversation}, confirmed by {ADMIN}."
        )


async def test_a_secret_source_that_was_read_marks_the_work_item(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """The mark of a `secret` connector (ADR 0373) goes to what the discussion opens, under its name."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_web import SECRET_SOURCE, taint
    from tranibor_core.restricted import source_mark

    await _set_up(client, project, offline)
    conversation = await _conversation()
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        taint(record, SECRET_SOURCE, [source_mark("payroll")])

    action, marks = await _filed(client, upstream, conversation)
    assert marks == ["connector:payroll"]
    assert action["target"]["restricted_names"] == ["payroll"]
