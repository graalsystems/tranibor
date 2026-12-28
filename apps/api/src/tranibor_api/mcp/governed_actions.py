# SPDX-License-Identifier: Apache-2.0
"""The governed actions (ADR 0035) as the MCP door shows them (S100-06): read, never decided here.

A platform step's action waits in its own table, not among the requests put to a person: the door's work item
said `pending_decision: null` while the ticket stood still on an approval, and an action that failed left no
word of why. These three reads put them beside the requests: a work item's actions, the actions that wait in
the caller's projects, and those that wait for the caller.

Deciding one takes a person's recent session (ADR 0030, ADR 0035): every entry carries the console page where
that is done, and no tool of the door does it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from ..db.models import Action, ActionEffect, Project, WorkItem
from ..knowledge.marked import readable_ids
from ..services.ended_actions import ended_ids

if TYPE_CHECKING:
    from .tools import Context

KIND = "governed_action"
WAITING = "pending_approval"
#: The actions of a work item shown, newest first: a transition proposes one per attempt.
SHOWN = 10
#: The waiting actions listed over the caller's projects, oldest first.
LISTED = 100


def _link(ctx: Context, project: Project, action: Action) -> str:
    from .tools import _url

    return _url(ctx, project, f"/actions/{action.id}")


async def actions_of(ctx: Context, item: WorkItem, project: Project) -> list[dict[str, Any]]:
    """The work item's latest actions: where each stands, what failed and why. The caller reads the work item
    already (`tools._work_item`)."""
    rows = list(
        (
            await ctx.session.execute(
                select(Action)
                .where(Action.work_item_id == item.id)
                .order_by(Action.created_at.desc(), Action.id.desc())
                .limit(SHOWN)
            )
        ).scalars()
    )
    if not rows:
        return []
    over = await ended_ids(ctx.session, rows)
    effects: dict[str, list[dict[str, Any]]] = {}
    for effect in (
        await ctx.session.execute(
            select(ActionEffect)
            .where(ActionEffect.action_id.in_([a.id for a in rows]))
            .order_by(ActionEffect.position)
        )
    ).scalars():
        effects.setdefault(effect.action_id, []).append(
            {"effect": effect.effect, "status": effect.status, "error": effect.error}
        )
    return [
        {
            "action": action.id,
            "kind": action.kind,
            "title": action.title,
            "status": action.status,
            "waiting_for_approval": action.status == WAITING and action.id not in over,
            "error": action.error,
            "effects": effects.get(action.id, []),
            "created_at": action.created_at.isoformat(),
            "console_url": _link(ctx, project, action),
        }
        for action in rows
    ]


async def _for_me(ctx: Context) -> list[Any]:
    """What the caller may approve now. Read at the call: the actions' service reaches the broker, which the
    door never imports (ADR 0105, `tests/licences/test_mcp_gateway_boundary.py`)."""
    from ..services.my_pending import governed_actions

    mine, _ = await governed_actions(ctx.session, ctx.caller.principal, None, None)
    return mine


async def waiting_in(ctx: Context, projects: list[tuple[Project, str]]) -> list[dict[str, Any]]:
    """The actions waiting for an approval in these projects, in the shape `list_pending_decisions` gives a
    request; `can_decide` says whether the caller is one of the approvers."""
    from .tools import _name

    by_project = {project.id: (project, org) for project, org in projects}
    if not by_project:
        return []
    rows = (
        await ctx.session.execute(
            select(Action, WorkItem)
            .outerjoin(WorkItem, Action.work_item_id == WorkItem.id)
            .where(Action.project_id.in_(list(by_project)), Action.status == WAITING)
            .order_by(Action.created_at, Action.id)
            .limit(LISTED)
        )
    ).all()
    if not rows:
        return []
    principal = ctx.caller.principal
    seen: set[str] = set()
    for org_id in sorted({by_project[a.project_id][0].org_id for a, _ in rows}):
        items = [i for a, i in rows if i is not None and by_project[a.project_id][0].org_id == org_id]
        seen |= await readable_ids(ctx.session, principal, items, org_id)
    decidable = {entry.id for entry in await _for_me(ctx)}
    over = await ended_ids(ctx.session, [action for action, _ in rows])
    waiting = []
    for action, item in rows:
        if item is not None and item.id not in seen:
            continue  # the action is the run's content (ADR 0114)
        if action.id in over:
            continue  # its work item or its project is over: nobody may approve it (S100-17)
        project, org = by_project[action.project_id]
        waiting.append(
            {
                "project": _name(org, project),
                "key": item.tracker_key if item is not None else None,
                "title": action.title,
                "kind": KIND,
                "question": f"Approve this action? {action.title}",
                "requested_at": action.created_at.isoformat(),
                "can_decide": action.id in decidable,
                "decision_url": _link(ctx, project, action),
            }
        )
    return waiting


async def waiting_for_me(ctx: Context, *, work_item_id: str | None = None) -> list[dict[str, Any]]:
    """The actions the caller is asked to approve, in the shape `get_pending_decision` lists a request."""
    from .tools import _name

    mine = await _for_me(ctx)
    if not mine:
        return []
    rows = (
        await ctx.session.execute(
            select(Action, Project, WorkItem)
            .join(Project, Action.project_id == Project.id)
            .outerjoin(WorkItem, Action.work_item_id == WorkItem.id)
            .where(Action.id.in_([entry.id for entry in mine]))
            .order_by(Action.created_at, Action.id)
        )
    ).all()
    org_of = {entry.id: entry.where.org or "" for entry in mine}
    return [
        {
            "action": action.id,
            "work_item": item.id if item is not None else None,
            "key": item.tracker_key if item is not None else None,
            "project": _name(org_of[action.id], project),
            "project_name": project.name,
            "title": action.title,
            "kind": KIND,
            "question": action.justification or f"Approve this action? {action.title}",
            "due_at": None,
            "drafted": False,
            "decision_url": _link(ctx, project, action),
        }
        for action, project, item in rows
        if (work_item_id is None or action.work_item_id == work_item_id)
        and (ctx.project is None or project.id == ctx.project.id)
    ]
