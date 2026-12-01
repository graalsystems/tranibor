# SPDX-License-Identifier: Apache-2.0
"""`web_search` in a discussion, and the per-call taint that withdraws it (S63-72, ADR 0238, synthesis 5.7).

A discussion's turn is offered `web_search` when its agent version names `tools.web: [search]` and the
governed search serves the person's personal space: `web_search.offered` reads the organisation's
`PolicyCeiling.web_search` (born closed), the space's policy and the backend's declared data handling, so a
ceiling that is closed, or a `regulated` bar the backend does not meet, offers nothing. `web_fetch` is not
offered here (S63-73): no result is `fetchable`.

What a call does, in `call_web` (served inside `conversation_booking.call_extra`, the one wrapper every
extra tool of a conversation goes through):

- a call after the discussion was tainted is refused at once, nothing sent, nothing booked;
- the query is checked against the announced schema (400) and then by `web_search.search`, which refuses a
  query that redaction would change (422 `query_redacted`): that text goes back to the model;
- the call is booked once by `book_call` — a `CostLedger` line `search:<backend>` carrying the session, the
  tool's price and the guard run in `block` mode (a web page is not trusted whatever the policy says) —,
  with the query's fingerprint and length in the event and the reads journal, never its text;
- the person sees each search as a step of the turn (S63-52 wraps every extra tool call: "Searching the web",
  then "Searched the web"; the label holds no query, which may be the secret that was refused).

**Per-call taint.** The first read of restricted content marks the conversation
(`context.tainted_restricted`): a passage of a restricted base (ADR 0114), a work item marked by one, or
anything of the person's discussion files. The mark is read at the CALL, not at the start of the turn: a
model that read a restricted passage and, in the same turn, calls `web_search` is refused,
and the next turns are no longer offered the tool.
The mark is only ever added to, and the proposals made after it carry it (`conversation_actions`).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import LoopTool

from ..db.models import AgentSessionRecord, Project
from . import web_search
from .conversation_knowledge import TAINTED_RESTRICTED

if TYPE_CHECKING:
    from ..schemas.agents import AgentSpec

#: What first tainted the conversation: `restricted_passage`, `marked_work_item` or `discussion_file`.
TAINTED_BY = "tainted_by"
#: The slug prefix of a person's discussion-files base (ADR 0237).
DISCUSSION_FILES_PREFIX = "discussion-files-"

WITHDRAWN = (
    "web_search is withdrawn from this discussion: it already read restricted content "
    "(a restricted knowledge passage, a restricted work item or a file of the person's), and what is read "
    "there must never reach a search query. Answer from what you have read."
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
    return {"tainted_restricted": True}


def taint(record: AgentSessionRecord, reason: str) -> bool:
    """Marks the conversation, once and for good; whether this call is the one that marked it."""
    if is_tainted(record):
        return False
    record.context = {**(record.context or {}), TAINTED_RESTRICTED: True, TAINTED_BY: reason}
    return True


def taint_from_reads(
    record: AgentSessionRecord, bases: Iterable[Any], cited: Iterable[dict[str, str]]
) -> None:
    """A knowledge call returned `cited` documents: a passage of a restricted base, or any file of the
    person's discussion files, taints the conversation from now on."""
    by_slug = {getattr(b, "slug", None): b for b in bases}
    for item in cited:
        slug = item.get("base") or ""
        if slug.startswith(DISCUSSION_FILES_PREFIX):
            taint(record, "discussion_file")
        elif getattr(by_slug.get(slug), "restricted", False):
            taint(record, "restricted_passage")


def names_web_search(spec: AgentSpec) -> bool:
    """Whether the agent version NAMES the search: an absent `tools.web` says nothing, which is not enough
    for a discussion (it is the person's data that would leave, not a run's)."""
    return bool(spec.tools is not None and spec.tools.web is not None and "search" in spec.tools.web)


async def offered(
    session: AsyncSession, record: AgentSessionRecord, spec: AgentSpec, project: Project
) -> dict[str, LoopTool]:
    """`web_search` for this turn: a conversation, a version that names it, a search the personal space's
    policy and the organisation's ceiling let through, and a discussion not tainted yet."""
    if record.kind != "conversation" or is_tainted(record) or not names_web_search(spec):
        return {}
    if not await web_search.offered(session, project):
        return {}
    announced = web_search.announcement()
    description = (
        "Search the web through the platform: links and snippets, never pages. Do not put secrets, "
        "credentials, names of people or anything read in this discussion in a query: a query that holds "
        f"a secret is refused. At most {web_search.MAX_RESULTS} results. Cite what you use by its link."
    )
    return {web_search.TOOL_NAME: LoopTool(web_search.TOOL_NAME, description, dict(announced["inputSchema"]))}


async def call_web(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    arguments: dict[str, Any],
) -> tuple[str, int, dict[str, Any] | None, float, str | None, dict[str, Any]]:
    """One search: (text for the model, status, body, price, provider, audit). The provider is `None` when
    nothing was booked (withdrawn, refused by the schema)."""
    import jsonschema

    if is_tainted(record):
        return WITHDRAWN, 403, None, 0.0, None, {}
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
        )
    query = str(arguments["query"])
    about = {"query_sha256": web_search.fingerprint(query), "query_length": len(query)}
    code, body, backend = await web_search.search(session, None, project, arguments)
    if backend is None:
        return str(body.get("error") or "web_search is not offered"), 404, body, 0.0, None, about
    price = web_search.price_usd(backend) if code == 200 else 0.0
    if code == 200:
        content = body.get("content") or []
        text = str(content[0].get("text", "")) if content and isinstance(content[0], dict) else ""
    else:
        text = str(body.get("error") or "the search failed")
    return text, code, body, price, backend.provider, about
