# SPDX-License-Identifier: Apache-2.0
"""An action's call is judged as it leaves, not only as it was proposed (extends ADR 0034, 0035 and 0250).

An action is judged when it is proposed, before any of its effects has returned, and its templates are filled
in again when each effect runs. The call that leaves may then differ from the call that was judged. So:

- `target`: a call's connector and operation are known when it is proposed, or it is refused, since nobody
  could read what they approve. Arguments that cite a result to come need a person (`actions.action_policy`).
- `refuse_what_nobody_released`: at the call, compensations included, the policy is read on the real
  connector, operation and arguments. One that needs a person leaves only if a person released the action, and
  only for the connector and the operation they could read.

What an agent wrote is not a template at all (`effects.AS_WRITTEN`): its call leaves as the grants' limits and
the approval conditions judged it. A file (`effects.FILES`, ADR 0395) leaves only when a person released the
action, and only as the reference that action holds.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Action, OrgConnector, Project
from .action_identity import person_only, released_by_permit, releasing_approver
from .action_sends import certain_text, cites_a_result
from .catalogue_rights import chosen_instance, instance_meant


def calls_of(effects: list[dict[str, Any]]) -> Iterator[tuple[dict[str, Any], bool]]:
    """Every connector call an action declares, its compensations' included, and whether its `with` is data
    (`effects.AS_WRITTEN`)."""
    from ..effects import is_as_written

    for spec in effects:
        for call, written in ((spec, is_as_written(spec)), (spec.get("compensate") or {}, False)):
            if call.get("effect") == "connector.call":
                yield dict(call), written


def target(call: dict[str, Any], params: dict[str, Any], *, written: bool = False) -> tuple[str, str] | None:
    """The connector and the operation a call names, as anybody can read them before it leaves; None when a
    template leaves either open. `written`: the call is data and holds no template."""
    if written:
        return str(call.get("connector", "")), str(call.get("operation", ""))
    connector = certain_text(str(call.get("connector", "")), params)
    operation = certain_text(str(call.get("operation", "")), params)
    return (connector, operation) if connector is not None and operation is not None else None


def why_open(call: dict[str, Any]) -> str:
    """Why `target` cannot tell, and what to write instead, for whoever proposed the action."""
    if cites_a_result([call.get("connector"), call.get("operation")]):
        return (
            "the connector and the operation of a call are known when it is proposed, "
            "never taken from a result"
        )
    return (
        "an effect knows only the action's `params`: put the value there, such as `connector: "
        '"{{ fields.connector }}"`, and write `{{ params.connector }}` in the effect'
    )


async def refuse_what_nobody_released(
    session: AsyncSession,
    project: Project,
    action: Action,
    connector: str,
    operation: str,
    arguments: dict[str, Any],
    *,
    instance: OrgConnector,
    files: dict[str, Any] | None = None,
) -> None:
    """`EffectRefused` when nobody released THIS call, given as it leaves. `instance`: the one it reaches,
    whatever else the project calls by that name (ADR 0393). `files`: its file references, by argument."""
    from ..effects import FILES, EffectRefused
    from .action_outputs import of_a_call
    from .apps.personal import released_at_the_call
    from .connectors import policy_for_call

    # `after_person` is `approval` here but for the action a person's decision released (ADR 0391 point 7):
    # one that nobody released, and one the policy approved before the rule was tightened, do not leave.
    permitted = released_by_permit(action)
    policy, why = await policy_for_call(
        session, project, connector, operation, arguments, chosen=instance.id, by_transition=permitted
    )
    if policy == "forbidden":
        raise EffectRefused(f"{connector}/{operation} is forbidden to this project, or unknown")
    if releasing_approver(action) is None:
        if files and policy == "allowed":
            raise EffectRefused(f"{connector}/{operation} carries a file, and nobody approved it")
        if policy != "allowed":
            matched = f": {why['level']}'s approval condition matches at {why['path']}" if why else ""
            raise EffectRefused(
                f"{connector}/{operation} needs an approval in this project{matched}, and nobody approved it"
            )
        return
    # The person decided on the step, not on this call: what raises the policy raises it still.
    if (
        permitted
        and (policy not in ("allowed", "after_person") or person_only(instance))
        # A personal app's press is its person's own approval of what they were shown (ADR 0401).
        and (why or not await released_at_the_call(session, project, action, instance, operation))
    ):
        raise EffectRefused(
            f"{connector}/{operation} now needs a person who reads the action itself, and the decision "
            "on the step before it is not that: nothing is done"
        )
    params = action.params or {}
    for declared, written in calls_of(action.effects or []):
        if target(dict(declared.get("with") or {}), params, written=written) != (connector, operation):
            continue
        held = (declared.get("with") or {}).get("arguments")
        approved = of_a_call(held if isinstance(held, dict) else {}, declared.get(FILES) or [])
        if approved != (files or {}):
            continue
        chosen = chosen_instance(declared, action.origin, action.proposed_by)
        meant = await instance_meant(session, project, connector, chosen)
        if meant is not None and meant.id == instance.id:
            return
    raise EffectRefused(
        f"{connector}/{operation} is not a call the approver of this action could read: nothing is done"
    )
