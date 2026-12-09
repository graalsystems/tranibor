# SPDX-License-Identifier: Apache-2.0
"""A house assistant reads every base its person may read (S63-71, ADR 0238, synthesis 5.8).

`knowledge: [{reach: person}]` offers a conversation every active base of the organisation the person may
read AT EACH TURN, minus the bases an administrator hid from Ask and the people's discussion files; a search
fans out over at most `MAX_SEARCHED_BASES` and names the bases it left out; reading a passage of a restricted
base marks the discussion (ADR 0114).
"""

# ruff: noqa: F811 - the fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits.conversations import _open, _record, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

READER = "reader@northwind.dev"
ORG = "/api/v1/orgs/northwind/knowledge"


@pytest.fixture
def reach_person(monkeypatch: pytest.MonkeyPatch) -> None:
    """The installation's manifest declares `knowledge: [{reach: person}]`."""
    from tranibor_api.services import assistants

    async def declared(session: object, row: object) -> dict[str, Any]:
        return {"knowledge": [{"reach": "person"}]}

    monkeypatch.setattr(assistants, "manifest", declared)


async def _base(session: Any, org_id: str, slug: str, text: str, **fields: Any) -> dict[str, str]:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument

    base = KnowledgeBase(org_id=org_id, slug=slug, name=slug, scope="org", serving_mode="index", **fields)
    session.add(base)
    await session.flush()
    document = KnowledgeDocument(
        org_id=org_id, knowledge_base_id=base.id, filename=f"{slug}.md", title=slug.upper(),
        mime="text/markdown", size_bytes=1, digest=f"sha256:{slug}", markdown=text, status="ready",
        source_version="v1",
    )  # fmt: skip
    session.add(document)
    await session.flush()
    return {"base": base.id, "document": document.id}


async def _world(extra: int = 0) -> dict[str, Any]:
    """An installation owning no base, and an organisation's bases: two open, one hidden from Ask, one
    restricted, another person's discussion files, and `extra` more open ones."""
    from tranibor_api.db.models import AssistantInstallation, KnowledgeGrant, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import index_document

    ids: dict[str, Any] = {"documents": {}}
    async with session_scope(orgs="*") as session:
        reader = (await session.execute(select(User).where(User.email == READER))).scalar_one()
        reader.groups = ["analysts"]
        ids["reader"] = reader.id
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        ids["org"] = org.id
        installation = AssistantInstallation(
            org_id=org.id, slug="house", plugin="p", plugin_version="1", manifest_digest="sha256:0",
            assistant_name="house", audience_groups=["analysts"],
        )  # fmt: skip
        session.add(installation)
        await session.flush()
        ids["installation"] = installation.id
        plan: list[tuple[str, str, dict[str, Any]]] = [
            ("open-a", "Rates stay flat this quarter.", {}),
            ("open-b", "Refunds are paid within fourteen days.", {}),
            ("hidden-notes", "Rates are hidden-from-ask material.", {"hidden_from_ask": True}),
            ("board-notes", "Rates and the confidential merger.", {"restricted": True}),
            ("discussion-files-someone-else", "Rates in a private file.", {"kind": "personal"}),
            # The reader's OWN files: visible_to says yes (owner grant), yet reach never serves them: only
            # S63-69's door does, within the discussion they were dropped into.
            ("discussion-files-mine", "Rates in my own private file.", {"kind": "personal"}),
            *[(f"extra-{i:02d}", f"Rates note number {i}.", {}) for i in range(extra)],
        ]
        for slug, text, fields in plan:
            made = await _base(session, org.id, slug, text, **fields)
            ids[slug] = made["base"]
            if slug == "discussion-files-mine":
                session.add(
                    KnowledgeGrant(
                        org_id=org.id, knowledge_base_id=made["base"], subject_type="user",
                        subject=reader.id, role="owner",
                    )
                )  # fmt: skip
            ids["documents"][slug] = made["document"]
    for document in ids["documents"].values():
        await index_document("northwind", document)
    return ids


async def _reader(client: AsyncClient, extra: int = 0) -> dict[str, Any]:
    await _agent(client)
    await add_member(client, READER, "contributor")
    ids = await _world(extra)
    await as_user(client, READER)
    return ids


def _offered(upstream: Upstream, request: int = 0) -> str:
    (_, sent) = upstream.model.requests[request]
    return json.dumps(sent.get("tools") or [])


def _tool_results(upstream: Upstream) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [m["content"] for m in last["messages"] if m["role"] == "tool"]


async def test_every_base_the_person_reads_is_offered_but_not_the_hidden_the_restricted_or_private_files(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, reach_person: None
) -> None:
    ids = await _reader(client)
    upstream.model.call("knowledge_search", {"query": "rates"}).say("done")
    conversation = await _open("northwind", READER, installation_id=ids["installation"])
    assert (await _say(client, conversation, "Rates?")).status_code == 200
    offered = _offered(upstream)
    assert "open-a" in offered and "open-b" in offered
    for withheld in (
        "hidden-notes", "board-notes", "discussion-files-someone-else", "discussion-files-mine"
    ):  # fmt: skip
        assert withheld not in offered, withheld
    (found,) = _tool_results(upstream)
    assert 'base="open-a"' in found and "hidden" not in found and "merger" not in found
    assert "private file" not in found and "own private" not in found


async def test_an_administrator_still_does_not_get_a_hidden_base_or_anyone_s_discussion_files(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, reach_person: None
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_knowledge import readable_bases

    ids = await _reader(client)
    await add_member(client, ADMIN, "org_admin")
    conversation = await _open("northwind", ADMIN, installation_id=ids["installation"])
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        slugs = {b.slug for b in await readable_bases(session, record)}
    assert "board-notes" in slugs  # an administrator reads a restricted base
    assert not slugs & {"hidden-notes", "discussion-files-someone-else"}


async def test_without_the_declaration_only_the_installation_s_own_bases_are_offered(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream
) -> None:
    ids = await _reader(client)
    upstream.model.say("hello")
    conversation = await _open("northwind", READER, installation_id=ids["installation"])
    assert (await _say(client, conversation, "Hi")).status_code == 200
    assert "open-a" not in _offered(upstream)


async def _hide_after_attaching(ids: dict[str, Any], how: str) -> None:
    """Attach `open-a` (hidden from Ask afterwards) and `open-b` (left visible, the control) to the
    installation, either as a binding or as a base the installation owns (a seeded one)."""
    from tranibor_api.db.models import AssistantKnowledgeBinding, KnowledgeBase
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug in ("open-a", "open-b"):
            if how == "bound":
                session.add(
                    AssistantKnowledgeBinding(
                        org_id=ids["org"], installation_id=ids["installation"], name="house_research",
                        knowledge_base_id=ids[slug],
                    )
                )  # fmt: skip
            else:
                (base,) = (
                    await session.execute(select(KnowledgeBase).where(KnowledgeBase.id == ids[slug]))
                ).scalars()
                base.installation_id = ids["installation"]
        await session.execute(
            update(KnowledgeBase).where(KnowledgeBase.id == ids["open-a"]).values(hidden_from_ask=True)
        )


@pytest.mark.parametrize("how", ["bound", "seeded"])
async def test_a_hidden_base_attached_to_the_installation_is_never_served_without_reach(
    how: str, client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream
) -> None:
    """No `reach: person` declaration: the two other paths into `installation_bases` (a binding, a base the
    installation owns) drop a base flagged hidden_from_ask, in the list and in a search result."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_knowledge import installation_bases

    ids = await _reader(client)
    await _hide_after_attaching(ids, how)
    conversation = await _open("northwind", READER, installation_id=ids["installation"])
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        slugs = {b.slug for b in await installation_bases(session, record)}
    assert "open-b" in slugs and "open-a" not in slugs
    upstream.model.call("knowledge_search", {"query": "rates refunds"}).say("done")
    assert (await _say(client, conversation, "Rates?")).status_code == 200
    (found,) = _tool_results(upstream)
    assert 'base="open-b"' in found and "open-a" not in found and "flat" not in found


async def test_a_base_made_invisible_mid_discussion_is_dropped_at_the_next_turn(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, reach_person: None
) -> None:
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    ids = await _reader(client)
    upstream.model.say("first")
    conversation = await _open("northwind", READER, installation_id=ids["installation"])
    assert (await _say(client, conversation, "One")).status_code == 200
    assert "open-b" in _offered(upstream, 0)
    async with session_scope(orgs="*") as session:  # an administrator restricts it between two turns
        await session.execute(
            update(KnowledgeBase).where(KnowledgeBase.id == ids["open-b"]).values(restricted=True)
        )
    upstream.model.call("knowledge_search", {"base": "open-b", "query": "refunds"}).say("nothing")
    assert (await _say(client, conversation, "Two")).status_code == 200
    assert "open-b" not in _offered(upstream, -2)
    (found,) = _tool_results(upstream)
    assert "no knowledge base `open-b` is offered" in found


async def test_a_search_fans_out_over_eight_bases_and_names_the_ones_it_left_out(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, reach_person: None
) -> None:
    from tranibor_api.services.conversation_knowledge import MAX_SEARCHED_BASES

    assert MAX_SEARCHED_BASES == 8
    ids = await _reader(client, extra=10)  # 12 readable in all: open-a, open-b, extra-00 ... extra-09
    upstream.model.call("knowledge_search", {"query": "rates note", "top_k": 10}).say("done")
    conversation = await _open("northwind", READER, installation_id=ids["installation"])
    assert (await _say(client, conversation, "Rates?")).status_code == 200
    (found,) = _tool_results(upstream)
    # in slug order the first eight are searched (extra-00 ... extra-07), the last four are named
    assert "Not searched (4 more bases, at most 8 per search): extra-08, extra-09, open-a, open-b" in found
    assert 'base="extra-00"' in found and 'base="open-a"' not in found
    # a base named by the model is searched even when the fan-out left it out
    upstream.model.call("knowledge_search", {"base": "open-a", "query": "rates"}).say("ok")
    assert (await _say(client, conversation, "And open-a?")).status_code == 200
    named = _tool_results(upstream)[-1]
    assert 'base="open-a"' in named and "Not searched" not in named


async def test_reading_a_restricted_passage_marks_the_discussion_and_an_open_one_does_not(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, reach_person: None
) -> None:
    from tranibor_api.db.models import KnowledgeGrant
    from tranibor_api.db.session import session_scope

    ids = await _reader(client)
    async with session_scope(orgs="*") as session:
        session.add(
            KnowledgeGrant(org_id=ids["org"], knowledge_base_id=ids["board-notes"], subject_type="user",
                           subject=ids["reader"], role="viewer")
        )  # fmt: skip
    conversation = await _open("northwind", READER, installation_id=ids["installation"])
    upstream.model.call("knowledge_search", {"base": "open-a", "query": "rates"}).say("flat")
    assert (await _say(client, conversation, "Open one")).status_code == 200
    assert "tainted_restricted" not in ((await _record(conversation)).context or {})
    upstream.model.call("knowledge_search", {"base": "board-notes", "query": "merger"}).say("a merger")
    assert (await _say(client, conversation, "Restricted one")).status_code == 200
    assert (await _record(conversation)).context["tainted_restricted"] is True


async def test_only_an_administrator_hides_a_base_from_ask(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import KnowledgeGrant
    from tranibor_api.db.session import session_scope

    ids = await _reader(client)
    async with session_scope(orgs="*") as session:  # an owner of the base, not an administrator
        session.add(
            KnowledgeGrant(org_id=ids["org"], knowledge_base_id=ids["open-a"], subject_type="user",
                           subject=ids["reader"], role="owner")
        )  # fmt: skip
    # the owner is told so: `can.hide_from_ask` is the administrators' alone, `can.widen` is not
    shown = (await client.get(f"{ORG}/open-a")).json()["can"]
    assert shown["hide_from_ask"] is False
    refused = await client.patch(f"{ORG}/open-a", json={"hidden_from_ask": True})
    assert refused.status_code == 403, refused.text
    await as_user(client, ADMIN)
    done = await client.patch(f"{ORG}/open-a", json={"hidden_from_ask": True})
    assert done.status_code == 200 and done.json()["hidden_from_ask"] is True
    assert done.json()["can"]["hide_from_ask"] is True
    assert (await client.get(f"{ORG}/open-a")).json()["hidden_from_ask"] is True


async def _house_assistant() -> None:
    """The organisation's house assistant (`ask`), whose manifest the `reach_person` fixture declares."""
    from tranibor_api.db.models import AssistantInstallation, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            AssistantInstallation(
                org_id=org.id, slug="ask", plugin="ask", plugin_version="0.3.2", manifest_digest="sha256:0",
                assistant_name="ask", audience_groups=["@members"],
            )
        )  # fmt: skip


async def test_what_ask_can_read_lists_every_base_with_its_audience_to_an_administrator_only(
    client: AsyncClient, admin: str, project: dict[str, Any], reach_person: None
) -> None:
    await _reader(client)
    await _house_assistant()
    refused = await client.get("/api/v1/orgs/northwind/ask/knowledge")
    assert refused.status_code == 403, refused.text
    await as_user(client, ADMIN)
    page = await client.get("/api/v1/orgs/northwind/ask/knowledge")
    assert page.status_code == 200, page.text
    body = page.json()
    by_slug = {base["slug"]: base for base in body["bases"]}
    assert body["max_bases_per_search"] == 8
    assert by_slug["hidden-notes"]["hidden_from_ask"] is True
    assert by_slug["hidden-notes"]["searched_by_ask"] is False
    assert by_slug["open-a"]["searched_by_ask"] is True
    assert not any(slug.startswith("discussion-files-") for slug in by_slug)


async def test_the_project_in_focus_ranks_its_base_ahead_of_org_wide_ones_under_the_cap(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, reach_person: None
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, KnowledgeBase, KnowledgeGrant
    from tranibor_api.db.session import session_scope

    ids = await _reader(client, extra=10)  # open-b sorts last by slug: only the focus can bring it in
    async with session_scope(orgs="*") as session:
        base = await session.get(KnowledgeBase, ids["open-b"])
        assert base is not None
        base.scope, base.projects = "projects", ["alpha"]
        session.add(
            KnowledgeGrant(org_id=ids["org"], knowledge_base_id=base.id, subject_type="user",
                           subject=ids["reader"], role="viewer")
        )  # fmt: skip
    conversation = await _open("northwind", READER, installation_id=ids["installation"])
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.context = {**(record.context or {}), "project": "alpha"}
    upstream.model.call("knowledge_search", {"query": "rates", "top_k": 10}).say("done")
    assert (await _say(client, conversation, "Rates?")).status_code == 200
    (found,) = _tool_results(upstream)
    # the focus base is searched (it is not named as left out); the cut falls on the org-wide bases
    # with the highest slugs
    assert "open-b" not in found.split("Not searched")[1]
    assert "Not searched (4 more bases, at most 8 per search): extra-07, extra-08, extra-09, open-a" in found


async def test_what_ask_can_read_runs_a_constant_number_of_queries(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from sqlalchemy import event
    from tranibor_api.db.session import get_engine

    async def queries(extra: int) -> int:
        await _reader(client, extra=extra)
        await as_user(client, ADMIN)
        seen: list[str] = []

        def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
            seen.append(statement)

        engine = get_engine().sync_engine
        event.listen(engine, "before_cursor_execute", count)
        try:
            assert (await client.get("/api/v1/orgs/northwind/ask/knowledge")).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return len(seen)

    few = await queries(0)
    # `_reader` builds a new world each call: a second one adds bases of a new slug set would clash, so
    # the many-bases case is a fresh listing after adding bases directly
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import Organization

        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        for index in range(6):
            await _base(session, org.id, f"more-{index}", "x")
    seen_many: list[str] = []

    def count_many(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen_many.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count_many)
    try:
        assert (await client.get("/api/v1/orgs/northwind/ask/knowledge")).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", count_many)
    assert len(seen_many) == few, f"{few} queries for 5 bases, {len(seen_many)} for 11: the listing is N+1"


async def test_the_real_manifest_with_reach_person_is_what_the_conversation_reads(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No patch of `assistants.manifest`: the document comes from the core loader, through `plugin_files`."""
    import shutil
    import tempfile
    from pathlib import Path

    import yaml
    from tranibor_api.services import plugin_files
    from tranibor_core.plugins import load_directory

    source = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "investment-assistant"
    root = Path(tempfile.mkdtemp()) / "plugin"
    shutil.copytree(source, root)
    path = root / "assistants" / "investment-assistant.yaml"
    document = yaml.safe_load(path.read_text())
    document["knowledge"].append({"reach": "person"})
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    loaded = load_directory(root).assistants["investment-assistant"]

    async def stored(session: object, org_id: str, plugin: str, name: str) -> tuple[None, dict[str, Any]]:
        return None, loaded

    monkeypatch.setattr(plugin_files, "plugin_assistant", stored)
    ids = await _reader(client)
    upstream.model.call("knowledge_search", {"base": "open-a", "query": "rates"}).say("flat")
    conversation = await _open("northwind", READER, installation_id=ids["installation"])
    assert (await _say(client, conversation, "Rates?")).status_code == 200
    (found,) = _tool_results(upstream)
    assert 'base="open-a"' in found


async def test_the_cap_never_drops_this_discussion_s_own_files(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """S63-69 appends the discussion's file base LAST. Its kind is not the point here (a `personal` base is
    hidden from the test's platform scope on PostgreSQL), only its place in the list and `restrict`."""
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_knowledge import MAX_SEARCHED_BASES, SEARCH_TOOL, serve

    ids = await _reader(client, extra=10)
    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(KnowledgeBase).where(KnowledgeBase.id.in_([ids[f"extra-{i:02d}"] for i in range(10)]))
        )
        bases = sorted(found.scalars(), key=lambda b: b.slug)
        files = bases[-1]  # extra-09, offered last: the position S63-69 gives the file base
        restrict = {files.id: {ids["documents"][files.slug]}}
        text = await serve(
            session, bases, SEARCH_TOOL, {"query": "Rates note number 9", "top_k": 10}, None, restrict
        )
    # A file of the discussion is placed as attached to it, never by its base (whose slug is internal).
    assert 'source="a file attached to this discussion"' in text and f'base="{files.slug}"' not in text
    assert f"at most {MAX_SEARCHED_BASES} per search" in text
    assert "Not searched (2 more bases" in text
