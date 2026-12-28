# SPDX-License-Identifier: Apache-2.0
"""An approval with changed arguments (ADR 0251 §5, S90-17).

An approver who finds one wrong argument in a call an agent proposed may approve the call with that
argument changed, instead of rejecting it and waiting for the agent to propose again. The changed call is
checked as a new call of that run would be: the operation's input schema and every level's constraint
(ADR 0128). Whoever changes the arguments writes the call that will run, so separation of duties (ADR 0035)
applies to them: their decision counts as one approval and another approver must approve the changed call.
An action whose rule asks for one approval cannot be approved with changes; the approver rejects with a
message and the agent proposes again.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ActionOrigin

from ..db.models import Action, Project, Run
from ..effects import AS_WRITTEN
from ..errors import ApiError, conflict, unprocessable
from .catalogue_rights import INSTANCE_KEY

#: What an approver reads when the rule leaves nobody to confirm a change.
ONE_APPROVAL = (
    "this action needs one approval, so nobody would confirm a change: reject it with a message;"
    " the agent reads it and proposes again"
)


def arguments_problem(refusal: Exception) -> ApiError:
    """The 400 for arguments the broker refuses: a call outside a grant (S60-06) names the level and the JSON
    path in a problem of its own, `arguments_outside_grant`; the schema's refusal stays plain."""
    from .broker import ArgumentsOutsideGrant

    if isinstance(refusal, ArgumentsOutsideGrant):
        return ApiError(
            status.HTTP_400_BAD_REQUEST,
            "Arguments outside the grant",
            str(refusal),
            type_=refusal.code,
            errors=[
                {
                    "code": refusal.code,
                    "loc": ["body", *refusal.path.strip("/").split("/")],
                    "msg": str(refusal),
                }
            ],
            extra={"code": refusal.code, "level": refusal.level, "path": refusal.path},
        )
    return ApiError(status.HTTP_400_BAD_REQUEST, "Arguments refused", str(refusal))


def since_the_last_change(decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The decisions about the call as it now stands: those from the last change of its arguments on. An
    approval given to the call before it was changed approved another call."""
    last = max((i for i, d in enumerate(decisions) if d.get("arguments") is not None), default=0)
    return decisions[last:]


async def changed_call(
    session: AsyncSession,
    project: Project,
    action: Action,
    arguments: dict[str, Any],
    minimum: int,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """What a decision that changes the call's arguments records: the decision's own entry fields (the new
    arguments and those they replace), the action's effects and its params with the new arguments. Refused
    when the action is not a run's tool call, when nobody would confirm the change, and when the changed call
    leaves what the run may call (400, as the call itself would be)."""
    if action.origin != ActionOrigin.TOOL.value or not action.run_id:
        raise unprocessable(
            "only a call an agent's run proposed can be approved with changes; a workflow's action renders"
            " its parameters from its work item: change the work item"
        )
    if minimum < 2:  # the changer's approval and someone else's
        raise unprocessable(ONE_APPROVAL)
    effects = deepcopy(action.effects or [])
    calls = [e for e in effects if e.get("effect") == "connector.call"]
    if len(calls) != 1:
        raise unprocessable("only an action of one call can be approved with changes")
    target = calls[0].setdefault("with", {})
    chosen = calls[0].get(INSTANCE_KEY)
    original = target.get("arguments") or {}
    if arguments == original:
        raise unprocessable("the arguments are unchanged: approve without `arguments`")
    tool = await _tool_of_run(session, project, action.run_id, target, chosen)
    from .broker import ArgumentsRefused, check_arguments, without_confirm

    arguments = without_confirm(tool, arguments)  # ADR 0290: the confirm argument is the platform's
    try:
        check_arguments(tool, arguments)
    except ArgumentsRefused as refusal:
        raise arguments_problem(refusal) from refusal
    target["arguments"] = arguments
    calls[0][AS_WRITTEN] = True  # checked as they are, so sent as they are
    params = {**(action.params or {}), "arguments": arguments}
    return {"arguments": arguments, "replaces": original}, effects, params


async def _tool_of_run(
    session: AsyncSession, project: Project, run_id: str, call: dict[str, Any], chosen: str | None = None
) -> Any:
    """The broker's tool the run reaches for this call, with its constraints as they stand now."""
    from .agent_reach import spec_of_run, tool_reach

    run = await session.get(Run, run_id)
    if run is None:
        raise conflict("the run that proposed this call is gone: reject it with a message instead")

    async def no_extensions(*_: Any) -> dict[str, Any]:
        return {}

    reach = await tool_reach(
        session, run, project, await spec_of_run(session, run, project), list_extensions=no_extensions
    )
    for tool in reach.brokered.values():
        if (
            tool.connector.name == call.get("connector")
            and tool.operation.name == call.get("operation")
            and (chosen is None or tool.connector.id == chosen)
        ):
            return tool
    raise conflict(
        f"the run no longer reaches {call.get('connector')}.{call.get('operation')}: reject it with a message"
    )


__all__ = ["ONE_APPROVAL", "arguments_problem", "changed_call", "since_the_last_change"]
