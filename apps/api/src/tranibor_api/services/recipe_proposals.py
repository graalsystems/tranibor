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
- **A revision is an edit** (ADR 0341 §2, S102-17). Instead of `script`, the proposal may carry
  `script_edits`, an ordered list of `{old, new}` (`tranibor_core.text_edits`, the rule of `edit_artifact`:
  each `old` found exactly once in the script as the edits before it left it), and `summary`, the assistant's
  one sentence of
  what changes in the calculation. The platform applies them to the script of the latest revision a make
  wrote of the discussion's artifact (`artifact`, its name, when the discussion's artifacts were made by more
  than one script), and the proposal goes on as a whole `script` would: every rule above, and every refusal of
  a script, holds for the edited script (`resolve_script`). The card shows the diff the platform computed
  and the sentence (`change`, kept in the proposal's target); the proposal keeps the base script's digest,
  and its confirmation is refused (`409 revision_moved`) when a make changed that artifact's script since
  (`check_not_moved`). A first make has no script to edit: it proposes its whole `script`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import text_edits
from tranibor_core.make import SCRIPT_CHARS, TOOL_SEPARATOR, recipe_tools, tool_names
from tranibor_core.recipe_parameters import (
    Parameters,
    ParametersError,
    params_problem,
    read_parameters,
)

from ..db.models import AgentSessionRecord, AssistantRead, Organization, Project, User
from ..errors import ApiError, conflict

#: The code of a read a recipe names that its discussion never called.
NOT_CALLED: Final = "recipe_tool_not_called"

#: The inputs of a make proposal that revises a script by edits (ADR 0341 §2), which the platform resolves
#: into the run's `script`: the run itself never receives them.
SCRIPT_EDITS: Final = "script_edits"
SUMMARY: Final = "summary"
ARTIFACT: Final = "artifact"
#: Where the proposal keeps what changes (its target), which the card shows.
CHANGE: Final = "script_change"
#: The most edits one proposal makes, the longest sentence, and the most of the diff the card shows.
EDITS_MAX: Final = 50
SUMMARY_CHARS: Final = 300
DIFF_CHARS: Final = 20_000
#: What a refusal shows of the script the edits were applied to, so that the next ones copy it exactly.
SHOWN_ON_REFUSAL: Final = 8_000

#: The problem codes of a revision by edits.
SCRIPT_OR_EDITS: Final = "script_or_edits"
EDITS_INVALID: Final = "script_edits_invalid"
EDIT_MISSING: Final = "script_edit_missing"
EDIT_AMBIGUOUS: Final = "script_edit_ambiguous"
NO_SCRIPT_TO_EDIT: Final = "no_script_to_edit"
WHICH_SCRIPT: Final = "which_script"
SUMMARY_REFUSED: Final = "summary_refused"
SCRIPT_TOO_LONG: Final = "script_too_long"
SCRIPT_UNCHANGED: Final = "script_unchanged"
REVISION_MOVED: Final = "revision_moved"

__all__ = [
    "CHANGE",
    "NOT_CALLED",
    "REVISION_MOVED",
    "check_not_moved",
    "check_recipe",
    "keeps_values",
    "resolve_script",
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


# -- a revision by edits (ADR 0341 §2, S102-17) -------------------------------------------------------------


def _refused(code: str, detail: str, errors: list[dict[str, Any]] | None = None) -> ApiError:
    return ApiError(422, "Unprocessable Entity", detail, errors=errors, extra={"code": code})


def _summary(value: Any, *, required: bool) -> str | None:
    """The assistant's sentence of what changes, whitespace folded: required with `script_edits`."""
    if value is None and not required:
        return None
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text or len(text) > SUMMARY_CHARS:
        raise _refused(
            SUMMARY_REFUSED,
            f"`{SUMMARY}` is one sentence of what the change does to the calculation, at most "
            f"{SUMMARY_CHARS} characters"
            + (f", and a revision by `{SCRIPT_EDITS}` gives one" if required else ""),
        )
    return text


def _bounded(script: str) -> str:
    if len(script) <= SHOWN_ON_REFUSAL:
        return script
    cut = f"[cut here: the first {SHOWN_ON_REFUSAL} of {len(script)} characters]"
    return f"{script[:SHOWN_ON_REFUSAL]}\n{cut}"


async def _made_here(session: AsyncSession, record: AgentSessionRecord) -> list[tuple[Any, Any]]:
    """The discussion's artifacts its person owns, each with the newest revision a make wrote (its recipe):
    what a revision by edits may revise, as `make_jobs` makes the next version of an artifact of the
    discussion. Oldest artifact first; none when the person is no longer a member."""
    from . import person_artifacts
    from .conversation_launches import person_of

    person = await person_of(session, record)
    if person is None:
        return []
    heads = await person_artifacts.heads_of_conversation(session, person, record.id)
    made = [(head, await person_artifacts.made_revision(session, head)) for head in heads]
    return [(head, revision) for head, revision in made if revision is not None and revision.recipe]


async def _base(session: AsyncSession, record: AgentSessionRecord, named: Any) -> tuple[Any, Any]:
    """The artifact a revision by edits revises and the revision whose script it edits: the one `artifact`
    names (by name or title), else the discussion's only script. Refused when the discussion made none (a
    first make proposes its whole script) or made several scripts and `artifact` names none of them."""
    made = await _made_here(session, record)
    if not made:
        raise _refused(
            NO_SCRIPT_TO_EDIT,
            f"`{SCRIPT_EDITS}` revise the script of an artifact a make wrote in this discussion, and it has "
            "none: a first make proposes its whole `script`",
        )
    listed = ", ".join(f"`{head.name}`" for head, _ in made)
    if named is not None:
        chosen = [(h, r) for h, r in made if named in {h.name, h.title}]
        if not chosen:
            raise _refused(
                WHICH_SCRIPT,
                f"`{ARTIFACT}` names no artifact a make wrote in this discussion: name one of {listed}",
            )
        return chosen[0]
    scripts = {str(revision.recipe.get("script_digest")) for _, revision in made}
    if len(scripts) > 1:
        raise _refused(
            WHICH_SCRIPT,
            f"this discussion's artifacts were made by {len(scripts)} scripts: name in `{ARTIFACT}` the one "
            f"whose script the edits revise, one of {listed}",
        )
    return made[-1]


async def resolve_script(
    session: AsyncSession, record: AgentSessionRecord, inputs: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """A make proposal's script, and what its card shows of the change: the inputs with `script_edits`
    applied, by the platform, to the latest script of the artifact they revise, as `script` (the run's input),
    and `{summary, artifact, version, base_digest, diff, truncated}`; or the inputs with their whole `script`
    and, when the assistant gave one, `{summary}`. `summary` and `artifact` never reach the run. Refused (422,
    with a code) when both or neither of `script` and `script_edits` are given, when an edit's `old` is
    missing or found more than once (naming its index), when the edited script is over `SCRIPT_CHARS` or
    unchanged, and when there is no script to edit."""
    fields = dict(inputs)
    edits, summary = fields.pop(SCRIPT_EDITS, None), fields.pop(SUMMARY, None)
    named = fields.pop(ARTIFACT, None)
    given = "script" in fields
    if given == (edits is not None):
        raise _refused(
            SCRIPT_OR_EDITS,
            f"a make proposes exactly one of `script` (the whole script) and `{SCRIPT_EDITS}` (edits of the "
            "script of an artifact this discussion made)",
        )
    if edits is None:
        said = _summary(summary, required=False)
        return fields, ({"summary": said} if said else None)
    try:
        asked = text_edits.read_edits(edits, most=EDITS_MAX)
    except ValueError as invalid:
        raise _refused(EDITS_INVALID, f"`{SCRIPT_EDITS}`: {invalid}") from invalid
    said = _summary(summary, required=True)
    head, revision = await _base(session, record, named)
    base = str(revision.recipe.get("script") or "")
    try:
        script = text_edits.apply_edits(base, asked)
    except text_edits.EditRefusedError as refused:
        missing = refused.why == text_edits.MISSING
        why = "is not in the script: copy the passage exactly" if missing else "is found more than once: "
        why += "" if missing else "give a longer passage, found once"
        raise _refused(
            EDIT_MISSING if missing else EDIT_AMBIGUOUS,
            f"`{SCRIPT_EDITS}[{refused.index}]`: its `old` {why}, as the edits before it left the script. "
            f"Nothing was proposed. The script of `{head.name}` (version {revision.version}):\n"
            + _bounded(base),
            errors=[
                {
                    "code": EDIT_MISSING if missing else EDIT_AMBIGUOUS,
                    "loc": ["inputs", SCRIPT_EDITS, refused.index, "old"],
                    "msg": str(refused),
                }
            ],
        ) from refused
    if script == base:
        raise _refused(SCRIPT_UNCHANGED, "the edits leave the script as it is: nothing to propose")
    if not script.strip() or len(script) > SCRIPT_CHARS:
        raise _refused(
            SCRIPT_TOO_LONG,
            f"the edited script would be {'empty' if not script.strip() else f'{len(script)} characters'}: a "
            f"make's script is at most {SCRIPT_CHARS} characters, and not empty",
        )
    diff, truncated = text_edits.unified(
        base,
        script,
        before_name=f"{head.name} (version {revision.version})",
        after_name=f"{head.name} (proposed)",
        cap=DIFF_CHARS,
    )
    change = {
        "summary": said,
        "artifact": head.name,
        "artifact_id": head.id,
        "version": revision.version,
        "base_digest": str(revision.recipe.get("script_digest") or _digest(base)),
        "diff": diff,
        "truncated": truncated,
        "edits": len(asked),
    }
    return {**fields, "script": script}, change


async def check_not_moved(
    session: AsyncSession, record: AgentSessionRecord, change: Mapping[str, Any]
) -> None:
    """A revision by edits is confirmed only while the script it edited is still the latest a make wrote of
    its artifact: refused (409 `revision_moved`) once another make changed it, or the artifact is gone."""
    base = change.get("base_digest")
    if not base:
        return
    current = next(
        (
            revision
            for head, revision in await _made_here(session, record)
            if head.id == change.get("artifact_id")
        ),
        None,
    )
    if current is None or current.recipe.get("script_digest") != base:
        raise conflict(
            f"the script of `{change.get('artifact')}` changed since these edits were proposed (version "
            f"{change.get('version')}): nothing is started, the assistant must propose them again on its "
            "latest script",
            extra={"code": REVISION_MOVED},
        )
