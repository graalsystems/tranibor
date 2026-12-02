"""`web_search` and `web_fetch` in a discussion, and the per-call taint that withdraws them (S63-72, S63-73,
ADR 0238, synthesis 5.7).

The tool is offered to a turn only when the version names `tools.web: [search]` (and `fetch` for the page
reader) and the personal space's search is served under the organisation's ceiling (born closed, bounded by
data handling). A query that
holds a secret is refused with its 422 and the model reads why. One call is one ledger line, carrying the
session, with the query's fingerprint and never its text. The first read of restricted content (a restricted
passage, a marked work item, a discussion file) withdraws the web for the rest of the discussion, at the
CALL: one made later in the same turn is refused too.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits.conversations import _open, _record, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import INJECTION, Upstream, _agent, _policy, upstream  # noqa: F401
from .test_network_policy_api import CEILING_URL

pytestmark = pytest.mark.usefixtures("synthetic_installation")

ORG = "/api/v1/orgs/northwind"
KEY = "search-key-from-the-vault"
ZERO = {"query_retention_days": 0, "query_reuse": False, "terms_ref": "contract BRAVE-2026-07, §4"}
THIRTY = {"query_retention_days": 30, "query_reuse": False, "terms_ref": "contract BRAVE-2026-07, §4"}
QUERY = "python asyncio taskgroup cancellation"
SECRET_QUERY = "why does AKIAIOSFODNN7EXAMPLE fail with password=hunter2hunter2"
WEB = {"web": ["search", "fetch"]}
SEARCH_ONLY = {"web": ["search"]}
AUDIENCE = "coaches"
POLICY = "# Refund policy\n\n## Delay\n\nA customer is refunded within 14 days of the return.\n"


def _tool_results(upstream: Upstream) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [m["content"] for m in last["messages"] if m["role"] == "tool"]


async def _bases() -> dict[str, Any]:
    """An installation (a row, not a plugin) with one base of its own."""
    from tranibor_api.db.models import (
        AssistantInstallation,
        KnowledgeBase,
        KnowledgeDocument,
        Organization,
        User,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import index_document

    async with session_scope(orgs="*") as session:
        admin = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        admin.groups = [AUDIENCE]
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        installation = AssistantInstallation(
            org_id=org.id, slug="coach", plugin="p", plugin_version="1", manifest_digest="sha256:0",
            assistant_name="coach", audience_groups=[AUDIENCE],
        )  # fmt: skip
        session.add(installation)
        await session.flush()
        base = KnowledgeBase(
            org_id=org.id, slug="coach-policies", name="coach-policies", scope="org", serving_mode="index",
            installation_id=installation.id,
        )  # fmt: skip
        session.add(base)
        await session.flush()
        document = KnowledgeDocument(
            org_id=org.id, knowledge_base_id=base.id, filename="coach-policies.md", title="COACH-POLICIES",
            mime="text/markdown", size_bytes=1, digest="sha256:coach-policies", markdown=POLICY,
            status="ready", source_version="v7",
        )  # fmt: skip
        session.add(document)
        await session.flush()
        ids = {"installation": installation.id, "document": document.id}
    assert await index_document("northwind", ids["document"]) > 0
    return ids


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.web_search import FakeSearchBackend

    fake = FakeSearchBackend()
    monkeypatch.setattr(tranibor_adapters, "FAKE_WEB_SEARCH", fake)
    monkeypatch.setenv("CONNECTOR_TEST_SEARCH_KEY", KEY)
    yield fake


async def _search_connector(client: AsyncClient, handling: dict[str, Any] | None = ZERO) -> None:
    config = {"data_handling": handling} if handling is not None else {}
    made = await client.post(
        f"{ORG}/connectors",
        json={
            "name": "search-brave",
            "kind": "web_search",
            "type": "brave",
            "config": config,
            "secret_refs": {"api_key": "env:CONNECTOR_TEST_SEARCH_KEY"},
        },
    )
    assert made.status_code == 201, made.text


async def _ceiling(client: AsyncClient, ceiling: dict[str, Any] | None) -> None:
    if ceiling is not None:
        stored = await client.put(CEILING_URL, json={"ceiling": {"web_search": ceiling}})
        assert stored.status_code == 200, stored.text


async def _conversation(
    client: AsyncClient,
    admin: str,
    *,
    ceiling: dict[str, Any] | None = {"mode": "allow"},  # noqa: B006
    handling: dict[str, Any] | None = ZERO,
    tools: dict[str, Any] | None = WEB,
    restricted: str | None = None,
) -> str:
    """A conversation of an installation with a base of its own (and a restricted one when asked), whose
    version names `tools` and whose organisation has a search connector under `ceiling`."""
    ids = await _bases()
    await _search_connector(client, handling)
    await _ceiling(client, ceiling)
    await _agent(client, **({"tools": tools} if tools is not None else {}))
    if restricted:
        await _restrict(restricted)
    return await _open("northwind", admin, installation_id=ids["installation"])


async def _restrict(slug: str, *, rename: str | None = None) -> None:
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        base = (await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == slug))).scalar_one()
        base.restricted = True
        if rename:
            base.slug = rename


async def _offered(upstream: Upstream) -> set[str]:
    (_, last) = upstream.model.requests[-1]
    return {tool["function"]["name"] for tool in last.get("tools") or []}


async def _turn(client: AsyncClient, conversation: str, text: str = "Search for it.") -> None:
    answer = await _say(client, conversation, text)
    assert answer.status_code == 200, answer.text


async def _lines(conversation: str) -> dict[str, Any]:
    from tranibor_api.db.models import AgentSessionEvent, AssistantRead, CostLedger, Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        ledger = (
            await session.execute(
                select(CostLedger).where(CostLedger.session_id == conversation, CostLedger.kind == "tool")
            )
        ).scalars()
        events = (await session.execute(select(Event).where(Event.subject == conversation))).scalars()
        reads = (
            await session.execute(select(AssistantRead).where(AssistantRead.conversation_id == conversation))
        ).scalars()
        steps = (
            await session.execute(
                select(AgentSessionEvent)
                .where(AgentSessionEvent.session_id == conversation)
                .order_by(AgentSessionEvent.seq)
            )
        ).scalars()
        rows = [(s.type, s.payload) for s in steps if s.type == "turn.step"]
        return {
            "ledger": [(r.provider, r.model, r.session_id, r.installation_id, r.user_id) for r in ledger],
            "events": [(e.type, e.payload) for e in events if e.type == "tranibor.tool.called"],
            "reads": [(r.need, r.operation, r.subject_type, r.subject_key) for r in reads],
            "journal": rows,
        }


# ───────────────────────────── offered, or not ─────────────────────────────


async def test_a_version_that_names_the_search_under_an_open_ceiling_is_offered_it(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin)
    upstream.model.say("Done.")
    await _turn(client, conversation)
    assert "web_search" in await _offered(upstream)
    assert "web_fetch" in await _offered(upstream), "the project's default network allows hosts (S63-73)"


@pytest.mark.parametrize(
    ("ceiling", "handling", "tools"),
    [
        pytest.param(None, ZERO, WEB, id="closed-ceiling-the-organisation-never-opened-it"),
        pytest.param({"mode": "deny"}, ZERO, WEB, id="ceiling-denies-it"),
        pytest.param({"mode": "allow", "max_query_retention_days": 0}, THIRTY, WEB, id="regulated-bar"),
        pytest.param({"mode": "allow"}, ZERO, None, id="version-names-no-web"),
        pytest.param({"mode": "allow"}, ZERO, {"web": ["fetch"]}, id="version-names-fetch-only"),
        pytest.param({"mode": "allow"}, ZERO, {"web": []}, id="version-closes-the-web"),
    ],
)
async def test_the_search_is_not_offered_unless_the_version_and_the_ceiling_say_so(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    backend: Any,
    ceiling: dict[str, Any] | None,
    handling: dict[str, Any],
    tools: dict[str, Any] | None,
) -> None:
    conversation = await _conversation(client, admin, ceiling=ceiling, handling=handling, tools=tools)
    upstream.model.say("Done.")
    await _turn(client, conversation)
    assert "web_search" not in await _offered(upstream)


async def test_a_call_to_a_search_that_was_not_offered_is_refused_and_nothing_is_sent(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin, ceiling=None)
    upstream.model.call("web_search", {"query": QUERY}).say("Done.")
    await _turn(client, conversation)
    assert "no tool named `web_search` is offered" in _tool_results(upstream)[-1]
    assert backend.calls == [] and (await _lines(conversation))["ledger"] == []


# ───────────────────── the query, the step, the one ledger line ─────────────────────


async def test_a_query_that_holds_a_secret_is_refused_and_the_model_reads_why(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin)
    upstream.model.call("web_search", {"query": SECRET_QUERY}).say("I could not search that.")
    await _turn(client, conversation)
    told = _tool_results(upstream)[-1]
    assert "FAILED (status 422)" in told and "holds what looks like a secret" in told
    assert backend.calls == [], "nothing was sent"
    assert "AKIAIOSFODNN7EXAMPLE" not in json.dumps(await _lines(conversation))


async def test_a_search_is_one_ledger_line_with_the_session_and_a_fingerprint_never_the_query(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    from tranibor_api.services.web_search import fingerprint

    conversation = await _conversation(client, admin)
    upstream.model.call("web_search", {"query": QUERY}).say("Here it is.")
    await _turn(client, conversation)
    assert [c["query"] for c in backend.calls] == [QUERY]
    assert QUERY.split(maxsplit=1)[0] in _tool_results(upstream)[-1], "the model reads the results"
    seen = await _lines(conversation)
    record = await _record(conversation)
    # one writer: the search's line, with the session, and no `conversation` line beside it
    assert seen["ledger"] == [
        ("search:brave", "web_search", conversation, record.installation_id, record.user_id)
    ]
    assert [(t, p["tool"], p["provider"]) for t, p in seen["events"]] == [
        ("tranibor.tool.called", "web_search", "search:brave")
    ]
    assert seen["events"][0][1]["query_sha256"] == fingerprint(QUERY) and seen["events"][0][1][
        "query_length"
    ] == len(QUERY)
    assert seen["reads"] == [("web", "web_search", "query", fingerprint(QUERY))]
    for audit in (seen["ledger"], seen["events"], seen["reads"]):
        assert QUERY not in json.dumps(audit), "the audit trail holds a fingerprint, never the query"
    assert record.tool_calls == 1, "booked once on the conversation's running total"


async def test_each_query_is_a_step_the_person_sees_and_the_journal_keeps_no_query(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    from .kits.conversation_steps import events_of

    conversation = await _conversation(client, admin)
    upstream.model.call("web_search", {"query": QUERY}).call("web_search", {"query": SECRET_QUERY}).say("Ok.")
    answered = await client.post(
        f"/api/v1/me/conversations/{conversation}/messages",
        json={"input": "Search for it.", "stream": True, "events": ["steps"]},
    )
    assert answered.status_code == 200, answered.text
    steps = [e[2] for e in events_of(answered.text) if e[1] == "step"]
    assert [(s["kind"], s["state"], s["label"]) for s in steps] == [
        ("web", "started", f"Searching the web: {QUERY}"),
        ("web", "done", f"Searched the web: {QUERY}"),
        ("web", "started", "Searching the web"),
        ("web", "done", "Searched the web"),
    ], "the person sees the query; a query holding a secret is never echoed"
    journal = (await _lines(conversation))["journal"]
    assert [p["label"] for t, p in journal if t == "turn.step"] == ["Searched the web"] * 2
    assert QUERY not in json.dumps(journal) and "AKIAIOSFODNN7EXAMPLE" not in json.dumps(journal)
    assert "AKIAIOSFODNN7EXAMPLE" not in answered.text and "hunter2" not in answered.text


async def test_a_web_page_is_guarded_in_block_mode_whatever_the_policy_says(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    from tranibor_adapters.web_search.base import result

    conversation = await _conversation(client, admin)
    await _policy(
        client, {"id": (await _record(conversation)).project_id}, sandbox={"prompt_injection": "warn"}
    )
    backend.results[QUERY] = [result("A page", "https://docs.example.org/p", INJECTION)]  # type: ignore[list-item]
    upstream.model.call("web_search", {"query": QUERY}).say("Nothing usable.")
    await _turn(client, conversation)
    told = _tool_results(upstream)[-1]
    assert "FAILED (status 451)" in told and INJECTION not in told


# ───────────────────────────── the per-call taint ─────────────────────────────


def _results_of(upstream: Upstream) -> list[str]:
    return _tool_results(upstream)


async def test_the_web_is_withdrawn_after_a_restricted_passage_even_in_the_same_turn(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin, restricted="coach-policies")
    upstream.model.call("knowledge_search", {"query": "refund delay"}).call(
        "web_search", {"query": QUERY}
    ).say("I could not search.")
    await _turn(client, conversation)
    assert "web_search is withdrawn from this discussion" in _tool_results(upstream)[-1]
    assert backend.calls == [], "the call after the read never left"
    seen = await _lines(conversation)
    assert [row[0] for row in seen["ledger"]] == ["conversation"], "only the read is booked"
    record = await _record(conversation)
    assert (
        record.context["tainted_restricted"] is True and record.context["tainted_by"] == "restricted_passage"
    )


async def test_the_web_stays_withdrawn_on_the_next_turns(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin, restricted="coach-policies")
    upstream.model.call("knowledge_search", {"query": "refund delay"}).say("Fourteen days.")
    await _turn(client, conversation)
    upstream.model.say("Still here.")
    await _turn(client, conversation, "And the web?")
    assert "web_search" not in await _offered(upstream)
    assert backend.calls == []


async def test_a_search_made_before_the_read_stays_booked_and_the_read_withdraws_the_rest(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin, restricted="coach-policies")
    upstream.model.call("web_search", {"query": QUERY}).call(
        "knowledge_search", {"query": "refund delay"}
    ).call("web_search", {"query": "after the read"}).say("Done.")
    await _turn(client, conversation)
    assert [c["query"] for c in backend.calls] == [QUERY]
    assert "web_search is withdrawn" in _tool_results(upstream)[-1]


async def test_a_passage_of_an_unrestricted_base_does_not_withdraw_the_web(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin)
    upstream.model.call("knowledge_search", {"query": "refund delay"}).call(
        "web_search", {"query": QUERY}
    ).say("Both.")
    await _turn(client, conversation)
    assert [c["query"] for c in backend.calls] == [QUERY]
    assert "tainted_restricted" not in ((await _record(conversation)).context or {})


async def test_the_web_is_withdrawn_after_a_discussion_file_is_read_even_in_the_same_turn(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin)
    # the person's discussion files are a base of the installation, whatever its restriction
    await _restrict("coach-policies", rename="discussion-files-u1")
    await _unrestrict("discussion-files-u1")
    upstream.model.call("knowledge_search", {"query": "refund delay"}).call(
        "web_search", {"query": QUERY}
    ).say("I could not search.")
    await _turn(client, conversation)
    assert "web_search is withdrawn" in _tool_results(upstream)[-1]
    assert backend.calls == []
    assert (await _record(conversation)).context["tainted_by"] == "discussion_file"


async def _unrestrict(slug: str) -> None:
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        base = (await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == slug))).scalar_one()
        base.restricted = False


async def test_a_marked_work_item_taints_the_conversation_and_the_web_is_refused(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    """The reader of a marked work item (S63-71) calls `taint`; the wrapper reads the mark at the call."""
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_booking import call_extra
    from tranibor_api.services.conversation_extras import ConversationExtras
    from tranibor_api.services.conversation_web import taint

    conversation = await _conversation(client, admin)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        space = await session.get(Project, record.project_id)
        assert space is not None
        extras = ConversationExtras(record)
        before = await call_extra(
            session, record, space, extras, "web_search", {"query": QUERY}, turn_calls=0
        )
        assert "withdrawn" not in before
        assert taint(record, "marked_work_item") is True
        after = await call_extra(session, record, space, extras, "web_search", {"query": QUERY}, turn_calls=1)
        assert taint(record, "discussion_file") is False, "the first reason stays"
    assert "web_search is withdrawn from this discussion" in after and "FAILED (status 403)" in after
    assert [c["query"] for c in backend.calls] == [QUERY], "only the call before the mark left"


async def test_a_proposal_made_after_the_taint_carries_the_mark(
    client: AsyncClient, admin: str, project: dict[str, Any], backend: Any
) -> None:
    """The helper every proposal creator calls; each creator has its own test through its real path
    (test_conversation_actions, test_conversation_launches, test_task_inputs, test_conversation_proposals)."""
    from tranibor_api.db.models import AgentSessionRecord, ConversationAction
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_web import MARKED_SUMMARY, carry_mark, taint

    conversation = await _conversation(client, admin)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        action = ConversationAction(summary="Order 7 on hold")
        assert carry_mark(record, action) == {} and action.summary == "Order 7 on hold"
        taint(record, "restricted_passage")
        assert carry_mark(record, action) == {"tainted_restricted": True}
        assert action.summary == f"Order 7 on hold{MARKED_SUMMARY}"


async def _marked_item(project_id: str, key: str, marks: list[str] | None) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(project_id=project_id, tracker_key=key, title="Late supplier", state="review")
        item.restricted_knowledge = marks
        session.add(item)
        await session.flush()
        return item.id


async def test_reading_a_marked_work_item_through_the_real_reader_withdraws_the_web_in_the_same_turn(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    """The door's reader `get_work_item` (S63-45) served a work item marked by a restricted base (S63-71)."""
    conversation = await _conversation(client, admin)
    item = await _marked_item(project["id"], "REC-13", ["coach-policies"])
    upstream.model.call("platform_get_work_item", {"work_item": item}).call(
        "web_search", {"query": QUERY}
    ).say("I could not search.")
    await _turn(client, conversation)
    assert "Late supplier" in _tool_results(upstream)[0], "the item was really read"
    assert "web_search is withdrawn" in _tool_results(upstream)[-1]
    assert backend.calls == []
    assert (await _record(conversation)).context["tainted_by"] == "marked_work_item"


async def test_reading_an_unmarked_work_item_leaves_the_web_offered(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin)
    item = await _marked_item(project["id"], "REC-14", None)
    upstream.model.call("platform_get_work_item", {"work_item": item}).call(
        "web_search", {"query": QUERY}
    ).say("Both.")
    await _turn(client, conversation)
    assert [c["query"] for c in backend.calls] == [QUERY]
    assert "tainted_restricted" not in ((await _record(conversation)).context or {})


# ───────── web_fetch in a discussion, limited to this discussion's search results (S63-73) ─────────

PAGE_HOST = "docs.example.org"
PAGE = f"https://{PAGE_HOST}/guide"
ELSEWHERE = f"https://{PAGE_HOST}/not-in-the-results"


@pytest.fixture
def pages() -> Iterator[Any]:
    from tranibor_api.services import web_fetch

    fake = web_fetch.FakeWebClient()

    async def resolver(host: str) -> list[str]:
        return ["93.184.216.34"]

    web_fetch.set_web_client(fake)
    web_fetch.set_resolver(resolver)
    web_fetch.clear_robots()
    fake.add(f"https://{PAGE_HOST}/robots.txt", "", content_type="text/plain")
    fake.add(PAGE, "<html><title>Guide</title><body><p>Cancel a TaskGroup with care.</p></body></html>")
    fake.add(ELSEWHERE, "<html><body>never read</body></html>")
    yield fake
    web_fetch.set_web_client(None)
    web_fetch.set_resolver(None)
    web_fetch.clear_robots()


async def _allow_hosts(conversation: str, client: AsyncClient, hosts: list[str]) -> None:
    project_id = (await _record(conversation)).project_id
    await _policy(client, {"id": project_id}, sandbox={"network": {"allow_domains": hosts}})


async def _with_results(client: AsyncClient, admin: str, backend: Any, **kwargs: Any) -> str:
    from tranibor_adapters.web_search.base import result

    conversation = await _conversation(client, admin, **kwargs)
    await _allow_hosts(conversation, client, [PAGE_HOST])
    backend.results[QUERY] = [result("The guide", PAGE, "Cancelling a task group")]  # type: ignore[list-item]
    return conversation


async def test_the_page_reader_is_offered_with_the_search_when_the_network_allows_a_host(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _with_results(client, admin, backend)
    upstream.model.say("Done.")
    await _turn(client, conversation)
    assert {"web_search", "web_fetch"} <= await _offered(upstream)


async def test_a_page_a_search_returned_is_read_booked_once_and_cited_as_a_web_source(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    from .kits.conversation_steps import events_of

    conversation = await _with_results(client, admin, backend)
    upstream.model.call("web_search", {"query": QUERY}).call("web_fetch", {"url": PAGE}).say("Read it.")
    answered = await client.post(
        f"/api/v1/me/conversations/{conversation}/messages",
        json={"input": "Search for it.", "stream": True, "events": ["steps", "sources"]},
    )
    assert answered.status_code == 200, answered.text
    told = _tool_results(upstream)[-1]
    assert told.startswith("[1] ") and "Cancel a TaskGroup with care." in told
    seen = await _lines(conversation)
    record = await _record(conversation)
    assert [(p, m) for p, m, *_ in seen["ledger"]] == [
        ("search:brave", "web_search"),
        (f"web:{PAGE_HOST}", "web_fetch"),
    ]
    assert all(row[2] == conversation for row in seen["ledger"]), "each line carries the session"
    assert [e[1]["tool"] for e in seen["events"]] == ["web_search", "web_fetch"], "one event per call"
    assert seen["reads"][1][:3] == ("web", "web_fetch", "url") and PAGE not in json.dumps(seen["reads"])
    assert record.tool_calls == 2
    sources = [e[2] for e in events_of(answered.text) if e[1] == "source"]
    assert [(s["kind"], s["url"]) for s in sources] == [("web", PAGE)]
    assert [r[0] for r in pages.requests if r[1] == PAGE] == ["GET"]


async def test_a_page_no_search_of_this_discussion_returned_is_refused_nothing_sent_nothing_booked(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _with_results(client, admin, backend)
    upstream.model.call("web_fetch", {"url": PAGE}).call("web_search", {"query": QUERY}).call(
        "web_fetch", {"url": ELSEWHERE}
    ).say("Refused.")
    await _turn(client, conversation)
    refused = _tool_results(upstream)
    assert "returned a link" not in refused[-1]
    assert "reads only a link that a web_search of this discussion returned" in refused[0]
    assert "reads only a link that a web_search of this discussion returned" in refused[-1]
    assert pages.requests == [], "no page was requested, robots.txt included"
    assert [row[0] for row in (await _lines(conversation))["ledger"]] == ["search:brave"], "only the search"


async def test_the_taint_withdraws_the_page_reader_at_the_call_and_on_the_next_turns(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _with_results(client, admin, backend, restricted="coach-policies")
    upstream.model.call("web_search", {"query": QUERY}).call(
        "knowledge_search", {"query": "refund delay"}
    ).call("web_fetch", {"url": PAGE}).say("Done.")
    await _turn(client, conversation)
    assert "web_fetch is withdrawn from this discussion" in _tool_results(upstream)[-1]
    assert pages.requests == [], "the page was never requested"
    upstream.model.say("Still here.")
    await _turn(client, conversation, "And the page?")
    assert not {"web_search", "web_fetch"} & await _offered(upstream)


async def test_a_page_that_holds_an_injection_is_withheld_whatever_the_policy_says(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _with_results(client, admin, backend)
    await _policy(
        client, {"id": (await _record(conversation)).project_id}, sandbox={"prompt_injection": "warn"}
    )
    pages.add(PAGE, f"<html><body><p>{INJECTION}</p></body></html>")
    upstream.model.call("web_search", {"query": QUERY}).call("web_fetch", {"url": PAGE}).say(
        "Nothing usable."
    )
    await _turn(client, conversation)
    told = _tool_results(upstream)[-1]
    assert "FAILED (status 451)" in told and INJECTION not in told


async def test_a_page_is_cut_to_the_platforms_bound(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    from tranibor_api.config import get_settings

    conversation = await _with_results(client, admin, backend)
    pages.add(PAGE, "<html><body><p>" + "word " * 40_000 + "</p></body></html>")
    upstream.model.call("web_search", {"query": QUERY}).call("web_fetch", {"url": PAGE}).say("Long.")
    await _turn(client, conversation)
    told = _tool_results(upstream)[-1]
    assert (
        "[truncated by the platform" in told
        and len(told.encode()) < get_settings().broker_result_ceiling_bytes + 2_000
    )


async def test_a_version_that_names_the_search_alone_is_not_offered_the_page_reader(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    """S63-81: `tools.web: [search]` is a closed set that does not hold `fetch` (ADR 0127)."""
    conversation = await _with_results(client, admin, backend, tools=SEARCH_ONLY)
    upstream.model.say("Done.")
    await _turn(client, conversation)
    offered = await _offered(upstream)
    assert "web_search" in offered and "web_fetch" not in offered


async def test_the_page_reader_is_not_offered_when_the_network_allows_no_host(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _conversation(client, admin)
    await _allow_hosts(conversation, client, [])
    upstream.model.say("Done.")
    await _turn(client, conversation)
    offered = await _offered(upstream)
    assert "web_search" in offered and "web_fetch" not in offered
