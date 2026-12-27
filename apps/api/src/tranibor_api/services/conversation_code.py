# SPDX-License-Identifier: Apache-2.0
"""A project's code, read by a discussion through the project's own source control connector (ADR 0300).

Three readers, each on the default branch of one repository the project declares: search a text, list a
directory, read a file. They are the discussion's alone: the MCP door does not announce them, so an `mcp:read`
token given before them opens no code.

**Who may.** Being added to the project is the right to read its code, whatever the person's account may do
on the forge (owner's decision of 2026-12-14): a role on the project itself, given directly or through a
group, or the organisation's administrator. A role held on the whole organisation is not enough: it reads
every project's tickets, and nobody added that person to this one. The rule is evaluated at every call.

**With what.** The connector's identity, never the person's, on the repositories `project_repository` gives it
(ADR 0298) and under the installation the organisation claimed (ADR 0073). A repository is named among the
project's; nothing else can be asked for. What comes back is redacted of the secrets it visibly holds, and
is data."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, cast

import httpx
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.base import CodeNotIndexed
from tranibor_adapters.errors import AdapterError
from tranibor_adapters.project_repository import (
    covered_configurations,
    needs_a_repository,
    with_project_repository,
)
from tranibor_adapters.registry import github_repository_key
from tranibor_contracts import Role
from tranibor_core.redaction import redact

from ..config import get_settings
from ..db.models import Connector, Organization, Project
from ..errors import ApiError
from ..mcp.caller import Caller
from ..mcp.tools import Context, Tool, ToolRefused, project_of
from ..rbac import Principal
from .connector_health import adapter_of
from .named_objects.matching import fold
from .project_sources import sources_of

if TYPE_CHECKING:
    from tranibor_adapters.base import CodeReader

#: Set while `@` asks the forge: its client logs each request's address, which holds what was typed.
_TYPED: ContextVar[bool] = ContextVar("typed_after_at", default=False)


class _Unsaid(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _TYPED.get()


logging.getLogger("httpx").addFilter(_Unsaid())

CODE_READERS = ("search_code", "list_code", "read_code")
#: What the title keys of the code's sources start with (`SOURCE_PHRASES`, and the console's catalogues).
CODE_SOURCES = "ask.source.code_"
#: What one read serves at most, under the platform readers' own cut (`RESULT_MAX`).
READ_LINES, READ_CHARS = 400, 11_000
LIST_ENTRIES = 300
SEARCH_FILES, EXCERPTS, EXCERPT_CHARS = 20, 3, 400

KIND = "scm"


def may_read_code(principal: Principal, org: str, slug: str) -> bool:
    """Whether the person was added to the project, or administers it by their role on its organisation: a
    confidential project is no administrator's (ADR 0372)."""
    return f"{org}/{slug}" in principal.project_roles or principal.role_for(org, slug) is Role.ORG_ADMIN


async def available(ctx: Context) -> bool:
    """Whether a project whose code the person may read has a source control: else the readers are not
    offered, and cost the discussion nothing."""
    principal = ctx.caller.principal
    query = (
        select(Project.slug)
        .join(Organization, Project.org_id == Organization.id)
        .where(
            Organization.slug == ctx.org,
            exists().where(Connector.project_id == Project.id, Connector.kind == KIND),
        )
    )
    slugs = (await ctx.session.execute(query)).scalars()
    return any(may_read_code(principal, str(ctx.org), slug) for slug in slugs)


async def any_code(session: AsyncSession, principal: Principal, org: str) -> bool:
    """`available` for a caller that is no door: whether a project whose code the person reads has a forge."""
    return await available(_as_person(session, principal, org))


def _as_person(session: AsyncSession, principal: Principal, org: str) -> Context:
    return Context(session, Caller(principal, None, frozenset({"mcp:read"})), None, org, "")


async def connected(session: AsyncSession, project: Project) -> bool:
    """Whether the project has a repository its code is read from; nothing is asked of the forge."""
    query = select(Connector).where(Connector.project_id == project.id, Connector.kind == KIND)
    row = (await session.execute(query)).scalar_one_or_none()
    return row is not None and bool(_configurations(row, project))


def is_path(path: str) -> bool:
    """A path as the readers take it, already clean."""
    try:
        return bool(path) and _clean_path(path) == path
    except ToolRefused:
        return False


async def find_paths(
    session: AsyncSession, principal: Principal, org: str, project: Project, words: str
) -> list[str]:
    """The files of the project's primary repository whose path holds `words`, a name that begins with them
    first. The forge lists one directory at a time: `dir/na` looks in `dir`; bare words look at the root and,
    where it can, at what its code search finds."""
    folder, _, stem = words.rpartition("/")
    typed = _TYPED.set(True)
    try:
        async with _opened(_as_person(session, principal, org), {"project": project.id}) as (code, name, _):
            entries = await code.list_code(name, _clean_path(folder))
            paths = [e.path for e in entries or [] if not e.directory]
            # Three letters: a forge's code search is counted, and `@` asks as the person types.
            if not folder and len(stem) >= 3 and "search_code" in code.capabilities:
                try:
                    paths += [match.path for match in await code.search_code(name, stem[:200], "")]
                except CodeNotIndexed as unindexed:
                    paths += unindexed.paths
    finally:
        _TYPED.reset(typed)
    wanted = fold(stem)
    found = [p for p in dict.fromkeys(paths) if wanted in fold(p)]
    return sorted(found, key=lambda p: (not fold(p.rsplit("/", 1)[-1]).startswith(wanted), p))


def _configurations(row: Connector, project: Project) -> dict[str, dict[str, Any]]:
    """`{repository: configuration}` of what the project's connector reaches, the primary first."""
    used = with_project_repository(row.kind, row.type, row.config, project.config)
    if needs_a_repository(row.kind, row.type, used):
        return {}
    key = github_repository_key(row.kind, row.type)
    primary = used.get(key) if key else used.get("repository") or used.get("project")
    if not primary:  # a type that holds one repository and calls it something else
        primary = next((s["name"] for s in sources_of(project)), project.slug)
    return {str(primary): used, **covered_configurations(row.kind, row.type, used, project.config)}


def _chosen(configurations: dict[str, dict[str, Any]], asked: object) -> str:
    if not isinstance(asked, str) or not asked.strip():
        return next(iter(configurations))
    wanted = asked.strip().removesuffix(".git").rstrip("/").lower()
    found = [n for n in configurations if wanted == n.lower() or wanted.endswith(f"/{n.lower()}")]
    found = found or [n for n in configurations if n.lower().rsplit("/", 1)[-1] == wanted]
    if len(found) != 1:
        known = ", ".join(f"`{n}`" for n in configurations)
        raise ToolRefused(f"repository `{asked}` is not one of this project's: {known}")
    return found[0]


def _clean_path(value: object) -> str:
    """A path inside the repository: no leading `/`, and no segment that climbs out of it."""
    path = value.strip().strip("/") if isinstance(value, str) else ""
    if path in ("", "."):
        return ""
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise ToolRefused(f"`{path}` is not a path of the repository")
    return path


@asynccontextmanager
async def _opened(
    ctx: Context, arguments: dict[str, Any]
) -> AsyncIterator[tuple[CodeReader, str, dict[str, Any]]]:
    """The reader of the repository asked for, its name, and what every result says of where it read."""
    project, org = await project_of(ctx, arguments)
    if not may_read_code(ctx.caller.principal, org, project.slug):
        raise ToolRefused(
            f"the person was not added to the project {project.name}: its code is read by its members only"
        )
    row = (
        await ctx.session.execute(
            select(Connector).where(Connector.project_id == project.id, Connector.kind == KIND)
        )
    ).scalar_one_or_none()
    configurations = _configurations(row, project) if row is not None else {}
    if row is None or not configurations:
        raise ToolRefused(f"the project {project.name} has no source control connected: its code is not read")
    name = _chosen(configurations, arguments.get("repository"))
    adapter = None
    try:
        async with asyncio.timeout(get_settings().connector_test_timeout_s):
            adapter = await adapter_of(ctx.session, project, row, configurations[name])
            if "read_code" not in getattr(adapter, "capabilities", frozenset()):
                raise ToolRefused(f"the source control of {project.name} does not let its code be read")
            where = {
                "project": f"{org}:{project.slug}",
                "project_name": project.name,
                "repository": name,
                "repositories": list(configurations),
                "console_url": f"{ctx.console}/p/{project.slug}",
            }
            yield cast("CodeReader", adapter), name, where
    except TimeoutError as error:
        raise ToolRefused(f"the source control of {project.name} did not answer in time") from error
    except (AdapterError, ApiError, httpx.HTTPError) as error:
        raise ToolRefused(
            f"the source control of {project.name} refused the read: {redact(str(error))[:300]}"
        ) from error
    finally:
        client = getattr(adapter, "client", None)
        if client is not None:
            with contextlib.suppress(Exception):
                await client.aclose()


def _others(where: dict[str, Any]) -> str:
    others = [n for n in where["repositories"] if n != where["repository"]]
    return f"\n(The project's other repositories: {', '.join(others)}.)" if others else ""


async def _search_code(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    text = arguments.get("query")
    if not isinstance(text, str) or not text.strip():
        raise ToolRefused("argument `query` missing: the text to find")
    path = _clean_path(arguments.get("path"))
    async with _opened(ctx, arguments) as (code, name, where):
        if "search_code" not in code.capabilities:
            raise ToolRefused(
                f"the source control of {name} has no code search: list its directories and read its files"
            )
        try:
            matches = await code.search_code(name, text.strip()[:200], path)
        except CodeNotIndexed as unindexed:
            return _not_indexed(name, text, path, unindexed) + _others(where), {**where, "files": 0}
    lines = []
    for match in matches[:SEARCH_FILES]:
        lines.append(f"- {match.path}")
        lines += [f"    {redact(e)[:EXCERPT_CHARS].strip()}" for e in match.excerpts[:EXCERPTS]]
    head = f"{len(matches)} file(s) of {name} (default branch) hold this text"
    if len(matches) > SEARCH_FILES:
        head += f", the first {SEARCH_FILES} below"
    if not matches:
        head += ". The forge's index may lag or leave files out: list the directories before you conclude"
    return "\n".join([f"{head}:", *lines]) + _others(where), {**where, "files": len(matches)}


def _not_indexed(name: str, text: str, path: str, unindexed: CodeNotIndexed) -> str:
    """What a search says when the forge does not index the repository: the contents were not searched; the
    files whose path holds a word of the text come first, then the others, so one read can follow."""
    words = {w for w in re.split(r"[^0-9a-z]+", text.lower()) if len(w) >= 3}
    named = [p for p in unindexed.paths if any(w in p.lower() for w in words)]
    first = set(named)
    rest = [p for p in unindexed.paths if p not in first]
    lines = [
        f"The forge does not index {name} for code search: its contents were NOT searched, and no answer "
        "here means the text is absent. Read the files that may hold it."
    ]
    if named:
        lines += [f"{len(named)} file(s) whose path holds a word you searched:"]
        lines += [f"- {p}" for p in named[:SEARCH_FILES]]
    shown = rest[: max(0, LIST_ENTRIES - min(len(named), SEARCH_FILES))]
    where = f"under `{path}`" if path else "of the default branch"
    lines += [f"The {len(unindexed.paths)} file(s) {where}:" if not named else "The other files:"]
    lines += [f"- {p}" for p in shown]
    if len(rest) > len(shown) or unindexed.truncated:
        lines.append("and more: list a directory to see the rest")
    return "\n".join(lines)


async def _list_code(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    path = _clean_path(arguments.get("path"))
    async with _opened(ctx, arguments) as (code, name, where):
        entries = await code.list_code(name, path)
    if entries is None:
        raise ToolRefused(f"`{path or '/'}` is not a directory of {name} on its default branch")
    ordered = sorted(entries, key=lambda e: (not e.directory, e.path))
    lines = [f"- {e.path}{'/' if e.directory else ''}" for e in ordered[:LIST_ENTRIES]]
    if len(ordered) > LIST_ENTRIES:
        lines.append(f"and {len(ordered) - LIST_ENTRIES} more")
    head = f"{len(ordered)} entries in `{path or '/'}` of {name} (default branch):"
    return "\n".join([head, *lines]) + _others(where), {**where, "path": path}


def _line(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _numbered_lines(text: str, first: int, last: int | None) -> tuple[str, int, int]:
    """The lines from `first` with their numbers, under the two limits; the last one shown, and how many."""
    lines = text.splitlines()
    shown: list[str] = []
    size = 0
    for number, line in enumerate(lines[first - 1 : last], start=first):
        numbered = f"{number}: {line}"[:2000]
        size += len(numbered) + 1
        if len(shown) == READ_LINES or (shown and size > READ_CHARS):
            break
        shown.append(numbered)
    return "\n".join(shown), first + len(shown) - 1, len(lines)


async def _read_code(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    path = _clean_path(arguments.get("path"))
    if not path:
        raise ToolRefused("argument `path` missing: a file of the repository")
    async with _opened(ctx, arguments) as (code, name, where):
        found = await code.read_code(name, path)
    if found is None:
        raise ToolRefused(f"`{path}` is not a file of {name} on its default branch")
    if found.text is None:
        raise ToolRefused(f"`{path}` of {name} is not a text file, or is too large to be read here")
    first = _line(arguments.get("start_line")) or 1
    body, last, total = _numbered_lines(redact(found.text), first, _line(arguments.get("end_line")))
    head = f"`{path}` of {name} (default branch), lines {first} to {last} of {total}"
    if not body:
        head = f"`{path}` of {name} (default branch) has {total} lines: none from line {first}"
    elif last < total:
        head += f"; read on with `start_line` {last + 1}"
    return f"{head}:\n{body}", {**where, "path": path, "url": found.url}


def tools(project: dict[str, Any]) -> list[Tool]:
    """The three readers; `project` is the door's own schema of that argument."""
    place = {
        **project,
        "repository": {
            "type": "string",
            "maxLength": 200,
            "description": "One of the project's repositories; left out, its primary one.",
        },
    }

    def schema(required: list[str], **properties: Any) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {**place, **properties},
            "required": [*(["project"] if project else []), *required],
            "additionalProperties": False,
        }

    path = {"type": "string", "maxLength": 500}
    line = {"type": "integer", "minimum": 1}
    return [
        Tool(
            "search_code",
            "Search a project's code",
            "Find a text (an identifier, a route, a message) in the code of a project's repository, on its "
            "default branch. Returns the files and excerpts; read a file before you state what it does.",
            schema(
                ["query"],
                query={"type": "string", "minLength": 1, "maxLength": 200},
                path={**path, "description": "Only under this directory."},
            ),
            False,
            _search_code,
        ),
        Tool(
            "list_code",
            "List a directory of a project's code",
            "List one directory of a project's repository, on its default branch.",
            schema([], path={**path, "description": "A directory; left out, the root."}),
            False,
            _list_code,
        ),
        Tool(
            "read_code",
            "Read a file of a project's code",
            f"Read a file of a project's repository, on its default branch, with its line numbers, at most "
            f"{READ_LINES} lines at a time.",
            schema(["path"], path=path, start_line=line, end_line=line),
            False,
            _read_code,
        ),
    ]
