# SPDX-License-Identifier: Apache-2.0
"""A proposal in plain words (S63-63, ADR 0158 amended, ADR 0235): the preview and the receipt of a
`ConversationAction`, built here from what the proposal stored, never by the model.

The card the person confirms shows `preview`: a title, lines (label and value), the form when the proposal has
one (the fields of the workflow's `metadata.inputs`), warnings and whether the proposal inherits a restricted
mark. It never shows a tool name, an operation name or JSON: a technical name is humanised ("create_issue"
becomes "Create issue") and a nested value becomes a sentence. Once the action is executed, `receipt` says
what was done and where to open it ("Created LEG-88" and a console path).

**Language (S63-95).** The text is English, and next to it every sentence the server fixed carries a stable
key and its parameters (`Phrase`: `title_phrase`, `warning_phrases`, a line's `label_key` and `value_phrase`,
the receipt's `phrase`), additively: the web renders them through its catalogue in the person's language and
falls back on the English text for a key it does not know. A phrase is never made of the person's words: those
are parameters or lines of their own. The keys are a contract, kept stable (`PHRASES`).

Pure functions of the stored row: no query, no write. The kinds are the eight the console proposes:

- `launch` of a bound start (`need` is the launch's name, `operation` `start`);
- `launch` of an assistant's task (`target.task`, S63-94): its description, its question, where it comes back;
  a make that revises a recipe's script also shows what changes (`script_change`, S102-17); every make shows
  the sources it reads, its form with the values and its script, and the proposal it replaced (S63-153);
- `launch` of `propose_work_item` (reserved need `tranibor`, operation `create_work_item`, with a form);
- `write` of `propose_item_action` (operation `item_action`), of `save_to_ticket` (`save_to_ticket`) and of
  `propose_work_item_comment` (`comment_work_item`);
- `write` of `propose_project` (operation `create_project`) and of `propose_workflow_copy` (`copy_workflow`);
- `write` of `propose_skill` (operation `create_skill`);
- `launch` of `propose_application` (operation `start_application`, S97-10): why it is software, where it is
  delivered, the starter, the requirements;
- `write` of a connector's operation, with the source's own preview when it serves one (`diff`); one of a
  connector opened to Ask (`target.source`, S63-121) also warns when it cannot be undone or reaches outside.
  When that preview holds a `card` (S63-186, `source_card`), the card is the source's own and the arguments
  are its details.
"""

from __future__ import annotations

from typing import Any, Final

from tranibor_core.recipe_parameters import ordered

from ..db.models import ConversationAction
from ..schemas.conversation_actions import (
    ActionForm,
    ActionFormField,
    ActionLine,
    ActionPreview,
    ActionReceipt,
    Phrase,
    RecipeRead,
    RecipeValue,
    RecipeView,
    ReplacedProposal,
    ScriptChange,
)
from .conversation_web import MARKED_SUMMARY
from .source_card import CARD, SourceCard, card_of

PLATFORM_NEED: Final = "tranibor"
WORK_ITEM: Final = "create_work_item"
ITEM_ACTION: Final = "item_action"
SAVE: Final = "save_to_ticket"
COMMENT: Final = "comment_work_item"
CREATE_PROJECT: Final = "create_project"
CREATE_SKILL: Final = "create_skill"
COPY_WORKFLOW: Final = "copy_workflow"
START_APPLICATION: Final = "start_application"
VALUE_MAX = 500
#: The most characters of a proposed make's script the card shows (the diff of a revision has the same cap).
SCRIPT_SHOWN = 20_000
#: The task whose proposals are recipes (`make_jobs.TASK`, not imported: the preview stays a leaf module).
MAKE: Final = "make"
LINES_MAX = 20
TEXT_SHOWN = 300
#: The most characters of what a task was asked that its receipt says: one line of the "done" list.
RECEIPT_ASKED = 160

#: The verbs a connector's operation name starts with that the console can say in the person's language
#: (`createIssue` -> "Create issue", S63-113): the verb is translated, the rest is the connector's own word.
WRITE_VERBS: Final = (
    "create",
    "update",
    "delete",
    "add",
    "remove",
    "assign",
    "close",
    "reopen",
    "comment",
    "send",
    "move",
    "set",
    "archive",
)

#: The keys of the sentences the server fixes: the web's catalogue holds one entry for each.
PHRASES: Final = (
    "label.where",
    "label.requester",
    "label.what_happens",
    "label.ticket",
    "label.what",
    "label.step",
    "label.title",
    "label.saved_as",
    "label.text",
    "label.what_would_change",
    "label.question",
    "label.name",
    "label.project_key",
    "label.repositories",
    "label.source",
    "label.copy_into",
    "label.to_adjust",
    "label.would_change",
    "label.operation",
    "label.why_an_application",
    "label.starter",
    "label.repository",
    "label.requirements",
    "label.skill_description",
    "label.skill_text",
    "label.kept_for",
    "value.skill_happens",
    "title.keep_skill",
    "receipt.skill_kept",
    "value.application_happens",
    "title.start_application",
    "receipt.application_started",
    "value.you",
    "value.project_happens",
    "value.copy_happens",
    "value.work_item_happens",
    "value.launch_happens",
    "value.task_happens",
    "value.task_happens_here",
    "value.task_happens_inbox",
    "summary.task",
    "summary.task_asked",
    "summary.task_start_asked",
    "receipt.task_started",
    "receipt.task_asked",
    "value.yes",
    "value.no",
    "value.does.pause",
    "value.does.resume",
    "value.does.rerun_stage",
    "value.saved_as_file",
    "value.saved_as_note",
    "title.create_request_in",
    "title.create_request",
    "title.start_workflow",
    "title.start_task",
    "title.create_project",
    "title.copy_workflow",
    "title.item_action.pause",
    "title.item_action.resume",
    "title.item_action.rerun_stage",
    "title.comment",
    "title.save_note",
    "title.save_file",
    "title.write.other",
    "title.write.create",
    "title.write.update",
    "title.write.delete",
    "title.write.add",
    "title.write.remove",
    "title.write.assign",
    "title.write.close",
    "title.write.reopen",
    "title.write.comment",
    "title.write.send",
    "title.write.move",
    "title.write.set",
    "title.write.archive",
    "warning.restricted_content",
    "warning.restricted_mark",
    "warning.approval_in_console",
    "warning.cannot_be_undone",
    "warning.external",
    "warning.comment_public",
    "warning.project_not_yet",
    "receipt.created",
    "receipt.created_bare",
    "receipt.started",
    "receipt.did.pause",
    "receipt.did.resume",
    "receipt.did.rerun_stage",
    "receipt.did_other",
    "receipt.saved_to",
    "receipt.commented",
    "receipt.project_created",
    "receipt.workflow_copied",
    "receipt.done",
)

_DOES = {"pause": "Pause", "resume": "Resume", "rerun_stage": "Run the step again"}
_DOES_TITLE = {"pause": "Pause {}", "resume": "Resume {}", "rerun_stage": "Run a step again on {}"}
_DID = {"pause": "Paused", "resume": "Resumed", "rerun_stage": "Ran the step again on"}


def humanise(name: str) -> str:
    """`due_date` -> `Due date`, `createIssue` -> `Create issue`."""
    spaced = "".join(f" {c.lower()}" if c.isupper() and i else c for i, c in enumerate(name))
    words = spaced.replace("_", " ").replace("-", " ").replace(".", " ").split()
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def ph(key: str, /, **params: str) -> Phrase:
    """The phrase `key` with its parameters (names and values of the proposal)."""
    return Phrase(key=key, params=params)


def _title_of_write(operation: str) -> tuple[str, Phrase | None]:
    """A connector write's title (its operation in words) and, when it starts with a verb the console knows,
    that title as a phrase: `title.write.<verb>` with the rest as `object` (the connector's own word)."""
    title = humanise(operation)
    verb, _, rest = title.lower().partition(" ")
    if verb not in WRITE_VERBS or not rest:
        return title, ph("title.write.other", title=title)
    return title, ph(f"title.write.{verb}", object=rest)


def _line(key: str, label: str, value: str, phrase: Phrase | None = None) -> ActionLine:
    """A line whose label the server fixed, with its value as a phrase when the server wrote that too."""
    return ActionLine(label=label, value=value, label_key=f"label.{key}", value_phrase=phrase)


def _clip(text: str, limit: int = VALUE_MAX) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def say(value: Any) -> str:
    """A value as a person reads it: no braces, no quotes around a string, a list as a list of words."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, str):
        return _clip(value.strip())
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, list | tuple):
        return _clip(", ".join(t for t in (say(v) for v in value) if t))
    if isinstance(value, dict):
        return _clip("; ".join(f"{humanise(str(k))}: {t}" for k, v in value.items() if (t := say(v))))
    return _clip(str(value))


def _lines(pairs: dict[str, Any], *, limit: int = LINES_MAX) -> list[ActionLine]:
    found = [
        ActionLine(label=humanise(str(k)), value=t, value_phrase=_yes_no(v))
        for k, v in pairs.items()
        if (t := say(v))
    ]
    return found[:limit]


def _yes_no(value: Any) -> Phrase | None:
    """The phrase of a yes/no value (S63-110), so a French reader does not read English `Yes`."""
    return ph("value.yes" if value else "value.no") if isinstance(value, bool) else None


def _target(action: ConversationAction) -> dict[str, Any]:
    return dict(action.target or {})


def _where(target: dict[str, Any]) -> str:
    project = str(target.get("project_name") or target.get("project") or "")
    workflow = str(target.get("workflow") or "")
    return f"{project} › {workflow}" if project and workflow else project or workflow


def _form(action: ConversationAction, target: dict[str, Any]) -> ActionForm | None:
    form = target.get("form")
    if not isinstance(form, dict):
        return None
    fields: list[ActionFormField] = []
    for entry in form.get("fields") or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        name = str(entry["name"])
        fields.append(
            ActionFormField(
                name=name,
                label=str(entry.get("title") or humanise(name)),
                type=str(entry.get("type") or "string"),
                required=bool(entry.get("required")),
                value=entry.get("value"),
                description=str(entry["description"]) if entry.get("description") else None,
                options=list(entry["enum"]) if isinstance(entry.get("enum"), list) else None,
                format=str(entry["format"]) if entry.get("format") else None,
            )
        )
    return ActionForm(
        title=str((action.arguments or {}).get("title") or ""),
        title_max=int(form.get("title_max") or 500),
        fields=fields,
    )


def _restricted(target: dict[str, Any]) -> tuple[bool, list[str], list[Phrase]]:
    marks = [str(m) for m in target.get("restricted_knowledge") or []]
    if not marks:
        return False, [], []
    names = [str(n) for n in target.get("restricted_names") or []] or marks
    shown = ", ".join(f"“{n}”" for n in names)
    text = f"May contain content from {shown}. The new ticket will be marked restricted."
    return True, [text], [ph("warning.restricted_content", names=shown)]


def _work_item(action: ConversationAction) -> ActionPreview:
    target = _target(action)
    where = _where(target)
    restricted, warnings, phrases = _restricted(target)
    return ActionPreview(
        title=f"Create a request in {where}" if where else "Create a request",
        title_phrase=ph("title.create_request_in", where=where) if where else ph("title.create_request"),
        lines=[
            _line("where", "Where", where),
            _line("requester", "Requester", "You", ph("value.you")),
            _line(
                "what_happens",
                "What happens",
                f"A ticket is created in {where or 'the project'} and its first step starts. "
                "You are the requester.",
                ph("value.work_item_happens", where=where),
            ),
        ],
        form=_form(action, target),
        warnings=warnings,
        warning_phrases=phrases,
        restricted=restricted,
    )


def _item_action(action: ConversationAction) -> ActionPreview:
    target, arguments = _target(action), dict(action.arguments or {})
    key = str(target.get("work_item_key") or arguments.get("work_item") or "the ticket")
    kind = str(arguments.get("action") or "")
    step = str(arguments.get("stage") or target.get("state") or "")
    return ActionPreview(
        title=_DOES_TITLE[kind].format(key) if kind in _DOES_TITLE else f"{humanise(kind) or 'Change'} {key}",
        title_phrase=ph(f"title.item_action.{kind}", ticket=key) if kind in _DOES_TITLE else None,
        lines=[
            _line("ticket", "Ticket", key),
            _line(
                "what",
                "What",
                _DOES.get(kind, humanise(kind)),
                ph(f"value.does.{kind}") if kind in _DOES else None,
            ),
            *([_line("step", "Step", step)] if step else []),
        ],
        warnings=[],
    )


def _save(action: ConversationAction) -> ActionPreview:
    target, arguments = _target(action), dict(action.arguments or {})
    key = str(target.get("work_item_key") or arguments.get("work_item") or "the ticket")
    as_file = target.get("path") == "handed_file"
    how = "A file its workflow can read" if as_file else "A note on the ticket"
    return ActionPreview(
        title=f"Save a file to {key}" if as_file else f"Save a note to {key}",
        title_phrase=ph("title.save_file" if as_file else "title.save_note", ticket=key),
        lines=[
            _line("ticket", "Ticket", key),
            _line("title", "Title", say(arguments.get("title"))),
            _line(
                "saved_as", "Saved as", how, ph("value.saved_as_file" if as_file else "value.saved_as_note")
            ),
            _line("text", "Text", _clip(str(arguments.get("markdown") or "").strip(), TEXT_SHOWN)),
        ],
        warnings=[],
    )


def _comment(action: ConversationAction) -> ActionPreview:
    target, arguments = _target(action), dict(action.arguments or {})
    key = str(target.get("work_item_key") or arguments.get("work_item") or "the ticket")
    outside = str(target.get("tracker") or "internal") != "internal"
    return ActionPreview(
        title=f"Comment on {key}",
        title_phrase=ph("title.comment", ticket=key),
        lines=[
            _line("ticket", "Ticket", key),
            # The whole text, never clipped: the person confirms exactly what is posted, in their name.
            _line("text", "Text", str(arguments.get("markdown") or "").strip()),
        ],
        warnings=["Public in the project's tracker, signed with your address."] if outside else [],
        warning_phrases=[ph("warning.comment_public")] if outside else [],
    )


def _create_project(action: ConversationAction) -> ActionPreview:
    target, arguments = _target(action), dict(action.arguments or {})
    name, slug = str(arguments.get("name") or ""), str(arguments.get("slug") or target.get("project") or "")
    repositories = [r for r in target.get("repositories") or [] if isinstance(r, dict)]
    shown = [f"{r.get('url')}{' (main)' if r.get('primary') else ''}" for r in repositories]
    return ActionPreview(
        title=f"Create the project {name}" if name else "Create a project",
        title_phrase=ph("title.create_project", name=name),
        lines=[
            _line("name", "Name", name),
            _line("project_key", "Project key", slug),
            *([_line("repositories", "Repositories", "\n".join(shown))] if shown else []),
            _line(
                "what_happens",
                "What happens",
                "The project is created as a draft and you become its owner.",
                ph("value.project_happens"),
            ),
        ],
        warnings=[],
    )


def _copy_workflow(action: ConversationAction) -> ActionPreview:
    target, arguments = _target(action), dict(action.arguments or {})
    workflow, into = str(arguments.get("source_workflow") or ""), str(arguments.get("target_project") or "")
    source = f"{arguments.get('source_project') or ''} › {workflow}"
    changes = say(arguments.get("changes_summary"))
    pending = bool(target.get("target_pending"))
    return ActionPreview(
        title=f"Copy the workflow {workflow} into {into}" if workflow and into else "Copy a workflow",
        title_phrase=ph("title.copy_workflow", workflow=workflow, project=into),
        lines=[
            _line("source", "Source", source),
            _line("copy_into", "Copy into", f"{into} › {arguments.get('target_name') or workflow}"),
            *([_line("to_adjust", "To adjust afterwards", changes)] if changes else []),
            _line(
                "what_happens",
                "What happens",
                "A new workflow is created in the project; nothing existing is changed.",
                ph("value.copy_happens"),
            ),
        ],
        warnings=["Confirm the card that creates this project first."] if pending else [],
        warning_phrases=[ph("warning.project_not_yet")] if pending else [],
    )


def _bound_launch(action: ConversationAction) -> ActionPreview:
    target, arguments = _target(action), dict(action.arguments or {})
    where = _where(target)
    inputs = arguments.get("inputs")
    workflow = (
        str(target.get("workflow_name") or humanise(str(target.get("workflow") or "")).lower())
        or "a workflow"
    )
    project = (
        str(target.get("project_name") or humanise(str(target.get("project") or "")).lower()) or "a project"
    )
    return ActionPreview(
        title=f"Start {workflow} in {project}",
        title_phrase=ph("title.start_workflow", workflow=workflow, project=project),
        lines=[
            _line("title", "Title", say(arguments.get("title"))),
            *([_line("where", "Where", where)] if where else []),
            *(_lines(inputs) if isinstance(inputs, dict) else []),
            _line(
                "what_happens",
                "What happens",
                "A ticket is created in your name and its first step starts.",
                ph("value.launch_happens"),
            ),
        ],
        warnings=[],
    )


_TASK_HAPPENS = {
    "conversation": (
        "value.task_happens_here",
        "It runs in the background; its result comes back in this discussion.",
    ),
    "inbox": ("value.task_happens_inbox", "It runs in the background; its result comes back in your inbox."),
}


def summary_phrase_of(action: ConversationAction) -> Phrase | None:
    """The proposal's summary as a phrase (S63-116, every kind since S63-126): for a task started from a
    discussion, `summary.task` and its translations; for every other kind, the preview's keyed title (a work
    item request, a project, a copy, a bound launch, a pause, a note, a connector write), so a pending line,
    the Ask home and the embedded assistant never show the stored `summary` (the journal's audit text, with
    JSON and slugs). A proposal drafted after a restricted read carries `marked`: the web appends the mark in
    the person's language, so the mark an approver must read (ADR 0238) cannot be lost. A pure function of the
    stored row, as the preview is."""
    from .conversation_tasks import summary_phrase

    target = _target(action)
    phrase: Phrase | None
    if action.kind == "launch" and target.get("task") and not target.get("workflow"):
        inputs = (action.arguments or {}).get("inputs")
        question = say(inputs.get("question")) if isinstance(inputs, dict) else ""
        translated = target.get("description_i18n")
        phrase = summary_phrase(
            str(target.get("description") or ""),
            {str(k): str(v) for k, v in translated.items() if v} if isinstance(translated, dict) else None,
            question,
        )
    else:
        phrase = _preview(action).title_phrase
    if phrase is not None and action.tainted_restricted:
        phrase = phrase.model_copy(update={"marked": True})
    return phrase


def readable_title_of(action: ConversationAction) -> str:
    """The proposal's title in English, in plain words (no JSON, no slug), for a caller that reads only text
    (the MCP door, S63-126); the mark of a restricted draft stays on it for the approver."""
    title = _preview(action).title
    return f"{title}{MARKED_SUMMARY}" if action.tainted_restricted else title


def _task_launch(action: ConversationAction) -> ActionPreview:
    """An assistant's task started from a discussion (`run_task` with `confirm: proposal`; S63-94, keyed as
    S63-110 asked): the task's description, the question it was given and where its result comes back. No
    workflow, no project, no ticket: the person never reads the task's code name nor its other inputs (a
    captured card, file ids). A make is the exception (S63-153): two proposals of it may share their
    description and their question, so its card also shows what tells them apart, the sources its script
    reads, its form with the values and the script, folded."""
    target, arguments = _target(action), dict(action.arguments or {})
    description = str(target.get("description") or "").strip()
    translated = target.get("description_i18n")
    title_i18n = (
        {str(lang): _clip(str(text), TEXT_SHOWN) for lang, text in translated.items() if text}
        if description and isinstance(translated, dict)
        else {}
    )
    inputs = arguments.get("inputs")
    question = say(inputs.get("question")) if isinstance(inputs, dict) else ""
    key, happens = _TASK_HAPPENS.get(
        str(target.get("back") or ""), ("value.task_happens", "It runs in the background.")
    )
    return ActionPreview(
        script_change=_script_change(target),
        recipe=_recipe(inputs) if str(target.get("task")) == MAKE and isinstance(inputs, dict) else None,
        replaces=_replaces(target),
        title=_clip(description, TEXT_SHOWN) if description else "Start a background task",
        title_phrase=None if description else ph("title.start_task"),
        title_i18n=title_i18n,
        lines=[
            *([_line("question", "Question", question)] if question else []),
            _line("what_happens", "What happens", happens, ph(key)),
        ],
        warnings=[],
    )


def _recipe(inputs: dict[str, Any]) -> RecipeView:
    """What a proposed make does (S63-153), from its stored inputs, which the platform checked before the card
    was stored: the sources its script reads, its form with the values it would run with, its script."""
    reads = [
        RecipeRead(
            connector=str(tool["connector"]), operations=[str(o) for o in tool.get("operations") or []]
        )
        for tool in inputs.get("tools") or []
        if isinstance(tool, dict) and tool.get("connector")
    ]
    # The order the form was written in, its fields' and its tables' columns', not the database's (S63-156).
    schema = ordered(inputs.get("parameters"))
    properties = schema.get("properties") if isinstance(schema, dict) else None
    given = inputs.get("params")
    values: dict[str, Any] = given if isinstance(given, dict) else {}
    parameters = [
        RecipeValue(
            name=str(name), label=_label(name, field), value=say(_in_columns(field, values.get(name)))
        )
        for name, field in (properties.items() if isinstance(properties, dict) else [])
    ]
    script = inputs.get("script")
    shown = script if isinstance(script, str) and script else None
    return RecipeView(
        reads=reads,
        parameters=parameters[:LINES_MAX],
        script=shown[:SCRIPT_SHOWN] if shown is not None else None,
        script_truncated=shown is not None and len(shown) > SCRIPT_SHOWN,
    )


def _in_columns(field: Any, value: Any) -> Any:
    """A table's rows with their cells in the order of its columns; any other value as it is."""
    items = field.get("items") if isinstance(field, dict) else None
    columns = items.get("properties") if isinstance(items, dict) else None
    if not isinstance(columns, dict) or not isinstance(value, list):
        return value
    return [
        {**{c: row[c] for c in columns if c in row}, **row} if isinstance(row, dict) else row for row in value
    ]


def _label(name: Any, field: Any) -> str:
    """A form field's label: its title, else its name in words."""
    title = field.get("title") if isinstance(field, dict) else None
    return str(title) if title else humanise(str(name))


def _replaces(target: dict[str, Any]) -> ReplacedProposal | None:
    """The proposal this one replaced (S63-153), as the proposal kept it."""
    replaced = target.get("replaces")
    if not isinstance(replaced, dict) or not replaced.get("action") or not replaced.get("proposed_at"):
        return None
    return ReplacedProposal(action=str(replaced["action"]), proposed_at=replaced["proposed_at"])


def _script_change(target: dict[str, Any]) -> ScriptChange | None:
    """What a make proposal changes in a recipe's script, as the proposal kept it (S102-17): the
    assistant's sentence and the diff the platform computed when it applied the edits."""
    change = target.get("script_change")
    if not isinstance(change, dict):
        return None
    version = change.get("version")
    return ScriptChange(
        summary=str(change["summary"]) if change.get("summary") else None,
        diff=str(change["diff"]) if isinstance(change.get("diff"), str) else None,
        truncated=change.get("truncated") is True,
        artifact=str(change["artifact"]) if change.get("artifact") else None,
        version=version if isinstance(version, int) and not isinstance(version, bool) else None,
    )


def _source_title(card: SourceCard) -> Phrase:
    """The source's title as a phrase, so that a pending line and a receipt say it too."""
    translated = {lang: {"title": text} for lang, text in card.title_i18n.items()}
    return Phrase(key="title.write.other", params={"title": card.title}, i18n=translated)


def _write(action: ConversationAction) -> ActionPreview:
    """A connector's write: the card its source made, else the arguments as lines, then what the source says
    it would change."""
    diff = dict(action.diff or {})
    where = _line("where", "Where", humanise(action.need))
    card = card_of(diff)
    if card is not None:
        warnings, phrases = _write_warnings(action)
        return ActionPreview(
            title=card.title,
            title_i18n=card.title_i18n,
            title_phrase=_source_title(card),
            lines=[where, *card.lines],
            groups=card.groups,
            table=card.table,
            effect=card.effect,
            details=[
                _line("operation", "Action", action.operation),
                *_lines(dict(action.arguments or {}), limit=LINES_MAX),
            ],
            warnings=warnings,
            warning_phrases=phrases,
        )
    if len(diff) > 1:
        diff.pop(CARD, None)  # not a whole card: the fields beside it say the same
    shown: list[ActionLine] = [where]
    shown += _lines(dict(action.arguments or {}), limit=LINES_MAX)
    if isinstance(diff.get("text"), str) and diff["text"].strip():
        shown.append(_line("what_would_change", "What would change", _clip(diff["text"].strip())))
    else:
        shown += [
            ActionLine(
                label=f"Would change: {line.label.lower()}",
                value=line.value,
                label_key="label.would_change",
                label_params={"field": line.label.lower()},
            )
            for line in _lines(diff, limit=LINES_MAX)
        ]
    warnings, phrases = _write_warnings(action)
    title, title_phrase = _title_of_write(action.operation)
    return ActionPreview(
        title=title,
        title_phrase=title_phrase,
        lines=shown[:LINES_MAX],
        warnings=warnings,
        warning_phrases=phrases,
    )


def _write_warnings(action: ConversationAction) -> tuple[list[str], list[Phrase]]:
    """What the platform says of a write whatever its source says: who approves it, and its effects."""
    governed = action.status == "governed"
    warnings = ["A person with the right approves it in the console before it runs."] if governed else []
    phrases = [ph("warning.approval_in_console")] if governed else []
    effects = _target(action).get("effects") or []  # a connector opened to Ask (S63-121, ADR 0253)
    if "destructive" in effects:
        warnings.append("Cannot be undone.")
        phrases.append(ph("warning.cannot_be_undone"))
    if "external" in effects:
        warnings.append("Reaches people or systems outside the organisation.")
        phrases.append(ph("warning.external"))
    return warnings, phrases


def _application(action: ConversationAction) -> ActionPreview:
    target, arguments = _target(action), dict(action.arguments or {})
    name, project = str(arguments.get("name") or ""), str(target.get("project") or "")
    requirements = [str(r) for r in arguments.get("requirements") or []]
    return ActionPreview(
        title=f"Start the application {name} in {project}" if name and project else "Start an application",
        title_phrase=ph("title.start_application", name=name, project=project),
        lines=[
            _line("why_an_application", "Why an application", say(target.get("reason"))),
            _line("where", "Where", _where(target)),
            _line("starter", "Started from", say(target.get("starter"))),
            _line("repository", "Repository", say(target.get("repository"))),
            _line("requirements", "Requirements", _clip("\n".join(f"- {r}" for r in requirements))),
            _line(
                "what_happens",
                "What happens",
                "A repository is started from the starter, a ticket in the project delivers it, and you "
                "keep a link to both in your artifacts. Its code is not kept here.",
                ph("value.application_happens"),
            ),
        ],
        warnings=[],
    )


def _create_skill(action: ConversationAction) -> ActionPreview:
    target, arguments = _target(action), dict(action.arguments or {})
    name = str(arguments.get("name") or "")
    return ActionPreview(
        title=f"Keep the skill {name}",
        title_phrase=ph("title.keep_skill", name=name),
        lines=[
            _line("name", "Name", name),
            _line("skill_description", "When to use it", str(arguments.get("description") or "")),
            # The whole SKILL.md, never clipped: the person keeps exactly what they read.
            _line("skill_text", "Full text", str(arguments.get("skill_md") or "")),
            # In a project's discussion the card asks whose it is.
            *([] if target.get("project") else [_line("kept_for", "Kept for", "You", ph("value.you"))]),
            _line(
                "what_happens",
                "What happens",
                "A skill is kept. It gives no right: a later discussion may follow its instructions.",
                ph("value.skill_happens"),
            ),
        ],
        warnings=[],
    )


def _preview(action: ConversationAction) -> ActionPreview:
    if _target(action).get("source"):  # a write of a connector opened to Ask, whatever the connector is named
        return _write(action)
    if action.need == PLATFORM_NEED and action.operation == WORK_ITEM:
        return _work_item(action)
    if action.need == PLATFORM_NEED and action.operation == ITEM_ACTION:
        return _item_action(action)
    if action.need == PLATFORM_NEED and action.operation == SAVE:
        return _save(action)
    if action.need == PLATFORM_NEED and action.operation == COMMENT:
        return _comment(action)
    if action.need == PLATFORM_NEED and action.operation == CREATE_PROJECT:
        return _create_project(action)
    if action.need == PLATFORM_NEED and action.operation == COPY_WORKFLOW:
        return _copy_workflow(action)
    if action.need == PLATFORM_NEED and action.operation == START_APPLICATION:
        return _application(action)
    if action.need == PLATFORM_NEED and action.operation == CREATE_SKILL:
        return _create_skill(action)
    if action.kind == "launch" and _target(action).get("task") and not _target(action).get("workflow"):
        return _task_launch(action)
    if action.kind == "launch":
        return _bound_launch(action)
    return _write(action)


def preview_of(action: ConversationAction) -> ActionPreview:
    """The preview; a proposal made after a restricted read says so in a warning of its own, and its title
    (the proposal's summary for some kinds) carries no English mark: the approver reads the summary."""
    built = _preview(action)
    if not action.tainted_restricted:
        return built
    if built.title.endswith(MARKED_SUMMARY):
        built.title = built.title.removesuffix(MARKED_SUMMARY)
    if not built.restricted:
        built.restricted = True
        built.warnings.append("Drafted after reading restricted content.")
        built.warning_phrases.append(ph("warning.restricted_mark"))
    return built


def _item_path(target: dict[str, Any], result: dict[str, Any]) -> str | None:
    project = result.get("project") or target.get("project")
    item = result.get("work_item_id") or target.get("work_item_id")
    return f"/p/{project}/items/{item}" if project and item else None


def receipt_of(action: ConversationAction) -> ActionReceipt | None:
    """What was done, for an executed action; `None` before."""
    if action.status != "executed":
        return None
    target, result = _target(action), dict(action.result or {})
    if action.need == PLATFORM_NEED and action.operation == WORK_ITEM:
        key = result.get("work_item_key")
        return ActionReceipt(
            text=f"Created {key}" if key else "Created",
            href=_item_path(target, result),
            phrase=ph("receipt.created", key=str(key)) if key else ph("receipt.created_bare"),
        )
    if action.need == PLATFORM_NEED and action.operation == ITEM_ACTION:
        kind = str(result.get("action") or "")
        did = _DID.get(kind, "Done on")
        item = str(result.get("work_item") or "")
        return ActionReceipt(
            text=f"{did} {item}".strip(),
            href=_item_path(target, {}),
            phrase=ph(f"receipt.did.{kind}" if kind in _DID else "receipt.did_other", work_item=item),
        )
    if action.need == PLATFORM_NEED and action.operation == SAVE:
        item = str(result.get("work_item") or "")
        return ActionReceipt(
            text=f"Saved to {item or 'the ticket'}",
            href=_item_path(target, {}),
            phrase=ph("receipt.saved_to", work_item=item),
        )
    if action.need == PLATFORM_NEED and action.operation == COMMENT:
        item = str(result.get("work_item") or "")
        return ActionReceipt(
            text=f"Commented on {item or 'the ticket'}",
            href=_item_path(target, {}),
            phrase=ph("receipt.commented", work_item=item),
        )
    if action.need == PLATFORM_NEED and action.operation == CREATE_PROJECT:
        project = str(result.get("project") or "")
        return ActionReceipt(
            text=f"Created the project {project}",
            href=f"/p/{project}" if project else None,
            phrase=ph("receipt.project_created", project=project),
        )
    if action.need == PLATFORM_NEED and action.operation == COPY_WORKFLOW:
        project, workflow = str(result.get("project") or ""), str(result.get("workflow") or "")
        return ActionReceipt(
            text=f"Copied {workflow} into {project}",
            href=f"/p/{project}/workflow" if project else None,
            phrase=ph("receipt.workflow_copied", workflow=workflow, project=project),
        )
    if action.need == PLATFORM_NEED and action.operation == START_APPLICATION:
        name = str((action.arguments or {}).get("name") or "")
        return ActionReceipt(
            text=f"Started the application {name}",
            href=_item_path(target, result),
            phrase=ph("receipt.application_started", name=name),
        )
    if action.need == PLATFORM_NEED and action.operation == CREATE_SKILL:
        name = str(result.get("name") or "")
        skill = result.get("skill_id")
        return ActionReceipt(
            text=f"Kept the skill {name}",
            href=f"/skills/own/{skill}" if skill else None,  # S109-10's page
            phrase=ph("receipt.skill_kept", name=name),
        )
    if (
        action.kind == "launch"
        and target.get("task")
        and not target.get("workflow")
        and target.get("description")
    ):
        # What the task was asked tells two of its receipts apart; its description is the same for every
        # start of the task, so it is said only when nothing was asked, in the person's language (S63-116).
        inputs = (action.arguments or {}).get("inputs")
        question = say(inputs.get("question")) if isinstance(inputs, dict) else ""
        if asked := _clip(" ".join(question.split()), RECEIPT_ASKED):
            return ActionReceipt(
                text=f"Started: {asked}",
                href=_item_path(target, result),
                phrase=ph("receipt.task_asked", question=asked),
            )
        what = " ".join(str(target["description"]).split()).rstrip(".")
        translated = target.get("description_i18n")
        return ActionReceipt(
            text=f"Started: {what}",
            href=_item_path(target, result),
            phrase=Phrase(
                key="receipt.task_started",
                params={"what": what},
                i18n={
                    str(lang): {"what": " ".join(str(text).split()).rstrip(".")}
                    for lang, text in (translated.items() if isinstance(translated, dict) else [])
                    if text
                },
            ),
        )
    if action.kind == "launch":
        key = result.get("work_item_key")
        return ActionReceipt(
            text=f"Created {key}" if key else "Started",
            href=_item_path(target, result),
            phrase=ph("receipt.created", key=str(key)) if key else ph("receipt.started"),
        )
    card = card_of(dict(action.diff or {}))
    if card is not None:
        translated_title = {lang: {"operation": text} for lang, text in card.title_i18n.items()}
        return ActionReceipt(
            text=f"Done: {card.title}",
            phrase=Phrase(key="receipt.done", params={"operation": card.title}, i18n=translated_title),
        )
    return ActionReceipt(
        text=f"Done: {humanise(action.operation)}",
        phrase=ph("receipt.done", operation=humanise(action.operation)),
    )
