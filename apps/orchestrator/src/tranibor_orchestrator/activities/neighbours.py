# SPDX-License-Identifier: Apache-2.0
"""What a step is told of the project's other work in progress (ADR 0390 §1), and of what merged beside it
since its work item began (§3).

Several work items of a project run at once, and their agents never heard of one another: each found at its
merge that another had changed the same files. A step that works on a repository now reads, among its
context's related items, the work items in progress whose scope meets its own: key, title, state, the shared
part of the scope, and the pull request when there is one. The platform reads it from its own records; no
agent writes to another. It informs and never holds a step back: most scopes that meet change different lines.

A work item marked as restricted (ADR 0114) is never told to another. A title or a path comes from a tracker
or an agent, and what looks like an instruction in one is left out rather than handed over: a neighbour's
text must neither steer this step nor stop it (`sandbox.prompt_injection: block`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from tranibor_contracts import ContextPack
from tranibor_contracts.stage import RelatedItem
from tranibor_core import matches_any
from tranibor_core.injection import suspicions
from tranibor_core.path_scopes import shared_patterns, tells_nothing
from tranibor_core.restricted import is_marked

from .findings import TITLE_MAX_CHARS, merged_rows_of, open_rows_of
from .repositories import scope_or_none
from .stage_triage import TRIAGE_ROLE

#: The work items in progress looked at, latest first: beyond it a project's scopes are not compared.
LOOKED_AT_MAX = 100
#: The neighbours a step is told of, and the paths named for each.
NEIGHBOURS_MAX = 10
PATHS_MAX = 5
#: The title of a neighbour whose own reads like an instruction.
TITLE_LEFT_OUT = "(title left out: it reads like an instruction)"
#: What a path pattern may hold to be shown: no space, no quote, nothing a sentence needs.
_PLAIN_PATTERN = re.compile(r"[\w./*?\[\]{}@+~!-]{1,200}")


async def with_neighbours(
    session: Any, bundle: Any, item: Any, pack: ContextPack, *, role: str, workspace: str
) -> ContextPack:
    """The pack with the neighbours among its related items. As it is for a step that opens no repository,
    and for a triage, which reads every open work item already (`stage_triage`)."""
    if workspace == "none" or role == TRIAGE_ROLE:
        return pack
    known = {related.key for related in pack.related_items}
    added: list[RelatedItem] = []
    # A work item merged and still open (it waits for its deployment) is told once, as merged.
    for found in [*await merged_beside(session, bundle, item), *await neighbours_of(session, bundle, item)]:
        if found.key not in known:
            known.add(found.key)
            added.append(found)
    return pack.model_copy(update={"related_items": [*pack.related_items, *added]}) if added else pack


async def neighbours_of(session: Any, bundle: Any, item: Any) -> list[RelatedItem]:
    """The project's work items in progress whose scope meets `item`'s, those that share more than
    Markdown files first, and the latest first among each. While `item` has no scope yet (its plan is what
    declares it), every one that has a scope is a neighbour, for the plan to go around it."""
    mine = _in_its_repositories(bundle, item)
    if mine is None:
        return []
    unscoped = tells_nothing(item.allowed_paths)
    beside_documents: list[RelatedItem] = []
    on_documents: list[RelatedItem] = []
    for row in await open_rows_of(session, item, limit=LOOKED_AT_MAX, started=True):
        if is_marked(row) or tells_nothing(row.allowed_paths):
            continue
        theirs = _in_its_repositories(bundle, row)
        if theirs is None:
            continue
        shared = list(theirs) if unscoped else shared_patterns(mine, theirs)
        if shared:
            theirs_beside = _not_markdown(shared)
            more = theirs_beside if unscoped else shared_patterns(_not_markdown(mine), theirs_beside)
            told = beside_documents if more else on_documents
            told.append(_told(row, [theirs[pattern] for pattern in shared]))
    return [*beside_documents, *on_documents][:NEIGHBOURS_MAX]


async def merged_beside(session: Any, bundle: Any, item: Any) -> list[RelatedItem]:
    """The project's work items whose pull request merged after `item`'s first run and changed files of its
    scope, the latest first: its plan, its branch or its review may predate them. The files are the forge's
    diff, kept at the merge. Nothing while `item` has no scope: everything would be in it."""
    mine = _in_its_repositories(bundle, item)
    if mine is None or tells_nothing(item.allowed_paths):
        return []
    scope = list(mine)
    changed: dict[str, tuple[Any, str | None, list[str]]] = {}
    for request, owner in await merged_rows_of(session, item, limit=LOOKED_AT_MAX):
        paths = [p for p in request.changed_paths or [] if matches_any(f"{request.repository}/{p}", scope)]
        if paths and not is_marked(owner):
            changed.setdefault(owner.id, (owner, request.pr_url, []))[2].extend(paths)
    return [_merged(owner, url, paths) for owner, url, paths in list(changed.values())[:NEIGHBOURS_MAX]]


def _merged(owner: Any, url: str | None, paths: list[str]) -> RelatedItem:
    # Code before Markdown, in the diff's order: the few named are the ones most likely to matter.
    named = _named(sorted(paths, key=lambda path: path.endswith(".md"))) or "files"
    summary = (
        f"merged since this work item began; it changed {named} in your scope, and the work branch may not "
        "hold it yet"
    )
    if url:
        summary += f"; its pull request: {url}"
    return RelatedItem(
        key=owner.tracker_key, title=_shown_title(owner), state=owner.state, url=url, summary=summary
    )


def _not_markdown(patterns: Iterable[str]) -> list[str]:
    return [pattern for pattern in patterns if not pattern.endswith(".md")]


def _in_its_repositories(bundle: Any, item: Any) -> dict[str, str] | None:
    """The work item's scope as paths of the project: each pattern under its repository's name, to the
    pattern as declared. A scope of several repositories names them already (ADR 0275 §3). `None` when there
    is no repository to compare in."""
    members = scope_or_none(bundle, item)
    if not members:
        return None
    prefix = f"{members[0].name}/" if len(members) == 1 else ""
    return {f"{prefix}{pattern}": pattern for pattern in item.allowed_paths or []}


def _told(row: Any, shared: list[str]) -> RelatedItem:
    paths = _named(shared) or "paths of your scope"
    summary = f"in progress, handled by another agent; it may change {paths}: leave its part to it"
    if row.pr_url:
        summary += f"; its pull request: {row.pr_url}"
    return RelatedItem(
        key=row.tracker_key, title=_shown_title(row), state=row.state, url=row.pr_url, summary=summary
    )


def _named(paths: list[str]) -> str:
    """The first of these paths that can be shown, and how many more there are; empty when none can."""
    shown = [f"`{path}`" for path in paths if _PLAIN_PATTERN.fullmatch(path)][:PATHS_MAX]
    more = len(paths) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more else "") if shown else ""


def _shown_title(row: Any) -> str:
    return TITLE_LEFT_OUT if suspicions(row.title) else row.title[:TITLE_MAX_CHARS]


__all__ = ["merged_beside", "neighbours_of", "with_neighbours"]
