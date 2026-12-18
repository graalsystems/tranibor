# SPDX-License-Identifier: Apache-2.0
"""The house assistant writes a recipe with tools by talking, and revises it (ADR 0334 §6, S102-07).

Ask proposes a recipe as it proposes any make (`run_task`, the person confirms the card, ADR 0309 §5): its
script, and for an automation its `tools` (the operations its script calls through the tool bridge, ADR 0334
§1-2) and its `parameters` (a form, ADR 0334 §5). Three rules hold what it proposes, on top of the ones a make
already has (`make_jobs.check_proposal`: the discussion's files, the form and its values, `check_at_start`'s
reach and policy):

- **Only reads it called in this discussion** (`check_called`). Each read a recipe names, and each read a
  column of its form takes its values from (`options_from`), was called in this discussion, as the person,
  before the proposal: the assistant wrote the script from what that read answered, not from a guess about
  its shape. The evidence is the discussion's reads journal (`assistant_reads`, one line per call the
  discussion made, whatever it answered). A write is not asked for: calling one in a discussion proposes a
  real write to the person, and a recipe's writes are proposed by its runs, as one batch (ADR 0334 §4).
  Refused with `422 recipe_tools_refused`, one error per name coded `recipe_tool_not_called`.
- **A change of values is not a revision.** The values are the form's (`PUT /artifacts/{id}/recipe/params`,
  S102-05): changing one changes neither the script nor its digest and needs no make; the assistant's
  instructions say so. A revision is a change of the recipe itself, its script, its tools or its form.
- **A change of script, tools or form is the next version of the same artifact**, even when what it made is
  byte for byte the same (`revises`, read by `make_jobs`): the recipe kept beside an artifact is the one that
  made its latest version, so a revision that made the same report is still a new version carrying the new
  recipe. Values the person set in the form are kept when the revision was proposed with the values the
  previous recipe ran with (the assistant did not change them) and they still fit the new form
  (`keeps_values`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.make import TOOL_SEPARATOR, recipe_tools, tool_names
from tranibor_core.recipe_parameters import (
    Parameters,
    ParametersError,
    params_problem,
    read_parameters,
)

from ..db.models import AgentSessionRecord, AssistantRead, Organization, Project, User
from ..errors import ApiError

#: The code of a read a recipe names that its discussion never called.
NOT_CALLED: Final = "recipe_tool_not_called"

__all__ = [
    "NOT_CALLED",
    "check_recipe",
    "keeps_values",
    "revises",
    "same_recipe",
]


def _digest(script: str) -> str:
    return "sha256:" + hashlib.sha256(script.encode("utf-8")).hexdigest()


def _tools(value: Any) -> list[dict[str, Any]]:
    """The tools as a recipe keeps them, or none when they are not a recipe's."""
    try:
        return [tool.model_dump(mode="json") for tool in recipe_tools(value)]
    except ValueError:
        return []


def same_recipe(recipe: Mapping[str, Any], script: str, tools: Any, parameters: Any) -> bool:
    """Whether `recipe` (a revision's, as kept) is this script with these tools and this form: the same
    recipe, whatever its values."""
    return (
        recipe.get("script_digest") == _digest(script)
        and _tools(recipe.get("tools")) == _tools(tools)
        and (recipe.get("parameters") or None) == (parameters or None)
    )


def revises(previous: Mapping[str, Any] | None, made_by: str, fields: Mapping[str, Any]) -> bool:
    """Whether a make the discussion asked for, whose output is byte for byte `previous`'s content, is still
    the next version of that artifact: `previous` was made by another run and its recipe is not this one."""
    if not previous or previous.get("run_id") == made_by:
        return False
    script = fields.get("script")
    return not same_recipe(
        previous, script if isinstance(script, str) else "", fields.get("tools"), fields.get("parameters")
    )


def keeps_values(
    previous: Mapping[str, Any] | None, kept: Mapping[str, Any] | None, fields: Mapping[str, Any]
) -> bool:
    """Whether a revision keeps the values its owner set in the form (`kept`, the head's `recipe_params`):
    the assistant proposed the values the previous recipe ran with, so it did not change them, and the
    owner's still fit the revision's form."""
    if not previous or kept is None or fields.get("parameters") is None:
        return False
    if (fields.get("params") or {}) != (previous.get("params") or {}):
        return False
    try:
        form = read_parameters(fields.get("parameters"))
    except ParametersError:
        return False
    return params_problem(form, dict(kept)) is None


def _option_reads(parameters: Any) -> list[str]:
    """The reads the form's columns take their values from (`options_from`), in its order."""
    if parameters is None:
        return []
    try:
        form: Parameters = read_parameters(parameters)
    except ParametersError:
        return []
    names: list[str] = []
    for parameter in form.parameters:
        for column in parameter.columns:
            if column.options_from is not None:
                name = f"{column.options_from.connector}{TOOL_SEPARATOR}{column.options_from.operation}"
                if name not in names:
                    names.append(name)
    return names


async def _called(session: AsyncSession, record: AgentSessionRecord, names: list[str]) -> set[str]:
    """Which of `names` (`<connector>__<operation>`) this discussion called: its reads journal holds a line
    of the operation under the need the connector's calls are journaled under."""
    from .assistant_reads import need_of

    if not names or not record.installation_id or not record.user_id:
        return set()
    operations = {name.partition(TOOL_SEPARATOR)[2] for name in names}
    rows = await session.execute(
        select(AssistantRead.need, AssistantRead.operation).where(
            AssistantRead.installation_id == record.installation_id,
            AssistantRead.user_id == record.user_id,
            AssistantRead.conversation_id == record.id,
            AssistantRead.operation.in_(operations),
        )
    )
    journaled = {(str(need), str(operation)) for need, operation in rows.all()}
    found: set[str] = set()
    for name in names:
        connector, _, operation = name.partition(TOOL_SEPARATOR)
        if (await need_of(session, record.installation_id, connector, operation), operation) in journaled:
            found.add(name)
    return found


async def _space(session: AsyncSession, record: AgentSessionRecord) -> tuple[Project, User] | None:
    from .personal_spaces import personal_space

    organisation = await session.get(Organization, record.org_id)
    user = await session.get(User, record.user_id) if record.user_id else None
    if organisation is None or user is None:
        return None
    return await personal_space(session, organisation, user), user


async def check_called(session: AsyncSession, record: AgentSessionRecord, inputs: Mapping[str, Any]) -> None:
    """Each read the recipe names, and each read a column of its form takes its values from, was called in
    this discussion (422 `recipe_tools_refused`, one error per name coded `recipe_tool_not_called`)."""
    from .ask_sources import person_reach
    from .recipe_tools import REFUSED

    try:
        named = tool_names(recipe_tools(inputs.get("tools")))
    except ValueError:
        named = []  # refused by `check_at_start`, which runs first
    options = _option_reads(inputs.get("parameters"))
    if not named and not options:
        return
    held = await _space(session, record)
    found = (await person_reach(session, held[0], held[1].id))[0] if held is not None else {}
    # A column whose `options_from` names a write is refused where its values are asked for (S102-05).
    reads = [
        name
        for name in [*named, *(n for n in options if n not in named)]
        if (tool := found.get(name)) is not None and not tool.is_write
    ]
    missing = [name for name in reads if name not in await _called(session, record, reads)]
    if not missing:
        return
    raise ApiError(
        422,
        "Recipe tools refused",
        "a recipe names only the reads this discussion called, as the person, so that its script is written "
        f"from what they answered: call {', '.join(missing)} here first, then propose the recipe again",
        errors=[
            {
                "code": NOT_CALLED,
                "loc": ["fields", "tools" if name in named else "parameters", name],
                "msg": f"`{name}` was not called in this discussion",
            }
            for name in missing
        ],
        extra={"code": REFUSED},
    )


async def check_recipe(session: AsyncSession, record: AgentSessionRecord, inputs: Mapping[str, Any]) -> None:
    """The rules of an automation's proposal (the module's): nothing for a make with neither tools nor a
    form."""
    if "tools" not in inputs and "parameters" not in inputs:
        return
    await check_called(session, record, inputs)
