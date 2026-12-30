# SPDX-License-Identifier: Apache-2.0
"""`web_search` and `web_fetch` in a discussion, and the per-call taint that withdraws them (S63-72, S63-73,
ADR 0238, synthesis 5.7).

A discussion's turn is offered `web_search` when its agent version names `tools.web: [search]` and the
governed search serves the person's personal space: `web_search.offered` reads the organisation's
`PolicyCeiling.web_search` (born closed), the space's policy and the backend's declared data handling, so a
ceiling that is closed, or a `regulated` bar the backend does not meet, offers nothing.
`web_fetch` (S63-73) is offered under the same conditions, when the version names `fetch` as well
(S63-81), and when the discussion's network allows at least one host: the hosts the ORGANISATION's ceiling
allows (`PolicyCeiling.network.allow_domains`, narrowed by the agent's, every deny list winning), not only
the personal space's, whose default opens package registries alone (ADR 0238 §4, amended 2026-12-11,
`network.discussion_network`). An empty ceiling list reads nothing; a ceiling without a list leaves the
personal space's network in force. It reads ONLY a link that a search of this very discussion
returned (`context.web_results`): any other URL is refused with a plain message, nothing sent, nothing booked.
When it is not offered, `web_search`'s description says no page can be read in this discussion; when it is,
a result on a host the network does not allow is `fetchable: false` and says so (`number_search_results`),
so the model answers from the snippet and never claims it tried to open the page. Each result carries the
number the answer cites it by; a result the answer cites is a `web` source of the turn, counted as a page.
Both tools take a `WebCaller` (`web_caller`), so a discussion and a run read the web by the same code; the
page is guarded in `block` mode, bounded like a broker read, and cited as a numbered web source.

What a call does, in `call_web` (served inside `conversation_booking.call_extra`, the one wrapper every
extra tool of a conversation goes through):

- a call after the discussion was tainted is refused at once, nothing sent, nothing booked (for both tools);
- the query is checked against the announced schema (400) and then by `web_search.search`, which refuses a
  query that redaction would change (422 `query_redacted`): that text goes back to the model;
- the call is booked once by `book_call` — a `CostLedger` line `search:<backend>` carrying the session, the
  tool's price and the guard run in `block` mode (a web page is not trusted whatever the policy says) —,
  with the query's fingerprint and length in the event and the reads journal, never its text;
- the person sees each search as a step of the turn (S63-52 wraps every extra tool call: "Searching the web",
  then "Searched the web with Staan": the engine that answered, whose terms cover the question). The live
  label carries the query, truncated (never one that redaction would
  change, `conversation_steps._with_query`), the journal's row keeps the plain label (its event holds the
  fingerprint and length only: the query may be the secret that was refused).

**Per-call taint.** The first read of restricted content marks the conversation
(`context.tainted_restricted`): a passage of a restricted base (ADR 0114), a work item marked by one, or
anything of the person's discussion files. The mark is read at the CALL, not at the start of the turn: a
model that read a restricted passage and, in the same turn, calls `web_search` is refused,
and so is every later call. The tools stay in the list (ADR 0283): the list never changes with the taint,
so the prompt cache's prefix holds, and the description says the call is refused after a restricted read.
The mark is only ever added to, and the proposals made after it carry it (`conversation_actions`).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import LoopTool

from ..db.models import AgentSessionRecord, Project
from . import web_fetch, web_search
from .conversation_knowledge import TAINTED_RESTRICTED
from .web_caller import WebCaller

if TYPE_CHECKING:
    from ..schemas.agents import AgentSpec

#: What first tainted the conversation: `restricted_passage`, `marked_work_item` or `discussion_file`.
TAINTED_BY = "tainted_by"
#: The reasons that are a restricted read (ADR 0114), the one that is not, and the key that remembers a
#: restricted read made after a file had already marked the discussion (S95-05): `tainted_by` names the first
#: reason only.
RESTRICTED_REASONS = frozenset({"restricted_passage", "marked_work_item"})
FILE_REASON = "discussion_file"
RESTRICTED_READ = "restricted_read"
#: The slugs of the restricted bases the discussion was served content of, directly or through a work item
#: they mark: what a work item it proposes is marked with (ADR 0114).
BASES_READ = "restricted_bases_read"
#: The slug prefix of a person's discussion-files base (ADR 0237).
DISCUSSION_FILES_PREFIX = "discussion-files-"

#: The search results of the discussion kept to tell which links `web_fetch` may read (a bound, not a log).
RESULTS = "web_results"
MAX_KEPT_RESULTS = 200

_WITHDRAWN = (
    "{tool} is withdrawn from this discussion: it already read restricted content "
    "(a restricted knowledge passage, a restricted work item or a file of the person's), and what is read "
    "there must never reach {where}. Answer from what you have read."
)
#: The web tools sit last in the list (`LoopTool.tier`, ADR 0283): they depend on policy that can change
#: between two turns of one discussion.
WEB_TIER = 2
#: Said in both tools' descriptions, which never change with the taint (ADR 0283): the refusal is at the call.
_AFTER_RESTRICTED = (
    "Once this discussion has read restricted content (a restricted knowledge passage, a restricted work "
    "item or a file of the person's) the tool is refused for the rest of it."
)
WITHDRAWN = _WITHDRAWN.format(tool="web_search", where="a search query")
WITHDRAWN_FETCH = _WITHDRAWN.format(tool="web_fetch", where="the web")

NOT_A_RESULT = (
    "web_fetch reads only a link that a web_search of this discussion returned: {url} is not one. "
    "Search first, then read one of the links it returned."
)

#: Said in a proposal made after the taint (`conversation_actions`).
MARKED_SUMMARY = " [drafted after reading restricted content]"


def is_tainted(record: AgentSessionRecord) -> bool:
    return bool((record.context or {}).get(TAINTED_RESTRICTED))


def carry_mark(record: AgentSessionRecord, action: Any) -> dict[str, bool]:
    """A proposal made once the discussion read restricted content says so, to the person who decides it and
    in the journal (ADR 0238, per-call taint): what it proposes may come from what they may not share. The
    one helper every proposal creator calls; the returned dict is merged into the journal payload."""
    if not is_tainted(record):
        return {}
    action.summary = f"{action.summary}{MARKED_SUMMARY}"
    action.tainted_restricted = True
    return {"tainted_restricted": True}


def read_restricted(record: AgentSessionRecord) -> bool:
    """Whether the discussion made a restricted read in the sense of ADR 0114: a passage of a restricted
    base, the list of its documents, or a work item marked by one. A file of the person's taints the
    discussion without being one. A mark that names no reason is a restricted read: it was the only reason
    there was before a mark named one, and the doubt goes to the restriction."""
    context = record.context or {}
    if context.get(RESTRICTED_READ) or context.get(BASES_READ):
        return True
    return is_tainted(record) and context.get(TAINTED_BY) != FILE_REASON


def note_bases_read(record: AgentSessionRecord, slugs: Iterable[str]) -> None:
    """Adds restricted bases to what the discussion read, which is only ever added to. A discussion tainted
    before the bases were recorded has no list, and gets none: a partial one would read as the whole. That
    it read one is remembered all the same, since a file may be what had tainted it (`read_restricted`)."""
    known, added = restricted_bases_read(record), set(slugs)
    if known is None:
        if added and not read_restricted(record):
            record.context = {**(record.context or {}), RESTRICTED_READ: True}
        return
    after = sorted({*known, *added})
    if after != known:
        record.context = {**(record.context or {}), BASES_READ: after}


def restricted_bases_read(record: AgentSessionRecord) -> list[str] | None:
    """The restricted bases the discussion was served content of; `None` when it read something restricted
    before they were recorded, so nobody knows which."""
    context = record.context or {}
    if BASES_READ in context:
        return list(context[BASES_READ])
    return None if is_tainted(record) else []


def taint(record: AgentSessionRecord, reason: str, bases: Iterable[str] = ()) -> bool:
    """Marks the conversation, once and for good; whether this call is the one that marked it. `bases` are
    the restricted bases behind the read: they are added whether or not it was already marked. A restricted
    read is remembered as one even when a file had marked the discussion first (`read_restricted`): the mark
    names only its first reason, and what is written afterwards must know which kind it was (ADR 0295 §10)."""
    note_bases_read(record, bases)
    if is_tainted(record):
        if reason in RESTRICTED_REASONS and not read_restricted(record):
            record.context = {**(record.context or {}), RESTRICTED_READ: True}
        return False
    record.context = {
        BASES_READ: [],
        **(record.context or {}),
        TAINTED_RESTRICTED: True,
        TAINTED_BY: reason,
    }
    return True


def forget_which_bases(record: AgentSessionRecord) -> None:
    """Makes the bases `record` read unknown, which is said by having no list. A restricted read the list
    alone told is remembered first."""
    restricted = read_restricted(record)
    context = {k: v for k, v in (record.context or {}).items() if k != BASES_READ}
    record.context = {**context, RESTRICTED_READ: True} if restricted else context


def carry_whole_mark(record: AgentSessionRecord, source: AgentSessionRecord) -> None:
    """Marks `record` as `source` is marked, another discussion whose content it is given: its reason, the
    restricted read a file's reason may hide, and its bases; unknown bases stay unknown."""
    if not is_tainted(source):
        return
    bases = restricted_bases_read(source)
    reason = str((source.context or {}).get(TAINTED_BY) or "restricted_passage")
    taint(record, reason, bases or ())
    if read_restricted(source):
        taint(record, "restricted_passage", bases or ())
    if bases is None:
        forget_which_bases(record)


def taint_from_reads(
    record: AgentSessionRecord, bases: Iterable[Any], cited: Iterable[dict[str, str]]
) -> None:
    """A knowledge call returned `cited` documents: a passage of a restricted base, or any file of the
    person's discussion files, taints the conversation from now on."""
    by_slug = {getattr(b, "slug", None): b for b in bases}
    for item in cited:
        slug = item.get("base") or ""
        if slug.startswith(DISCUSSION_FILES_PREFIX):
            taint(record, FILE_REASON)
        elif getattr(by_slug.get(slug), "restricted", False):
            taint(record, "restricted_passage", [slug])


def names_web_search(spec: AgentSpec) -> bool:
    """Whether the agent version NAMES the search: an absent `tools.web` says nothing, which is not enough
    for a discussion (it is the person's data that would leave, not a run's)."""
    return bool(spec.tools is not None and spec.tools.web is not None and "search" in spec.tools.web)


def names_web_fetch(spec: AgentSpec) -> bool:
    """Whether the agent version ALSO names the page reader (`tools.web: [search, fetch]`, ADR 0127): a
    version that names the search alone is not offered `web_fetch` (S63-81)."""
    return bool(spec.tools is not None and spec.tools.web is not None and "fetch" in spec.tools.web)


async def offered(
    session: AsyncSession, record: AgentSessionRecord, spec: AgentSpec, project: Project
) -> dict[str, LoopTool]:
    """`web_search` for this turn: a conversation, a version that names it, a search the personal space's
    policy and the organisation's ceiling let through (the taint is read at the call, ADR 0283). `web_fetch`
    comes with it when the version names `fetch` too and the network the discussion reads the web through
    allows a host."""
    if record.kind != "conversation" or not names_web_search(spec):
        return {}
    if not await web_search.offered(session, project):
        return {}
    announced = web_search.announcement()
    description = (
        "Search the web through the platform: links and snippets, never pages. Do not put secrets, "
        "credentials, names of people or anything read in this discussion in a query: a query that holds "
        f"a secret is refused. At most {web_search.MAX_RESULTS} results, each with its number `n`: cite what "
        "you use by that number, as [n]. " + _AFTER_RESTRICTED
    )
    reads = names_web_fetch(spec) and await web_fetch.offered(session, WebCaller.for_turn(record, project))
    if not reads:
        # Said before the call, so the model never claims it tried to open a page and failed.
        description += (
            " No web page can be read in this discussion (there is no page reader here): answer from the "
            "snippets, and say plainly that the answer rests on search snippets, not on the pages."
        )
    tools = {
        web_search.TOOL_NAME: LoopTool(
            web_search.TOOL_NAME, description, dict(announced["inputSchema"]), tier=WEB_TIER
        )
    }
    if reads:
        reader = (
            "Read one web page (text) through the platform: ONLY a link that a web_search of this discussion "
            "returned with `fetchable: true`; any other link is refused. Cite the page by its number. "
            + _AFTER_RESTRICTED
        )
        tools[web_fetch.TOOL_NAME] = LoopTool(
            web_fetch.TOOL_NAME, reader, dict(web_fetch.announcement()["inputSchema"]), tier=WEB_TIER
        )
    return tools


def _results_of(body: dict[str, Any] | None) -> list[str]:
    found = ((body or {}).get("structuredContent") or {}).get("results") or []
    return [str(hit["url"]) for hit in found if isinstance(hit, dict) and hit.get("url")]


def _remember_results(record: AgentSessionRecord, urls: list[str]) -> None:
    """The links the discussion's searches returned, newest last, bounded."""
    kept = [*(record.context or {}).get(RESULTS, []), *urls]
    record.context = {**(record.context or {}), RESULTS: list(dict.fromkeys(kept))[-MAX_KEPT_RESULTS:]}


def _same_link(url: str) -> str:
    return url.strip().split("#", 1)[0]


def was_returned(record: AgentSessionRecord, url: str) -> bool:
    return _same_link(url) in {_same_link(u) for u in (record.context or {}).get(RESULTS, [])}


async def call_web(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    arguments: dict[str, Any],
) -> tuple[str, int, dict[str, Any] | None, float, str | None, dict[str, Any], web_search.Backend | None]:
    """One search: (text for the model, status, body, price, provider, audit, backend). The provider is
    `None` when nothing was booked (withdrawn, refused by the schema); the backend is the engine the search
    is booked to, which knows whether the question left and for which others (ADR 0386 §4)."""
    import jsonschema

    if is_tainted(record):
        return WITHDRAWN, 403, None, 0.0, None, {}, None
    try:
        jsonschema.validate(arguments, web_search.INPUT_SCHEMA)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        return (
            f"argument refused by the schema of web_search at {where}: {exc.message}",
            400,
            None,
            0.0,
            None,
            {},
            None,
        )
    code, body, backend = await web_search.search(session, WebCaller.for_turn(record, project), arguments)
    about = web_search.audit_of(str(arguments["query"]), backend)
    if backend is None:
        return str(body.get("error") or "web_search is not offered"), 404, body, 0.0, None, about, None
    price = web_search.price_usd(backend) if code == 200 else 0.0
    if code == 200:
        from .conversation_steps import note_engine

        note_engine(backend.name)
        _remember_results(record, _results_of(body))
        content = body.get("content") or []
        text = str(content[0].get("text", "")) if content and isinstance(content[0], dict) else ""
    else:
        text = str(body.get("error") or "the search failed")
    return text, code, body, price, backend.provider, about, backend


async def call_fetch(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    arguments: dict[str, Any],
) -> tuple[str, int, dict[str, Any] | None, str | None, dict[str, Any]]:
    """One page: (text for the model, status, body, provider, audit). The provider is `None` when nothing was
    booked (withdrawn, refused by the schema, not a link a search returned). The page is bounded like a
    broker read; its price is nothing, a read of the open web."""
    import jsonschema

    from ..config import get_settings
    from .broker import bounded_result

    if is_tainted(record):
        return WITHDRAWN_FETCH, 403, None, None, {}
    try:
        jsonschema.validate(arguments, web_fetch.INPUT_SCHEMA)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        return f"argument refused by the schema of web_fetch at {where}: {exc.message}", 400, None, None, {}
    url = str(arguments["url"])
    if not was_returned(record, url):
        return NOT_A_RESULT.format(url=url), 403, None, None, {}
    code, body, provider = await web_fetch.fetch(
        session, WebCaller.for_turn(record, project), arguments, fakes=get_settings().fakes
    )
    about = {"url_sha256": web_search.fingerprint(url), "host": provider.removeprefix("web:")}
    if code == 200:
        body = bounded_result(body)
        content = body.get("content") or []
        text = str(content[0].get("text", "")) if content and isinstance(content[0], dict) else ""
    else:
        text = str(body.get("error") or "the page could not be read")
    return text, code, body, provider, about
