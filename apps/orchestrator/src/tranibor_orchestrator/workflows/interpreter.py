# SPDX-License-Identifier: Apache-2.0
"""`WorkflowInterpreter`: runs the pinned DSL for a ticket (docs/plan/02 §2.1).

The workflow does **no** input/output and **never** calls a model: it decides, the activities act.
All the decision logic comes from `tranibor_core.WorkflowEngine`, which makes it testable without
Temporal and replayable without surprises.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import Counter, deque
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_contracts import Workflow
    from tranibor_contracts.open_lists import STORED
    from tranibor_core import WorkflowEngine
    from tranibor_core.domain import TRIAL_STATE
    from tranibor_core.dsl import UnknownStateError
    from tranibor_core.dsl.when_values import when_values

    from ..activities import tracker as tracker_activities
    from ..activities.interpretation import (
        activity_of,
        load_context,
        message_of,
        record_workflow_failure,
        work_item_values,
    )

#: How the interpreter reads a definition the platform stored (`tranibor_contracts.open_lists.STORED`).
STORED_DOCUMENT = {STORED: True}

#: `migrate` receives the target definition in the signal, records it and no longer kills the ticket
#: (ADR 0031, S16-05). Histories from before this marker replay the old path.
MIGRATION_BY_DEFINITION = "migration-par-definition"  # lang: fr-ok — a patch id is never renamed
#: A system transition proposes a governed action, at a date (S20-05). Histories from before this
#: marker had none: their system transitions only know guarantees.
TRANSITION_ACTIONS = "actions-de-transition"  # lang: fr-ok — a patch id is never renamed
#: A human transition can be a TASK: a form, an attestation (S20-06). Before this marker, every
#: human transition asked for an approval.
HUMAN_TASKS = "taches-humaines"  # lang: fr-ok — a patch id is never renamed
#: The train brings the ticket the end of ITS departure, and the approval its workflow requires (ADR
#: 0041, S21-21). Before this marker, the ticket took any `cd.*` event as its own, whatever its
#: environment: a finished staging counted for prod.
TRAIN_PER_ENVIRONMENT = "train-par-environnement"  # lang: fr-ok — a patch id is never renamed
#: The release train is gone (ADR 0302, S58-30c): a work item that reaches a `via: release_train` transition
#: boards nothing and goes to a person, and one that waited for its train waits `LAST_DEPARTURE` more. Before
#: this marker, it boarded and waited for its transition's timeout. Never asked bare: `patched` is memoised
#: for the whole execution, and a work item upgraded while it waits answered `False` in its replay. Each visit
#: of a train step asks its own id (`<id>-visit-<n>`), each ten minutes of the wait another (`-wait-<n>`).
RELEASE_TRAIN_REMOVED = "release-train-removed"
#: A ticket parked by a question or an escalation RESUMES (#313): an answer, or "Replay the stage",
#: brings it back to the state it left, with a fresh attempts budget. Before this marker,
#: `on_answer: resume` was declared and nothing played it: only the abandon got out of it.
RESUME_AFTER_ESCALATION = "resume-after-escalation"
#: A `done` result that lacks a declared output fails the stage, whatever the output's type (S31-02,
#: ADR 0049). Histories recorded before this marker advanced on such a result unless a gate refused.
DECLARED_OUTPUTS_REQUIRED = "declared-outputs-required"
#: With an executor that announces `suspend` and `resume` (S35-03, ADR 0016), a question
#: SUSPENDS the run's sandbox, and the answer resumes THAT run instead of replaying the stage:
#: one run, not two. Histories before this marker, and every executor without the two
#: capabilities, replay the stage as before.
SUSPEND_AROUND_HUMAN = "suspend-around-human"
#: A step that ends `needs_human` and names, in `awaits_actions`, actions its run proposed through a tool
#: waits for them (S90-11, ADR 0251 §3): once each has settled, the platform answers its question with
#: their outcomes and the step resumes. Before this marker, `awaits_actions` was not read: a person answered.
AWAITS_PROPOSED_ACTIONS = "awaits-proposed-actions"
#: A stage stopped on budget — the gateway refused its key, or the work item is over its budget —
#: goes to a person and is never retried (S27-01, ADR 0047). Before this marker, a `FAILED` result
#: with `reason="budget"` and no `on_budget_exceeded` was retried with a fresh key.
BUDGET_NEVER_RETRIES = "budget-never-retries"
#: A run on its person's own subscription whose vendor's CLI is signed out, or whose plan is at its usage
#: limit (`subscription_login_required`, `subscription_limit`; ADR 0264 §8, S89-23), goes to its person and
#: is never retried, nor moved to the organisation's gateway: a request names the remedy (sign in again on
#: their runner; replay once the plan resets). Asked only for such a result: no history before this marker
#: holds the question, and one recorded before it retried the stage as a failed attempt, as it replays.
SUBSCRIPTION_NEVER_RETRIES = "subscription-never-retries"
#: A lent subscription that stopped a run, where its person chose the organisation's gateway then (S89-93,
#: ADR 0303 §4): the stage runs again, on the gateway, instead of waiting for its person. Asked only when
#: `collect_spend` answers `on_stop: organisation`: no history before this marker holds that answer.
SUBSCRIPTION_HANDS_OVER = "subscription-hands-over"
#: A `preferred` run offered to its work owner's runner that no machine of theirs claimed within
#: `prefer_wait_minutes`, its offer withdrawn unclaimed (#2664, ADR 0262 §9): the stage runs again at
#: once, its attempt given back, and placement puts that run on the platform. Asked only when
#: `collect_spend` answers `falls_back: platform`: no history before this marker holds that answer, and
#: one recorded before it closed the stage `queue_timeout`, as it replays.
PREFERRED_FALLS_BACK_TO_THE_PLATFORM = "preferred-falls-back-to-the-platform"
#: A run that failed on the platform's own error before its agent started (`platform_error`: the internal API
#: answered 5xx, or nothing, to the runner's start-up calls through every try, #3233) gives its attempt back,
#: and the stage runs again, at most `PLATFORM_RETRIES` times; the timeline says "platform error, retried".
#: Asked only for such a result: no history before this marker holds one, and one recorded before it
#: counted the run as a failed attempt, as it replays.
PLATFORM_ERROR_GIVES_THE_ATTEMPT_BACK = "platform-error-gives-the-attempt-back"
#: How many runs of one stage a platform error may give back (#3233): past them, the next one counts as
#: an attempt, so a platform that stays down ends in the stage's own escalation, not in a loop of runs.
PLATFORM_RETRIES = 3
#: A run queued at its start (an offer waiting for its person's runner, a Job waiting for a slot) is awaited
#: for its queue bound (`QUEUE_MAX_MINUTES`) on top of its budget (S89-17, ADR 0262 §6). Before this marker
#: `await_run` had the budget's time only: an offer to a laptop asleep longer than that ended with the
#: activity's timeout and a failed interpreter, never `queue_timeout` at its bound. Asked only for a run
#: queued at its start: a history recorded before the marker replays its shorter timeouts.
AWAIT_RUN_COVERS_ITS_QUEUE = "await-run-covers-its-queue"
#: A run on its work owner's own subscription (ADR 0264 §7, S89-19) keeps its result on a work item that
#: earlier gateway runs left past its USD budget: no USD cap counts a run that spent none of the
#: organisation's money, so the interpreter does not turn its `done` into a person's decision on budget. Asked
#: only for such a run (`collect_spend` answers `credential: subscription`): no history before this marker
#: holds one, and one recorded before it sent that result to a person, as it replays.
SUBSCRIPTION_OUTSIDE_THE_WORK_ITEM_BUDGET = "subscription-outside-the-work-item-budget"
#: The same failure on two consecutive attempts of a stage escalates instead of retrying (S27-07):
#: a third identical attempt would cost the same and fail the same.
IDENTICAL_FAILURE_ESCALATES = "identical-failure-escalates"
#: A system transition can open one child work item per element of a list and wait until every child
#: is settled (S38-12, ADR 0057). No history before this marker holds a `spawn:`.
FAN_OUT = "fan-out-and-join"
#: A transition declares the outcome it repairs (`repairs: ci_failed`, ADR 0181 C1), and the interpreter
#: takes it on that outcome instead of guessing a repair from the agent's role. Asked only for a
#: workflow that declares one; no history before this marker holds such a workflow.
REPAIRS_DECLARED = "repairs-declared"

#: `prepare_stage` mints a run's key at what is left, and refuses to start a stage below the floor
#: (S27-02, ADR 0047): the stage is then sent to a person without a run. Before this marker,
#: `prepare_stage` never refused on budget.
BUDGET_RESERVATION = "budget-reservation"
#: The policy's `attempts.by_role` caps an agent transition's `max_attempts` (S27-08). Before
#: this marker it was read by no one.
POLICY_ATTEMPTS_CEILING = "policy-attempts-ceiling"
#: The ticket's spend is read from the cost ledger — models and tools — at start and after each
#: stage (S27-03, ADR 0047). Before this marker it lived in workflow memory, summed from model
#: spend only, and a restarted interpreter started again at zero.
TICKET_SPEND_FROM_LEDGER = "ticket-spend-from-ledger"
#: Once a transition's pending guarantees (CI, review) have their verdict, ALL its guarantees are
#: evaluated again before deciding (S22-32, #359): one more activity per resolution, not per poll.
#: Before this marker, the synchronous ones kept the verdict read when the transition was entered,
#: and an ADR number taken on the default branch during the CI was merged as a duplicate.
GATES_REREAD_AFTER_WAIT = "gates-reread-after-wait"
#: An escalation writes where the work item resumes — `[parked, origin, transition]` — on its
#: `state_changed` event (S22-41). Before this marker the mirror carried the state and the reason.
ESCALATION_CONTEXT_STORED = "escalation-context-stored"
#: An interpreter started again from the database (#497) did not know where its parked work item
#: resumes: `rerun_stage` and an answer were dropped (S22-41). A request to resume on a work item
#: this interpreter did not park now reads it back (`escalation_context`). The id is numbered per
#: request (`-1`, `-2`…): a request the old code dropped, replayed, must answer no without making
#: every later request answer no — `patched` gives one answer per id for the whole run.
ESCALATION_CONTEXT_AFTER_RESTART = "escalation-context-after-restart"
#: `prepare_stage` refusing a stage on its configuration — a model the resolver refuses, an agent,
#: instructions, a skill or a knowledge base it cannot use — escalates the work item like a failed
#: attempt, and the interpreter waits for the configuration to be fixed and the stage replayed
#: (#543). Before this marker the refusal failed the interpreter, and the work item had no workflow.
STAGE_CONFIG_REFUSAL_ESCALATES = "stage-config-refusal-escalates"
#: An interpreter (re)started on a work item restores each transition's attempts from its runs
#: that ended without success (#550). Before this marker it started at attempt 1: `prepare_stage`
#: handed back the run of that number, already over, `await_run` its old result, and the stage was
#: never played again.
ATTEMPTS_FROM_RUNS = "attempts-from-runs"
#: A `rerun_stage` grants ONE more attempt to the stage it replays, not a fresh allowance
#: (S27-13, ADR 0047 decision 4): `max_attempts` stays a cap, and a person's click is one more try.
#: Before this marker the click reset the stage's attempts: each click bought `max_attempts` new ones.
RERUN_GRANTS_ONE_ATTEMPT = "rerun-grants-one-attempt"
#: An answer that resumes a parked work item grants the stage ONE more attempt too, like a rerun
#: (S27-04, ADR 0047 decision 4). Before this marker an answer reset the stage's attempts, so each
#: question answered bought `max_attempts` new ones.
ANSWER_GRANTS_ONE_ATTEMPT = "answer-grants-one-attempt"
#: `open_pull_request` refusing a work item that has no branch — its implementation changed nothing,
#: so nothing was pushed — escalates the work item with that reason (S22-46, #539). Before this
#: marker GitHub answered 422 `head invalid` and the interpreter failed.
OPEN_PR_WITHOUT_BRANCH_ESCALATES = "open-pr-without-branch-escalates"
#: The executor refusing a run on the deployment's configuration at `start_run` — a policy asking for
#: a RuntimeClass the warm pool does not run (#750, S38-13e) — escalates the work item at once, like
#: `prepare_stage`'s refusals: the run is already closed `failed` with the reason, and replaying it
#: would be refused the same way until an operator fixes the configuration. Before this marker the
#: refusal failed the interpreter, and the work item had no workflow.
START_REFUSAL_ESCALATES = "start-refusal-escalates"
#: An agent step that measured no change takes its state's "already fixed" exit (S22-47, #539): the
#: work item ends there when the exit's guarantees prove the fix is already on the default branch, and
#: escalates at once otherwise. Before this marker it went on to test, review, and the pull request.
ALREADY_FIXED_ON_EVIDENCE = "already-fixed-on-evidence"
#: The transition selected after a step that recorded decisions — a decision step's answers, an
#: agent's declared confidence — is written on its ledger records (ADR 0121 §6, S52-05): one more
#: activity, `note_transition_taken`. Before this marker no ledger existed.
DECISION_LEDGER = "decision-ledger"
#: A new pass of a work item whose ticket came back (C1) numbers its runs past those of the passes
#: before it, and starts its attempts budget at zero (`attempts_before_pass`). No history before this
#: marker holds a pass after the first.
FRESH_ATTEMPTS_EACH_RECURRENCE = "fresh-attempts-each-recurrence"
#: A migration — a re-route (ADR 0123) — requested while a human step waits is played at once: the
#: pending request is closed as superseded (it judges no decision) and the loop migrates. Before this
#: marker the human wait did not see it; the API refused such a migration.
HUMAN_WAIT_YIELDS_TO_MIGRATION = "human-wait-yields-to-migration"
#: A human step nobody answered in time goes to the workflow's `on_timeout` state when it declares one, even
#: when the transition declares `on_reject` (#2513): silence is not a send-back, which re-ran the agent before
#: it (on its person's own subscription, on a personal installation) every `timeout_hours`, with no feedback
#: to act on. `on_reject` is a person's refusal only. Before this marker the silence took `on_reject`.
HUMAN_TIMEOUT_IS_NO_REFUSAL = "human-timeout-is-no-refusal"
#: A migration sent while a person is asked AND the work item is paused waits for the resume, the request
#: still open (ADR 0308 §6, S96-06); at the resume the request is closed as superseded, the loop migrates, and
#: the step of the arrival state is asked at once. Before this marker the request was closed at once and the
#: migration waited in the main loop for the resume: the work item stood without a request and on its old
#: workflow until a person resumed it, and nothing said why.
MIGRATION_WAITS_FOR_THE_RESUME = "migration-waits-for-the-resume"
#: A run a person stopped (`POST /runs/{id}/cancel`, a work item's `stop`; ADR 0142 §2-3) takes its
#: stage to a person: it is not retried and does not count as an attempt, and the work item waits with
#: "run stopped by <who>: <reason>". A work item stopped meanwhile ends as a stop does. No history
#: before this marker holds such a result.
RUN_STOPPED_GOES_TO_A_PERSON = "run-stopped-goes-to-a-person"
#: The status comment is best-effort (#1646, S62-05): when the tracker does not take it once
#: `update_status_comment`'s retries are spent, the interpreter logs it and goes on. The comment only
#: mirrors the platform's state, and the next mirror rewrites it whole. Before this marker the failure
#: failed the interpreter (FON-277 stood still for two days, 2026-11-09).
STATUS_COMMENT_BEST_EFFORT = "status-comment-best-effort"
#: A status comment missed under `STATUS_COMMENT_BEST_EFFORT` is published on the work item
#: (`record_status_comment_missed`, S62-20), so its timeline says why the board may lag. Before this
#: marker only the worker's log said so.
STATUS_COMMENT_MISS_PUBLISHED = "status-comment-miss-published"
#: A decision that names the request it answers (`request_id`) is applied only while that request is
#: the one pending (#1795, S67-15). A decision made for a request that has since been closed, or
#: replaced by another (an approval in `pr_open` delivered once the work item had escalated to
#: `needs_human`), is journaled and ignored instead of deciding whatever waits now: it moved a work
#: item `needs_human -> abandoned`. A decision without `request_id` (an old sender) is applied as before.
DECISION_NAMES_ITS_REQUEST = "decision-names-its-request"
#: A step that failed and escalates back to the state it started from (no retry policy, or one whose
#: `escalate_to` is that state, and no question state) holds there, paused, until a person resumes or
#: stops it (tranibor#2808). Before this marker the loop selected the same step again at once: an
#: assistant task ran its failing step 50 times in an hour, nothing changed between attempts. A work item
#: that names a task also gets a `step_failed` note, which its person reads in their inbox. Asked only
#: on such an escalation: no history before this marker holds one that was not replayed in a loop.
FAILED_STEP_HOLDS = "failed-step-holds-where-it-started"

#: A change of several repositories merges member by member (ADR 0275 §7, S58-14): a member a forge's
#: merge queue holds makes `enqueue_merge` answer `pending`, and the interpreter asks again until it
#: lands; a stop after a member merged (`PartiallyMerged`) escalates the work item naming what merged.
#: A work item of one repository never meets either, and asks nothing: its history is the one it was.
CHANGE_SET_MERGE = "change-set-merge"

#: The forge refused a work item's merge because its branch conflicts with the base branch (ADR 0315):
#: `enqueue_merge` raises a typed `MergeConflict`, judged as a failing `mergeable` guarantee, so the work
#: item follows its merge transition's `on_fail` (attempts counted, `escalate_to` once spent). Before this
#: marker the error failed the interpreter: the work item stood "dead" until a person restarted it
#: (LEARNING-40, 17/12). Asked only when that error is raised: no history before it holds one.
MERGE_CONFLICT_FOLLOWS_ON_FAIL = "merge-conflict-follows-on-fail"

#: A transition that declares `publish:` publishes its outputs once its result is accepted, or once its
#: person approved (S95-12, ADR 0295 §14): one `publish_step_output` each, after the state is written. Asked
#: only where the transition declares it: the history of a workflow that does not is the one it was.
PUBLISH_OUTPUTS = "publish-outputs"
#: A transition's `when` reads the work item's values, not only its last stage's answer (S101-06, ADR 0331): a
#: name the last stage's step neither declares nor wrote is read from the latest revision of the work item's
#: output of that name, through the `work_item_values` activity. Asked only where a `when` leaving the state
#: reads such a name: before this marker it never matched there, and a history that met one replays that way.
WHEN_READS_THE_WORK_ITEM = "when-reads-the-work-item"

#: The spec and the plan reach a step's prompt only when its transition declares them in `inputs`
#: (`spec_markdown`, `plan_markdown`; #909, ADR 0077 §4), as `GET /internal/runs/{id}/ticket` serves them.
#: Asked once, when the interpreter starts, and carried across a `continue_as_new`: a work item whose
#: interpreter started before this marker keeps embedding them in every step's prompt to its end, so a
#: workflow already running does not lose a document its steps never had to declare.
PROMPT_DOCUMENTS_DECLARED = "prompt-documents-declared"

#: Every human transition out of a waiting state is offered (#2110, ADR 0320): the request carries the
#: choices, each with its own form, and the decision names the transition it takes. Before this marker the
#: interpreter asked for the first human transition only, and the others could never be taken. Asked only
#: for a state with more than one human transition: no other history gains the marker.
HUMAN_CHOICES = "human-transitions-offered"

#: A transition's `when` reads the outputs the runner measured on a step's own commits (`changed_code`,
#: `changed_tests`, `changed_docs`; ADR 0329 §1), and a value an agent wrote under one of those names is
#: dropped. Asked only for a result that names one (measured, or written by its agent): no history before
#: this marker holds a runner that measured them, and one that held an agent's value read it, as it replays.
MEASURED_OUTPUTS_FOR_WHEN = "measured-outputs-for-when"
#: A work item parked after a review that asked for changes too often (`on_changes_requested` spent) is sent
#: back to fixing when its person sends the pending request back (#3306, ADR 0329 §3): it goes to the retry
#: state (`on_changes_requested.to`), the review gets one more attempt, and the person's words are the
#: `human_feedback` the fixing step reads. The request says so. Before this marker, sending back the
#: abandon left the work item where it was, and a new abandon was asked. Asked only on such a parking.
SEND_BACK_AFTER_CHANGES_REQUESTED = "send-back-after-changes-requested"
#: A finished run's diff is collected (`collect_run_artifacts`, on the `tracker` queue) while its spend is
#: booked and its outcome recorded (`collect_spend`, `record_run_outcome`, on `executor`), not after them
#: (S101-03, ADR 0328): neither reads what the other writes, and the gates, which read both, still start
#: once both are done. Before this marker the three ran one after the other, about 1.2 s of every run's
#: settling. Asked only for a run a person did not stop: such a run's diff is not collected.
DIFF_BESIDE_THE_SPEND = "diff-collected-beside-the-spend"
#: The steps a workflow's `parallel:` group starts together from one state run at the same time, and the work
#: item moves to the group's `join` once every one passed (ADR 0330). Asked only when the selected step
#: belongs to a group: no history before this marker holds a workflow that declares one.
PARALLEL_STEPS = "parallel-steps"


def _attempts_ceiling(context: dict[str, Any], actor: Any) -> int | None:
    """The policy's ceiling on this transition's attempts (`attempts.by_role`, S27-08); `None`
    when the policy names none for the role, for a job (no role: ADR 0056), or for a history
    recorded before `POLICY_ATTEMPTS_CEILING`."""
    ceilings = context.get("attempts_ceilings")
    if not ceilings or actor is None or not workflow.patched(POLICY_ATTEMPTS_CEILING):
        return None
    ceiling = ceilings.get(str(actor.role))
    return int(ceiling) if ceiling else None


# The helpers and the mixins read the patch ids above: imported once they exist.
from .interpreter_parts.awaiting import AwaitingMixin  # noqa: E402
from .interpreter_parts.external import ExternalMixin  # noqa: E402
from .interpreter_parts.gates import GatesMixin  # noqa: E402
from .interpreter_parts.helpers import (  # noqa: E402, F401
    _MIGRATION,
    ACTION_REREAD,
    CHILDREN_REREAD,
    CONFIGURATION_REFUSALS,
    DEFAULT_RETRY,
    FILE_MAX_MINUTES,
    HISTORY_THRESHOLD,
    NO_RETRY,
    POLL_RETRY,
    InterpreterInput,
    InterpreterStatus,
    Refusal,
    _decision,
    _for_this_environment,
    wait_signal,
)
from .interpreter_parts.humans import HumansMixin  # noqa: E402
from .interpreter_parts.parallel import ParallelMixin  # noqa: E402
from .interpreter_parts.refusals import RefusalsMixin  # noqa: E402
from .interpreter_parts.resume import ResumeMixin  # noqa: E402
from .interpreter_parts.stages import StagesMixin  # noqa: E402
from .interpreter_parts.suspension import SuspensionMixin  # noqa: E402
from .interpreter_parts.system import SystemMixin  # noqa: E402
from .interpreter_parts.trains import TrainsMixin  # noqa: E402

#: Re-exported for the modules that import them from here (`workflows/trial.py`, tests).
__all__ = [
    "ACTION_REREAD",
    "CHILDREN_REREAD",
    "CONFIGURATION_REFUSALS",
    "DEFAULT_RETRY",
    "FILE_MAX_MINUTES",
    "HISTORY_THRESHOLD",
    "NO_RETRY",
    "POLL_RETRY",
    "InterpreterInput",
    "InterpreterStatus",
    "Refusal",
    "WorkflowInterpreter",
    "wait_signal",
]


def _is_a_trial(exc: BaseException) -> bool:
    """The interpreter met a trial's work item: its state is `trial`, which no workflow declares."""
    return isinstance(exc, UnknownStateError) and exc.state == TRIAL_STATE


@workflow.defn(name="WorkflowInterpreter", sandboxed=False)
class WorkflowInterpreter(
    ParallelMixin,  # first: it wraps the gates, the requests and the suspension of a group's steps
    AwaitingMixin,
    ExternalMixin,
    GatesMixin,
    HumansMixin,
    RefusalsMixin,
    ResumeMixin,
    StagesMixin,
    SuspensionMixin,
    SystemMixin,
    TrainsMixin,
):
    """One workflow per ticket, deterministic ID `wi-<project>-<tracker_key>`."""

    def __init__(self) -> None:
        self.inbox: deque[dict[str, Any]] = deque()
        self.decisions: deque[dict[str, Any]] = deque()
        self.attempts: Counter[str] = Counter()
        self.state: str = ""
        self.cost_usd: float = 0.0
        self.paused: bool = False
        self.stopped: bool = False
        self.current_run: str | None = None
        self.last_run: str | None = None
        self.pending_request: str | None = None
        #: The request ids of the decisions ignored because their request was no longer the pending one.
        self.stale_decisions: list[str] = []
        self.last_outcome: str | None = None
        #: The outputs of the work item's last stage: a transition's `when` chooses on them (S48-01).
        self.last_outputs: dict[str, Any] | None = None
        #: The step (its key) whose answer `last_outputs` is: a name it declares is read there (ADR 0331).
        self.last_stage: str | None = None
        #: The work item's version of each output that the step being played was accepted with, or will be:
        #: what its run produced, or what its person approved. `publish:` publishes these (S95-12).
        self.accepted_versions: dict[str, int] = {}
        self.workflow_override: dict[str, Any] | None = None
        self.state_mapping: dict[str, str] = {}
        #: The whole `migrate` signal: the definition, its identifier, the mapping.
        self.migration: dict[str, Any] = {}
        self.migrations: int = 0
        self.findings_count: int = 0
        #: The ticket's fields, which an action date reads; `fields_changed` replaces them.
        self.fields: dict[str, Any] = {}
        self.fields_version: int = 0
        #: The settled actions their `action_settled` announced, by identifier.
        self.settled_actions: dict[str, str] = {}
        #: What the ticket is waiting for: an action's date, the action itself.
        self.waiting: str | None = None
        self.current_action: str | None = None
        #: The failure signature of each stage's last attempt (S27-07).
        self.failure_signatures: dict[str, str] = {}
        #: The parked ticket (question, escalation) and where it will resume: `(parked, origin, transition)`.
        self.resume_point: tuple[str, str, str] | None = None
        #: The attempts from before the last resumption: a run number is not reused (it makes up
        #: the run's identifier), while the attempts budget starts again from zero.
        self.attempt_resets: Counter[str] = Counter()
        #: The stages whose next run is placed on the platform: their last run's offer to the work owner's
        #: runner was withdrawn unclaimed (#2664). Read and emptied by the stage's next preparation.
        self.to_the_platform: set[str] = set()
        #: The runs of each stage a platform error gave back (#3233), at most `PLATFORM_RETRIES`.
        self.platform_retries: Counter[str] = Counter()
        #: "Replay the stage" requested (`rerun_stage`), not yet played.
        self.rerun_requested: bool = False
        #: The policy's `attempts.by_role` ceilings, read with the context: a rerun needs them (S27-13).
        self.ceilings: dict[str, Any] = {}
        #: The run suspended across a person's answer (S35-03): `{run_id, key, until, answered}`.
        self.suspension: dict[str, Any] | None = None
        #: The actions a parked step waits for (S90-11):
        #: `{request_id, run_id, statuses, deadline, reread_at}`.
        self.awaited: dict[str, Any] | None = None
        #: How many times this execution met a `via: release_train` step, and how many times it waited ten
        #: minutes there: they name the marker `RELEASE_TRAIN_REMOVED` asks.
        self.train_visits: int = 0
        self.train_waits: int = 0
        #: How many suspended runs were resumed: names each resumption, for idempotence.
        self.resumptions: int = 0
        #: A request to resume (`rerun_stage`, an answer) on a work item this interpreter did not
        #: park: where it resumes is read from the database before the request is played (S22-41).
        self.resume_lookup_pending: bool = False
        #: How many such requests arrived: numbers the patch id of each (see the marker).
        self.resume_lookups: int = 0
        self.project_id: str = ""
        self.work_item_id: str = ""
        #: How many `child_settled` signals arrived: a join re-reads its children when it moves.
        self.children_settled: int = 0
        #: The run whose ledger records wait for the transition selected next (ADR 0121 §6).
        self.ledger_run: str | None = None
        #: Whether a step's prompt holds the spec and the plan only when it declares them (#909).
        self.prompt_documents_declared: bool = False
        #: The human transition a person took among those offered (#2110); `None` when only one was.
        self.human_choice: Any = None

    # ───────────────────────── signals and queries ─────────────────────────

    @workflow.signal
    def human_decision(self, decision: dict[str, Any]) -> None:
        self.decisions.append(decision)  # whether it still answers something is read where it is taken
        if decision.get("kind") == "question":
            self._look_up_resume()

    @workflow.signal
    def inbound(self, event: dict[str, Any]) -> None:
        self.inbox.append(event)

    @workflow.signal
    def question_asked(self, payload: dict[str, Any]) -> None:
        self.pending_request = str(payload.get("request_id") or "")

    @workflow.signal
    def finding(self, payload: dict[str, Any]) -> None:
        self.findings_count += 1

    @workflow.signal
    def fields_changed(self, payload: dict[str, Any]) -> None:
        """The fields changed (S20-05): an action date is recomputed, its timer is re-armed."""
        self.fields = dict(payload.get("fields") or {})
        self.fields_version += 1

    @workflow.signal
    def child_settled(self, payload: dict[str, Any]) -> None:
        """A child work item this one opened is closed (S38-12): the join re-reads its children."""
        self.children_settled += 1

    @workflow.signal
    def action_settled(self, payload: dict[str, Any]) -> None:
        """A transition action is settled: succeeded, failed, rejected (S20-05)."""
        self.settled_actions[str(payload.get("action_id"))] = str(payload.get("status"))

    @workflow.signal
    def control(self, message: dict[str, Any]) -> None:
        action = message.get("action")
        if action == "pause":
            self.paused = True
        elif action == "resume":
            self.paused = False
        elif action == "stop":
            self.stopped = True
            self.paused = False
        elif action == "migrate":
            self.workflow_override = message.get("workflow", message)
            self.state_mapping = dict(message.get("state_mapping", {}))
            self.migration = dict(message)
        elif action == "rerun_stage":
            self.rerun_requested = True
            self._look_up_resume()

    @workflow.query
    def status(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "cost_usd": self.cost_usd,
            "attempts": dict(self.attempts),
            "current_run": self.current_run,
            "last_run": self.last_run,
            "paused": self.paused,
            "stopped": self.stopped,
            "pending_request": self.pending_request,
            "stale_decisions": list(self.stale_decisions),
            "waiting_until": self.waiting,
            "action": self.current_action,
        }

    # ───────────────────────── main loop ─────────────────────────

    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        params = InterpreterInput(**payload)
        try:
            return await self._run(params, payload)
        except (asyncio.CancelledError, workflow.ContinueAsNewError):
            raise
        except Exception as exc:
            # The workflow dies: say so BEFORE dying. Without this trace, the ticket stays in its
            # original state and nothing, neither screen nor event, tells "it is waiting" from "it
            # is dead". The bench of 2026-09-24 lost two tickets that way.
            with contextlib.suppress(Exception):
                await execute_on_its_queue(
                    record_workflow_failure,
                    {
                        "project_id": params.project_id,
                        "work_item_id": params.work_item_id,
                        "message": message_of(exc),
                        "activity": activity_of(exc),
                        "state": self.state,
                    },
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(maximum_attempts=3, initial_interval=timedelta(seconds=1)),
                )
            if _is_a_trial(exc):
                # A trial's work item has no interpreter (#1781): one started on it before 0.27.11
                # stayed open, its workflow task failing on every replay (#1865). It ends here, after
                # the same commands as before, so the histories left over replay and close.
                workflow.logger.warning("interpreter on a trial work item ended", extra={"state": self.state})
                return {"state": self.state, "cost_usd": self.cost_usd, "stopped": True}
            raise

    async def _run(self, params: InterpreterInput, payload: dict[str, Any]) -> dict[str, Any]:
        self.attempts.update(params.attempts)
        self.attempt_resets.update(params.attempts_reset)
        if params.parked:
            self.resume_point = (params.parked[0], params.parked[1], params.parked[2])
        self.suspension = dict(params.suspended) if params.suspended else None
        self.awaited = dict(params.awaited) if params.awaited else None
        self.project_id = params.project_id
        self.work_item_id = params.work_item_id
        self.cost_usd = params.cost_usd
        self.prompt_documents_declared = (
            params.prompt_documents_declared
            if params.prompt_documents_declared is not None
            else workflow.patched(PROMPT_DOCUMENTS_DECLARED)
        )

        context = await execute_on_its_queue(
            load_context,
            {"project_id": params.project_id, "work_item_id": params.work_item_id},
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=DEFAULT_RETRY,
        )
        # A stored definition: a plugin's step effect it names is read even once the plugin is gone
        # (ADR 0181), and refused only when it is reached.
        engine = WorkflowEngine(Workflow.model_validate(context["workflow"], context=STORED_DOCUMENT))
        self._start_from(params, engine, context)
        self._restore_attempts(context)
        self.ceilings = dict(context.get("attempts_ceilings") or {})

        await self._mirror(params, "started")

        while not engine.is_terminal(self.state) and not self.stopped:
            await workflow.wait_condition(lambda: not self.paused or self.stopped)
            if self.stopped:
                break
            if self.workflow_override is not None:
                if workflow.patched(MIGRATION_BY_DEFINITION):
                    engine = await self._migrate_by_definition(params, engine)
                else:
                    engine = self._migrate(engine)
                continue

            # The condition first, `patched` next: a workflow that declares no `repairs:` asks nothing,
            # so no history of one gains a marker (ADR 0181 C1).
            repairs = engine.declares_repairs and workflow.patched(REPAIRS_DECLARED)
            transition = engine.select_transition(
                self.state, self.last_outcome, await self._when_values(params, engine), repairs=repairs
            )
            self.last_outcome = None
            await self._note_transition_taken(params, transition)
            if transition is None:
                moved = await self._wait_external(engine, context)
                if moved == _MIGRATION:
                    continue
                if moved is None:
                    break
                self.state = moved
                await self._mirror(params, "external event")
                continue

            kind = engine.actor_kind(transition)
            # A job (ADR 0056) runs in a run like an agent; no history holds one before it existed.
            if kind in ("agent", "job"):
                # Alone, or with the steps its `parallel:` group starts (ADR 0330): the step that decided.
                transition, decision = await self._run_step(params, engine, transition, context)
            elif kind == "decision":
                # ADR 0121: no history holds one, the validator refused it until it ran (S52-01).
                decision = await self._run_decision(params, engine, transition, context)
            elif kind == "human":
                decision = await self._wait_human(params, engine, transition)
                # The person may have taken another human transition of the state (#2110).
                transition = self.human_choice or transition
            elif kind == "train":
                decision = await self._run_train(params, engine, transition)
            else:
                decision = await self._run_system(params, engine, transition)

            if decision is None:
                continue
            self._note_the_resume_point(engine, transition, kind, decision)
            self.ledger_run = self._recorded_run(kind, transition, decision)
            self.state = decision.next_state
            await self._mirror(params, decision.reason)
            await self._publish_outputs(params, engine, transition, decision)
            await self._hold_where_it_started(params, kind, transition, decision)

            if workflow.info().get_current_history_length() > params.history_threshold:
                workflow.continue_as_new(
                    {
                        **payload,
                        "resume_from": self.state,
                        "attempts": dict(self.attempts),
                        "cost_usd": self.cost_usd,
                        "attempts_reset": dict(self.attempt_resets),
                        "parked": list(self.resume_point) if self.resume_point else None,
                        "suspended": self.suspension,
                        "last_outputs": self.last_outputs,
                        "prompt_documents_declared": self.prompt_documents_declared,
                        **({"last_stage": self.last_stage} if self.last_stage else {}),
                        **({"awaited": self.awaited} if self.awaited else {}),
                    }
                )

        await self._release_suspension()  # the work item ends: no sandbox left waiting
        await execute_on_its_queue(
            tracker_activities.close_out,
            {"project_id": params.project_id, "work_item_id": params.work_item_id},
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=DEFAULT_RETRY,
        )
        return {"state": self.state, "cost_usd": self.cost_usd, "stopped": self.stopped}

    def _start_from(self, params: InterpreterInput, engine: WorkflowEngine, context: dict[str, Any]) -> None:
        """The state, spend and fields the interpreter starts from."""
        if workflow.patched(TICKET_SPEND_FROM_LEDGER):
            # A restarted interpreter starts from what the ticket has cost, not from zero.
            self.cost_usd = max(self.cost_usd, float(context.get("ticket_cost_usd", 0.0)))
        self.state = params.resume_from or context.get("state") or engine.initial_state
        # Across a `continue_as_new` the payload carries them; a restarted interpreter reads the last
        # run's back from the database (S48-01).
        self.last_outputs = params.last_outputs or context.get("last_outputs") or None
        self.last_stage = params.last_stage or context.get("last_stage") or None
        if self.fields_version == 0:  # a `fields_changed` that arrived before the read is newer
            self.fields = dict(context.get("fields") or {})

    async def _when_values(self, params: InterpreterInput, engine: WorkflowEngine) -> dict[str, Any] | None:
        """What the `when` of the transitions leaving the state read (ADR 0331): the last stage's answer, and
        under it the work item's values of the names that answer does not hold. The condition first,
        `patched` next: a state whose `when` read only the last stage's answer asks nothing, and selects
        exactly as before (ADR 0106)."""
        needed = engine.item_values_needed(self.state, self.last_stage, self.last_outputs)
        if not needed or not workflow.patched(WHEN_READS_THE_WORK_ITEM):
            return self.last_outputs
        read = await execute_on_its_queue(
            work_item_values,
            {"project_id": params.project_id, "work_item_id": params.work_item_id, "names": needed},
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=DEFAULT_RETRY,
        )
        return when_values(self.last_outputs, read)

    def _restore_attempts(self, context: dict[str, Any]) -> None:
        """The attempts each transition spent before this interpreter, read from its runs (#550).

        Only a run that ended without success counts: one still queued or running, or a last run that
        succeeded, keeps its number, and the stage awaits it or reads its result back (ADR 0008).
        The attempts budget counts them too, as if nothing had died.
        """
        spent = {str(k): int(v) for k, v in (context.get("attempts_spent") or {}).items()}
        behind = {key: count for key, count in spent.items() if count > self.attempts[key]}
        # The condition first, `patched` next: a history without runs behind never asks.
        if behind and workflow.patched(ATTEMPTS_FROM_RUNS):
            for key, count in behind.items():  # `Counter.update` would add them
                self.attempts[key] = count
        # A new pass (C1): its runs are numbered past the earlier passes', and those count for nothing
        # in its budget. `max`: across a `continue_as_new`, the pass's own attempts stay counted.
        earlier = {str(k): int(v) for k, v in (context.get("attempts_before_pass") or {}).items()}
        if earlier and workflow.patched(FRESH_ATTEMPTS_EACH_RECURRENCE):
            for key, count in earlier.items():
                self.attempts[key] = max(self.attempts[key], count)
                self.attempt_resets[key] = max(self.attempt_resets[key], count)
