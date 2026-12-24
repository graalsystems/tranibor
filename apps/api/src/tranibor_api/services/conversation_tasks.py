# SPDX-License-Identifier: Apache-2.0
"""The `run_task` tool of an assistant's conversation (ADR 0137 point 2, S63-13).

An installation whose manifest declares tasks with an `on_demand` trigger offers its conversations ONE tool,
`run_task(task)`, whose `task` is one of those names. Calling it starts the task the way the person's click
does (`assistant_tasks.run_now`): the work item is in the person's personal space, they are its initiator, the
session's identity applies and NO delegation is used, the budget check and the installation's readiness are
the click's. The agent is told the work item's key, never more: the result comes back where the task
delivers it (this discussion for a task that delivers to `conversation`, ADR 0239; the inbox otherwise).

S63-75 (ADR 0239): the call may carry `inputs` (a question, the focus card the person's turn captured, file
references), checked against the task workflow's `metadata.inputs`. A task declaring `confirm: proposal` is
NOT started by the call: it stores a `ConversationAction` of kind `launch` (target `task`) that the person
confirms through the existing confirm route, in a session (`conversation_launches.confirm` starts it, as
them). A task without `confirm` behaves as before. A run started from the conversation remembers it, for
the `conversation` delivery of its report.

S63-153: a make proposed while another make of the same discussion still awaits the person replaces it (the
earlier one becomes `replaced` and can no longer be confirmed), and its card names the proposal it replaced.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core.domain import aware
from tranibor_core.prompt_loop import LoopTool

from ..db.models import (
    AgentSessionRecord,
    AssistantInstallation,
    ConversationAction,
    Membership,
    Organization,
    User,
)
from ..errors import ApiError
from ..rbac import Principal
from ..schemas.conversation_actions import Phrase
from . import assistant_tasks, assistants, confidential, make_jobs, recipe_proposals
from .agent_sessions import journal
from .conversation_web import MARKED_SUMMARY, carry_mark
from .org_groups import groups_of

TOOL = "run_task"


async def _on_demand_tasks(session: AsyncSession, row: AssistantInstallation) -> list[dict[str, Any]]:
    document = await assistants.manifest(session, row)
    return [
        declared
        for declared in (document or {}).get("tasks") or []
        if isinstance(declared, dict) and assistant_tasks.trigger_declaration(declared, "on_demand")
    ]


def back_to(declared: dict[str, Any] | None) -> str:
    """Where a task's result comes back (S63-94, ADR 0239): `conversation` when the task delivers into the
    discussion it was started from, else `inbox` (`deliver` defaults to it)."""
    deliver = (declared or {}).get("deliver") or ["inbox"]
    return "conversation" if "conversation" in deliver else "inbox"


def comes_back(declared: dict[str, Any] | None) -> str:
    """Where a task's result comes back, as the agent tells the person: in this same discussion when the
    task delivers there, else in the person's inbox."""
    return "in this same discussion" if back_to(declared) == "conversation" else "in the person's inbox"


def description_i18n(declared: dict[str, Any]) -> dict[str, str]:
    """The task's description in the other languages its manifest declares (`i18n.<lang>.description`,
    S63-113), whitespace folded: what the card says for a person whose language is not English. The English
    `description` stays the fallback and the journal's wording; a language without a description is absent."""
    translated = declared.get("i18n")
    out: dict[str, str] = {}
    for lang, entry in (translated if isinstance(translated, dict) else {}).items():
        text = " ".join(str(entry.get("description") or "").split()) if isinstance(entry, dict) else ""
        if text:
            out[str(lang)] = text
    return out


SUMMARY_MAX = 300


def summary_phrase(
    description: str, translated: dict[str, str] | None, question: str, *, fallback: bool = False
) -> Phrase:
    """A task proposal's summary as a phrase (S63-116): `summary.task` ("{what}") or `summary.task_asked`
    ("{what}: {question}"), the description translated by `i18n` when the manifest declares it. The question
    is the person's own words and is never translated. With no description the phrase is the fallback's own
    (`title.start_task`, or `summary.task_start_asked`)."""
    what = " ".join(description.split()).rstrip(".")
    asked = " ".join(question.split())
    if not what:
        if asked:
            return Phrase(key="summary.task_start_asked", params={"question": asked[:SUMMARY_MAX]})
        return Phrase(key="title.start_task")
    params = {"what": what[:SUMMARY_MAX]}
    if asked:
        params["question"] = asked[:SUMMARY_MAX]
    return Phrase(
        key="summary.task_asked" if asked else "summary.task",
        params=params,
        i18n={
            lang: {"what": " ".join(text.split()).rstrip(".")[:SUMMARY_MAX]}
            for lang, text in (translated or {}).items()
            if text.strip()
        },
    )


def in_words(declared: dict[str, Any], inputs: dict[str, Any]) -> str:
    """What a proposed task does, in the words a person reads on the card (S63-94): its declared description
    and the question it was given, never the task's or the assistant's code name."""
    what = " ".join(str(declared.get("description") or "").split()) or "Start a background task"
    question = " ".join(str(inputs.get("question") or "").split())
    text = f"{what.rstrip('.')}: {question}" if question else what
    return text if len(text) <= 300 else text[:299] + "…"


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    """`{run_task: its definition}` for an assistant conversation whose installation has on-demand tasks."""
    if not record.installation_id or not record.user_id:
        return {}
    row = await session.get(AssistantInstallation, record.installation_id)
    tasks = await on_demand_tasks(session, row) if row else []
    if not tasks:
        return {}
    note = await _automations_note(session, record, [str(t["name"]) for t in tasks])
    return {TOOL: task_tool(tasks, note)}


async def on_demand_tasks(session: AsyncSession, row: AssistantInstallation) -> list[dict[str, Any]]:
    """The installation's tasks a person may start from a discussion (an `on_demand` trigger)."""
    return await _on_demand_tasks(session, row)


def task_tool(tasks: Sequence[dict[str, Any]], note: str = "") -> LoopTool:
    """The definition of `run_task` over the declared on-demand `tasks`, as a discussion offers it; `note` is
    the organisation's sentence, if any (`AUTOMATIONS_OFF_NOTE`). Pure, so that a played suite offers the
    model the same definition a discussion does (S63-163), not one that takes any arguments."""
    ordered = sorted(tasks, key=lambda t: str(t["name"]))
    names = [str(t["name"]) for t in ordered]
    description = (
        "Start one of the assistant's tasks for the person. It runs in the background; when it ends, its "
        "result comes back where the task says, never in this call. Tasks: "
        + "; ".join(f"{t['name']} (its result comes back {comes_back(t)})" for t in ordered)
        + ". To the person, say what the task does in plain words, never its name."
        + (MAKE_EDITS_NOTE if make_jobs.TASK in names else "")
        + note
    )
    parameters = {
        "type": "object",
        "properties": {
            "task": {"type": "string", "enum": names},
            "inputs": {
                "type": "object",
                "description": "The task's inputs (a question, the text of the card about the ticket or "
                "project this discussion is about, file references), as its workflow declares them; omit "
                "when it declares none.",
            },
        },
        "required": ["task"],
        "additionalProperties": False,
    }
    return LoopTool(TOOL, description, parameters)


#: How a `make` revises a script this discussion made (ADR 0341 §2, S102-17): by edits the platform applies.
MAKE_EDITS_NOTE = (
    " A `make` takes `script` (the whole script), or, to revise the script of an artifact a make wrote in "
    "this discussion, `script_edits` instead: `[{old, new}, ...]`, each `old` copied exactly from that "
    "script and found there once, applied in order by the platform to its latest version, with `summary`, "
    "one sentence of what the change does to the calculation (and `artifact`, its name, when several "
    "scripts made this discussion's artifacts)."
)


#: What the agent is told where the organisation's `automations` is off (ADR 0334 §8, S102-10): its own
#: instructions teach a recipe with tools, which this organisation does not run.
AUTOMATIONS_OFF_NOTE = (
    " Automations are off in this organisation (the setting `automations`, which its administrator turns "
    "on): "
    "a `make` names no `tools`, so never propose a recipe that calls a source. When the person asks for a "
    "repeated piece of work between sources, say that automations are off here and that an administrator of "
    "the organisation turns them on; a make on the discussion's files still runs."
)


async def _automations_note(session: AsyncSession, record: AgentSessionRecord, names: list[str]) -> str:
    """The sentence `run_task` adds when it offers `make` where the organisation's `automations` is off; a
    make proposed with tools there is refused all the same (`recipe_tools.check_at_start`)."""
    from .recipe_tools import automations_on

    if make_jobs.TASK not in names or await automations_on(session, record.org_id):
        return ""
    return AUTOMATIONS_OFF_NOTE


async def _principal(session: AsyncSession, record: AgentSessionRecord) -> Principal | None:
    """The conversation's owner as the request would see them: their role in the organisation and groups."""
    user = await session.get(User, record.user_id) if record.user_id else None
    organisation = await session.get(Organization, record.org_id)
    if user is None or organisation is None:
        return None
    membership = (
        await session.execute(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.org_id == organisation.id,
                Membership.project_id.is_(None),
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        return None
    return Principal(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name or "",
        org_roles={organisation.slug: Role(membership.role)},
        confidential=await confidential.marked(session, {organisation.id: organisation.slug}),
        groups=await groups_of(session, user),
    )


async def call(session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any]) -> str:
    """Starts the task as the conversation's owner, or proposes it (`confirm: proposal`); what the agent reads
    back."""
    task = str(arguments.get("task") or "")
    from .conversation_origin import bound_project_id, writes_allowed

    if bound_project_id(record) is not None or not writes_allowed(record):
        # S63-48: this principal is the person's whole role; a restricted discussion never starts a task.
        return "task not started: this discussion was opened with a restricted token"
    principal = await _principal(session, record)
    row = await session.get(AssistantInstallation, record.installation_id) if record.installation_id else None
    organisation = await session.get(Organization, record.org_id)
    if principal is None or row is None or organisation is None:
        return "task not started: the person is no longer a member of the organisation"
    raw = arguments.get("inputs")
    if raw is not None and not isinstance(raw, dict):
        return "task not started: `inputs` is an object"
    inputs: dict[str, Any] = dict(raw or {})
    document = await assistants.manifest(session, row)
    declared = assistant_tasks.task_declaration(document, task) if document is not None else None
    if declared is not None and declared.get("confirm") == "proposal":
        return await _propose(session, record, row, declared, inputs)
    try:
        item, _ = await assistant_tasks.run_now(
            session,
            principal,
            organisation.slug,
            row.slug,
            task,
            fields=inputs or None,
            conversation_id=record.id,
        )
    except ApiError as refused:
        return refusal_of(refused, "task not started")
    return (
        f"The task `{task}` was started ({item.tracker_key}). Its result will come back "
        f"{comes_back(declared)}; tell the person so in plain words, and do not start it again for the same "
        "request."
    )


async def _revised(session: AsyncSession, record: AgentSessionRecord) -> dict[str, str] | None:
    """The tool a make proposed in this discussion revises: the one artifact of the discussion a script made
    (ADR 0341 §3); None when it made none, or several (a revision's output names one only once it ran)."""
    from . import person_artifacts

    made = await person_artifacts.tools_of_conversation(session, record.user_id or "", record.id)
    return {"artifact": made[0].id, "name": made[0].name} if len(made) == 1 else None


#: How many of a refusal's errors the model is told, and how long each may be: enough to correct its call.
REFUSAL_ERRORS, REFUSAL_ERROR_CHARS = 8, 300


def refusal_of(refused: ApiError, outcome: str = "task not proposed") -> str:
    """What the model reads of a refused proposal or start: the refusal and, for each input refused, where and
    why (the `loc` and `msg` `validate_fields` gives). Told only "fields refused", the assistant cannot tell
    which input to correct, and proposes again without the ones it was asked for (found in production on
    2026-12-21: a recipe's form sent as a list lost its tools and its form, and its run could not start)."""
    told = f"{outcome}: {refused.detail}"
    errors = [e for e in refused.errors if isinstance(e, dict)]
    if not errors:
        return told
    said = []
    for error in errors[:REFUSAL_ERRORS]:
        path = [str(p) for p in error.get("loc") or []]
        where = ".".join(["inputs", *path[1:]] if path[:1] == ["fields"] else path) or "inputs"
        said.append(f"{where}: {str(error.get('msg') or '')[:REFUSAL_ERROR_CHARS]}")
    more = len(errors) - REFUSAL_ERRORS
    return f"{told}. " + "; ".join(said) + (f"; and {more} more" if more > 0 else "")


async def _pending_makes(session: AsyncSession, record: AgentSessionRecord) -> list[ConversationAction]:
    """The makes of this discussion still awaiting the person, oldest first (S63-153): a make proposed again
    replaces them, so that the person never has two cards of one tool to choose between. A proposal already
    confirmed, refused or expired is left as it is."""
    rows = (
        await session.execute(
            select(ConversationAction)
            .where(
                ConversationAction.conversation_id == record.id,
                ConversationAction.kind == "launch",
                ConversationAction.need == make_jobs.TASK,
                ConversationAction.status == "proposed",
            )
            .order_by(ConversationAction.created_at, ConversationAction.id)
        )
    ).scalars()
    return [row for row in rows if (row.target or {}).get("task") == make_jobs.TASK]


def _replaced(previous: ConversationAction) -> dict[str, str]:
    """What a new make's card keeps of the proposal it replaces: its id and when it was proposed."""
    proposed_at = aware(previous.created_at)
    return {"action": previous.id, "proposed_at": proposed_at.isoformat() if proposed_at else ""}


async def _propose(
    session: AsyncSession,
    record: AgentSessionRecord,
    row: AssistantInstallation,
    declared: dict[str, Any],
    inputs: dict[str, Any],
) -> str:
    """Stores the launch proposal of a `confirm: proposal` task; starts NOTHING."""
    task = str(declared["name"])
    if assistant_tasks.trigger_declaration(declared, "on_demand") is None:
        return f"task not proposed: the task `{task}` has no `on_demand` trigger"
    change: dict[str, Any] | None = None
    try:
        if task == make_jobs.TASK:
            # A revision by edits (ADR 0341 §2): the platform applies them to the latest script, and the
            # proposal goes on with the edited `script`, under every rule a whole script meets.
            inputs, change = await recipe_proposals.resolve_script(session, record, inputs)
        inputs = await assistant_tasks.check_inputs(session, row, declared, inputs)
        if task == make_jobs.TASK:
            # A make names only this discussion's ready documents (S97-08): refused before any card is shown.
            inputs = await make_jobs.check_proposal(session, record, inputs)
    except ApiError as refused:
        return refusal_of(refused)
    revised = await _revised(session, record) if task == make_jobs.TASK else None
    pending = await _pending_makes(session, record) if task == make_jobs.TASK else []
    action = ConversationAction(
        org_id=record.org_id,
        conversation_id=record.id,
        user_id=record.user_id or "",
        need=task,
        operation="start",
        kind="launch",
        arguments={"inputs": inputs},
        summary=in_words(declared, inputs),
        # What the card says (`action_preview`): the task's description and where its result comes back,
        # kept with the proposal so the preview stays a pure function of the stored row.
        target={
            "task": task,
            "installation": row.slug,
            "description": " ".join(str(declared.get("description") or "").split()),
            "description_i18n": description_i18n(declared),
            "back": back_to(declared),
            # What the card shows of a script's change: the assistant's sentence and, for edits, the diff the
            # platform computed and the base script's digest its confirmation checks (S102-17).
            **({recipe_proposals.CHANGE: change} if change else {}),
            # The tool this make would revise, when the discussion made one (ADR 0341 §3): what its card's
            # "Replay on the last run" replays the proposed script on.
            **({"revises": revised} if revised is not None else {}),
            # The make still awaiting the person that this one replaces (S63-153): its card says so.
            **({"replaces": _replaced(pending[-1])} if pending else {}),
        },
    )
    marked = carry_mark(record, action)
    session.add(action)
    await session.flush()
    for previous in pending:
        previous.status, previous.result = "replaced", {"replaced_by": action.id}
        await journal(
            session, record, "action.replaced", {"action_id": previous.id, "replaced_by": action.id}
        )
    # The journal keeps labels, never content (ADR 0235 §5): the task's description, never the person's
    # question, which the stored proposal and its card carry.
    labelled = in_words(declared, {}) + (MARKED_SUMMARY if marked else "")
    await journal(
        session,
        record,
        "action.proposed",
        {"action_id": action.id, "need": task, "operation": "start", "summary": labelled, **marked},
    )
    edited = (
        f" The platform applied your {change['edits']} edit(s) to the script of `{change['artifact']}` "
        f"(version {change['version']}); the card shows the person what changed and your summary."
        if change and change.get("diff") is not None
        else ""
    )
    replacing = (
        " It replaces your earlier proposal "
        + ", ".join(f"`{previous.id}`" for previous in pending)
        + ", which the person can no longer confirm."
        if pending
        else ""
    )
    return (
        f"Action `{action.id}` is proposed and awaits the person's confirmation: {action.summary}. NOTHING "
        f"was started.{edited}{replacing} Tell the person what you propose and that they confirm or refuse "
        "it on the card shown in this discussion; once confirmed, its result comes back "
        f"{comes_back(declared)}. Do not call the tool again for the same request."
    )
