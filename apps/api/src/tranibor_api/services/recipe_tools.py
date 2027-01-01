# SPDX-License-Identifier: Apache-2.0
"""The tools a recipe's script calls (ADR 0334 §1, §2, §8; S102-02).

A make (ADR 0309 §5) whose work item's fields name `tools` (`tranibor_core.make.RecipeTool`) is a **recipe
run**: its job step in the `make` image is offered tool scripts by the orchestrator (`tools.scripts`), its
runner serves the tool bridge on a Unix socket for the script, and this module decides, for the API, what
the run reaches:

- **Exactly the named operations its initiator may call in Ask** (ADR 0282): the connectors an administrator
  opened to Ask, every operation of them the service decides on, within the connectors' `user_groups` for
  that person (`ask_sources.person_reach`, the same selection a discussion's turn reads). Nothing else: no
  tool of the deployment catalogue, no extension, no web tool, no operation of the project's.
- **Its writes are proposed, never made by the run** (ADR 0334 §4, S102-04): a write its owner may propose in
  Ask is offered unless the organisation's policy forbids it (`forbidden`, never offered); the script's call
  of it is recorded in the run's batch (`write_batches.record`) and answered `proposed`, and the owner
  confirms the batch once the run has ended.
- **Refused at the start** (`check_at_start`, 422 `recipe_tools_refused`, one error per name) when a name is
  not in that set, so that a person learns it before anything runs; and never offered later, whatever the
  fields say: `reach_of_run` reads the set again at every listing and every call.
- **Journaled with the origin `recipe`** and the recipe's script digest, which the API computes from the
  work item's own `script` field, never from what the call sends (`RecipeRun.digest`).
- **Only where the organisation turned `automations` on** (ADR 0334 §8, S102-10, `automations_off`): off (the
  default), a make, a run again or a schedule that names tools is refused before anything starts, and a run
  started while it was on is offered nothing once it is turned off. A make without tools is unchanged.
- **At most `MAX_TOOL_CALLS` calls** per run (ADR 0334 §8), whatever the policy's own cap says.
- **As the person who started it**, by the one rule of a recipe's reads (`task_reads.acting_for_read`,
  S102-03): a run started by its owner's gesture (`person:`) calls in the identity Ask calls that connector
  in; a run its schedule started (`subscriber:`) reaches only what needs no person, else the read fails
  `identity_unavailable` and the schedule stops, never under the connector's own identity (ADR 0135 §3).
- **Or what an administrator granted its owner** (ADR 0334 §10, `automation_grants`): a read of a connector
  that answers under its own identity only, which Ask never offers. Named at the start only while a live grant
  covers it; each call checked against the grants before it leaves (`check_grant`: `grant_constraint`,
  `grant_expired`, `not_granted`) and made in the connector's own identity, by hand or on the schedule.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.automations_setting import ORG_SETTING as AUTOMATIONS_SETTING
from tranibor_core.automations_setting import automations_enabled_of
from tranibor_core.make import MAX_TOOL_CALLS, recipe_tools, tool_names

from ..db.models import Membership, Organization, OrgConnector, Project, Run, User, WorkItem
from ..errors import ApiError
from . import make_jobs, scheduled_reads
from .broker import BrokerTool, is_job_step
from .network import made_by_a_script
from .spaces import space_of

#: The origin a recipe's calls are journaled with (the ledger's `origin`, the `tool.called` event's).
ORIGIN = "recipe"
#: The problem a start that names a tool its person may not call answers, and the code of each name.
REFUSED = "recipe_tools_refused"
NOT_OFFERED = "recipe_tool_not_offered"
INVALID = "recipe_tools_invalid"
#: The refusal of a recipe that names tools where the organisation's `automations` is not `on` (ADR 0334 §8).
AUTOMATIONS_OFF = "automations_off"
#: The initiators a recipe's person is read from: the owner's gesture, or their schedule (S97-11).
_PERSON_KINDS = frozenset({"person", "subscriber"})

__all__ = [
    "AUTOMATIONS_OFF",
    "INVALID",
    "MAX_TOOL_CALLS",
    "NOT_OFFERED",
    "ORIGIN",
    "REFUSED",
    "RecipeRun",
    "call_cap",
    "check_at_start",
    "check_grant",
    "names_tools",
    "needs_a_grant",
    "owner_reach",
    "owner_space",
    "reach_of_run",
    "reach_read_once",
    "recipe_of_run",
    "refusal_of",
    "refuse_when_off",
]


@dataclass(frozen=True, slots=True)
class RecipeRun:
    """A job step of a make whose recipe names tools: the names it names, and its script's SHA-256 (hex)."""

    names: tuple[str, ...]
    digest: str


def recipe_of_run(run: Run, item: WorkItem | None) -> RecipeRun | None:
    """The recipe a run carries out, or `None` for any run that is not a `make` job step naming tools. A
    `tools` field that is not a recipe's names nothing: the run is still a recipe run, offered nothing."""
    if item is None or not is_job_step(run) or not made_by_a_script(run):
        return None
    fields = item.fields or {}
    if "tools" not in fields:
        return None
    try:
        names = tuple(tool_names(recipe_tools(fields.get("tools"))))
    except ValueError:
        names = ()
    script = fields.get("script")
    text = script if isinstance(script, str) else ""
    return RecipeRun(names, hashlib.sha256(text.encode("utf-8")).hexdigest())


def names_tools(fields: dict[str, Any]) -> bool:
    """Whether a make's fields name tools: what makes it a recipe the setting `automations` governs. An
    absent, null or empty `tools` names none, and such a make is one of before ADR 0334."""
    return bool(fields.get("tools"))


async def automations_on(session: AsyncSession, org_id: str) -> bool:
    """Whether the organisation `org_id` turned `automations` on; False for one the session does not see."""
    organisation = await session.get(Organization, org_id)
    return automations_enabled_of(organisation.settings if organisation is not None else None)


async def refuse_when_off(session: AsyncSession, org_id: str) -> None:
    """403 `automations_off` unless the organisation turned `automations` on (ADR 0334 §8): a recipe that
    names tools is refused before anything starts, with the sentence a person and the house assistant
    read."""
    if await automations_on(session, org_id):
        return
    raise ApiError(
        403,
        "Forbidden",
        f"automations are off in this organisation: a recipe may not name tools until an administrator turns "
        f"the organisation setting `{AUTOMATIONS_SETTING}` on; a make without tools still runs",
        extra={"code": AUTOMATIONS_OFF},
    )


def call_cap(cap: int, recipe: RecipeRun | None) -> int:
    """The run's cap of tool calls: the policy's, and for a recipe run never above `MAX_TOOL_CALLS` (ADR 0334
    §8)."""
    if recipe is None:
        return cap
    return min(cap, MAX_TOOL_CALLS) if cap else MAX_TOOL_CALLS


async def _person(session: AsyncSession, initiated_by: str | None, org_id: str) -> User | None:
    """The member a make's initiator names (`person:` or `subscriber:`), a member of the organisation."""
    kind, _, email = (initiated_by or "").partition(":")
    if kind not in _PERSON_KINDS or not email:
        return None
    found = await session.execute(
        select(User)
        .join(Membership, Membership.user_id == User.id)
        .where(func.lower(User.email) == email.lower(), Membership.org_id == org_id)
        .limit(1)
    )
    return found.scalar_one_or_none()


async def _reads(
    session: AsyncSession, project: Project, user_id: str | None, *, live_only: bool = True
) -> dict[str, BrokerTool]:
    """What the person reaches in Ask, every write included (the caller tells them apart), and the reads an
    administrator granted to their automations (ADR 0334 §10): the live grants only, or (`live_only=False`)
    every operation ever granted, so that a call of one revoked or expired since is refused saying so."""
    from .ask_sources import person_reach

    found, _ = await person_reach(session, project, user_id)
    for name, tool in (await _granted(session, project, user_id, live_only=live_only)).items():
        found.setdefault(name, tool)
    return found


async def _granted(
    session: AsyncSession, project: Project, user_id: str | None, *, live_only: bool
) -> dict[str, BrokerTool]:
    """The read operations granted to the person's automations, as tools of their connectors (each grantable:
    it answers under its own identity only), within the connectors' `user_groups`."""
    from . import automation_grants
    from .broker import tools_of_selection
    from .connector_persons import groups_of_user

    granted = await automation_grants.granted_names(session, project.org_id, user_id, live_only=live_only)
    if not granted:
        return {}
    connectors = {
        c.name: c
        for c in (
            await session.execute(
                select(OrgConnector).where(
                    OrgConnector.org_id == project.org_id, OrgConnector.name.in_(list(granted))
                )
            )
        ).scalars()
        if automation_grants.grantable(c) is None
    }
    if not connectors:
        return {}
    found = await tools_of_selection(
        session,
        {name: sorted(granted[name]) for name in connectors},
        project,
        bound=frozenset(connectors),
        person=await groups_of_user(session, project.org_id, user_id),
        service_decides=True,  # the grant is the administrator's decision on the operation
    )
    return {name: tool for name, tool in found.items() if not tool.is_write and not tool.needs_approval}


def needs_a_grant(tool: BrokerTool) -> bool:
    """Whether a recipe's call of `tool` stands on an administrator's grant (ADR 0334 §10): its connector has
    no person's mode, so a recipe reaches it through a grant only (Ask never offers it)."""
    from .ask_sources import reach_identity

    return reach_identity(tool.connector) is None


async def check_grant(
    session: AsyncSession, run: Run, project: Project, tool: BrokerTool, arguments: dict[str, Any]
) -> str:
    """The id of the live grant that allows this call of a recipe's run, its arguments within the grant's
    constraint; `automation_grants.GrantRefused` otherwise, before anything leaves. The grant is its owner's:
    the member the run's initiator names (`person:` by hand, `subscriber:` on the schedule)."""
    from . import automation_grants

    item = await session.get(WorkItem, run.work_item_id) if run.work_item_id else None
    person = await _person(session, item.initiated_by if item is not None else None, project.org_id)
    return await automation_grants.authorize(
        session,
        project.org_id,
        person.id if person is not None else None,
        tool.connector,
        tool.operation.name,
        arguments,
    )


def _why(name: str, found: dict[str, BrokerTool]) -> str:
    tool = found.get(name)
    if tool is None:
        return (
            f"`{name}` is not an operation its owner may call in Ask (one of a connector an administrator "
            "opened to Ask, within its groups), nor a read an administrator granted to their automations"
        )
    return (
        f"`{name}` writes, and the organisation's policy forbids it: a recipe's writes are proposed as one "
        "batch its owner confirms (ADR 0334 §4), and a forbidden operation is never proposed"
    )


async def _forbidden(session: AsyncSession, project: Project, tool: BrokerTool) -> bool:
    """A write the organisation's policy (narrowed by the project) forbids: never offered to a recipe."""
    from .connectors import policy_for_project

    name, operation = tool.connector.name, tool.operation.name
    return (
        await policy_for_project(session, project, name, operation, chosen=tool.connector.id) == "forbidden"
    )


async def _offered(session: AsyncSession, project: Project, found: dict[str, BrokerTool], name: str) -> bool:
    """Whether a recipe may name `name`: a read its owner reaches in Ask, or a write they may propose there
    that the policy does not forbid (ADR 0334 §4)."""
    tool = found.get(name)
    if tool is None:
        return False
    return not tool.is_write or not await _forbidden(session, project, tool)


#: The reaches already read inside `reach_read_once`, by space and person; `None` outside it.
_READ_ONCE: Final[ContextVar[dict[tuple[str, str], dict[str, BrokerTool]] | None]] = ContextVar(
    "owner_reach_read_once", default=None
)
#: The spaces already read inside it, by organisation and person; `None` outside it.
_SPACES_ONCE: Final[ContextVar[dict[tuple[str, str], Project] | None]] = ContextVar(
    "owner_space_read_once", default=None
)


@contextmanager
def reach_read_once() -> Iterator[None]:
    """Within it, `owner_reach` and `owner_space` read each owner's reach and space once: for a page that
    judges several automations of one owner at one instant. Never around a call that leaves, which judges the
    reach as it is then."""
    token, spaces = _READ_ONCE.set({}), _SPACES_ONCE.set({})
    try:
        yield
    finally:
        _READ_ONCE.reset(token)
        _SPACES_ONCE.reset(spaces)


async def owner_space(session: AsyncSession, organisation: Organization, user: User) -> Project:
    """`spaces.space_of`, read once per owner inside `reach_read_once`. Refused as it refuses."""
    known = _SPACES_ONCE.get()
    if known is None:
        return await space_of(session, organisation, user)
    key = (organisation.id, user.id)
    if key not in known:
        known[key] = await space_of(session, organisation, user)
    return known[key]


async def owner_reach(session: AsyncSession, space: Project, user_id: str) -> dict[str, BrokerTool]:
    """What a recipe of `user_id` may name now, writes included: what they reach in Ask from their space."""
    known = _READ_ONCE.get()
    if known is None:
        return await _reads(session, space, user_id)
    if (space.id, user_id) not in known:
        known[space.id, user_id] = await _reads(session, space, user_id)
    return dict(known[space.id, user_id])


async def refusal_of(
    session: AsyncSession, space: Project, found: dict[str, BrokerTool], name: str
) -> str | None:
    """Why a recipe may not name `name` now (the sentence `check_at_start` refuses it with), or None."""
    return None if await _offered(session, space, found, name) else _why(name, found)


async def check_at_start(session: AsyncSession, space: Project, user: User, fields: dict[str, Any]) -> None:
    """A make whose fields name `tools` starts only when each is a read its person may call in Ask, or a write
    they may propose there that the organisation's policy does not forbid (422 `recipe_tools_refused`
    otherwise, one error per name, nothing started), and only where the organisation turned `automations` on
    (403 `automations_off` otherwise, ADR 0334 §8). Fields without `tools`: nothing."""
    if "tools" not in fields:
        return
    if names_tools(fields):
        await refuse_when_off(session, space.org_id)
    try:
        names = tool_names(recipe_tools(fields["tools"]))
    except ValueError as bad:
        detail = str(bad)[:1000]
        raise ApiError(
            422,
            "Recipe tools refused",
            f"`tools` is a list of {{connector, operations}} within ADR 0334's bounds: {detail}",
            errors=[{"code": INVALID, "loc": ["fields", "tools"], "msg": detail}],
            extra={"code": REFUSED},
        ) from bad
    found = await _reads(session, space, user.id)
    refused = [name for name in names if not await _offered(session, space, found, name)]
    if refused:
        raise ApiError(
            422,
            "Recipe tools refused",
            "a recipe calls only the reads its owner may call in Ask and proposes only the writes they may "
            f"propose there; refused: {', '.join(refused)}",
            errors=[
                {"code": NOT_OFFERED, "loc": ["fields", "tools", name], "msg": _why(name, found)}
                for name in refused
            ],
            extra={"code": REFUSED},
        )


async def reach_of_run(
    session: AsyncSession, run: Run, project: Project, *, for_call: bool = False
) -> dict[str, BrokerTool] | None:
    """What a recipe run is offered (`agent_reach.tool_reach` reads it first): the reads it names that its
    initiator may call in Ask now and the writes they may propose there that the policy does not forbid,
    nothing else; `None` for any other run. A run its schedule started is not offered the reads it may not
    make (S108-02, `scheduled_reads`); `for_call` keeps them, so that the call of one is refused saying why
    (`task_reads`) rather than answered as unknown."""
    item = await session.get(WorkItem, run.work_item_id) if run.work_item_id else None
    recipe = recipe_of_run(run, item)
    if recipe is None or item is None:
        return None
    if not recipe.names or not await automations_on(session, project.org_id):
        return {}  # turned off since it started: offered nothing (ADR 0334 §8)
    person = await _person(session, item.initiated_by, project.org_id)
    found = await _reads(session, project, person.id if person is not None else None, live_only=False)
    offered = {name: found[name] for name in recipe.names if await _offered(session, project, found, name)}
    again = make_jobs.again_of(item)
    if not for_call and again is not None and again.by == make_jobs.ON_SCHEDULE:
        for one in await scheduled_reads.refused_reads(session, project, offered):
            offered.pop(f"{one.connector}__{one.operation}", None)
    return offered
