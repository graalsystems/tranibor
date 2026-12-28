# SPDX-License-Identifier: Apache-2.0
"""One service turns a block into cards (ADR 0391, S112-25). The platform's own drawing and a partner's page
both read through it, so a page never reads more than a block shows.

The rules are `tranibor_core.plugins.app_cards`'; this module brings the rows and the rights. Everything is
read a page at a time: one query of each kind for all the cards of a block, never one per card.

What is offered is what `human_decisions.decide` accepts: the same pending request, the same assignee, the
same comparison of groups (`require_answers_for`), and nothing while another answer is still being acted on.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ActionStatus, HumanActor, Workflow, artifact_digest, inline_bytes
from tranibor_core import WorkflowEngine, utcnow
from tranibor_core.errors import TraniborError
from tranibor_core.plugins import app_cards
from tranibor_core.plugins import apps as app_files

from ...app_sessions import AppContext
from ...db.models import Action, ArtifactRecord, HumanRequest, WorkflowDef, WorkItem
from ...errors import ApiError, not_found
from ...logging import get_logger
from .. import plugin_files, work_item_messages
from ..artifacts import SENT_BY_A2A, SENT_BY_PERSON, filename_of, sent_by_caller
from ..definitions import workflow_model
from ..human_assignee import actor_of_the_step, assignee_from_actor, assignees_of_requests, sla_passed
from ..human_decisions import require_answers_for
from ..pending_requests import already_answered_here, by_default
from ..tickets import state_read
from . import queries

log = get_logger("tranibor.apps.screens")

#: The blocks that show work items one by one.
CARDS = ("decisions", "list", "agenda")


@dataclass
class Reading:
    """One request of one person of one installation."""

    ctx: AppContext
    session: AsyncSession
    files: plugin_files.AppFiles
    words: app_cards.Words
    scope: queries.Scope
    #: definition id → its model; `None` for one that no longer parses
    models: dict[str, Workflow | None] = field(default_factory=dict)

    @property
    def app(self) -> Mapping[str, Any]:
        document: Mapping[str, Any] = self.files.document
        return document


async def reading(ctx: AppContext, session: AsyncSession) -> Reading:
    """The app as this installation pins it; 404 when nobody can read it any more."""
    installation = ctx.installation
    files = await plugin_files.app_at(
        session, installation.org_id, installation.plugin_digest, installation.app_name
    )
    if files is None:
        log.warning("apps.screens.unreadable", app=ctx.app, digest=installation.plugin_digest)
        raise not_found("App", ctx.app)
    workflows = await queries.workflows_of(session, ctx.project_id, ctx.project.default_workflow)
    scope = queries.Scope(workflows, installation.time_zone, utcnow())
    words = app_cards.translator(files.texts, installation.language)
    return Reading(ctx, session, files, words, scope)


# -- finding ----------------------------------------------------------------------------------------------


def screen_of(found: Reading, screen_id: str) -> Mapping[str, Any]:
    """A screen the caller's role opens; 404 for any other."""
    screen: Mapping[str, Any]
    for screen in app_cards.screens_of(found.app, found.ctx.role):
        if screen["id"] == screen_id:
            return screen
    raise not_found("Screen", screen_id)


def block_of(found: Reading, screen_id: str, block_id: str) -> Mapping[str, Any]:
    blocks: list[Mapping[str, Any]] = screen_of(found, screen_id)["blocks"]
    for block in blocks:
        if block["id"] == block_id:
            return block
    raise not_found("Block", block_id)


def _missing(found: Reading, screen_id: str, block: Mapping[str, Any], workflow: str) -> bool:
    if workflow in found.scope.workflows.active:
        return False
    log.warning(
        "apps.screens.workflow_missing",
        app=found.ctx.app,
        screen=screen_id,
        block=block["id"],
        workflow=workflow,
    )
    return True


def _sort_of(block: Mapping[str, Any]) -> Mapping[str, Any] | None:
    declared: Mapping[str, Any] | None = block["source"].get("sort")
    if declared is None and block["type"] == "agenda":
        return {"by": block["date"]}
    return declared


# -- the cards --------------------------------------------------------------------------------------------


async def _models(found: Reading, items: Sequence[WorkItem]) -> dict[str, Workflow | None]:
    """The workflow of each work item: the version it was born in, else the project's default."""
    workflows = found.scope.workflows
    known = {row_id for ids in workflows.ids.values() for row_id in ids}
    default = workflows.active.get(workflows.default or "")
    of = {item.id: item.workflow_def_id if item.workflow_def_id in known else default for item in items}
    wanted = {row_id for row_id in of.values() if row_id and row_id not in found.models}
    if wanted:
        rows = await found.session.execute(select(WorkflowDef).where(WorkflowDef.id.in_(wanted)))
        for row in rows.scalars():
            try:
                found.models[row.id] = workflow_model(row)
            except (TraniborError, ValueError):
                log.warning("apps.screens.workflow_unreadable", workflow=row.name, version=row.version)
                found.models[row.id] = None
    return {item_id: found.models.get(row_id or "") for item_id, row_id in of.items()}


@dataclass(frozen=True, slots=True)
class _Waiting:
    """A work item's pending request, and the transitions of it this person may take."""

    request: HumanRequest
    takeable: Mapping[str, Mapping[str, Any]]


def _may_answer(found: Reading, assignee: Any, *, after_sla: bool) -> bool:
    try:
        require_answers_for(
            found.ctx.principal,
            assignee,
            found.ctx.answers_for,
            found.ctx.project,
            after_sla=after_sla,
        )
    except ApiError:
        return False
    return True


async def _waiting(
    found: Reading, items: Sequence[WorkItem], models: Mapping[str, Workflow | None]
) -> dict[str, _Waiting]:
    open_items = {item.id: item for item in items if item.closed_at is None and models.get(item.id)}
    if not open_items:
        return {}
    rows = await found.session.execute(
        select(HumanRequest)
        .where(HumanRequest.work_item_id.in_(open_items), HumanRequest.decided_at.is_(None))
        .order_by(HumanRequest.requested_at.desc(), HumanRequest.id.desc())
    )
    asked: dict[str, list[HumanRequest]] = {}
    for row in rows.scalars():
        asked.setdefault(str(row.work_item_id), []).append(row)
    pending = []
    for item_id, requests in asked.items():
        workflow = models[item_id]
        assert workflow is not None
        if chosen := by_default(workflow, requests):
            pending.append((open_items[item_id], chosen))
    if not pending:
        return {}
    assignees = await assignees_of_requests(found.session, pending)
    answered = {}
    for (item, row), assignee in zip(pending, assignees, strict=True):
        workflow = models[item.id]
        assert workflow is not None
        after_sla = sla_passed(row)
        if not _may_answer(found, assignee, after_sla=after_sla):
            continue
        if item.state == WorkflowEngine(workflow).question_state() and await already_answered_here(
            found.session, workflow, item, row
        ):
            continue
        takeable = {}
        for transition_id, asks in app_cards.offered(row.transition_id, row.payload or {}).items():
            actor = actor_of_the_step(workflow, transition_id)
            if not isinstance(actor, HumanActor):
                continue
            # Another transition than the request's own: its group too is one the role answers for.
            if transition_id != row.transition_id and not (assignee and assignee.reassigned):
                other = assignee_from_actor(actor, found.ctx.project.slug)
                if not _may_answer(found, other, after_sla=after_sla):
                    continue
            takeable[transition_id] = asks
        if takeable:
            answered[item.id] = _Waiting(row, takeable)
    return answered


@dataclass
class _Outputs:
    """What one work item's outputs and handed files give a card."""

    values: dict[str, Any] = field(default_factory=dict)
    documents: dict[str, dict[str, Any]] = field(default_factory=dict)
    photos: list[dict[str, Any]] = field(default_factory=list)
    revisions: dict[str, tuple[int, str]] = field(default_factory=dict)


def _file(row: ArtifactRecord) -> dict[str, Any]:
    return {"id": row.id, "name": filename_of(row), "media_type": row.media_type, "bytes": row.size}


async def _outputs(found: Reading, block: Mapping[str, Any], ids: Sequence[str]) -> dict[str, _Outputs]:
    """One query for the whole page. An inline output whose content no longer matches its digest gives
    nothing; a stored file is checked when its bytes are read."""
    names = app_cards.outputs_named(block)
    photos = bool((block.get("card") or {}).get("photos"))
    of: dict[str, _Outputs] = {item_id: _Outputs() for item_id in ids}
    if not ids or not (names or photos):
        return of
    wanted: list[Any] = [ArtifactRecord.name.in_(names)]
    if photos:
        wanted += [ArtifactRecord.run_id.startswith(by) for by in (SENT_BY_PERSON, SENT_BY_A2A)]
    rows = await found.session.execute(
        select(ArtifactRecord)
        .where(ArtifactRecord.work_item_id.in_(ids), or_(*wanted))
        .order_by(ArtifactRecord.work_item_id, ArtifactRecord.name, ArtifactRecord.version)
    )
    latest: dict[tuple[str, str], ArtifactRecord] = {}
    handed: dict[tuple[str, str], ArtifactRecord] = {}
    for row in rows.scalars():  # by version: the last one wins
        key = str(row.work_item_id), row.name
        # A file somebody sent is a photo, never an output: it may bear the name of one (S112-63).
        if sent_by_caller(row):
            handed[key] = row
        else:
            latest[key] = row
    for (item_id, name), row in latest.items():
        if name not in names:
            continue
        mine = of[item_id]
        mine.revisions[name] = (row.version, row.digest)
        if row.storage_key is None:
            if artifact_digest(inline_bytes(row.content)) != row.digest:
                log.error("apps.screens.output_corrupted", work_item=item_id, name=name, v=row.version)
                continue
            mine.values[name] = row.content
        mine.documents[name] = _file(row)
    for (item_id, name), row in sorted(handed.items()):
        if photos and app_cards.is_image(row.media_type):
            of[item_id].photos.append(_file(row))
            of[item_id].revisions[name] = (row.version, row.digest)
    return of


async def _held(found: Reading, ids: Sequence[str]) -> set[str]:
    """The work items with an action that waits for an approval in the console."""
    rows = await found.session.execute(
        select(Action.work_item_id)
        .where(
            Action.project_id == found.ctx.project_id,
            Action.work_item_id.in_(ids),
            Action.status == ActionStatus.PENDING_APPROVAL.value,
            Action.imported.is_(False),
        )
        .distinct()
    )
    return {str(item_id) for item_id in rows.scalars()}


def _facts(item: WorkItem) -> dict[str, Any]:
    closed = item.closed_at
    return {
        "id": item.id,
        "key": item.tracker_key,
        "title": item.title,
        "state": item.state,
        "created_at": app_cards.aware(item.created_at),
        "updated_at": app_cards.aware(item.updated_at),
        "closed_at": app_cards.aware(closed) if closed else None,
        "fields": item.fields or {},
    }


@dataclass(frozen=True, slots=True)
class Drawn:
    """A card, with what a decision on it needs (S112-26)."""

    card: dict[str, Any]
    item: WorkItem
    #: the pending request, when the card offers a choice
    request: HumanRequest | None


async def _draw(found: Reading, block: Mapping[str, Any], items: Sequence[WorkItem]) -> list[Drawn]:
    if not items:
        return []
    ids = [item.id for item in items]
    models = await _models(found, items)
    waiting = await _waiting(found, items, models) if block.get("choices") else {}
    outputs = await _outputs(found, block, ids)
    messages = await work_item_messages.last_ids(found.session, ids)
    held = await _held(found, ids)
    drawn = []
    for item in items:
        workflow = models.get(item.id)
        state = workflow.states.get(item.state) if workflow else None
        display, outcome = state_read(item, state)
        facts, mine, asked = _facts(item), outputs[item.id], waiting.get(item.id)
        choices = (
            app_cards.choices(
                block,
                facts,
                mine.values,
                words=found.words,
                request_payload=asked.request.payload or {},
                takeable=asked.takeable,
            )
            if asked
            else []
        )
        request = asked.request if asked and choices else None
        card = app_cards.card(
            block,
            facts,
            mine.values,
            words=found.words,
            state_display=found.words(display),
            outcome=outcome,
            documents=mine.documents,
            photos=mine.photos,
            held=item.id in held,
            request_id=request.id if request else None,
            choices=choices,
        )
        card["seen"] = app_cards.seen(
            card,
            state=item.state,
            request_id=card["request_id"],
            revisions=mine.revisions,
            last_message=messages.get(item.id),
        )
        drawn.append(Drawn(card, item, request))
    return drawn


async def read_card(found: Reading, screen_id: str, block_id: str, item_id: str) -> Drawn:
    """The card of `item_id` as the block shows it NOW; 404 for anything it does not show: another
    workflow's work item, another customer's, one that left the states, one that is restricted."""
    block = block_of(found, screen_id, block_id)
    if block["type"] not in CARDS or _missing(found, screen_id, block, block["source"]["workflow"]):
        raise not_found("Item", item_id)
    item = await queries.shown_item(found.session, found.scope, block["source"], item_id)
    if item is None:
        raise not_found("Item", item_id)
    (drawn,) = await _draw(found, block, [item])
    drawn.card["messages"] = [
        {"at": app_cards.aware(row.at), "text": row.text, "via": row.via, "sender": row.sender}
        for row in await work_item_messages.of_item(found.session, item)
    ]
    return drawn


# -- the blocks -------------------------------------------------------------------------------------------


def _assistant_document(root: Any, name: str) -> Mapping[str, Any] | None:
    manifest = app_files.read_app(root, "plugin.yaml")
    for ref in (manifest.get("contents") or {}).get("assistants") or []:
        document: Mapping[str, Any] = app_files.read_app(root, str(ref))
        if (document.get("metadata") or {}).get("name") == name:
            return document
    return None


async def _assistant(found: Reading, name: str) -> dict[str, Any] | None:
    """The name and first words of an assistant of the pinned version, in the installation's language."""
    installation = found.ctx.installation
    root = await plugin_files.root_of(found.session, installation.org_id, installation.plugin_digest)
    if root is None:
        return None
    try:
        document = _assistant_document(root, name)
    except app_files.AppFileError as refused:
        log.warning("apps.screens.assistant_unreadable", assistant=name, problems=refused.problems[:3])
        return None
    if document is None:
        return None
    metadata = document["metadata"]
    said = (metadata.get("i18n") or {}).get(installation.language) or {}
    return {
        "name": said.get("display_name") or metadata["display_name"],
        "welcome": said.get("description") or metadata.get("description"),
    }


async def _total(found: Reading, block: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
    declared = block["value"]
    if declared["count"]:
        count = await queries.count_items(found.session, found.scope, block["source"])
        return {"value": count, "format": declared.get("format", "number")}, False
    if "sum" not in declared:
        return {"value": None, "format": declared.get("format", "number")}, False
    values = await queries.values_of(found.session, found.scope, block["source"], declared["sum"])
    value, partial = app_cards.total(values)
    return {"value": value, "format": declared.get("format", "number")}, partial


async def read_block(
    found: Reading, screen_id: str, block: Mapping[str, Any], *, cursor: str | None = None
) -> dict[str, Any]:
    """One block with what it shows; `cursor` asks the next cards of one that lists them."""
    words, kind = found.words, str(block["type"])
    drawn: dict[str, Any] = {"id": block["id"], "type": kind}
    for key in ("title", "help", "empty"):
        if key in block:
            drawn[key] = words(block[key])
    if "opens" in block:
        opened = {s["id"] for s in app_cards.screens_of(found.app, found.ctx.role)}
        if block["opens"] in opened:
            drawn["opens"] = block["opens"]
    if kind == "text":
        installation = found.ctx.installation
        drawn["text"] = app_cards.settings_text(
            words(block["text"]), installation.settings or {}, found.app.get("settings")
        )
        return drawn
    if kind == "conversation":
        if (assistant := await _assistant(found, block["assistant"])) is None:
            drawn["unavailable"] = "assistant_missing"
        else:
            drawn["assistant"] = assistant
        return drawn
    workflow = block["start"]["workflow"] if kind == "start" else block["source"]["workflow"]
    if _missing(found, screen_id, block, workflow):
        drawn["unavailable"] = "workflow_missing"
        return drawn
    if kind == "start":
        row = await found.session.get(WorkflowDef, found.scope.workflows.active[workflow])
        metadata = workflow_model(row).metadata
        attachments = metadata.attachments.model_dump(mode="json") if metadata.attachments else None
        drawn["start"] = app_cards.start_form(block["start"], metadata.inputs, attachments, words=words)
    elif kind == "total":
        drawn["value"], drawn["partial"] = await _total(found, block)
    else:
        items, next_cursor = await queries.select_items(
            found.session,
            found.scope,
            block["source"],
            sort=_sort_of(block),
            block=f"{found.ctx.installation.id}/{screen_id}/{block['id']}",
            cursor=cursor,
        )
        drawn["cards"] = [one.card for one in await _draw(found, block, items)]
        drawn["next_cursor"] = next_cursor
        drawn["all_at_once"] = bool(block.get("all_at_once"))
    return drawn


async def read_screen(found: Reading, screen_id: str) -> dict[str, Any]:
    screen = screen_of(found, screen_id)
    return {
        "id": screen["id"],
        "title": found.words(screen["title"]),
        "read_at": found.scope.now,
        "blocks": [await read_block(found, screen_id, block) for block in screen["blocks"]],
    }


async def asked_of(
    found: Reading, block: Mapping[str, Any], *, sort: Mapping[str, Any] | None = None
) -> dict[str, HumanRequest]:
    """The work items of a `decisions` block that wait for a decision of the caller, with the request each
    one waits on; none for another block. 100 work items are looked at, in `sort`'s order or the block's."""
    if block["type"] != "decisions" or not found.ctx.answers_for:
        return {}
    if block["source"]["workflow"] not in found.scope.workflows.active:
        return {}
    items, _ = await queries.select_items(
        found.session,
        found.scope,
        block["source"],
        sort=sort,
        block=block["id"],
        limit=app_cards.WAITING_MOST + 1,
    )
    models = await _models(found, items)
    declared = {choice["transition"] for choice in block["choices"]}
    return {
        item_id: asked.request
        for item_id, asked in (await _waiting(found, items, models)).items()
        if declared & set(asked.takeable)
    }


async def waiting_of(found: Reading, screens: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """By screen, how many cards of its `decisions` blocks wait for a decision of the caller, 99 at most:
    the rule that draws the choices, without drawing the cards."""
    counts = {}
    for screen in screens:
        waiting: set[tuple[str, str]] = set()
        for block in screen["blocks"]:
            waiting.update((block["id"], item_id) for item_id in await asked_of(found, block))
        counts[screen["id"]] = app_cards.waiting_most(waiting)
    return counts


async def stored_file(found: Reading, drawn: Drawn, file_id: str) -> ArtifactRecord:
    """The revision the card names under `file_id`; 404 for any other. An output has no project of its own:
    it is looked up with its work item, never by its id alone."""
    named = {f["id"] for f in (*drawn.card["documents"], *drawn.card["photos"])}
    if file_id not in named:
        raise not_found("File", file_id)
    row = (
        await found.session.execute(
            select(ArtifactRecord).where(
                ArtifactRecord.id == file_id, ArtifactRecord.work_item_id == drawn.item.id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("File", file_id)
    return row
