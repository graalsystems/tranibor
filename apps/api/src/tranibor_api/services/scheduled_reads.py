# SPDX-License-Identifier: Apache-2.0
"""Which reads a run its schedule started may not make (S108-02, ADR 0356 points 1 to 3). The one judge.

A schedule is unattended for up to ninety days, so two things count there that a discussion and a run its
owner starts by hand do not (ADR 0282): an operation the organisation's policy, narrowed by the project,
`forbidden` (`forbidden_by_policy`), and a connector an administrator keeps off schedules
(`org_connectors.scheduled_reads` false, `connector_off_schedule`). Only a READ made in the person's name is
judged: a connector with no person's mode is reached through an administrator's grant (ADR 0334 §10,
`recipe_tools.needs_a_grant`), which is a decision on that very operation and stands; a write is proposed in
the run's batch and confirmed by its owner.

Asked at the agreement (`automation_delegations`), at the schedule and its window (`make_again`), at every
call of a scheduled run (`task_reads`), in what that run is offered (`recipe_tools.reach_of_run`) and by the
automation's page (`automations`).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ConnectorOperation, Organization, OrgConnector, Project, User
from ..errors import ApiError
from ..schemas.delegations import ScheduleRefusedRead
from .connectors import policy_for_project
from .spaces import space_of

#: The refusal of an agreement or a schedule that needs a read a scheduled run cannot make (409).
NOT_ON_SCHEDULE: Final = "not_on_schedule"
FORBIDDEN_BY_POLICY: Final = "forbidden_by_policy"
CONNECTOR_OFF_SCHEDULE: Final = "connector_off_schedule"

_Code = Literal["forbidden_by_policy", "connector_off_schedule"]


def _refused_read(connector: str, operation: str, code: _Code) -> ScheduleRefusedRead:
    why = (
        f"Your organisation's policy forbids `{operation}` of `{connector}`."
        if code == FORBIDDEN_BY_POLICY
        else f"An administrator keeps `{connector}` off schedules."
    )
    return ScheduleRefusedRead(
        connector=connector,
        operation=operation,
        code=code,
        sentence=f"{why} A scheduled run does not make this read, a run you start by hand does.",
    )


async def refused_reads(
    session: AsyncSession, project: Project, names: Iterable[str]
) -> list[ScheduleRefusedRead]:
    """Of `names` (`connector__operation`), the reads a scheduled run of `project` (its owner's personal
    space) may not make, by name. A write, a name that is no operation of a connector opened to Ask, and a
    read that stands on a grant are none of them."""
    from .ask_sources import reach_identity

    refused: list[ScheduleRefusedRead] = []
    for name in sorted(set(names)):
        connector_name, _, operation = name.partition("__")
        row = (
            await session.execute(
                select(OrgConnector, ConnectorOperation.access)
                .join(ConnectorOperation, ConnectorOperation.connector_id == OrgConnector.id)
                .where(
                    OrgConnector.org_id == project.org_id,
                    OrgConnector.name == connector_name,
                    ConnectorOperation.name == operation,
                )
            )
        ).one_or_none()
        if row is None:
            continue
        connector, access = row
        if access == "write" or not connector.offered_to_ask or reach_identity(connector) is None:
            continue
        if not connector.scheduled_reads:
            refused.append(_refused_read(connector_name, operation, "connector_off_schedule"))
        elif (
            await policy_for_project(session, project, connector_name, operation, as_ask=True) == "forbidden"
        ):
            refused.append(_refused_read(connector_name, operation, "forbidden_by_policy"))
    return refused


async def refused_for_owner(
    session: AsyncSession, organisation: Organization, owner: User, names: Iterable[str]
) -> list[ScheduleRefusedRead]:
    """`refused_reads` from the owner's personal space, where their automations run; none without one (its
    runs are refused for that)."""
    try:
        space = await space_of(session, organisation, owner)
    except ApiError:  # no member any more: their space is frozen, and refuses every run itself
        return []
    return await refused_reads(session, space, names)


def summary(refused: list[ScheduleRefusedRead]) -> str:
    """One sentence naming every read a schedule cannot make, why, and what to do."""
    said = ", ".join(
        f"`{one.operation}` of `{one.connector}` "
        + ("(forbidden by the policy)" if one.code == FORBIDDEN_BY_POLICY else "(kept off schedules)")
        for one in refused
    )
    return (
        f"a scheduled run cannot make these reads: {said}. A run you start by hand does; to schedule it, "
        "ask an administrator to allow them"
    )


def not_on_schedule(refused: list[ScheduleRefusedRead]) -> ApiError:
    """409 `not_on_schedule`, naming each operation and why (`refused_reads` in the body)."""
    return ApiError(
        409,
        "Conflict",
        summary(refused),
        extra={"code": NOT_ON_SCHEDULE, "refused_reads": [one.model_dump(mode="json") for one in refused]},
    )
