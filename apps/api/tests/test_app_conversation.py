# SPDX-License-Identifier: Apache-2.0
"""A person of an app talks to the partner's assistant (S112-46).

The model is scripted (`FakeModelServer`): what is under test is what the platform offers it, what a call of
one of those tools reads, and what the person reads back. The tests of the wall run on PostgreSQL."""

from __future__ import annotations

# ruff: noqa: F811 - `upstream` is a fixture another module defines
import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits.app_scenes import Scene, _manifest, _reminder, _scene, _set
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`
from .test_agent_sessions import Upstream, _agent, _ledger, upstream  # noqa: F401 - a fixture

WORDS = "who-has-not-paid-me-secret-words"


def _document() -> dict[str, Any]:
    document = _manifest()
    document["screens"][0]["blocks"].append({"id": "ask", "type": "conversation", "assistant": "secretary"})
    return document


@pytest.fixture
def assistant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The assistant the pinned version ships, as files; a test edits it before it opens a discussion."""
    from tranibor_api.services import plugin_files

    shipped: dict[str, Any] = {
        "apiVersion": "tranibor/v1",
        "kind": "Assistant",
        "metadata": {"name": "secretary", "display_name": "Your secretary"},
        "agent": "secretary",
    }

    async def root_of(*_args: Any) -> Path:
        (tmp_path / "plugin.yaml").write_text(
            yaml.safe_dump({"contents": {"assistants": ["secretary.yaml"]}}), encoding="utf-8"
        )
        (tmp_path / "secretary.yaml").write_text(yaml.safe_dump(shipped), encoding="utf-8")
        return tmp_path

    monkeypatch.setattr(plugin_files, "root_of", root_of)
    return shipped


async def _start(client: AsyncClient, scene: Scene, screen: str = "today", block: str = "ask") -> Any:
    return await client.post(
        scene.url("/conversations"), json={"screen": screen, "block": block}, headers=scene.headers
    )


async def _send(client: AsyncClient, scene: Scene, conversation: str, text: str = WORDS) -> Any:
    return await client.post(
        scene.url(f"/conversations/{conversation}/messages"), json={"text": text}, headers=scene.headers
    )


async def _answered(client: AsyncClient, scene: Scene, conversation: str) -> dict[str, Any]:
    for _ in range(600):
        got = await client.get(scene.url(f"/conversations/{conversation}"), headers=scene.headers)
        assert got.status_code == 200, got.text
        if not got.json()["answering"]:
            return dict(got.json())
        await asyncio.sleep(0.05)
    raise AssertionError("no answer")


async def _ask(client: AsyncClient, scene: Scene, text: str = WORDS) -> dict[str, Any]:
    opened = await _start(client, scene)
    assert opened.status_code == 201, opened.text
    sent = await _send(client, scene, opened.json()["id"], text)
    assert sent.status_code == 202, sent.text
    return await _answered(client, scene, opened.json()["id"])


def _offered(upstream: Upstream) -> set[str]:
    (_, body) = upstream.model.requests[-1]
    return {tool["function"]["name"] for tool in body.get("tools") or []}


def _results(upstream: Upstream) -> str:
    (_, body) = upstream.model.requests[-1]
    return "\n".join(str(m["content"]) for m in body["messages"] if m["role"] == "tool")


async def _connector(name: str, reserved_to: str | None) -> None:
    from tranibor_api.db.models import ConnectorOperation, Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        row = OrgConnector(
            org_id=org_id,
            name=name,
            kind="mcp",
            type="mcp",
            config={"url": f"https://{name}.test/mcp"},
            exclusive_project_id=reserved_to,
            status="ok",
        )
        session.add(row)
        await session.flush()
        for operation, access in (("search", "read"), ("send", "write")):
            session.add(
                ConnectorOperation(
                    org_id=org_id,
                    connector_id=row.id,
                    name=operation,
                    access=access,
                    policy="allowed",
                    groups=[],
                )
            )


async def _base(project: str | None, slug: str, text: str, **columns: Any) -> None:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import index_document

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        base = KnowledgeBase(
            org_id=org_id,
            slug=slug,
            name=slug,
            serving_mode="index",
            owner_project=project,
            scope="projects" if project else "org",
            projects=[project] if project else [],
            **columns,
        )
        session.add(base)
        await session.flush()
        document = KnowledgeDocument(
            org_id=org_id,
            knowledge_base_id=base.id,
            filename=f"{slug}.md",
            title=slug,
            mime="text/markdown",
            size_bytes=1,
            digest=f"sha256:{slug}",
            markdown=text,
            status="ready",
        )
        session.add(document)
        await session.flush()
        document_id = document.id
    assert await index_document("northwind", document_id) > 0


# ───────────────────────── what it may call ─────────────────────────


async def test_an_app_s_discussion_offers_no_tool_outside_the_list(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    scene = await _scene("acme", document=_document())
    other = await _scene("globex", document=_document())
    await _connector("acme-mail", scene.project_id)
    await _connector("globex-mail", other.project_id)
    await _connector("house-crm", None)
    await _base(None, "house-rules", "# House\n\nEvery customer pays in thirty days.\n")
    await _agent(
        client,
        "secretary",
        mcp_servers=[
            {"connector": name, "tools": ["*"]} for name in ("acme-mail", "globex-mail", "house-crm")
        ],
    )
    upstream.model.say("Hello.")

    await _ask(client, scene)

    assert _offered(upstream) == {
        "app_list_blocks",
        "app_read_block",
        "app_show_card",
        "acme-mail__search",
    }


async def test_it_offers_the_web_only_when_the_agent_names_it(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    scene = await _scene("acme", document=_document())
    await _base(f"c-{scene.app}", "acme-prices", "# Prices\n\nA visit is 80 euros.\n")
    await _base(f"c-{scene.app}", "acme-salaries", "# Salaries\n\nConfidential.\n", restricted=True)
    await _agent(client, "secretary")
    upstream.model.call("knowledge_search", {"query": "visit salaries confidential"}).say("80 euros.")

    await _ask(client, scene)

    assert _offered(upstream) == {
        "app_list_blocks",
        "app_read_block",
        "app_show_card",
        "knowledge_search",
        "knowledge_get",
    }
    assert "80 euros" in _results(upstream) and "Confidential" not in _results(upstream)


# ───────────────────────── "Who has not paid me?" ─────────────────────────


async def test_who_has_not_paid_me_is_answered_from_this_customer_s_work_items_with_their_cards(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    scene = await _scene("acme", document=_document())
    other = await _scene("globex", document=_document())
    mine, _ = await _reminder(scene, {"client": "Camille", "amount": 480, "due_on": "2026-12-12"})
    theirs, _ = await _reminder(other, {"client": "Zebulon", "amount": 90, "due_on": "2026-12-12"})
    await _agent(client, "secretary")
    where = {"screen": "reminders", "block": "to-send"}
    upstream.model.call("app_read_block", where)
    upstream.model.calls(
        [("app_show_card", {**where, "item": mine}), ("app_show_card", {**where, "item": theirs})]
    )
    upstream.model.say("Camille owes you 480 euros.")

    got = await _ask(client, scene, "Who has not paid me?")

    assert "Camille" in _results(upstream) and "Zebulon" not in _results(upstream)
    assert [m["role"] for m in got["messages"]] == ["person", "assistant"]
    (card,) = got["messages"][1]["cards"]
    assert (card["screen"], card["block"], card["card"]["item"]) == ("reminders", "to-send", mine)
    assert [c["id"] for c in card["card"]["choices"]] == ["send", "leave"]
    assert got["messages"][1]["text"] == "Camille owes you 480 euros."


async def test_a_card_is_read_again_and_goes_once_the_block_no_longer_shows_it(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem

    scene = await _scene("acme", document=_document())
    mine, _ = await _reminder(scene)
    await _agent(client, "secretary")
    upstream.model.call("app_show_card", {"screen": "reminders", "block": "to-send", "item": mine})
    upstream.model.say("Here it is.")
    got = await _ask(client, scene)
    assert got["messages"][1]["cards"][0]["card"]["title"] == "Camille"

    await _set(WorkItem, mine, fields={"client": "Dominique", "amount": 480, "due_on": "2026-12-12"})
    again = (await client.get(scene.url(f"/conversations/{got['id']}"), headers=scene.headers)).json()
    assert again["messages"][1]["cards"][0]["card"]["title"] == "Dominique", "read now, not as it was"

    await _set(WorkItem, mine, state="paid")
    gone = (await client.get(scene.url(f"/conversations/{got['id']}"), headers=scene.headers)).json()
    assert "cards" not in gone["messages"][1]


# ───────────────────────── who, where, how much ─────────────────────────


async def test_a_block_that_is_no_discussion_or_of_another_role_opens_nothing(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    scene = await _scene("acme", document=_document())
    await _agent(client, "secretary")
    assert (await _start(client, scene, "today", "due")).status_code == 404
    assert (await _start(client, scene, "today", "nope")).status_code == 404


@pytest.mark.parametrize(
    ("policy", "code"),
    [
        ({"conversation": {"max_turns": 1}}, "turn_limit_reached"),
        ({"budget": {"per_user_month_usd": 0.0001}}, "budget_exhausted"),
        ({"budget": {"per_installation_month_usd": 0.0001}}, "budget_exhausted"),
        ({"budget": {"per_conversation_usd": 0.0001}}, "budget_exhausted"),
    ],
)
async def test_an_app_s_discussion_has_limits(
    client: AsyncClient,
    project: dict[str, Any],
    upstream: Upstream,
    assistant: dict[str, Any],
    policy: dict[str, Any],
    code: str,
) -> None:
    if "conversation" in policy:
        assistant["policy"] = policy
    scene = await _scene("acme", document=_document())
    await _agent(client, "secretary")
    upstream.model.say("Once.").say("Twice.")
    first = await _ask(client, scene)
    assert first["messages"][-1]["text"] == "Once."
    assistant["policy"] = policy  # read again at every message: a cap the first turn has spent

    refused = await _send(client, scene, first["id"])

    assert refused.status_code == 409 and refused.json()["code"] == code, refused.text
    assert len(upstream.model.requests) == 1
    assert [line.backend for line in await _ledger() if line.kind == "model"] == ["app_chat"]


async def test_a_discussion_nothing_was_said_in_is_given_back(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    scene = await _scene("acme", document=_document())
    await _agent(client, "secretary")
    upstream.model.say("Here.")
    first = (await _start(client, scene)).json()["id"]
    assert (await _start(client, scene)).json()["id"] == first
    assert (await _send(client, scene, first)).status_code == 202
    await _answered(client, scene, first)
    assert (await _start(client, scene)).json()["id"] != first


async def test_an_assistant_that_is_not_ready_takes_no_message(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    from tranibor_api.db.models import AppInstallation

    scene = await _scene("acme", document=_document())
    await _agent(client, "secretary")
    opened = (await _start(client, scene)).json()
    await _set(AppInstallation, scene.installation_id, status="incomplete")
    refused = await _send(client, scene, opened["id"])
    assert refused.status_code == 409 and refused.json()["code"] == "assistant_unavailable", refused.text
    assert (await _start(client, scene)).status_code == 409


async def test_a_second_message_waits_for_the_answer_and_a_turn_without_one_says_nothing(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    scene = await _scene("acme", document=_document())
    await _agent(client, "secretary")
    upstream.model.refuse(503, {"error": {"message": "overloaded"}})
    got = await _ask(client, scene)
    assert [m["role"] for m in got["messages"]] == ["person"] and got["answering"] is False


async def test_the_answer_is_told_on_the_project_s_stream_with_no_word_of_it(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    scene = await _scene("acme", document=_document())
    await _agent(client, "secretary")
    upstream.model.say("answer-words-never-told")
    got = await _ask(client, scene)

    async def told() -> list[Any]:
        async with session_scope(orgs="*") as session:
            found = await session.execute(select(Event).where(Event.type == "tranibor.conversation.answered"))
            return list(found.scalars())

    for _ in range(100):
        if rows := await told():
            break
        await asyncio.sleep(0.05)
    (row,) = rows
    assert row.project_id == scene.project_id and row.payload == {"conversation_id": got["id"]}


async def test_no_space_is_made_for_a_person_of_an_app(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import session_scope

    scene = await _scene("acme", document=_document())
    await _agent(client, "secretary")
    upstream.model.say("Hello.")
    got = await _ask(client, scene)

    async with session_scope(orgs="*") as session:
        spaces = (
            await session.execute(select(Project.id).where(Project.owner_user_id == scene.user_id))
        ).all()
        record = await session.get_one(AgentSessionRecord, got["id"])
        assert spaces == []
        assert (record.project_id, record.user_id) == (scene.project_id, scene.user_id)
        assert (record.app_installation_id, record.app_digest) == (scene.installation_id, scene.digest)
        assert record.search_text in (None, "")


async def test_the_console_neither_shows_it_to_another_nor_takes_a_turn_of_it(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    """`client` is the organisation's administrator: the partner's."""
    from tranibor_api.db.models import AgentSessionRecord, AuditLog
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.conversations import converse

    scene = await _scene("acme", document=_document())
    await _agent(client, "secretary")
    upstream.model.say("answer-words-never-told")
    got = await _ask(client, scene)

    listed = await client.get("/api/v1/me/conversations")
    assert listed.status_code == 200 and got["id"] not in listed.text
    assert (await client.get(f"/api/v1/me/conversations/{got['id']}")).status_code == 404

    async with session_scope(orgs="*") as session:
        record = await session.get_one(AgentSessionRecord, got["id"])
        with pytest.raises(ApiError) as refused:
            await converse(session, record, "and in the console?")
        assert refused.value.extra == {"code": "conversation_closed"}

        lines = list((await session.execute(select(AuditLog))).scalars())
        (created,) = [line for line in lines if line.action == "conversation.create"]
        assert created.target_id == got["id"], "the partner's administrator sees that it exists"
    said = json.dumps([line.payload for line in lines], default=str)
    audit = await client.get("/api/v1/audit", params={"action": "conversation.create"})
    assert audit.status_code == 200 and got["id"] in audit.text, audit.text
    for words in (WORDS, "answer-words-never-told"):
        assert words not in said + audit.text


# ───────────────────────── the wall (PostgreSQL) ─────────────────────────


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_it_reads_one_customer(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    scene = await _scene("acme", document=_document())
    other = await _scene("globex", document=_document())
    await _base(f"c-{scene.app}", "acme-book", "# Boiler\n\nThe boiler code is amber-acme.\n")
    await _base(f"c-{other.app}", "globex-book", "# Boiler\n\nThe boiler code is violet-globex.\n")
    await _agent(client, "secretary")
    upstream.model.call("knowledge_search", {"query": "boiler code"}).say("amber-acme")

    await _ask(client, scene, "What is the boiler code?")

    assert "amber-acme" in _results(upstream) and "violet-globex" not in _results(upstream)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_every_session_of_a_discussion_has_the_wall(
    client: AsyncClient,
    project: dict[str, Any],
    upstream: Upstream,
    assistant: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A probe that selects every work item, in the tool called after the model answered and in every
    session the turn opens."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.services import confidential
    from tranibor_api.services.apps import conversations

    scene = await _scene("acme", document=_document())
    other = await _scene("globex", document=_document())
    mine, _ = await _reminder(scene)
    await _reminder(other)
    await _agent(client, "secretary")
    seen: list[set[str]] = []

    async def probe(session: Any) -> None:
        rows = await session.execute(select(WorkItem.id).execution_options(**confidential.ALL_PROJECTS))
        seen.append(set(rows.scalars()))

    opened_by_the_turn = conversations.in_project

    @asynccontextmanager
    async def probed(ctx: Any) -> AsyncIterator[Any]:
        async with opened_by_the_turn(ctx) as session:
            await probe(session)
            yield session

    called = conversations.AppExtras.call

    async def call(self: Any, session: Any, name: str, arguments: dict[str, Any]) -> str:
        await probe(session)
        return str(await called(self, session, name, arguments))

    monkeypatch.setattr(conversations, "in_project", probed)
    monkeypatch.setattr(conversations.AppExtras, "call", call)
    upstream.model.call("app_list_blocks", {}).say("Done.")

    got = await _ask(client, scene)

    assert got["messages"][-1]["text"] == "Done."
    for _ in range(100):
        if len(seen) >= 4:  # the turn, its tool, what is kept, what is told
            break
        await asyncio.sleep(0.05)
    assert len(seen) >= 4 and all(found == {mine} for found in seen), seen


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_organisation_s_month_counts_every_customer_s_spend(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, assistant: dict[str, Any]
) -> None:
    """Behind the wall a turn sees one customer; the cap of the organisation is on all of them."""
    from tranibor_api.db.models import CostLedger, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import CEILING_KEY

    scene = await _scene("acme", document=_document())
    other = await _scene("bolt", document=_document())
    await _agent(client, "secretary")
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, scene.org_id)
        assert organisation is not None
        organisation.settings = {
            **organisation.settings,
            CEILING_KEY: {"ceiling": {"budgets": {"monthly_org_usd": 10.0}}},
        }
    opened = (await _start(client, scene)).json()
    async with session_scope(orgs="*") as session:
        session.add(CostLedger(project_id=other.project_id, ts=utcnow(), kind="model", cost_usd=10.0))

    upstream.model.say("Never said.")
    # The cap is read when the turn begins, as a console's turn does: the message stays, with no answer.
    assert (await _send(client, scene, opened["id"])).status_code == 202
    got = await _answered(client, scene, opened["id"])

    assert [m["role"] for m in got["messages"]] == ["person"]
    assert not upstream.model.requests
