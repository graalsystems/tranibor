# SPDX-License-Identifier: Apache-2.0
"""A recipe's parameters are a form its owner fills (S102-05, ADR 0334 §5): read and change their values with
no model, and offer a table column's values from a read of the system it names.

**What the form is.** The recipe of the artifact's newest revision a make wrote (`tranibor_core.make.Recipe`)
declares `parameters` in the closed subset of `tranibor_core.recipe_parameters` (ADR 0314 §1, a list of
strings and a table of at most 8 columns and 200 rows besides). `read` answers it with the values the next run
takes (`make_jobs.current_params`): its owner's, kept on the artifact for this script
(`artifact_heads.recipe_params`, through `person_artifacts.recipe_params_of`), else the ones the recipe ran
with.

**Changing a value.** `put` checks the values against the form (422 `params_refused`, with a sentence that
names the parameter, the row and the column) and keeps them on the artifact. Nothing else changes: not the
script, not its digest, not a revision (a revision never changes, ADR 0049; what one ran with stays in its
recipe). The next run, by hand or on the schedule (`make_again`), takes them. No model is called. The owner's
own gesture, from their session (403 `decision_requires_session` for an API token); 404 for anyone else, as
every gesture on a person's artifact (`person_artifacts.owned_head`). One audit row
(`artifact.recipe_params`), which names the parameters that changed, never a value.

**A column's values** (`options`). A string column may name `options_from: {connector, operation}`. The
console asks for the values of THAT column (the recipe names the read; the caller names only the parameter and
the column, so this is no door to any other operation): the operation must be one Ask offers the owner in
the discussion the artifact was made in (`ask_sources.reached_operation`, ADR 0282: opened, called as the
person, never under the connector's own identity, within its groups), and a READ: a write is refused (422
`options_from_write`) and never called. It is called with no argument, as the person, booked as a turn's
call (`conversation_actions.read_as_person`), and its answer is read as a list of values (`options_of`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.make import Recipe
from tranibor_core.recipe_parameters import Parameters, ordered, params_problem, read_parameters

from ..audit import record as audit
from ..db.models import AgentSessionRecord, Project
from ..decision_session import require_person_session
from ..errors import ApiError
from ..rbac import Principal
from . import make_jobs, person_artifacts

#: The refusals, each with its `code`.
NO_RECIPE: Final = "no_recipe"
NO_PARAMETERS: Final = "no_parameters"
PARAMS_REFUSED: Final = make_jobs.PARAMS_REFUSED
NO_OPTIONS_FROM: Final = "no_options_from"
OPTIONS_FROM_WRITE: Final = "options_from_write"
OPTIONS_UNAVAILABLE: Final = "options_unavailable"
OPTIONS_FAILED: Final = "options_failed"
#: The most values a column is offered, and the longest a value and its label.
MAX_OPTIONS: Final = 500
MAX_OPTION_CHARS: Final = 200
#: Where a value and its label are read in an object of the answer, first found first.
_VALUE_KEYS: Final = ("value", "id", "code", "key", "name")
_LABEL_KEYS: Final = ("label", "name", "title", "description", "value", "id", "code")


def _refused(status: int, code: str, sentence: str) -> ApiError:
    titles = {403: "Forbidden", 409: "Conflict", 422: "Unprocessable entity", 502: "Bad gateway"}
    return ApiError(status, titles.get(status, "Refused"), sentence, extra={"code": code})


@dataclass(frozen=True, slots=True)
class Form:
    """A recipe's form as its owner reads it: what it declares, the values the next run takes, and the script
    they leave untouched (its digest)."""

    artifact_id: str
    parameters: dict[str, Any] | None
    params: dict[str, Any]
    script_digest: str
    #: The version whose recipe it is.
    version: int


@dataclass(frozen=True, slots=True)
class Option:
    value: str
    label: str


@dataclass(frozen=True, slots=True)
class Options:
    """The values offered to one column, as a read of `connector`'s `operation` gave them."""

    parameter: str
    column: str
    connector: str
    operation: str
    options: list[Option]
    truncated: bool


async def _recipe(session: AsyncSession, principal: Principal, artifact_id: str) -> tuple[Any, Recipe, int]:
    head = await person_artifacts.owned_head(session, principal, artifact_id)  # 404 for anyone else
    made = await person_artifacts.made_revision(session, head)
    recipe = make_jobs.recipe_of(made) if made is not None else None
    if made is None or recipe is None:
        raise _refused(409, NO_RECIPE, "this artifact was not made by a script: it has no recipe and no form")
    return head, recipe, made.version


def _current(head: Any, recipe: Recipe) -> dict[str, Any]:
    """The values the next run takes: the owner's, set for this script and fitting its form, else the
    recipe's."""
    return make_jobs.current_params(person_artifacts.recipe_params_of(head, recipe.script_digest), recipe)


def _form(head: Any, recipe: Recipe, version: int) -> Form:
    return Form(
        artifact_id=head.id,
        # The order the form was written in, not the database's (S63-156).
        parameters=ordered(recipe.parameters),
        params=_current(head, recipe),
        script_digest=recipe.script_digest,
        version=version,
    )


async def read(session: AsyncSession, principal: Principal, artifact_id: str) -> Form:
    """The form of the artifact's recipe and its current values, for its owner only; `parameters` is `None`
    for a recipe without one."""
    head, recipe, version = await _recipe(session, principal, artifact_id)
    return _form(head, recipe, version)


async def put(session: AsyncSession, principal: Principal, artifact_id: str, values: Any) -> Form:
    """The owner sets the values the next run takes: checked against the form, kept on the artifact; the
    script, its digest and every revision stay as they are. Their session only."""
    require_person_session(principal, "changing the parameters of an artifact's recipe")
    head, recipe, version = await _recipe(session, principal, artifact_id)
    if recipe.parameters is None:
        raise _refused(
            409, NO_PARAMETERS, "this artifact's recipe declares no parameters: it has no values to set"
        )
    problem = params_problem(read_parameters(recipe.parameters), values)
    if problem is not None:
        raise _refused(422, PARAMS_REFUSED, f"the recipe's parameters: {problem}")
    before = _current(head, recipe)
    await person_artifacts.keep_recipe_params(session, head, principal, recipe.script_digest, dict(values))
    changed = sorted(key for key in {*before, *values} if before.get(key) != values.get(key))
    await audit(
        session,
        principal,
        "artifact.recipe_params",
        org_id=head.org_id,
        target_type="artifact",
        target_id=head.id,
        changed=changed[:20],
    )
    return _form(head, recipe, version)


# -- a column's values -----------------------------------------------------------------------------------


async def options(
    session: AsyncSession, principal: Principal, artifact_id: str, parameter: str, column: str
) -> Options:
    """The values a read of the operation a table's column names offers, called as the owner (see the module's
    docstring). Their session only."""
    from .ask_sources import reached_operation
    from .conversation_actions import read_as_person

    require_person_session(principal, "reading the values a recipe's column is offered")
    head, recipe, _ = await _recipe(session, principal, artifact_id)
    declared: Parameters | None = (
        read_parameters(recipe.parameters) if recipe.parameters is not None else None
    )
    source = declared.options_from(parameter, column) if declared is not None else None
    if source is None:
        raise _refused(
            422,
            NO_OPTIONS_FROM,
            f"the column `{column}` of `{parameter}` names no read to offer its values from",
        )
    record = await session.get(AgentSessionRecord, head.origin)
    project = (
        await session.get(Project, record.project_id) if record is not None and record.project_id else None
    )
    if (
        record is None
        or project is None
        or record.user_id != head.owner_user_id
        or record.org_id != head.org_id
    ):
        raise _refused(
            409,
            OPTIONS_UNAVAILABLE,
            "the discussion this artifact was made in was erased: its connectors are not reached from here",
        )
    reached = await reached_operation(session, record, project, source.connector, source.operation)
    if reached is None:
        raise _refused(
            409,
            OPTIONS_UNAVAILABLE,
            f"`{source.operation}` of `{source.connector}` is not an operation Ask offers you: type the "
            "values, or ask an administrator to open the connector to Ask",
        )
    tool, mode = reached
    if tool.is_write:
        raise _refused(
            422,
            OPTIONS_FROM_WRITE,
            f"`{source.operation}` of `{source.connector}` writes: a column's values are offered from a read "
            "only, and it was not called",
        )
    code, body = await read_as_person(session, record, project, tool, mode)
    if code >= 400:
        said = body.get("error") if isinstance(body, Mapping) else None
        raise _refused(
            502,
            OPTIONS_FAILED,
            f"`{source.operation}` of `{source.connector}` answered {code}: {str(said or '')[:300]}",
        )
    found, truncated = options_of(body)
    return Options(parameter, column, source.connector, source.operation, found, truncated)


def _answer(body: Any) -> Any:
    """What a result carries: its `structuredContent`, else the JSON of its first text block, else its
    lines."""
    if not isinstance(body, Mapping):
        return body
    if body.get("structuredContent") is not None:
        return body["structuredContent"]
    for block in body.get("content") or []:
        if isinstance(block, Mapping) and block.get("type") == "text":
            text = str(block.get("text") or "")
            try:
                return json.loads(text)
            except ValueError:
                return [line for line in text.splitlines() if line.strip()]
    return []


def _listed(answer: Any) -> list[Any]:
    """The list an answer holds: itself, or the one list among an object's values (`{"items": [...]}`)."""
    if isinstance(answer, list):
        return answer
    if isinstance(answer, Mapping):
        lists = [value for value in answer.values() if isinstance(value, list)]
        if len(lists) == 1:
            return lists[0]
    return []


def _text(value: Any) -> str | None:
    if isinstance(value, bool) or value is None or isinstance(value, Mapping | list):
        return None
    text = str(value).strip()
    return text[:MAX_OPTION_CHARS] if text else None


def options_of(body: Any) -> tuple[list[Option], bool]:
    """The values a read's answer offers, in its order, each once: a list of texts or numbers, or of objects
    whose value is their `value`, `id`, `code`, `key` or `name` and whose label their `label`, `name` or
    `title`; at most `MAX_OPTIONS`, and whether more were left out."""
    found: list[Option] = []
    seen: set[str] = set()
    items = _listed(_answer(body))
    for item in items:
        if isinstance(item, Mapping):
            value = next((v for k in _VALUE_KEYS if (v := _text(item.get(k))) is not None), None)
            label = next((v for k in _LABEL_KEYS if (v := _text(item.get(k))) is not None), value)
        else:
            value = label = _text(item)
        if value is None or value in seen:
            continue
        if len(found) == MAX_OPTIONS:
            return found, True
        seen.add(value)
        found.append(Option(value, label or value))
    return found, False


__all__ = [
    "MAX_OPTIONS",
    "NO_OPTIONS_FROM",
    "NO_PARAMETERS",
    "NO_RECIPE",
    "OPTIONS_FAILED",
    "OPTIONS_FROM_WRITE",
    "OPTIONS_UNAVAILABLE",
    "PARAMS_REFUSED",
    "Form",
    "Option",
    "Options",
    "options",
    "options_of",
    "put",
    "read",
]
