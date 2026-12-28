# SPDX-License-Identifier: Apache-2.0
"""An artifact a make wrote is made again from its recipe, by its owner's hand or on a schedule (S97-11, ADR
0309 §5): the next version, checked as any other.

**What runs.** The recipe of the artifact's newest revision a make wrote (`tranibor_core.make.Recipe`): the
same request and the same script, byte for byte, with its owner's current values of its parameters (S102-05,
ADR 0334 §5: `artifact_heads.recipe_params`, set by `services.recipe_params`, else the values it ran with),
in the release's CURRENT `make` image (the one `TRANIBOR_JOB_IMAGES` maps, which is the only image whose pod
the platform closes: `tranibor_core.make.closed_job`). The image the recipe names is recorded, never pulled
again.

**On which files.** The same input documents as they are NOW: for each file the recipe read, the newest ready
document of the artifact's discussion that bears its name, so that giving a file again under its name is its
next version (`discussion_files.documents_now`), read with the owner's rights at that moment. A discussion
that was erased, a file no longer there, or one the owner no longer reads, refuses the run with a sentence
(409 or 403, with its `code`): it never runs on fewer files.

**Where it goes.** A make like any other (`make_jobs`): a work item of the task in the owner's personal space,
started by `assistant_tasks.start_run` with the task's cost cap as its budget, the files handed to it, one job
step with no network; its delivery writes the ONE file of `out/` the recipe names as the artifact's next
version, on the same head (the discussion, the owner and the name are the head's), tainted by its inputs,
render-checked before the discussion is told, with two proposals again for its findings. Nothing is published:
its readers read the version the owner published until the owner publishes again (ADR 0295 §9).

**By hand.** `make_again`: the owner, in their session (an API token is refused, as for the make itself), and
nobody else (404, as for every gesture on a person's artifact, `person_artifacts.owned_head`).

**On a schedule.** `put_schedule` stores a cron in an IANA time zone on an artifact that has a recipe, for its
owner only, at most once an hour (`MIN_GAP`). The API's task loop (`assistant_tasks.task_loop`, the scheduler
of a person's task subscriptions, ADR 0137) runs `run_due` each minute: a window within `CATCH_UP` is CLAIMED
by one conditional update of `last_window`, and the work item's key carries the artifact and the window, so a
window makes one run and one version whatever the passes and the replicas (ADR 0008). Each window runs as the
owner, with their rights at that moment (`deps.principal_for_user`): an owner who left the organisation, lost
the assistant, or no longer reads an input, or an input that is gone, STOPS the schedule (`stopped`, said in
the discussion); a budget spent or an assistant not ready skips that window only (`last_refusal`). A call of
the run that would need a person stops it too, at the call (`stop_for`, ADR 0334 §3, `task_reads`). The
schedule is the owner's standing confirmation of a script they confirmed once, so the task's `confirm:
proposal` is met by it and nobody rewrites the script in between; its run's initiator is `subscriber:<email>`
(ADR 0273 §12). A revision that reads in its owner's name starts only under their delegation of it (S102-12,
ADR 0338 §2, `automation_delegations`): without one that holds, the window is not started and the schedule
stops saying "agree to the reads on its page"; the run's work item names the delegation, under which each of
its reads in their name is judged. Moving the schedule to a revision the delegation does not cover asks for a
new agreement first. A revision that names a read the organisation's policy forbids, or one of a connector
kept off schedules, is neither scheduled nor started (409 `not_on_schedule`, S108-02, ADR 0356 §3).
A schedule that is on, or that its owner paused, holds its discussion against the retention
(`assistant_retention`); each run it starts, and turning it on again, move the discussion's clock (ADR 0356 §7
as amended).

**Testing the schedule now.** `rehearse` (S102-27, ADR 0338 §2): the owner, in their session, starts now the
run the schedule would start at its next window, by the same path (the revision the schedule runs, as the
owner with their rights at that moment, the organisation's switch, then `for_scheduled_start`, its initiator
`subscriber:`, its work item naming the delegation its reads in their name are judged under), so that its
success proves the next window's. It is a real run, and writes the artifact's next version as a window's does.
It leaves the schedule as it was: it claims no window, is never the schedule's last run, and a refusal stops
nothing. Refused before it starts, it answers the refusal (409 `delegation_required`, …) and starts nothing; a
call of it refused under the delegation is said on the run (`make_jobs.REHEARSAL_REFUSED`), never by stopping
the schedule.

**Suspended** (S108-03, ADR 0356 §4, `services.org_automations`). An administrator's suspension starts no
window and refuses the owner's `put_schedule`, `delete_schedule` and `rehearse`, and its pause, resume and
deletion from My space (409 `automation_suspended`); a run by hand stays theirs, and what stops a schedule by
itself still stops a suspended one.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.cron import min_gap, next_fire
from tranibor_core.make import TASK, Recipe, tool_names
from tranibor_core.make import recipe_tools as tools_of

from ..audit import record as audit
from ..db.models import (
    AgentSessionRecord,
    ArtifactSchedule,
    AssistantInstallation,
    ConversationAction,
    Organization,
    User,
    WorkItem,
)
from ..decision_session import require_person_session
from ..errors import ApiError, not_found, unprocessable
from ..logging import get_logger
from ..rbac import Permission, Principal
from . import assistants, discussion_files, make_jobs, person_artifacts, recipe_tools, scheduled_reads
from .assistant_access import holds
from .assistant_tasks import ON_DEMAND, latest_window, over_budget, start_run, task_declaration
from .conversation_turns import retention_until
from .conversation_web import is_tainted
from .handed_files import HandedFile, slug

logger = get_logger("tranibor.make_again")

#: The shortest gap between two windows of a schedule: a make is a pod, a sandbox and a render check.
MIN_GAP: Final = timedelta(hours=1)
#: The trigger a schedule's run carries (its initiator is the person's standing subscription, ADR 0273 §12).
SCHEDULE: Final = "schedule"

#: The refusals, each with its `code`. Those of `STOPS` stop a schedule; the others skip one window.
NO_RECIPE: Final = "no_recipe"
DISCUSSION_GONE: Final = "discussion_gone"
INPUT_GONE: Final = "input_gone"
INPUT_UNREADABLE: Final = "input_unreadable"
ASSISTANT_GONE: Final = "assistant_gone"
NOT_IN_AUDIENCE: Final = "not_in_audience"
NOT_READY: Final = "assistant_not_ready"
OVER_BUDGET: Final = "over_budget"
#: What an owner who no longer holds the artifact is told by their schedule: a 404 to a request.
OWNER_GONE: Final = "owner_gone"
#: A version named to run (by hand, or the one a schedule is set on) that no make wrote (ADR 0334 §6).
NOT_A_RECIPE: Final = "revision_not_a_recipe"
#: A run named to run again after that is not one of the artifact's (S102-08).
NOT_A_RUN: Final = "not_a_run"
#: A scheduled run of a revision that reads in its owner's name with no delegation that holds for it (S102-12,
#: ADR 0338 §2): not started, and its schedule stops ("agree to the reads on its page").
DELEGATION_REQUIRED: Final = "delegation_required"
#: A revision that names a read a scheduled run cannot make (S108-02, ADR 0356 §3): not scheduled, not
#: started, and a schedule that meets it stops.
NOT_ON_SCHEDULE: Final = scheduled_reads.NOT_ON_SCHEDULE
#: A replay (ADR 0341 §3) with no previous run to answer its calls, or of a proposal that is not a revision of
#: this artifact's recipe proposed in its discussion.
NO_RUN_TO_REPLAY: Final = "no_run_to_replay"
NOT_A_PROPOSED_REVISION: Final = "not_a_proposed_revision"
#: Testing the schedule of an artifact that has none (S102-27).
NOT_SCHEDULED: Final = "not_scheduled"
#: A recipe that names tools where the organisation's `automations` is not `on` (ADR 0334 §8, S102-10): its
#: schedule stops and says so, and turning the setting on again does not start it without its owner.
AUTOMATIONS_OFF: Final = recipe_tools.AUTOMATIONS_OFF
#: A copy of an offered tool runs only the revision of the offer it follows, while its approval holds (ADR
#: 0338 §1, S102-11, `tool_offers.copy_refusal`): a revoked approval stops its schedule.
TAKEN_TOOL: Final = "taken_tool"
OFFER_REVOKED: Final = "offer_revoked"
#: An administrator suspended the automation (S108-03, ADR 0356 §4): its owner neither sets nor removes its
#: schedule. Not a `STOPS`: no window is started while it holds.
SUSPENDED: Final = "automation_suspended"
STOPS: Final = frozenset(
    {
        AUTOMATIONS_OFF,
        TAKEN_TOOL,
        OFFER_REVOKED,
        NO_RECIPE,
        DISCUSSION_GONE,
        INPUT_GONE,
        INPUT_UNREADABLE,
        ASSISTANT_GONE,
        NOT_IN_AUDIENCE,
        OWNER_GONE,
        NOT_A_RECIPE,
        DELEGATION_REQUIRED,
        NOT_ON_SCHEDULE,
    }
)


def _refused(code: str, sentence: str, status: int = 409) -> ApiError:
    return ApiError(status, "Forbidden" if status == 403 else "Conflict", sentence, extra={"code": code})


def refuse_suspended(found: ArtifactSchedule | None) -> None:
    """A suspension is the administrator's to lift (ADR 0356 §4): the owner's gestures on the schedule are
    refused, so that it is not shaken off by making the schedule again."""
    if found is None or found.suspended_at is None:
        return
    reason = (found.suspended_reason or "").rstrip(". ")
    raise _refused(
        SUSPENDED,
        f"an administrator suspended this automation: {reason}. Only an administrator can resume it; you can "
        "still run it by hand",
    )


def code_of(error: ApiError) -> str:
    """The refusal's code; a 404 from the door is an owner who no longer holds the artifact."""
    if error.status_code == 404:
        return OWNER_GONE
    return str(error.extra.get("code") or "")


@dataclass(frozen=True, slots=True)
class Prepared:
    """What a recipe run again needs, read with the owner's rights now."""

    artifact_id: str
    name: str
    recipe: Recipe
    record: AgentSessionRecord
    files: list[discussion_files.KeptFile]
    organisation: Organization
    row: AssistantInstallation
    user: User
    #: The values of the recipe's parameters the run takes: its owner's current ones (S102-05, ADR 0334 §5).
    params: dict[str, object] | None = None
    #: The version whose recipe runs (ADR 0334 §6): the one named, else the newest a make wrote.
    version: int | None = None


async def prepared(
    session: AsyncSession, principal: Principal, artifact_id: str, *, version: int | None = None
) -> Prepared:
    """The artifact `principal` owns, the recipe of its revision `version` (the newest a make wrote when none
    is named) and its inputs as they are now; refused with a sentence otherwise (404 for anyone but its owner,
    as if it did not exist)."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    made = (
        await person_artifacts.made_revision(session, head)
        if version is None
        else await person_artifacts.made_revision_at(session, head, version)
    )
    recipe = make_jobs.recipe_of(made) if made is not None else None
    if recipe is None and version is not None:
        raise _refused(
            NOT_A_RECIPE,
            f"version {version} of this artifact was not made by a script: it has no recipe to run; choose a "
            "revision of its recipe",
        )
    if made is None or recipe is None:
        raise _refused(NO_RECIPE, "this artifact was not made by a script: it has no recipe to run again")
    from .tool_offers import copy_refusal  # `tool_offers` stops this module's schedules

    refused = await copy_refusal(session, person_artifacts.taken_offer_of(head), recipe)
    if refused is not None:
        raise refused
    record = await session.get(AgentSessionRecord, head.origin)
    if record is None or record.user_id != head.owner_user_id or record.org_id != head.org_id:
        raise _refused(
            DISCUSSION_GONE,
            "the discussion this artifact was made in was erased, and its files with it: it cannot be made "
            "again from them; ask for a new make",
        )
    try:
        files = await discussion_files.documents_now(
            session, principal, record, [one.filename for one in recipe.inputs]
        )
    except discussion_files.InputGoneError as gone:
        raise _refused(
            INPUT_GONE,
            f"the file `{gone}` this artifact was made from is no longer in its discussion: give it there "
            "again under that name, or ask for a new make; it is never made with fewer files",
        ) from gone
    except discussion_files.InputUnreadableError as unreadable:
        raise _refused(
            INPUT_UNREADABLE,
            f"you no longer read the file `{unreadable}` this artifact was made from: it is never made with "
            "fewer files",
            403,
        ) from unreadable
    row = await session.get(AssistantInstallation, record.installation_id) if record.installation_id else None
    organisation = await session.get(Organization, head.org_id)
    user = await session.get(User, head.owner_user_id)
    if row is None or organisation is None or user is None:
        raise _refused(ASSISTANT_GONE, "the assistant that made this artifact is no longer installed")
    kept = person_artifacts.recipe_params_of(head, recipe.script_digest)
    params = make_jobs.current_params(kept, recipe) if recipe.parameters is not None else None
    return Prepared(head.id, head.name, recipe, record, files, organisation, row, user, params, made.version)


async def _declared(session: AsyncSession, principal: Principal, ready: Prepared) -> dict[str, object]:
    """The task as the assistant declares it now, under the rules every run of it meets: the installation is
    ready, the owner is in its audience, their month and the installation's are not spent."""
    document = await assistants.manifest(session, ready.row)
    declared = task_declaration(document, TASK) if document is not None else None
    if document is None or declared is None:
        raise _refused(ASSISTANT_GONE, "the assistant that made this artifact no longer makes anything")
    if not holds(principal, Permission.ASSISTANT_USE, ready.organisation.slug, ready.row):
        raise _refused(NOT_IN_AUDIENCE, "its owner is no longer among the people who use this assistant", 403)
    status, _ = await assistants.refresh(session, ready.row)
    if status != assistants.READY:
        raise _refused(NOT_READY, f"the assistant is {status}: nothing it makes runs until it is ready")
    spent = await over_budget(session, ready.row, document, ready.user.id)
    if spent:
        raise _refused(OVER_BUDGET, spent)
    return declared


async def _start(
    session: AsyncSession,
    ready: Prepared,
    declared: dict[str, object],
    *,
    again: make_jobs.Again,
    key_suffix: str,
    trigger: str,
) -> tuple[WorkItem, bool]:
    """The make's work item, its inputs handed: the recipe's request and script, the files as they are now."""
    fields: dict[str, object] = {
        "question": ready.recipe.question,
        "script": ready.recipe.script,
        # A file of the person's taints whatever is made from it (ADR 0238 §5); so does the discussion's mark.
        "restricted": bool(ready.files) or is_tainted(ready.record),
    }
    if ready.files:
        fields["files"] = [one.id for one in ready.files]
    if ready.recipe.tools:
        # The operations its script calls (ADR 0334 §1): checked again at this start, as its owner reaches.
        fields["tools"] = [tool.model_dump(mode="json") for tool in ready.recipe.tools]
    if ready.recipe.parameters is not None:
        # The same form, with its owner's values as they are now (ADR 0334 §5): the script is unchanged.
        fields["parameters"] = ready.recipe.parameters
        fields["params"] = ready.params or {}
    inputs = [
        {"file_id": one.id, "name": slug(one.filename), "filename": one.filename} for one in ready.files
    ]
    return await start_run(
        session,
        organisation=ready.organisation,
        row=ready.row,
        user=ready.user,
        declared=dict(declared),
        key_suffix=key_suffix,
        trigger=trigger,
        title_suffix=f" again — {ready.name}"[:120],
        fields=fields,
        conversation_id=ready.record.id,
        handed=[HandedFile(filename=one.filename, data=one.data) for one in ready.files],
        documents={make_jobs.HANDED: {"inputs": inputs, make_jobs.AGAIN: again.kept()}},
    )


async def _is_a_run(session: AsyncSession, principal: Principal, artifact_id: str, item_id: str) -> bool:
    """Whether `item_id` is one of the runs of the artifact `principal` owns (`automations.runs_of`)."""
    from . import automations  # `automations` reads this module's schedules

    return any(item.id == item_id for item in await automations.runs_of(session, principal, artifact_id))


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y%m%dT%H%MZ")


async def _open_run(session: AsyncSession, principal: Principal, ready: Prepared) -> WorkItem | None:
    """The newest open run that makes this artifact again from the revision `ready` runs (ADR 0348 §9): by
    its owner's hand or on its schedule, never a replay (which makes no version) nor the discussion's first
    make. `None`: nothing of it is open."""
    from . import automations  # `automations` reads this module's schedules

    for item in await automations.runs_of(session, principal, ready.artifact_id):
        again = make_jobs.again_of(item)
        if item.closed_at is not None or again is None or again.is_replay:
            continue
        if again.version is None or ready.version is None or again.version == ready.version:
            return item
    return None


# -- by hand ------------------------------------------------------------------------------------------------


async def make_again(
    session: AsyncSession,
    principal: Principal,
    artifact_id: str,
    *,
    version: int | None = None,
    after: str | None = None,
    now: datetime | None = None,
    join_open: bool = False,
) -> WorkItem:
    """The owner's gesture: the artifact's recipe runs again on its inputs as they are now, and makes its next
    version. Their session only (403 `decision_requires_session` for a token); 404 for anyone else. With
    `version`, the recipe of that revision runs (ADR 0334 §6): what it makes is the newest version, so an
    earlier revision is made current again. With `after`, it is run again from the page of one of its runs
    (S102-08): that run is kept beside it (422 `not_a_run` for a work item that is not one of its runs).

    `join_open` (the route's, unless `again=true`, ADR 0348 §9): while a run of the same revision is open (by
    hand or on its schedule; a replay is not one), that run is answered and nothing starts or is audited."""
    require_person_session(principal, "making an artifact again")
    now = now or utcnow()
    ready = await prepared(session, principal, artifact_id, version=version)
    if after is not None and not await _is_a_run(session, principal, ready.artifact_id, after):
        raise ApiError(
            422,
            "Unprocessable",
            "`after` names a run of this artifact's recipe, from its page",
            extra={"code": NOT_A_RUN},
        )
    if join_open:
        joined = await _open_run(session, principal, ready)
        if joined is not None:
            return joined
    declared = await _declared(session, principal, ready)
    item, _ = await _start(
        session,
        ready,
        declared,
        again=make_jobs.Again(
            artifact=ready.artifact_id,
            output=ready.recipe.output,
            by=make_jobs.BY_HAND,
            version=ready.version,
            after=after,
        ),
        key_suffix=f"again-{ready.artifact_id[:8]}-{stamp(now)}-{utcnow().strftime('%S%f')}",
        trigger=ON_DEMAND,
    )
    await audit(
        session,
        principal,
        "artifact.make_again",
        org_id=ready.organisation.id,
        target_type="artifact",
        target_id=ready.artifact_id,
        work_item=item.id,
        version=ready.version,
    )
    return item


# -- a replay (ADR 0341 §3, S102-18) ------------------------------------------------------------------------


def _proposed(ready: Prepared, action: ConversationAction | None, action_id: str) -> Prepared:
    """`ready` with the script, tools and form of the make proposed in the artifact's discussion: what its
    replay runs, before anybody confirmed it. Refused (422) for anything else."""
    inputs = ((action.arguments or {}).get("inputs") if action is not None else None) or {}
    script = inputs.get("script") if isinstance(inputs, dict) else None
    if (
        action is None
        or action.conversation_id != ready.record.id
        or action.kind != "launch"
        or action.need != TASK
        or not isinstance(script, str)
        or not script
    ):
        raise ApiError(
            422,
            "Unprocessable",
            f"`{action_id}` is not a make proposed in this artifact's discussion: a replay runs this "
            "artifact's recipe, or a revision of it proposed there",
            extra={"code": NOT_A_PROPOSED_REVISION},
        )
    try:
        tools = tools_of(inputs.get("tools"))
    except ValueError:
        tools = []
    parameters = inputs.get("parameters")
    recipe = ready.recipe.model_copy(
        update={
            "question": str(inputs.get("question") or ready.recipe.question),
            "script": script,
            "script_digest": "sha256:" + hashlib.sha256(script.encode("utf-8")).hexdigest(),
            "tools": tools,
            "parameters": parameters if isinstance(parameters, dict) else None,
        }
    )
    params = inputs.get("params") if isinstance(parameters, dict) else None
    return replace(ready, recipe=recipe, params=dict(params) if isinstance(params, dict) else None)


async def _replayed_run(
    session: AsyncSession, principal: Principal, artifact_id: str, of: str | None
) -> WorkItem:
    """The run whose recorded answers a replay reads: the one named, else the newest that ended and is no
    replay itself."""
    from . import automations  # `automations` reads this module's schedules

    items = await automations.runs_of(session, principal, artifact_id)
    if of is not None:
        found = next((item for item in items if item.id == of), None)
        if found is None:
            raise ApiError(
                422,
                "Unprocessable",
                "`run` names a run of this artifact's recipe, from its page",
                extra={"code": NOT_A_RUN},
            )
        return found
    for item in items:
        again = make_jobs.again_of(item)
        if item.closed_at is not None and (again is None or not again.is_replay):
            return item
    raise _refused(
        NO_RUN_TO_REPLAY, "this tool has not run yet: a replay answers its calls from a previous run"
    )


async def replay(
    session: AsyncSession,
    principal: Principal,
    artifact_id: str,
    *,
    of: str | None = None,
    action: str | None = None,
    now: datetime | None = None,
) -> WorkItem:
    """The owner's replay (ADR 0341 §3): the artifact's current revision, or the revision `action` proposed in
    its discussion, runs on the recorded answers of the run `of` (the newest that ended when none is named).
    Its calls are answered from that run's trace and never reach a source (`recipe_replays.answer`); it writes
    nothing and proposes nothing; its delivery writes no version and tells the discussion how its figures
    compare. Their session only; 404 for anyone else."""
    require_person_session(principal, "replaying a tool")
    now = now or utcnow()
    ready = await prepared(session, principal, artifact_id)
    if action is not None:
        ready = _proposed(ready, await session.get(ConversationAction, action), action)
    previous = await _replayed_run(session, principal, ready.artifact_id, of)
    declared = await _declared(session, principal, ready)
    item, _ = await _start(
        session,
        ready,
        declared,
        again=make_jobs.Again(
            artifact=ready.artifact_id,
            output=ready.recipe.output,
            by=make_jobs.REPLAY,
            version=None if action is not None else ready.version,
            replay_of=previous.id,
            action=action,
        ),
        key_suffix=f"again-{ready.artifact_id[:8]}-replay-{stamp(now)}-{utcnow().strftime('%S%f')}",
        trigger=ON_DEMAND,
    )
    await audit(
        session,
        principal,
        "artifact.replay",
        org_id=ready.organisation.id,
        target_type="artifact",
        target_id=ready.artifact_id,
        work_item=item.id,
        replay_of=previous.id,
        **({"proposal": action} if action is not None else {"version": ready.version}),
    )
    return item


# -- on a schedule ------------------------------------------------------------------------------------------


async def schedule_of(session: AsyncSession, artifact_id: str) -> ArtifactSchedule | None:
    return (
        await session.execute(select(ArtifactSchedule).where(ArtifactSchedule.artifact_id == artifact_id))
    ).scalar_one_or_none()


def _checked_cron(cron: str, timezone: str, now: datetime) -> None:
    try:
        next_fire(cron, now, timezone)
        gap = min_gap(cron, timezone)
    except (ValueError, KeyError) as error:
        raise unprocessable(f"not a schedule: {error}") from error
    if gap < MIN_GAP.total_seconds():
        raise unprocessable(
            f"an artifact is made again at most once an hour: this cron fires every {gap // 60} minute(s)"
        )


async def put_schedule(  # noqa: PLR0913 - the schedule's fields, one by one
    session: AsyncSession,
    principal: Principal,
    artifact_id: str,
    *,
    cron: str,
    timezone: str = "UTC",
    enabled: bool = True,
    version: int | None = None,
    follow_latest: bool | None = None,
    now: datetime | None = None,
) -> ArtifactSchedule:
    """The owner sets when the artifact is made again: a cron read in `timezone`, at most once an hour. Their
    session only; refused as running it now would be (no recipe, an input gone or unreadable, a recipe naming
    tools while the organisation's `automations` is off: 403 `automations_off`). A new or changed schedule
    starts at the window after `now`, and setting it again clears why it stopped. It runs one revision (ADR
    0334 §6): `version` when named (moving the schedule to it), else the one it was set on, else, for a new
    schedule, the newest revision a make wrote. A revision written later runs on the schedule only once its
    owner moves the schedule to it, unless the schedule follows the newest revision (`follow_latest`, S102-26:
    stored as no version, each window runs the newest, under an agreement that covers its reads, ADR 0338 §2
    as amended). `follow_latest` absent keeps the schedule's way."""
    require_person_session(principal, "scheduling an artifact")
    now = now or utcnow()
    cron, timezone = " ".join(cron.split()), timezone.strip() or "UTC"
    head = await person_artifacts.owned_head(session, principal, artifact_id)  # 404 for anyone else
    found = await schedule_of(session, head.id)
    refuse_suspended(found)
    following = (
        follow_latest
        if follow_latest is not None
        else (version is None and found is not None and found.version is None)
    )
    pinned = None if following else version if version is not None else found.version if found else None
    ready = await prepared(session, principal, artifact_id, version=pinned)
    if ready.recipe.tools:
        # An automation is scheduled only where the organisation turned `automations` on (ADR 0334 §8).
        await recipe_tools.refuse_when_off(session, ready.organisation.id)
    if enabled:
        # A schedule that would stop at its first window is not set (ADR 0356 §3), whether or not the
        # revision needs an agreement. Turning one off is never refused.
        refused = await scheduled_reads.refused_for_owner(
            session, ready.organisation, ready.user, tool_names(list(ready.recipe.tools))
        )
        if refused:
            raise scheduled_reads.not_on_schedule(refused)
    if (
        found is not None
        and (version is not None or following)
        and found.version != ready.version
        and ready.version
    ):
        # Moved to a revision whose reads in its owner's name the delegation does not cover: a new agreement
        # first (S102-12, ADR 0338 §2, 409 `agreement_required`).
        from .automation_delegations import require_for_move  # it reads this module's schedules

        await require_for_move(session, principal, ready.artifact_id, ready.version, ready.recipe)
    _checked_cron(cron, timezone, now)
    if found is None:
        found = ArtifactSchedule(
            org_id=ready.organisation.id,
            artifact_id=ready.artifact_id,
            owner_user_id=ready.user.id,
            cron=cron,
            timezone=timezone,
        )
        session.add(found)
    if enabled and found.enabled is False:
        ready.record.retention_until = retention_until(ready.record, now)  # as `turned_on` says
    found.cron, found.timezone, found.enabled = cron, timezone, enabled
    found.version = None if following else ready.version
    found.stopped = found.last_refusal = None
    window = latest_window(cron, timezone, now)
    if window is not None:
        found.last_window = stamp(window)  # a window that passed before the gesture never runs
    await session.flush()
    await audit(
        session,
        principal,
        "artifact.schedule",
        org_id=ready.organisation.id,
        target_type="artifact",
        target_id=ready.artifact_id,
        cron=cron,
        timezone=timezone,
        enabled=enabled,
        version=ready.version,
        follows_latest=following,
    )
    return found


async def turned_on(session: AsyncSession, found: ArtifactSchedule, now: datetime) -> None:
    """Turning a schedule on again moves its discussion's clock as a run does (ADR 0356 §7 as amended). The
    clock may have passed during the pause: without this, a schedule that stops at its first window (its
    agreement ended meanwhile) would lose its discussion before its owner could settle it."""
    held = await _held(session, found)
    record = await session.get(AgentSessionRecord, held[0]) if held is not None else None
    if record is not None and record.user_id == found.owner_user_id:
        record.retention_until = retention_until(record, now)


async def get_schedule(session: AsyncSession, principal: Principal, artifact_id: str) -> ArtifactSchedule:
    """The artifact's schedule, for its owner only; 404 when it has none."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    found = await schedule_of(session, head.id)
    if found is None:
        raise not_found("Artifact schedule", artifact_id)
    return found


async def take_off(session: AsyncSession, found: ArtifactSchedule) -> None:
    """The owner's schedule `found` is removed, wherever they ask it from (its artifact's page, My space); 409
    `automation_suspended` while an administrator holds it."""
    refuse_suspended(found)
    # Judged by the database too: a suspension made since it was read is not deleted with the row.
    gone = await session.execute(
        delete(ArtifactSchedule)
        .where(ArtifactSchedule.id == found.id, ArtifactSchedule.suspended_at.is_(None))
        .execution_options(synchronize_session=False)
    )
    if not gone.rowcount:  # type: ignore[attr-defined]
        refuse_suspended(await session.get(ArtifactSchedule, found.id, populate_existing=True))
    session.expunge(found)


async def delete_schedule(session: AsyncSession, principal: Principal, artifact_id: str) -> None:
    found = await get_schedule(session, principal, artifact_id)
    await take_off(session, found)
    await audit(
        session,
        principal,
        "artifact.unschedule",
        org_id=found.org_id,
        target_type="artifact",
        target_id=artifact_id,
    )


def next_window(found: ArtifactSchedule, now: datetime | None = None) -> datetime | None:
    """When the schedule fires next, `None` while it is off or suspended."""
    if not found.enabled or found.suspended_at is not None:
        return None
    try:
        return next_fire(found.cron, now or utcnow(), found.timezone)
    except (ValueError, KeyError):
        return None


async def _claim(session: AsyncSession, found: ArtifactSchedule, stamp: str) -> bool:
    """Takes the window for this pass: one conditional update, so two passes never both run it."""
    claimed = await session.execute(
        update(ArtifactSchedule)
        .where(
            ArtifactSchedule.id == found.id,
            # Suspended since the pass read it (ADR 0356 §4): no window is started.
            ArtifactSchedule.suspended_at.is_(None),
            (ArtifactSchedule.last_window.is_(None)) | (ArtifactSchedule.last_window != stamp),
        )
        .values(last_window=stamp)
        .execution_options(synchronize_session=False)
    )
    await session.refresh(found)
    return bool(claimed.rowcount)  # type: ignore[attr-defined]


async def _say_stopped(session: AsyncSession, found: ArtifactSchedule, reason: str) -> None:
    """Stops the schedule and says why: on the schedule (`stopped`), and in the discussion the artifact was
    made in while its owner still holds it and the discussion exists."""
    found.enabled = False
    found.stopped = reason[:500]
    logger.info("artifact.schedule_stopped", artifact=found.artifact_id, reason=reason[:200])
    held = await _held(session, found)
    record = await session.get(AgentSessionRecord, held[0]) if held is not None else None
    if held is not None and record is not None and record.user_id == found.owner_user_id:
        notice = (
            f"The schedule that made {held[1]} again stopped: {reason}. Set it again once that is settled."
        )
        record.messages = [*(record.messages or []), {"role": "assistant", "content": notice}]
    from .automations import tell_stopped  # `automations` reads this module's schedules

    await tell_stopped(session, found)  # its owner is told in person too (S102-08, ADR 0334 §9)


async def stop_for(session: AsyncSession, item: WorkItem, reason: str) -> bool:
    """The schedule that started `item` stops and says why (ADR 0334 §3: a scheduled run's call needed a
    person): `enabled` false, `stopped` the sentence, told in the discussion. Only the schedule whose latest
    run `item` is, and only while it is on; False when there is none. Read in the platform scope: the run's
    own door is the organisation's, and a schedule is its owner's alone. A rehearsal (S102-27) stops nothing:
    the sentence is kept on its own run, which says it, and the schedule stays as it was."""
    from ..db.session import in_platform_scope

    again = make_jobs.again_of(item)
    if again is None or again.by != make_jobs.ON_SCHEDULE:
        return False
    if again.rehearsal:
        if not (item.documents or {}).get(make_jobs.REHEARSAL_REFUSED):
            item.documents = {**(item.documents or {}), make_jobs.REHEARSAL_REFUSED: reason[:500]}
            await session.flush()
        return False
    async with in_platform_scope(session):
        found = await schedule_of(session, again.artifact)
        if found is None or not found.enabled or found.last_work_item_id != item.id:
            return False
        await _say_stopped(session, found, reason)
        await session.flush()
    return True


async def stop_schedule(session: AsyncSession, artifact_id: str, reason: str) -> bool:
    """The schedule of the artifact `artifact_id` stops and says why, its owner told in person (ADR 0338 §1:
    the approval of the tool a copy was taken from was revoked); False when it has none or it is off. The
    caller holds the platform scope: a schedule is its owner's alone."""
    found = await schedule_of(session, artifact_id)
    if found is None or not found.enabled:
        return False
    await _say_stopped(session, found, reason)
    await session.flush()
    return True


async def _held(session: AsyncSession, found: ArtifactSchedule) -> tuple[str, str] | None:
    """The discussion and the name of the artifact, read through its owner's door: `None` once they no
    longer hold it."""
    user = await session.get(User, found.owner_user_id)
    if user is None:
        return None
    from ..deps import principal_for_user  # `deps` imports the services

    principal = await principal_for_user(session, user, narrow=False)
    try:
        head = await person_artifacts.owned_head(session, principal, found.artifact_id)
    except ApiError:
        return None
    return str(head.origin), str(head.name)


async def _fire(session: AsyncSession, found: ArtifactSchedule, now: datetime) -> str | None:
    """One schedule's pass: what it started (`again:<window>`), or nothing."""
    window = latest_window(found.cron, found.timezone, now)
    if window is None or found.last_window == stamp(window):
        return None
    taken = stamp(window)
    if not await _claim(session, found, taken):
        return None
    user = await session.get(User, found.owner_user_id)
    if user is None:
        await _say_stopped(session, found, "its owner is gone")
        return None
    from ..deps import principal_for_user  # `deps` imports the services

    principal = await principal_for_user(session, user, narrow=False)
    try:
        ready = await prepared(session, principal, found.artifact_id, version=found.version)
        declared = await _declared(session, principal, ready)
        if ready.recipe.tools:
            # The organisation's switch comes first (ADR 0334 §8): with automations off, the schedule stops
            # for that, not for an agreement its owner could not use anyway.
            await recipe_tools.refuse_when_off(session, ready.organisation.id)
        from .automation_delegations import for_scheduled_start  # it reads this module's schedules

        # A revision that reads in its owner's name starts only under a delegation that holds for it
        # (S102-12, ADR 0338 §2): refused before it starts, the schedule stops (`delegation_required`).
        delegation = await for_scheduled_start(
            session, ready.artifact_id, ready.user, ready.recipe, ready.row.id
        )
        item, created = await _start(
            session,
            ready,
            declared,
            again=make_jobs.Again(
                artifact=ready.artifact_id,
                output=ready.recipe.output,
                by=make_jobs.ON_SCHEDULE,
                window=taken,
                version=ready.version,
                delegation=delegation,
            ),
            key_suffix=f"again-{ready.artifact_id[:12]}-{taken}",
            trigger=SCHEDULE,
        )
    except ApiError as refused:
        code = code_of(refused)
        reason = (
            "its owner no longer holds this artifact in the organisation"
            if code == OWNER_GONE
            else refused.detail or refused.title
        )
        if code in STOPS:
            await _say_stopped(session, found, reason)
        else:
            found.last_refusal = reason[:500]
            logger.info("artifact.schedule_refused", artifact=found.artifact_id, reason=reason[:200])
        return None
    found.last_run_at, found.last_work_item_id, found.last_refusal = now, item.id, None
    # A run moves the discussion's clock as a turn does (ADR 0356 §7), once per window (`_claim`): a schedule
    # that ends leaves the discussion its full retention after its last run.
    ready.record.retention_until = retention_until(ready.record, now)
    return f"again:{taken}" if created else None


async def rehearse(
    session: AsyncSession, principal: Principal, artifact_id: str, *, now: datetime | None = None
) -> WorkItem:
    """The owner tests their schedule now (S102-27, ADR 0338 §2): the revision the schedule runs starts as its
    next window would (`_fire`), as the owner with their rights now, under the delegation that holds for it,
    its initiator `subscriber:`, so that its reads in their name go through the delegation and not through
    their session. Their session only (403 `decision_requires_session`); 404 for anyone else; 409
    `not_scheduled` without a schedule, `automation_suspended` while an administrator holds it; refused,
    before anything starts, as the window would be (409 `delegation_required`,
    `no_recipe`, `assistant_not_ready`, …; 403 `automations_off`, …), and then nothing
    else happens: the schedule is left as it was (no window claimed, no `stopped`, no `last_refusal`, no last
    run), whether it is on or stopped."""
    require_person_session(principal, "testing an artifact's schedule")
    now = now or utcnow()
    head = await person_artifacts.owned_head(session, principal, artifact_id)  # 404 for anyone else
    found = await schedule_of(session, head.id)
    if found is None:
        raise _refused(NOT_SCHEDULED, "this artifact has no schedule: set one, then test it")
    refuse_suspended(found)  # it would run as the schedule an administrator holds (ADR 0356 §4)
    user = await session.get(User, found.owner_user_id)
    if user is None:
        raise not_found("Artifact", artifact_id)
    from ..deps import principal_for_user  # `deps` imports the services

    # As the window runs: its owner with their rights at that moment, not the session's narrowing.
    scheduled = await principal_for_user(session, user, narrow=False)
    ready = await prepared(session, scheduled, head.id, version=found.version)
    declared = await _declared(session, scheduled, ready)
    if ready.recipe.tools:
        await recipe_tools.refuse_when_off(session, ready.organisation.id)
    from .automation_delegations import for_scheduled_start  # it reads this module's schedules

    delegation = await for_scheduled_start(session, ready.artifact_id, ready.user, ready.recipe, ready.row.id)
    item, _ = await _start(
        session,
        ready,
        declared,
        again=make_jobs.Again(
            artifact=ready.artifact_id,
            output=ready.recipe.output,
            by=make_jobs.ON_SCHEDULE,
            version=ready.version,
            delegation=delegation,
            rehearsal=True,
        ),
        key_suffix=f"again-{ready.artifact_id[:8]}-rehearsal-{stamp(now)}-{utcnow().strftime('%S%f')}",
        trigger=SCHEDULE,
    )
    await audit(
        session,
        principal,
        "artifact.schedule.rehearse",
        org_id=ready.organisation.id,
        target_type="artifact",
        target_id=ready.artifact_id,
        work_item=item.id,
        version=ready.version,
        delegation=delegation,
    )
    return item


async def run_due(session: AsyncSession, now: datetime | None = None) -> dict[str, str]:
    """One pass over every schedule that is on and not suspended (the platform scope): `{artifact id: what it
    started}`. A schedule that fails is logged and left for the next pass, never the others."""
    now = now or utcnow()
    started: dict[str, str] = {}
    schedules = (
        (
            await session.execute(
                select(ArtifactSchedule)
                .where(ArtifactSchedule.enabled.is_(True), ArtifactSchedule.suspended_at.is_(None))
                .order_by(ArtifactSchedule.id)
            )
        )
        .scalars()
        .all()
    )
    for found in schedules:
        try:
            async with session.begin_nested():
                what = await _fire(session, found, now)
        except (ApiError, ValueError) as failure:
            logger.warning("artifact.schedule_failed", artifact=found.artifact_id, error=str(failure)[:200])
            continue
        if what:
            started[found.artifact_id] = what
    return started


__all__ = [
    "AUTOMATIONS_OFF",
    "DELEGATION_REQUIRED",
    "MIN_GAP",
    "NOT_A_RECIPE",
    "NOT_A_RUN",
    "NOT_ON_SCHEDULE",
    "NOT_SCHEDULED",
    "OFFER_REVOKED",
    "STOPS",
    "TAKEN_TOOL",
    "Prepared",
    "code_of",
    "delete_schedule",
    "get_schedule",
    "make_again",
    "next_window",
    "prepared",
    "put_schedule",
    "refuse_suspended",
    "rehearse",
    "run_due",
    "schedule_of",
    "stop_for",
    "stop_schedule",
    "take_off",
]
