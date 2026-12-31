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
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore

from .kits.artifact_pages import a_runs_output, page_store  # noqa: F401
from .kits.conversations import _open, _record
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .kits.web_in_conversation import (  # noqa: F401
    ELSEWHERE,
    KEY,
    ORG,
    PAGE,
    PAGE_HOST,
    THIRTY,
    ZERO,
    _allow_hosts,
    _ceiling,
    _offered,
    _search_connector,
    _turn,
    backend,
    pages,
)
from .test_agent_sessions import INJECTION, Upstream, _agent, _policy, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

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


async def test_a_discussion_s_query_that_holds_a_secret_is_not_booked(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    """Finding #4020 (ADR 0386 §5): the question left for no engine, so no engine has a line for it, in a
    discussion as in a run. The engine's `requests_per_minute` is counted on those lines."""
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    conversation = await _conversation(client, admin)
    upstream.model.call("web_search", {"query": SECRET_QUERY}).say("I could not search that.")
    await _turn(client, conversation)
    assert "FAILED (status 422)" in _tool_results(upstream)[-1] and backend.calls == [], "nothing was sent"
    record = await _record(conversation)
    async with session_scope(orgs="*") as session:
        searches = (
            await session.execute(select(CostLedger.provider).where(CostLedger.model == "web_search"))
        ).scalars()
        assert list(searches) == [], "no engine was asked: no line, in any project"
    assert record.tool_calls == 0, "not a call on the conversation's running total"
    seen = await _lines(conversation)
    assert seen["reads"] == [], "nothing was read: no line in the reads journal"
    (event,) = [p for _, p in seen["events"]]
    assert (event["tool"], event["provider"], event["status_code"]) == ("web_search", "search:brave", 422), (
        "the refusal is still in the events"
    )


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


async def test_an_engine_that_failed_a_discussion_s_question_has_its_line_and_the_turn_made_one_call(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding #3952 (ADR 0386 §4, amended): the engine asked first fails, the next one answers."""
    import tranibor_adapters
    from tranibor_adapters.fakes.web_search import FakeSearchBackend
    from tranibor_adapters.web_search import SearchError
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_search

    fakes = {"brave": FakeSearchBackend(), "staan": FakeSearchBackend()}
    fakes["staan"].errors[QUERY] = SearchError("staan: HTTP 503")
    real = tranibor_adapters.build

    def build(kind: str, type_name: str, config: dict[str, Any]) -> Any:
        return fakes[type_name] if kind == "web_search" else real(kind, type_name, config)

    monkeypatch.setattr(tranibor_adapters, "build", build)
    monkeypatch.setenv("CONNECTOR_TEST_SEARCH_KEY", KEY)
    web_search.forget_failures()
    first = {
        "name": "search-staan",
        "kind": "web_search",
        "type": "staan",
        "config": {"data_handling": ZERO, "market": "en-us", "priority": 1, "price_usd_per_query": 0.002},
        "secret_refs": {"api_key": "env:CONNECTOR_TEST_SEARCH_KEY"},
    }
    assert (await client.post(f"{ORG}/connectors", json=first)).status_code == 201
    conversation = await _conversation(client, admin)
    upstream.model.call("web_search", {"query": QUERY}).say("Here it is.")
    try:
        await _turn(client, conversation)
    finally:
        web_search.forget_failures()
    assert [len(fake.calls) for fake in (fakes["staan"], fakes["brave"])] == [1, 1]
    seen = await _lines(conversation)
    record = await _record(conversation)
    assert seen["ledger"] == [
        ("search:brave", "web_search", conversation, record.installation_id, record.user_id)
    ], "the discussion made one call: one line names it"
    assert record.tool_calls == 1
    async with session_scope(orgs="*") as session:
        failed = (
            await session.execute(select(CostLedger).where(CostLedger.provider == "search:staan"))
        ).scalars()
        kept = [(r.project_id, r.session_id, r.installation_id, r.user_id, r.cost_usd) for r in failed]
    assert kept == [(record.project_id, None, record.installation_id, None, 0.0)], (
        "the question was sent to staan: its line is the space's and the assistant's, at zero, and is "
        "neither a turn nor a call of the person"
    )
    (event,) = [p for _, p in seen["events"]]
    assert event["search_tried"] == [{"provider": "search:staan", "refusal": "upstream", "asked": True}]


async def test_a_discussion_s_question_that_left_for_no_engine_is_not_booked(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    backend: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Neither engine's key can be read (ADR 0386 §4, amended): the refusal reads `upstream`, as an engine's
    failure does, and nothing was sent."""
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_search

    first = {
        "name": "search-staan",
        "kind": "web_search",
        "type": "staan",
        "config": {"data_handling": ZERO, "market": "en-us", "priority": 1},
        "secret_refs": {"api_key": "env:CONNECTOR_TEST_SEARCH_KEY"},
    }
    assert (await client.post(f"{ORG}/connectors", json=first)).status_code == 201
    conversation = await _conversation(client, admin)
    monkeypatch.delenv("CONNECTOR_TEST_SEARCH_KEY")
    web_search.forget_failures()
    upstream.model.call("web_search", {"query": QUERY}).say("I could not search.")
    try:
        await _turn(client, conversation)
    finally:
        web_search.forget_failures()
    assert "FAILED (status 502)" in _tool_results(upstream)[-1] and backend.calls == []
    async with session_scope(orgs="*") as session:
        searches = (
            await session.execute(select(CostLedger.provider).where(CostLedger.model == "web_search"))
        ).scalars()
        assert list(searches) == [], "no engine was asked: no line, for the one told nor for the other"
    assert (await _record(conversation)).tool_calls == 0
    (event,) = [p for _, p in (await _lines(conversation))["events"]]
    assert event["provider"] == "search:staan"
    assert event["search_tried"] == [{"provider": "search:brave", "refusal": "upstream", "asked": False}]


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
        ("web", "done", f"Searched the web with Brave: {QUERY}"),
        ("web", "started", "Searching the web"),
        ("web", "done", "Searched the web"),
    ], "the person sees the query and who read it; a query holding a secret is never echoed, nor sent"
    assert steps[1]["params"] == {"engine": "Brave", "query": QUERY}
    journal = (await _lines(conversation))["journal"]
    assert [p["label"] for t, p in journal if t == "turn.step"] == [
        "Searched the web with Brave",
        "Searched the web",
    ]
    assert {p["label_key"] for t, p in journal if t == "turn.step"} == {"ask.step.web_search.done"}, (
        "one key for every search: what reads the journal looks for it"
    )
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


async def test_the_web_stays_offered_and_is_refused_at_the_call_on_the_next_turns(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any
) -> None:
    conversation = await _conversation(client, admin, restricted="coach-policies")
    upstream.model.call("knowledge_search", {"query": "refund delay"}).say("Fourteen days.")
    await _turn(client, conversation)
    upstream.model.say("Still here.")
    await _turn(client, conversation, "And the web?")
    assert "web_search" in await _offered(upstream), "the list never changes with the taint (ADR 0283)"
    upstream.model.call("web_search", {"query": QUERY}).say("I could not search.")
    await _turn(client, conversation, "Search anyway")
    assert "web_search is withdrawn from this discussion" in _tool_results(upstream)[-1]
    assert backend.calls == [], "refused at the call, nothing sent"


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


@pytest.mark.parametrize("sent_by", ["person:u1", "a2a:t1", None])
async def test_a_file_handed_to_a_work_item_withdraws_the_web_as_one_dropped_in_the_discussion_does(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    backend: Any,
    page_store: FakeObjectStore,
    sent_by: str | None,
) -> None:
    """`read_artifact` serves it like any artifact of the work item; a step's own output leaves the web."""
    from sqlalchemy import update
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    conversation = await _conversation(client, admin)
    item = await _marked_item(project["id"], "REC-14", None)
    await a_runs_output(page_store, project, {"id": item}, name="brief", type_="markdown", data=b"# Brief")
    if sent_by is not None:
        async with session_scope(orgs="*") as session:
            await session.execute(update(ArtifactRecord).values(run_id=sent_by))
    upstream.model.call("platform_read_artifact", {"work_item": item, "name": "brief"}).call(
        "web_search", {"query": QUERY}
    ).say("Done.")
    await _turn(client, conversation)
    assert "# Brief" in _tool_results(upstream)[0], "the file was really read"
    withdrawn = "web_search is withdrawn" in _tool_results(upstream)[-1]
    assert withdrawn is (sent_by is not None) and len(backend.calls) == (0 if withdrawn else 1)
    tainted_by = (await _record(conversation)).context.get("tainted_by")
    assert tainted_by == ("discussion_file" if withdrawn else None)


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


async def test_the_taint_refuses_the_page_reader_at_the_call_and_on_the_next_turns(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _with_results(client, admin, backend, restricted="coach-policies")
    upstream.model.call("web_search", {"query": QUERY}).call(
        "knowledge_search", {"query": "refund delay"}
    ).call("web_fetch", {"url": PAGE}).say("Done.")
    await _turn(client, conversation)
    assert "web_fetch is withdrawn from this discussion" in _tool_results(upstream)[-1]
    assert pages.requests == [], "the page was never requested"
    upstream.model.call("web_fetch", {"url": PAGE}).say("Still here.")
    await _turn(client, conversation, "And the page?")
    assert {"web_search", "web_fetch"} <= await _offered(upstream), (
        "offered: the list never changes (ADR 0283)"
    )
    assert "web_fetch is withdrawn from this discussion" in _tool_results(upstream)[-1]
    assert pages.requests == []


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


# ───────────── what a discussion cites from a search, and what it may not read ─────────────

NEWS = "https://www.postgresql.org/about/news/postgresql-181-released/"
NEWS_TITLE = "PostgreSQL 18.1 Released!"


async def _two_results(client: AsyncClient, admin: str, backend: Any) -> str:
    """A search that returns a page the discussion may read ([1]) and one on a host it may not ([2])."""
    from tranibor_adapters.web_search.base import result

    conversation = await _with_results(client, admin, backend)
    backend.results[QUERY] = [
        result("The guide", PAGE, "Cancelling a task group"),
        result(NEWS_TITLE, NEWS, "PostgreSQL 18.1 is the latest release"),
    ]
    return conversation


def _found(told: str) -> dict[str, Any]:
    return dict(json.loads(told))


async def test_each_search_result_carries_the_number_the_answer_cites_it_by(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _two_results(client, admin, backend)
    upstream.model.call("web_search", {"query": QUERY}).say("Done.")
    await _turn(client, conversation)
    found = _found(_tool_results(upstream)[-1])
    assert [(r["n"], r["url"]) for r in found["results"]] == [(1, PAGE), (2, NEWS)]


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param("The latest release is PostgreSQL 18.1 [2].", id="cited-by-its-number"),
        pytest.param(f"The latest release is PostgreSQL 18.1 ({NEWS}).", id="cited-by-its-link"),
    ],
)
async def test_a_search_result_the_answer_cites_is_a_web_source_with_its_title_and_counted(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    backend: Any,
    pages: Any,
    answer: str,
) -> None:
    """Live on dev (0.31.3): an answer drawn from the search's snippets cited a postgresql.org link, and
    the turn came back with `sources: []` and `reach.web_pages: 0`."""
    from .kits.conversation_steps import events_of

    conversation = await _two_results(client, admin, backend)
    upstream.model.call("web_search", {"query": QUERY}).say(answer)
    answered = await client.post(
        f"/api/v1/me/conversations/{conversation}/messages",
        json={"input": "Search for it.", "stream": True, "events": ["steps", "sources"]},
    )
    assert answered.status_code == 200, answered.text
    seen = events_of(answered.text)
    streamed = [e[2] for e in seen if e[1] == "source"]
    assert [(s["n"], s["kind"], s["title"], s["url"]) for s in streamed] == [(2, "web", NEWS_TITLE, NEWS)]
    final = seen[-1][2]
    assert [(s["n"], s["kind"], s["title"], s["url"]) for s in final["sources"]] == [
        (2, "web", NEWS_TITLE, NEWS)
    ], "the result it cites, not the one it left aside"
    assert final["reach"]["web_pages"] == 1
    read = (await client.get(f"/api/v1/me/conversations/{conversation}")).json()
    last = read["messages"][-1]
    assert [(s["n"], s["url"]) for s in last["sources"]] == [(2, NEWS)]
    assert last["reach"]["web_pages"] == 1


async def test_a_result_the_answer_does_not_cite_is_no_source(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    from .kits.conversation_steps import events_of

    conversation = await _two_results(client, admin, backend)
    upstream.model.call("web_search", {"query": QUERY}).say("Nothing relevant came back.")
    answered = await client.post(
        f"/api/v1/me/conversations/{conversation}/messages",
        json={"input": "Search for it.", "stream": True, "events": ["sources"]},
    )
    final = events_of(answered.text)[-1][2]
    assert final["sources"] == [] and final["reach"]["web_pages"] == 0


async def test_a_page_read_after_its_search_keeps_the_results_number_and_title(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    from .kits.conversation_steps import events_of

    conversation = await _two_results(client, admin, backend)
    upstream.model.call("web_search", {"query": QUERY}).call("web_fetch", {"url": PAGE}).say(
        "Cancel with care [1]."
    )
    answered = await client.post(
        f"/api/v1/me/conversations/{conversation}/messages",
        json={"input": "Search for it.", "stream": True, "events": ["sources"]},
    )
    assert _tool_results(upstream)[-1].startswith("[1] ")
    final = events_of(answered.text)[-1][2]
    assert [(s["n"], s["title"], s["url"]) for s in final["sources"]] == [(1, "The guide", PAGE)]
    assert final["reach"]["web_pages"] == 1


async def test_a_result_on_a_host_the_discussion_may_not_read_says_so_plainly(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    """The model is told which pages it may not open and why, so it never says it tried and failed."""
    conversation = await _two_results(client, admin, backend)
    upstream.model.call("web_search", {"query": QUERY}).say("Done.")
    await _turn(client, conversation)
    found = _found(_tool_results(upstream)[-1])
    assert [r["fetchable"] for r in found["results"]] == [True, False]
    note = found["note"]
    assert "[2]" in note and "outside the hosts" in note and "snippet" in note
    assert "did not try" in note or "never tried" in note


async def test_when_no_page_can_be_read_the_search_says_so_before_it_is_called(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _conversation(client, admin)
    await _allow_hosts(conversation, client, [])
    upstream.model.say("Done.")
    await _turn(client, conversation)
    (_, last) = upstream.model.requests[-1]
    (search,) = [t["function"] for t in last["tools"] if t["function"]["name"] == "web_search"]
    assert "No web page can be read in this discussion" in search["description"]
    assert "web_fetch" not in await _offered(upstream)


# ──────── the page reader reads what the organisation's network allows (ADR 0238 §4, 2026-12-11) ────────

NEWS_HOST = "www.postgresql.org"
#: The search backend's host: the organisation's network bounds the platform's own calls too.
SEARCH_HOST = "api.search.brave.com"


async def _org_network(client: AsyncClient, network: dict[str, Any]) -> None:
    """The organisation's ceiling: the search open, and its network section as given."""
    from .kits.web_in_conversation import CEILING_URL

    stored = await client.put(
        CEILING_URL, json={"ceiling": {"web_search": {"mode": "allow"}, "network": network}}
    )
    assert stored.status_code == 200, stored.text


async def _space_registries_only(conversation: str, client: AsyncClient) -> None:
    """The personal space's own network as it is born: package registries, never the page's host."""
    await _allow_hosts(conversation, client, ["pypi.org", "github.com"])


async def test_the_page_reader_opens_a_host_the_organisation_allows_beyond_the_personal_space(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    """Live on dev: the search worked, `reach.web_pages` counted 4, and no page was ever opened, because the
    reader was bounded by the personal space's registries."""
    from tranibor_adapters.web_search.base import result

    pages.add(f"https://{NEWS_HOST}/robots.txt", "", content_type="text/plain")
    pages.add(NEWS, "<html><title>News</title><body><p>PostgreSQL 18.1 is out.</p></body></html>")
    conversation = await _conversation(client, admin)
    await _space_registries_only(conversation, client)
    await _org_network(client, {"allow_domains": [SEARCH_HOST, "postgresql.org", "pypi.org", "github.com"]})
    backend.results[QUERY] = [result(NEWS_TITLE, NEWS, "PostgreSQL 18.1 is the latest release")]  # type: ignore[list-item]
    upstream.model.call("web_search", {"query": QUERY}).call("web_fetch", {"url": NEWS}).say("18.1 [1].")
    await _turn(client, conversation)
    assert "web_fetch" in await _offered(upstream)
    found, read = _tool_results(upstream)[-2:]
    assert [r["fetchable"] for r in _found(found)["results"]] == [True]
    assert "PostgreSQL 18.1 is out." in read
    assert [url for (_, url, _, _) in pages.requests if url == NEWS] == [NEWS]


async def test_the_page_reader_never_reads_beyond_the_organisations_list(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _two_results(client, admin, backend)
    await _org_network(client, {"allow_domains": [SEARCH_HOST, PAGE_HOST]})
    upstream.model.call("web_search", {"query": QUERY}).say("Done.")
    await _turn(client, conversation)
    found = _found(_tool_results(upstream)[-1])
    assert [r["fetchable"] for r in found["results"]] == [True, False]


async def test_the_organisations_deny_list_wins_over_its_open_web(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    conversation = await _two_results(client, admin, backend)
    await _org_network(client, {"allow_domains": ["*"], "deny_domains": ["postgresql.org"]})
    upstream.model.call("web_search", {"query": QUERY}).call("web_fetch", {"url": NEWS}).say("Done.")
    await _turn(client, conversation)
    found, refused = _tool_results(upstream)[-2:]
    assert [r["fetchable"] for r in _found(found)["results"]] == [True, False]
    assert "denied" in refused or "not allowed" in refused or "network" in refused, refused
    assert not any(url == NEWS for (_, url, _, _) in pages.requests), "a denied host is never called"


async def test_an_organisation_whose_network_list_is_empty_offers_no_page_reader(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any
) -> None:
    """Closed is closed, whatever the personal space allows."""
    conversation = await _conversation(client, admin)
    await _allow_hosts(conversation, client, [PAGE_HOST])
    await _org_network(client, {"allow_domains": []})
    upstream.model.say("Done.")
    await _turn(client, conversation)
    offered = await _offered(upstream)
    assert "web_search" in offered and "web_fetch" not in offered
