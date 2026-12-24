# SPDX-License-Identifier: Apache-2.0
"""What runs in a person's name, through the MCP door (ADR 0348 §8, S105-07): `list_my_automations`,
`pause_my_automation` and `resume_my_automation`.

The same list and the same gestures as the console's (`services.space_automations`, the routes under
`/orgs/{org}/me/space/automations`): the person's scheduled recipes, task subscriptions and event rules, each
with its trigger as a sentence, its last and next run, its month's spend and its state, and the kind's own
switch to pause or resume one. Deleting one stays in the console: it ends a delegation and cannot be undone.

They are announced on the root door only, to a token that is not bound to a project (a person's space belongs
to no project, ADR 0030 point 3), as a person's artifacts are (`artifact_tools.personal`). An external agent
has them only when its version names them in full (`Tool.named_only`). Listing needs `mcp:read`; a pause or a
resume is a write (`mcp:write`), the person's own, which every member of an organisation may make in their own
space."""

from __future__ import annotations

from typing import Any

from ..deps import Page
from ..errors import ApiError
from ..keyset import position_page
from ..rbac import Permission
from ..schemas.spaces import SpaceAutomation
from ..services import space_automations
from .artifact_tools import personal
from .fence import as_data, one_line
from .tools import Context, Tool, ToolRefused, _limit

LIST_NAME = "list_my_automations"
PAUSE_NAME = "pause_my_automation"
RESUME_NAME = "resume_my_automation"
STATES = ("active", "paused", "failing", "stopped")
#: The longest title a line shows; the structured content holds it whole.
LISTED_CHARS = 100


def _organisation(ctx: Context, arguments: dict[str, Any]) -> str:
    """The organisation named, or the caller's only one."""
    orgs = sorted(ctx.caller.principal.org_roles)
    named = arguments.get("org")
    if named is not None:
        if not isinstance(named, str) or named not in orgs:
            raise ToolRefused(f"argument `org`: one of your organisations ({', '.join(orgs) or 'none'})")
        return named
    if not orgs:
        raise ToolRefused("you belong to no organisation: nothing runs in your name")
    if len(orgs) != 1:
        raise ToolRefused(f"argument `org` missing: you belong to several organisations ({', '.join(orgs)})")
    return orgs[0]


async def _space(ctx: Context, arguments: dict[str, Any]) -> space_automations.Space:
    space = await space_automations.space_of(ctx.session, ctx.caller.principal, _organisation(ctx, arguments))
    ctx.target_org_id = space.organisation.id
    return space


def _line(row: SpaceAutomation) -> str:
    last = f"last {row.last_run.outcome} {row.last_run.at:%Y-%m-%d %H:%M}Z" if row.last_run else "never ran"
    following = f", next {row.next_run_at:%Y-%m-%d %H:%M}Z" if row.next_run_at else ""
    detail = f" ({one_line(row.state_detail, LISTED_CHARS)})" if row.state_detail else ""
    return (
        f"- {one_line(row.title, LISTED_CHARS)} — id `{row.id}` — {row.state}{detail} — "
        f"{one_line(row.trigger, 2 * LISTED_CHARS)} — {last}{following} — "
        f"{row.month_spent_usd:.2f} USD this month"
    )


async def _list(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    kind, state = arguments.get("kind"), arguments.get("state")
    if kind is not None and kind not in space_automations.KINDS:
        raise ToolRefused(f"argument `kind` is one of {', '.join(space_automations.KINDS)}")
    if state is not None and state not in STATES:
        raise ToolRefused(f"argument `state` is one of {', '.join(STATES)}")
    cursor = arguments.get("cursor")
    if cursor is not None and (not isinstance(cursor, str) or not cursor):
        raise ToolRefused("argument `cursor` is the `next_cursor` of a previous answer")
    space = await _space(ctx, arguments)
    rows = [
        row
        for row in (await space_automations.automations_of(ctx.session, space)).automations
        if (kind is None or row.kind == kind) and (state is None or row.state == state)
    ]
    try:
        window, meta = position_page(rows, Page(cursor=cursor, limit=_limit(arguments)))
    except ApiError as error:
        raise ToolRefused("unknown `cursor`: start again without one") from error
    text = f"{len(window)} thing(s) that run in your name in {space.organisation.slug}."
    if window:
        text += f" Pause one with {PAUSE_NAME} and its id, resume it with {RESUME_NAME}.\n"
        text += as_data("\n".join(_line(row) for row in window), tag="automations")
    if meta.next_cursor:
        text += f"\n[more: call {LIST_NAME} with cursor `{meta.next_cursor}`]"
    structured = {
        "org": space.organisation.slug,
        "automations": [row.model_dump(mode="json") for row in window],
        "next_cursor": meta.next_cursor,
    }
    return text, structured


async def _switch(ctx: Context, arguments: dict[str, Any], *, on: bool) -> tuple[str, Any]:
    reference = arguments.get("id")
    if not isinstance(reference, str) or not reference:
        raise ToolRefused(f"argument `id` missing: a row's id, as {LIST_NAME} gives them")
    space = await _space(ctx, arguments)
    gesture = space_automations.resume if on else space_automations.pause
    try:
        async with ctx.session.begin_nested():
            row = await gesture(ctx.session, ctx.caller.principal, space, reference)
    except ApiError as error:
        if error.status_code == 404:
            raise ToolRefused(
                f"`{reference[:140]}` is not one of the things that run in your name"
            ) from error
        if error.status_code == 409:
            raise ToolRefused(error.detail or error.title) from error
        raise
    done = (
        "resumed: it fires again at its next trigger" if on else "paused: nothing of it fires until resumed"
    )
    return f"`{row.id}` {done}.\n{as_data(_line(row), tag='automation')}", row.model_dump(mode="json")


async def _pause(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    return await _switch(ctx, arguments, on=False)


async def _resume(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    return await _switch(ctx, arguments, on=True)


_ORG = {
    "type": "string",
    "maxLength": 120,
    "description": "Your organisation's slug; needed if you have several.",
}
_ID = {"type": "string", "maxLength": 140, "description": f"The row's `id`, as {LIST_NAME} gives it."}


def _list_tool() -> Tool:
    return Tool(
        LIST_NAME,
        "List what runs in your name",
        "List everything that runs in your name in an organisation, as one list: your scheduled recipes "
        "(artifacts made again on a schedule), your subscriptions to an assistant's tasks and your event "
        "rules. Each with its trigger as a sentence, its last run and its next one, what it spent this month "
        "and its state (`active`, `paused`, `failing`, `stopped`). `kind` and `state` keep some; a "
        f"`next_cursor` continues the list. Pause one with {PAUSE_NAME}, resume it with {RESUME_NAME}; "
        "deleting one is done in the console.",
        {
            "type": "object",
            "properties": {
                "org": _ORG,
                "kind": {"type": "string", "enum": list(space_automations.KINDS)},
                "state": {"type": "string", "enum": list(STATES)},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                "cursor": {"type": "string", "maxLength": 500},
            },
            "additionalProperties": False,
        },
        False,
        _list,
        named_only=True,
    )


def _switch_tool(name: str, title: str, description: str, execute: Any) -> Tool:
    return Tool(
        name,
        title,
        description,
        {
            "type": "object",
            "properties": {"org": _ORG, "id": _ID},
            "required": ["id"],
            "additionalProperties": False,
        },
        True,
        execute,
        # Every member pauses and resumes what runs in their own name: the organisation role is not asked
        # for more than membership (ADR 0348 §4).
        needs=Permission.MEMBER_READ,
        named_only=True,
        org_level=True,
    )


def space_tools(ctx: Context) -> list[Tool]:
    """The three tools, where the door serves a person's own things (`artifact_tools.personal`); none
    elsewhere."""
    if not personal(ctx):
        return []
    return [
        _list_tool(),
        _switch_tool(
            PAUSE_NAME,
            "Pause something that runs in your name",
            f"Pause one row of {LIST_NAME} by its `id`: nothing of it fires until it is resumed (a run "
            "already started goes on). Pausing a paused row changes nothing. A `stopped` row cannot be "
            "paused.",
            _pause,
        ),
        _switch_tool(
            RESUME_NAME,
            "Resume something that runs in your name",
            f"Resume one row of {LIST_NAME} by its `id`: it fires again at its next trigger; a fire missed "
            "while it was paused is not caught up. Resuming an active row changes nothing. A `stopped` row "
            "cannot be resumed: it can only be deleted, in the console.",
            _resume,
        ),
    ]
