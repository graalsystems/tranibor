# SPDX-License-Identifier: Apache-2.0
"""The runner: the twelve-step algorithm of docs/plan/02 §2.2.

It is disposable and memoryless: everything it produces goes to the internal API and
the object store. If it dies, the orchestrator replays it with the same `run_id`, and
the API's idempotence means nothing is counted twice.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import os
import shlex
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import httpx
from pydantic import ValidationError
from tranibor_contracts import (
    Artifacts,
    Diagnostics,
    Evidence,
    LaunchSpec,
    Question,
    StageInput,
    StageOutputs,
    StageResult,
    StageStatus,
    is_inert_binary_path,
)
from tranibor_contracts.delivery import (
    Commands,
    MemberBranch,
    ResultDelivery,
    branch_of,
    changed_kinds,
    commits_of,
    repository_of,
    without_commands,
)
from tranibor_contracts.enums import RunCredential, SubscriptionProvider
from tranibor_contracts.wire import run_relative
from tranibor_core import telemetry
from tranibor_core.agent_isolation import (
    AGENT_ISOLATION_ACCEPT_ENV,
    NONE_ACCEPTED,
    agent_isolation_none_accepted,
    unisolated_agent_refusal,
)
from tranibor_core.context_breakdown import PARTS_EVENT, Hints, register
from tranibor_core.effort import NOTE_NO_BACKEND
from tranibor_core.egress_gate import REPORT_EVENT as EGRESS_GATE_EVENT
from tranibor_core.hosted import CONNECT_PORT, MCP_PORT, MODEL_PORT
from tranibor_core.production import ENVIRONMENT_VARIABLE, is_production
from tranibor_core.recap import build_recap, parse_journal
from tranibor_core.redaction import REDACTED, redact
from tranibor_core.subscription_stop import SUBSCRIPTION_STOPS, THEN_ITS_AGENTS_WORDS
from tranibor_core.subscription_usage import PLAN_USAGE_EVENT
from tranibor_core.workspace import is_read_only_scope
from tranibor_core.write_roots import write_root_fault

from . import compression, confine, job_tools, lfs, run_dir, safe_files, tool_scripts
from .acp import AcpClient, AgentDidNotStartError, AgentExitedError, AgentProtocolError, AgentUnreachableError
from .acp.client import PromptOutcome, WriteGuard, started_session
from .acp.guard import TurnGuard
from .backends import Backend, LaunchPlan, get_backend
from .budget import (
    BUDGET_REASON,
    SUBSCRIPTION_LIMIT,
    SUBSCRIPTION_LOGIN_REQUIRED,
    gateway_budget_refusal,
    subscription_limit,
    subscription_signed_out,
)
from .client import DELIVERY_RETRY_DELAYS, GitGrant, InternalApiError, InternalClient, platform_unavailable
from .config import RunnerSettings, agent_base_environment, get_settings
from .dod import CheckOutcome, DodReport, run_checks, with_code_checks
from .egress import AUTH_VARIABLE as EGRESS_AUTH_VARIABLE
from .egress import authenticate_proxy_env
from .exits import Exit
from .gateway_probe import GatewayProbe
from .guardrails import GuardRails
from .hosted import REPORT_HOSTED_IMAGE, REPORT_HOSTED_PROVENANCE, REPORT_RESPONSE, result_of, run_hosted
from .hosted_workspace import HostedWorkspaceError, export_tree, import_tree
from .inputs import InputInvalidError, inputs_markdown, mount_inputs
from .job import (
    REPORT_COMMAND,
    REPORT_IMAGE,
    command_digest,
    job_result,
    run_job,
    write_fields,
    write_settings,
)
from .knowledge import KnowledgeInvalidError, lay_out
from .launcher import SHARED_UMASK, Launcher, share_with_group
from .local_tools import start_if_absent
from .local_tools import stop as stop_tools
from .loopback import Loopback
from .loopback.agent import (
    agent_view,
    proxy_environment,
    relayed_servers,
    without_unenforceable_servers,
)
from .loopback.connect import ConnectProxy, upstream_proxy
from .loopback.mcp import McpProxy
from .loopback.model import ModelProxy
from .mcp_probe import HANDSHAKE, UNAUTHORIZED, without_unanswering_servers
from .outputs import expected_files, outputs_markdown, store_outputs
from .photos import Image, Reach, is_photo, lay_out_photos
from .previous_run import previous_run_markdown
from .prompt import run_prompt
from .refusal_shims import EVENT as SHIM_REFUSED
from .refusal_shims import ShimRefusals
from .remote import (
    REPORT_CARD,
    REPORT_ENDPOINT,
    REPORT_PROVENANCE,
    REPORT_TASK,
    run_remote,
)
from .result import complete_result, fallback_result, load_result, repair_prompt, write_result
from .scope import ScopeCheck, check_scope, with_read_only_denied
from .skills import InvalidSkill, place_skills
from .subscription import (
    ALL_TOKEN_VARIABLES,
    ENVIRONMENT_DROPPED_EVENT,
    FILES_DROPPED_EVENT,
    FOREIGN_COMMAND_REASON,
    GATEWAY_VARIABLES,
    OFF_RUNNER_REASON,
    OUTPUT_REFUSED_EVENT,
    OUTPUT_REFUSED_REASON,
    PUSH_REFUSED_REASON,
    PUSH_UNREAD_REASON,
    REDACTED_EVENT,
    Scrubber,
    limit_summary,
    placed_for_a_subscription,
    platform_client,
    signed_out_summary,
    token_values,
    vendor_cli_base,
    vendor_environment,
)
from .subscription_meter import SubscriptionMeter
from .workspace import (
    BaseMerge,
    CloneUnreachableError,
    Member,
    Workspace,
    WorkspaceError,
    agent_git_env,
    agent_home,
    git_dir_for,
    github_repository,
    inline_outputs,
    is_local_url,
    member_ref,
    unresolved_conflicts,
    workspace_env,
)

if TYPE_CHECKING:
    from tranibor_tools_mcp.bridge import Bridge

MAX_RESULT_REPAIRS = 2
#: The check that fails while a conflict the base merge left still carries a marker (ADR 0315).
CONFLICTS_CHECK = "conflicts"
#: What `run.failed` keeps of why the agent did not start: it carries the agent's stderr excerpt (#2821).
_START_DETAIL = 2600

#: What the journal keeps of a job's stdout and stderr: the tail, enough to see why it failed.
JOB_LOG_TAIL = 4000
MAX_SCOPE_REMINDERS = 1
#: The age past which the run's git token is asked again before the stage delivers: a GitHub installation
#: token lasts 3600 s, and the fetch of the base and the push that follow can take a few minutes.
GIT_TOKEN_RENEWAL_S = 45 * 60

#: The `reason` of a step whose push failed for good (TRANIBOR-23): the forge refused it, or the network cut
#: every try. The API's `failure_cause` folds it into `agent`: it is not a platform answer.
PUSH_FAILED = "push_failed"

#: The key, in `artifacts.reports`, of the commit where the run starts (S22-11).
REPORT_START_COMMIT = "start_commit"
#: The key, in `artifacts.reports`, of the head of the work branch once the run committed (ADR 0329 §2): the
#: commit the run judged, which the step's next run diffs from.
REPORT_END_COMMIT = "end_commit"


@dataclass
class RunOutcome:
    """What a run returns: an exit code and the posted result."""

    exit_code: Exit
    result: StageResult | None = None
    transcript_path: Path | None = None
    detail: str = ""


#: The ACP updates that the console shows live (S25-01): they leave at once,
#: with what was waiting, instead of waiting for a batch of 25 events to fill up. A revised plan
#: would otherwise stay in the buffer as long as the agent does not speak: the plan shown would be the
#: old one.
NO_WAIT = frozenset({"plan"})


def _no_wait(type_: str, payload: dict[str, Any]) -> bool:
    if type_ == PLAN_USAGE_EVENT:
        return True  # the next runs' placement reads how full the plan is (ADR 0304 §3)
    if type_ != "session/update":
        return False
    update = payload.get("update", payload)
    return isinstance(update, dict) and update.get("sessionUpdate") in NO_WAIT


#: After a failed post of the journal, nothing is posted for this long (seconds): a down API makes the agent
#: wait once per window.
JOURNAL_COOL_DOWN_S = 10.0

#: Unsent events the journal keeps in memory while the API does not answer; past it the oldest are dropped.
MAX_BUFFERED_EVENTS = 2000


@dataclass
class EventJournal:
    """ACP journal: sent in batches to the API, written as JSONL for the transcript."""

    client: InternalClient | None
    path: Path
    batch_size: int = 25
    seq: int = 0
    buffer: list[dict[str, Any]] = field(default_factory=list)
    #: False once the agent has put a link where the local copy is written: that copy stops, the batches to
    #: the API (the record that counts) go on.
    local_copy: bool = True
    #: How many copies of a subscription run's token the client took out since it was last asked
    #: (`Scrubber.take`, ADR 0264 §6); `None` for a gateway run.
    redactions: Callable[[], int] | None = None
    #: The pauses of `drain`, before each new try of the step's last batch.
    drain_delays: tuple[float, ...] = DELIVERY_RETRY_DELAYS
    #: Monotonic seconds; injectable so a test needs no real wait.
    clock: Callable[[], float] = time.monotonic
    _cool_down_until: float = 0.0
    #: Events dropped from memory (past `MAX_BUFFERED_EVENTS`) that no batch has told the API about yet.
    _dropped: int = 0

    async def record(self, type_: str, payload: dict[str, Any]) -> None:
        self._append(type_, payload)
        self._bound()
        if len(self.buffer) >= self.batch_size or _no_wait(type_, payload):
            await self.flush()

    def _append(self, type_: str, payload: dict[str, Any]) -> None:
        self.seq += 1
        event = {"seq": self.seq, "type": type_, "payload": payload}
        self.buffer.append(event)
        if self.local_copy:
            root = self.path.parent.parent
            try:
                line = json.dumps(event, ensure_ascii=False) + "\n"
                safe_files.write_text(root, self.path.relative_to(root), line, append=True)
            except safe_files.LinkRefusedError as exc:
                # The agent planted a link in the transcript's place (S65-04b): nothing is written through
                # it, and the run is not failed for a log it can break at will — the API still gets every
                # event, this one included. Said once, in the journal.
                self.local_copy = False
                self.seq += 1
                self.buffer.append(
                    {
                        "seq": self.seq,
                        "type": "journal.local_copy_refused",
                        "payload": {"path": str(exc.path), "error": str(exc)[:300]},
                    }
                )

    async def flush(self) -> None:
        """One post of what waits. A batch the API did not take (a 5xx, no answer) goes back in front of the
        buffer and leaves with the next one; the API drops the `seq`s it knows. After a failure nothing is
        posted for `JOURNAL_COOL_DOWN_S`, so a down API holds the agent up once per window, not per event."""
        await self._send()
        await self._journal_redactions()

    async def drain(self) -> None:
        """The step's last flush: tried again over `drain_delays`, whatever the cool-down says, so the batch
        that carries `run.result` waits out a restart of the API. A refused batch ends it at once."""
        for delay in (*self.drain_delays, None):
            await self._send(patient=True)
            await self._journal_redactions(patient=True)
            if not self.buffer or delay is None:
                return
            await asyncio.sleep(delay)

    async def _send(self, *, patient: bool = False) -> None:
        if self.client is None:
            self.buffer = []  # nobody to send to: a journal only on the local copy
            return
        if not patient and self.clock() < self._cool_down_until:
            return
        if not self.buffer:
            return
        if self._dropped:
            self._append("journal.events_dropped", {"count": self._dropped})
            self._dropped = 0
        # The batch leaves the buffer before the post: an event recorded while it is on its way (the
        # tool bridge records from its own requests, ADR 0122) waits for the next batch, instead of
        # being cleared with this one unsent.
        batch, self.buffer = self.buffer, []
        try:
            await self.client.post_events(batch)
        except InternalApiError as exc:
            if exc.status_code < 500:
                return  # refused: it would never be accepted, and a lost journal must never fail a run
            self._keep(batch)
        except Exception:
            self._keep(batch)

    def _keep(self, batch: list[dict[str, Any]]) -> None:
        self.buffer = [*batch, *self.buffer]
        self._cool_down_until = self.clock() + JOURNAL_COOL_DOWN_S
        self._bound()

    def _bound(self) -> None:
        """At most `MAX_BUFFERED_EVENTS` unsent events in memory: the oldest go first (the local copy keeps
        every one), and the next batch says how many."""
        if (excess := len(self.buffer) - MAX_BUFFERED_EVENTS) > 0:
            del self.buffer[:excess]
            self._dropped += excess

    async def _journal_redactions(self, *, patient: bool = False) -> None:
        """`subscription.token_redacted` (ADR 0264 §6): how many copies of its person's token the runner's
        client took out of what it sent since the last time, posted at once, and in the local copy too (a
        resumed run numbers on from it). A count only: its own post holds nothing to scrub, so it never calls
        for another."""
        if self.redactions is None or self.client is None or not (count := self.redactions()):
            return
        self._append(REDACTED_EVENT, {"count": count})
        await self._send(patient=patient)


def _push_failed(result: StageResult, what: str) -> None:
    """A push that failed for good (a refusal, or the whole retry schedule spent): a `done` step fails with
    `PUSH_FAILED`. Another status keeps its own, with its reason: a question or `tests_failed` is not lost.
    The note always ends the summary, whatever its length. The commits stay in the pod that ran them: a replay
    starts from the work branch as the remote has it."""
    if result.status is StageStatus.DONE:
        result.status = StageStatus.FAILED
        result.reason = PUSH_FAILED
    note = f" ({what}; nothing of this attempt is on the remote)"
    result.summary = f"{result.summary[: 4000 - len(note)]}{note}"


async def _journal_update(journal: EventJournal, refusals: ShimRefusals, params: dict[str, Any]) -> None:
    """An ACP `session/update`, then what a refusal shim printed in the call's output (#1346): the
    shim holds no credential to post it with (ADR 0115), the runner journals it after the call."""
    await journal.record("session/update", params)
    for refusal in refusals.of(params):
        await journal.record(SHIM_REFUSED, refusal)


#: Git's "empty tree" object: the reference when there is no earlier history.
#: `git diff $EMPTY_TREE..HEAD` therefore returns all the content as added.
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _platform_unavailable(call: str, error: BaseException) -> RunOutcome:
    """A start-up call the platform never answered, through every try (#3233): the agent did not start,
    and the exit code says so to the orchestrator, which does not count the run as an attempt of its step.
    The runner's log says which call and what the platform answered."""
    detail = f"the platform did not answer {call}: {str(error) or type(error).__name__}"[:500]
    print(f"tranibor-runner: {detail}", file=sys.stderr)
    return RunOutcome(Exit.PLATFORM_UNAVAILABLE, detail=detail)


def with_gateway_key(stage_input: StageInput, gateway_key: str) -> StageInput:
    """The input with the run's gateway key from the run's Secret (#523).

    The orchestrator no longer stores the key with the input: it travels in the run's Secret, as
    `TRANIBOR_RUN_GATEWAY_KEY`. Without that variable (an orchestrator older than #523), the key
    the input carries is used, as before; this fallback is kept for one release.
    """
    if not gateway_key:
        return stage_input
    return stage_input.model_copy(update={"gateway_key": gateway_key})


def guard_rails(
    client: InternalClient, stage_input: StageInput, workspace: Workspace, scripts_dir: str
) -> GuardRails:
    """The run's guard rails, told of every scope the tools server is granted through `client`: a path
    granted during the run is writable at once (#3262)."""
    guards = GuardRails(
        stage_input.permissions,
        list(stage_input.allowed_paths),
        workspace=str(workspace.path),
        scripts_dir=scripts_dir,
    )
    client.on_scope_granted(functools.partial(widen_live, guards, workspace))
    return guards


def widen_live(guards: GuardRails, workspace: Workspace, paths: list[str]) -> None:
    """A scope granted during the run (#3262), applied at once: the guard rails, and the file the Claude
    Code hook reads at each write. Without it, the granted path stayed refused until the run ended."""
    if guards.extend_scope(paths):
        workspace.write_allowed_paths(guards.allowed_paths)


async def scope_granted_since_start(
    client: InternalClient, guards: GuardRails, workspace: Workspace, journal: EventJournal
) -> None:
    """The run's scope as the API holds it now, read again before the scope check (#3262).

    A grant made during the run (`request_scope_change`, or `request_capability` for a `scope`) widens
    the run's `StageInput` in the API. The scope check used to judge the diff against the scope the run
    started with, and reverted the change the agent had been granted, before any gate read it. A failed
    read keeps the scope the run already knows: the check is then as strict as it was."""
    try:
        latest = await client.fetch_input()
    except Exception as exc:  # the check goes on with what the run knows
        await journal.record("scope.refresh_failed", {"error": str(exc)[:300]})
        return
    if added := guards.extend_scope(list(latest.allowed_paths)):
        await journal.record("scope.widened", {"paths": added})


def file_system_guard(guards: GuardRails) -> WriteGuard:
    """What the ACP client's file system asks before it writes (C2): the permission request's own
    `check_write`, so it writes what the agent was allowed and no more. A refusal counts as a denial."""

    def guard(path: str) -> tuple[bool, str]:
        decision = guards.check_write(path)
        if not decision.allowed:
            guards.decisions.append(decision)
        return decision.allowed, decision.reason

    return guard


def _without_code_commands(stage_input: StageInput) -> StageInput:
    """The same stage input with no test, lint or typecheck command, the ones each repository of a scope of
    several declares for itself included (ADR 0275 §3): `without_commands` blanks the stage's only."""
    blank: StageInput = without_commands(stage_input)
    section = blank.delivery
    if section is None or not section.repositories:
        return blank
    none = Commands(test="", lint="", typecheck="")
    members = [
        member.model_copy(update={"commands": none}) if member.commands is not None else member
        for member in section.repositories
    ]
    return blank.model_copy(update={"delivery": section.model_copy(update={"repositories": members})})


async def _changed(stage_input: StageInput, workspace: Any, start_ref: str) -> list[str]:
    """The files of the repository the step changed since it started, the run directory's left out; none
    for a step that cloned nothing."""
    if not repository_of(stage_input):
        return []
    return [f for f in await workspace.changed_files(start_ref) if run_relative(f) is None]


async def _repairable(
    stage_input: StageInput, workspace: Any, start_ref: str, report: Any, journal: Any, max_iterations: int
) -> bool:
    """Whether red checks go back to the agent to repair (S59-05). A step that changed no file cannot
    have broken them: they are measured and reported, never handed to it — a triager told to fix a red
    baseline spent its turns on the repository's tooling instead of triaging."""
    if report.ok:
        return True
    if any(check.name == CONFLICTS_CHECK for check in report.failures()):
        # The base merge left the conflicts to this step (ADR 0315): it has them to repair, changed or not.
        return True
    changed = await _changed(stage_input, workspace, start_ref)
    if not changed and max_iterations:
        await journal.record(
            "dod.not_repaired",
            {"reason": "the step changed no file", "failures": [c.name for c in report.failures()]},
        )
    return bool(changed)


class Runner:
    """Run an agent step from end to end."""

    def __init__(self, settings: RunnerSettings | None = None, client: InternalClient | None = None) -> None:
        self.settings = settings or get_settings()
        self.client = client
        #: For tests only: the transport the A2A client and the card fetch go through (ADR 0062).
        self.remote_transport: Any = None
        #: For tests only: the transports a prompt step's model and MCP calls go through (ADR 0080).
        self.model_transport: Any = None
        self.mcp_transport: Any = None
        #: For tests only: how the runner reaches a hosted container, and the loopback listeners'
        #: ports (ADR 0080); the fixed ones (4001-4003) otherwise.
        self.hosted_transport: Any = None
        self.loopback_ports: tuple[int, int, int] = (MODEL_PORT, MCP_PORT, CONNECT_PORT)
        self.readiness_interval = 1.0
        self.started = time.monotonic()
        #: The skills index that a backend does not read itself, added to the prompt.
        self.skills_index = ""
        #: The mounted inputs that are photos (S112-36), shown to the step once its backend is known.
        self.photos: list[dict[str, Any]] = []
        #: Where the knowledge bases lie in the workspace (ADR 0051), added to the prompt.
        self.knowledge_index = ""
        #: The skill files the run placed (text ones), whose paragraphs the context breakdown registers.
        self.skill_files: list[str] = []
        #: "Calling tools from a script" (ADR 0122 §5), added to the first prompt when the run was offered
        #: tool scripts and its client was written (S57-11b).
        self.tool_instructions = ""
        #: The agent's container's launcher, when the deployment says the agent runs there (ADR 0146);
        #: `None` under `process`, where the agent is the runner's child.
        self.launcher: Launcher | None = None
        #: The proxy variables the agent's container starts with (ADR 0146 §7): the loopback CONNECT proxy,
        #: never the pod's egress proxy with the run's token. The project's checks get them too.
        self.agent_proxy_env: dict[str, str] = {}
        #: The loopback listeners of an agent in a container, closed when the run ends.
        self.agent_listeners = contextlib.AsyncExitStack()
        #: Their CONNECT listener: its repeated refusals are journaled before the result (#1987), since
        #: `agent_listeners` closes after the journal's last flush.
        self.agent_connect: ConnectProxy | None = None
        #: What `agent.isolation` journals: where this run's agent runs (ADR 0146 §9).
        self.isolation: dict[str, str] = {"mode": "process"}
        #: The run's git token (S22-07): in memory only, for the clone and the push.
        self.git_token: str | None = None
        #: When the token in hand was minted (`time.monotonic()`), `None` until one was: a GitHub
        #: installation token lasts an hour, and a longer stage asks again before it delivers.
        self.git_token_at: float | None = None
        #: A scope of several repositories' tokens, one per owner (ADR 0275 §8), as the API minted them:
        #: in memory only, like `git_token`; `None` until asked, and for a scope of one.
        self.git_grants: list[GitGrant] | None = None
        #: The token each member of a scope of several repositories is fetched and pushed with, by name
        #: (`None`: a member on this machine's file system, which no credential opens).
        self.git_tokens: dict[str, str | None] = {}
        #: The directories, under the workspace, where the project's checks run for a scope of several
        #: repositories (ADR 0275 §3): its `write` members'. Empty: at the root, as before.
        self.check_members: list[str] = []
        #: The base branch merged before the agent started (ADR 0315), its conflicts checked after it.
        self.base_merge: BaseMerge | None = None
        #: The run's compression proxy (ADR 0055), when it runs one.
        self.compressor: compression.Compressor | None = None
        #: The platform's tool server, when the run serves it itself (no sidecar).
        self.tools: Any = None
        #: What keeps a subscription run's token off the platform (ADR 0264 §6), made once from its provider's
        #: variable (`_scrubber`); `None` for a gateway run.
        self.scrubber: Scrubber | None = None

    @property
    def subscription(self) -> bool:
        """Whether the run is on its person's own subscription (ADR 0264 §1), as the daemon that started the
        runner says (`TRANIBOR_RUN_CREDENTIAL`)."""
        return self.settings.run_credential is RunCredential.SUBSCRIPTION

    def _scrubber(self) -> Scrubber | None:
        """The run's scrub, from the token its provider's variable holds; `None` for a gateway run."""
        if self.subscription and self.scrubber is None:
            self.scrubber = Scrubber(token_values(self.settings.run_provider))
        return self.scrubber

    async def run(self) -> RunOutcome:
        # The API is reached directly (`NO_PROXY` names it, `runner_environment`): the client may exist
        # before the proxy variables carry any credential. A subscription run's scrubs everything it sends.
        client = self.client or platform_client(self.settings, self._scrubber())
        owns_client = self.client is None
        try:
            # ADR 0070: before anything makes a network call — git, pip, the agent — the egress
            # proxy learns which run is calling. ADR 0115: with the run's egress token, not its run
            # token, since the agent inherits these variables.
            try:
                credential = await self._egress_credential(client)
            except (InternalApiError, httpx.TransportError) as exc:
                if platform_unavailable(exc):
                    return _platform_unavailable("the egress token", exc)
                if not isinstance(exc, InternalApiError) or exc.status_code != 409:
                    raise
                # The run is closed (ADR 0143): the platform has its result, or stopped waiting for
                # it. As for the input below, there is nothing to do, and that is not a failure.
                return RunOutcome(Exit.OK, detail="the run is closed")
            os.environ.update(authenticate_proxy_env(os.environ, self.settings.run_id, credential))
            # 1. input
            try:
                stage_input = await client.fetch_input()
            except ValidationError as exc:
                # The input is there and this runner cannot read it: an image built FROM an older runner
                # than the API (#1431). Said as such, not as a missing input.
                return RunOutcome(Exit.INPUT_INVALID, detail=f"{Exit.INPUT_INVALID.explanation}: {exc}")
            except Exception as exc:
                if platform_unavailable(exc):
                    return _platform_unavailable("the step's input", exc)
                detail = str(exc)
                if "409" in detail:  # the run is closed (result posted, or abandoned): we exit cleanly
                    return RunOutcome(Exit.OK, detail="result already posted")
                return RunOutcome(Exit.INPUT_NOT_FOUND, detail=detail)
            return await self.execute(with_gateway_key(stage_input, self.settings.gateway_key), client)
        finally:
            if owns_client:
                await client.aclose()

    async def execute(self, stage_input: StageInput, client: InternalClient) -> RunOutcome:
        workspace = Workspace(
            self.settings.workspace,
            self.settings.git_user_name,
            self.settings.git_user_email,
            git_dir=git_dir_for(self.settings.workspace, self.settings.git_dir_root),
        )
        scrubber = self._scrubber()
        if scrubber is not None:
            # Placed for its person's subscription (ADR 0264 §3): a gateway key the step may carry is used by
            # nothing of this run, not the agent's environment, not a listener, not the probe.
            stage_input = stage_input.model_copy(update={"gateway_key": None})
        journal = EventJournal(
            client,
            workspace.path / run_dir.path("transcript.jsonl"),
            self.settings.event_batch_size,
            seq=_events_already_journaled(workspace.path / run_dir.path("transcript.jsonl")),
            redactions=None if scrubber is None else scrubber.take,
        )
        # The run's compression proxy (ADR 0055) and its tool server die with the run, whatever way
        # the run ends: a server left behind by an early exit holds its port (#474).
        self.compressor = None
        self.tools = None
        try:
            # The agent's session is a span of the run's trace, child of the orchestrator's stage
            # span (ADR 0018). Its name and its model only: never the prompt, never the transcript.
            with telemetry.agent_span(
                stage_input.run_id,
                trace_parent=stage_input.trace_parent,
                agent=stage_input.agent.backend,
                model=stage_input.model.litellm_model,
                project=stage_input.project.slug,
                work_item=stage_input.work_item.key,
                stage=stage_input.transition.role,
            ) as span:
                outcome = (
                    await self._refuse_off_an_outpost(journal)
                    or await self._isolate(journal)
                    or await self._execute(stage_input, client, workspace, journal)
                )
                status = outcome.result.status if outcome.result else None
                telemetry.record_outcome(
                    span,
                    str(status) if status else outcome.exit_code.name.lower(),
                    failed=outcome.exit_code != Exit.OK or status == StageStatus.FAILED,
                )
                return outcome
        finally:
            await compression.stop(self.compressor)
            await stop_tools(self.tools)
            await self.agent_listeners.aclose()

    async def _journal_effort(self, journal: EventJournal, stage_input: StageInput) -> None:
        """What the run asked of the model's reasoning and what carries it (ADR 0255 §6). Nothing for `auto`.
        The provider's parameter itself is on each model call (`hosted.model_call`, `prompt.started`)."""
        params = stage_input.model.params
        requested = params.get("effort_requested") or params.get("effort")
        if not isinstance(requested, str) or requested == "auto":
            return
        applied = str(params.get("effort", "auto"))
        note = params.get("effort_note")
        backend = stage_input.agent.backend
        via: str | None = None
        if applied != "auto":
            if backend in ("prompt", "hosted") or self.launcher is not None:
                via = "loopback" if backend != "prompt" else "runner"
            elif _native_effort(backend):
                via = "backend"
            else:
                note = NOTE_NO_BACKEND
        event: dict[str, Any] = {"requested": requested, "applied": applied if via else "auto"}
        if via:
            event["via"] = via
        if note:
            event["note"] = note
        await journal.record("run.effort", event)

    async def _execute(
        self, stage_input: StageInput, client: InternalClient, workspace: Workspace, journal: EventJournal
    ) -> RunOutcome:
        await journal.record(
            "run.started", {"run_id": stage_input.run_id, "role": stage_input.transition.role}
        )
        await self._journal_isolation(journal)
        await self._journal_effort(journal, stage_input)

        self.tools = await self._start_tools(client, journal, stage_input)

        # 2. clone and branch, with the run's git token (S22-07): without it, a private repository returned
        # "Repository not found". It stays in memory, never in the workspace nor in the journal.
        prepared = await self._prepare(client, journal, stage_input, workspace)
        if isinstance(prepared, RunOutcome):
            return prepared
        stage_input = prepared
        # Without a repository, the reference is git's empty tree: everything the agent writes is
        # therefore "added", which is exactly the truth for a directory that had nothing.
        base = (
            await workspace.base_sha(repository.base_branch)
            if (repository := repository_of(stage_input))
            else EMPTY_TREE
        )
        # The scope is judged on what THIS run writes: the ticket's branch already carries the work
        # of the earlier steps, which the agent did not do and cannot undo. Measured from the
        # base, it was charged to the researcher of a study (dev tenant, 08/10), failing twice
        # on three files that the framing step had pushed.
        start_ref = await workspace.head_sha() if repository_of(stage_input) else EMPTY_TREE

        # 3. contexte
        context = await self._context(client)
        if (
            refusal := await self._write_context(client, journal, stage_input, workspace, context)
        ) is not None:
            return refusal
        if (
            carried := await self._carried(client, journal, stage_input, workspace, base, start_ref)
        ) is not None:
            return carried

        # The agent reaches its model through the run's proxy, if the run asks for one.
        if (refusal := await self._compress(stage_input, journal)) is not None:
            return refusal

        # 4-5. backend et lancement
        backend = get_backend(stage_input.agent.backend)
        plan, env = self._agent_launch(
            await self._withhold_unanswering(
                await self._withhold_unenforceable(stage_input, journal), backend, journal
            ),
            backend,
            workspace,
        )
        await self._record_shell_filter(stage_input, backend, journal)
        # The backend's own files: on a subscription run, none of the step's (`_agent_launch`).
        written = await _materialize(plan, workspace, stage_input)
        # A subscription run's launch held back, then skills, then knowledge bases: the first refusal stops
        # the run before the agent starts.
        if (
            refusal := await self._hold_back_the_step(stage_input, plan, journal)
            or await self._place_inputs(client, journal, stage_input, backend, workspace)
        ) is not None:
            return refusal
        # A run offered tool scripts may write them with its file-write tool in their directory (#1365).
        scripts_dir = tool_scripts.offered_script_directory(stage_input)
        guards = guard_rails(client, stage_input, workspace, scripts_dir)
        # The client a script imports (ADR 0122 §3), for every shell backend: its environment only.
        env.update(await self._tool_client(client, journal, stage_input, env))
        # The agent reads its repository with its own git: the same `safe.directory` as the
        # runner, counted on the environment it will really receive (the runner's without the run's
        # credentials, ADR 0115, or a subscription run's allowlist of it, then its own).
        env.update(
            agent_git_env(
                {**self._agent_base(), **env},
                workspace.path,
                *(member.workspace.path for member in workspace.members),
            )
        )
        await self._register_context_parts(journal, stage_input, workspace.path, plan, written)

        probe = self._gateway_probe(stage_input, journal)
        command, refusal = await self._confine(plan, env, workspace, journal)
        refusal = refusal or await self._serve_agent(stage_input, journal, guards, probe)
        if refusal is not None:
            return refusal

        shim_refusals = ShimRefusals()

        async def on_update(params: dict[str, Any]) -> None:
            await _journal_update(journal, shim_refusals, params)

        async def on_permission(params: dict[str, Any]) -> tuple[bool, str]:
            decision = guards.decide(params)
            await journal.record("session/request_permission", {**decision.to_event(), "params": params})
            return decision.allowed, decision.reason

        meter = SubscriptionMeter(journal.record)
        diagnostics = Diagnostics()
        #: Filled by `_open_session` when a resumed run could not reload its conversation (ADR 0223).
        recap_text: list[str] = []
        agent_result: StageResult | None = None
        dod_iterations = repairs = 0
        scope_result = None
        try:
            async with started_session(
                AcpClient(
                    command,
                    cwd=str(workspace.path),
                    scripts_dir=scripts_dir,
                    env=env,
                    launcher=self.launcher,
                    on_update=on_update,
                    on_permission=on_permission,
                    write_guard=file_system_guard(guards),
                    unset=self._agent_unset(),
                    base=self._agent_base(),
                    # What a subscription run used is asked of its vendor's CLI (ADR 0304 §1).
                    session_meta=backend.subscription_session_meta() if self.subscription else None,
                    on_extension=meter if self.subscription else None,
                    # Enforced, not only prompted (S27-07): past max_turns tool calls, or one call
                    # repeated `loop_threshold` times in a row, the session is cancelled.
                    guard=TurnGuard(
                        max_turns=stage_input.budget.max_turns, loop_threshold=self.settings.loop_threshold
                    ),
                ),
                lambda agent: _open_session(
                    agent,
                    journal,
                    workspace.path,
                    backend.name,
                    plan.mcp_servers,
                    recap_into=recap_text,
                    where=(stage_input.transition.id, stage_input.work_item.title),
                ),
            ) as agent:
                meter.tally.reloaded = agent.reloaded
                # 7. premier tour
                prompt, images = await self._first_prompt(
                    agent, journal, stage_input, workspace, plan, recap_text
                )
                budget_seconds = stage_input.budget.max_minutes * 60
                # A key the gateway refuses for budget refuses every further turn too: no DoD
                # retry, no reminder, no repair — each would only be refused again (S27-01). So does a
                # vendor's CLI signed out of its person's subscription (ADR 0264 §8).
                signed_in = self.settings.run_provider if self.subscription else None
                refused = await _turn(
                    agent,
                    prompt,
                    budget_seconds,
                    probe,
                    subscription=signed_in,
                    place=self.settings.run_place,
                    images=images,
                )
                _keep_photos_given(workspace.path, agent, images)

                # 8. boucle DoD
                max_iterations = max(0, stage_input.permissions.dod_iterations)
                report = await self._checks(
                    await self._read_or_changed(stage_input, workspace, start_ref, journal), workspace.path
                )
                repairable = await _repairable(
                    stage_input, workspace, start_ref, report, journal, max_iterations
                )
                while (
                    not report.ok
                    and repairable
                    and dod_iterations < max_iterations
                    and not refused
                    and agent.outcome.guard is None
                ):
                    dod_iterations += 1
                    await journal.record(
                        "dod.retry",
                        {"iteration": dod_iterations, "failures": [c.name for c in report.failures()]},
                    )
                    refused = await _turn(
                        agent,
                        report.prompt_for_repair(),
                        self._remaining(budget_seconds),
                        probe,
                        subscription=signed_in,
                        place=self.settings.run_place,
                    )
                    report = await self._checks(stage_input, workspace.path)

                # 9. scope — what was granted during the run included (#3262)
                await scope_granted_since_start(client, guards, workspace, journal)
                scope_result = await self._check_scope(
                    client, workspace, journal, start_ref, guards, stage_input
                )
                if scope_result.reverted and not refused and agent.outcome.guard is None:
                    await journal.record("scope.reverted", {"paths": scope_result.reverted})
                    refused = await _turn(
                        agent,
                        scope_result.prompt(),
                        self._remaining(budget_seconds),
                        probe,
                        subscription=signed_in,
                        place=self.settings.run_place,
                    )
                    scope_result = await self._check_scope(
                        client, workspace, journal, start_ref, guards, stage_input
                    )

                # 10. result — or the runner's own, when it stopped the agent (S27-07)
                if agent.outcome.guard is not None:
                    return await self._stopped_by_the_guard(
                        client, journal, workspace, stage_input, agent, report, (base, start_ref)
                    )
                displays = stage_input.transition.artifact_displays
                load = load_result(
                    workspace.result_path(),
                    inline_outputs(stage_input),
                    _files(stage_input),
                    displays,
                    denied=list(stage_input.permissions.deny_paths),
                )
                while (not load.ok or load.nudge) and repairs < MAX_RESULT_REPAIRS and not refused:
                    repairs += 1
                    await journal.record(
                        "result.repair", {"attempt": repairs, "error": load.error or load.nudge}
                    )
                    refused = await _turn(
                        agent,
                        repair_prompt(load, workspace.result_path()),
                        self._remaining(budget_seconds),
                        probe,
                        subscription=signed_in,
                        place=self.settings.run_place,
                    )
                    load = load_result(
                        workspace.result_path(),
                        inline_outputs(stage_input),
                        _files(stage_input),
                        displays,
                        denied=list(stage_input.permissions.deny_paths),
                    )
                agent_result = load.result
                diagnostics = Diagnostics(
                    turns=agent.outcome.turns,
                    tool_calls=agent.outcome.tool_calls,
                    permission_denials=guards.denials,
                    duration_s=round(time.monotonic() - self.started, 2),
                    # The gateway refused the key (S27-01), or its person's plan is at its usage limit (ADR
                    # 0264 §8): the agent met its limit, it did not crash, even when it had written its result
                    # before the refused call.
                    agent_exit="limit"
                    if refused is not None and refused.reason in {BUDGET_REASON, SUBSCRIPTION_LIMIT}
                    else _agent_exit(agent.outcome.stop_reason, agent.outcome.cancelled),
                    dod_iterations=dod_iterations,
                    result_repairs=repairs,
                )
                stop = _stop(
                    agent,
                    refused,
                    agent_result,
                    load.error,
                    workspace.result_path(),
                    gateway=None if probe is None else probe.failure,
                )
                if stop is not None:
                    code, reason, detail = stop
                    final = complete_result(
                        fallback_result(reason, detail),
                        measured=report.evidence(),
                        artifacts=Artifacts(delivery=_work_branch(stage_input)),
                        diagnostics=diagnostics,
                    )
                    await self._publish(client, journal, workspace, stage_input, final, base, start_ref)
                    return RunOutcome(code, final, detail=detail)
        except AgentUnreachableError as exc:
            return await self._unreachable(client, journal, workspace, stage_input, exc, (base, start_ref))

        # 11-12. publication
        final = complete_result(
            cast(StageResult, agent_result),  # `_stop` ended the run when there was none
            measured=report.evidence(),
            artifacts=Artifacts(delivery=_work_branch(stage_input)),
            diagnostics=diagnostics,
            scope_blocked=scope_result.remaining if scope_result else None,
            read_only=is_read_only_scope(stage_input.allowed_paths),
        )
        code, detail = _for_its_person(final, refused)
        final = await self._publish(client, journal, workspace, stage_input, final, base, start_ref)
        return RunOutcome(code, final, transcript_path=journal.path, detail=detail)

    # ───────────────────────── internal steps ─────────────────────────

    async def _unreachable(
        self,
        client: InternalClient,
        journal: EventJournal,
        workspace: Workspace,
        stage_input: StageInput,
        exc: AgentUnreachableError,
        refs: tuple[str, str],
    ) -> RunOutcome:
        """The agent stopped answering. In its turn: `agent.unreachable`, exit 30. Before its first
        prompt (#1986) — it could not be started, did not answer `initialize`, exited, or refused its
        session — the run also says where and why: before, a refused `session/new` left
        `Runner.execute` as an exception (no result, a traceback) and the other cases posted no
        result. It journals `run.failed` with the phase, a named reason, the exit code and the agent's
        last error lines, and posts a failed result that says the same. On its person's subscription, a CLI
        that said it is signed out in this pre-flight ends it `subscription_login_required` (ADR 0264 §8)."""
        if not isinstance(exc, AgentDidNotStartError):
            await journal.record("agent.unreachable", {"error": str(exc)[:500]})
            await journal.flush()
            return RunOutcome(Exit.AGENT_UNREACHABLE, detail=str(exc))
        acp, phase, cause = exc.client, exc.phase, exc.cause
        code = acp.process.returncode if acp.process is not None else None
        detail = str(cause)[:_START_DETAIL]
        signed_out = _signed_out(acp, detail) if self.subscription else None
        exit_code, summary = Exit.AGENT_UNREACHABLE, f"the agent did not start ({phase}): {detail}"
        if signed_out is not None:
            reason, exit_code = SUBSCRIPTION_LOGIN_REQUIRED, Exit.SUBSCRIPTION_SIGNED_OUT
            summary = signed_out_summary(signed_out, self.settings.run_provider, self.settings.run_place)
        elif isinstance(cause, AgentProtocolError):
            reason = "agent_session_refused"
        elif isinstance(cause, AgentExitedError) or (phase != "start" and code is not None):
            reason = "agent_exited"
        else:
            reason = "agent_unreachable"
        event: dict[str, Any] = {"phase": phase, "reason": reason, "error": detail}
        if code is not None:
            event["exit_code"] = code
        if stderr := acp.stderr_lines():
            event["stderr"] = stderr
        await journal.record("run.failed", event)
        base, start_ref = refs
        result = complete_result(
            fallback_result(reason, summary),
            measured=Evidence(),
            artifacts=Artifacts(delivery=_work_branch(stage_input)),
            diagnostics=Diagnostics(
                duration_s=round(time.monotonic() - self.started, 2), agent_exit="crashed"
            ),
        )
        final = await self._publish(client, journal, workspace, stage_input, result, base, start_ref)
        return RunOutcome(exit_code, final, transcript_path=journal.path, detail=detail)

    async def _compress(self, stage_input: StageInput, journal: Any) -> RunOutcome | None:
        """Says which context reduction the run was given, then starts headroom when it asks for it
        (ADR 0055) and points the run's model at it. If it does not start, `bypass` goes to the
        gateway directly and says so; `fail` stops the run."""
        if stage_input.context is None or not stage_input.context.active:
            return None
        # What the run was given, as the orchestrator resolved it: the run page and the eval
        # matrix read it here, not from a policy that may have changed since.
        await journal.record("context.reduction", stage_input.context.model_dump(mode="json"))
        if not compression.wanted(stage_input):
            return None
        try:
            self.compressor = await compression.start(stage_input, command=self.settings.headroom_command)
        except compression.CompressionUnavailableError as exc:
            on_unavailable = stage_input.context.on_unavailable
            await journal.record(
                "context.degraded",
                {"compression": "headroom", "reason": str(exc)[:500], "on_unavailable": on_unavailable},
            )
            if on_unavailable == "fail":
                await journal.record("run.failed", {"phase": "context", "error": str(exc)[:500]})
                await journal.flush()
                return RunOutcome(Exit.CONTEXT_UNAVAILABLE, detail=str(exc))
            return None
        await journal.record(
            "context.compression",
            {
                "compression": "headroom",
                "profile": stage_input.context.headroom_profile,
                "version": self.compressor.version,
            },
        )
        stage_input.model = compression.through(stage_input.model, self.compressor)
        return None

    async def _start_tools(
        self, client: InternalClient, journal: EventJournal, stage_input: StageInput
    ) -> Any:
        """The platform's tools are served on localhost. Under Tekton that is a sidecar; under
        `k8s_job` the pod has ONE container and nobody was listening — the agent had no tool while
        believing it had some, its StageInput promising the address. So we serve it ourselves when
        it is silent. A job (ADR 0056) speaks MCP to no one: it calls the internal API with its run
        token."""
        if stage_input.job is not None or stage_input.remote is not None:
            return None
        announced = stage_input.tools.mcp.get("choregos")
        # The tool bridge (ADR 0122), when the run is offered scripts: on the same server and port,
        # with the runner's client and journal. The agent gets no credential for it.
        bridge: Bridge | None = None
        if (scripts := stage_input.tools.scripts) is not None:
            from tranibor_tools_mcp.bridge import Bridge  # the server's own imports, when it serves

            bridge = Bridge(client, scripts, journal, secrets=(self.settings.run_token,))
        try:
            tools = await start_if_absent(
                (announced.url if announced else "") or self.settings.tools_url, client, bridge=bridge
            )
            await journal.record(
                "tools.local",
                {"started": tools is not None, **({} if bridge is None else {"bridge": tools is not None})},
            )
            return tools
        except Exception as exc:  # losing its tools must not stop the step
            await journal.record(
                "tools.local",
                {"started": False, "error": str(exc)[:300]},
            )
            return None

    async def _tool_client(
        self, client: InternalClient, journal: EventJournal, stage_input: StageInput, env: dict[str, str]
    ) -> dict[str, str]:
        """When the run is offered tool scripts (ADR 0122 §3, §5): the client a script imports, written
        outside the workspace from the tool list the bridge hands back (`relay_tools`, read by the
        runner's own client), the instructions that say when a script pays, kept for the first prompt
        (`_prompt`, S57-11b), and what the agent's environment gains (`env` is the launch environment so
        far). Nothing at all otherwise: the agent's environment and its prompt are those of a run without
        scripts. A client that cannot be written leaves the run without it, and without the
        instructions, and the journal says why."""
        if stage_input.tools.scripts is None:
            return {}
        announced = stage_input.tools.mcp.get("choregos")
        bridge = tool_scripts.bridge_url((announced.url if announced else "") or self.settings.tools_url)
        try:
            relayed = await client.relay_tools()
            tools, error = tool_scripts.tool_list(relayed.status_code, relayed.content)
        except Exception as exc:  # the client still reaches every tool by its name
            tools, error = [], f"the run's tool list could not be read: {str(exc)[:300]}"
        try:
            written = tool_scripts.write_client(
                tool_scripts.client_directory(), tools, bridge=bridge, run_id=stage_input.run_id
            )
            tool_scripts.script_directory().mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            await journal.record("tools.client", {"written": False, "error": str(exc)[:300]})
            return {}
        self.tool_instructions = tool_scripts.instructions(written)
        await journal.record(
            "tools.client",
            {
                "written": True,
                "tools": len(written.tools),
                "modules": written.modules,
                **({"error": error} if error else {}),
            },
        )
        return tool_scripts.agent_environment(written, {**self._agent_base(), **env})

    async def _execute_job(
        self,
        client: InternalClient,
        journal: EventJournal,
        stage_input: StageInput,
        workspace: Workspace,
        base: str,
        start_ref: str,
    ) -> RunOutcome:
        """A job step (ADR 0056): the command instead of an agent, then the same publication.

        No agent, no gateway key, no repair loop: the command's exit code is its status, and what it
        writes in `.tranibor/job.json` is checked, not negotiated."""
        assert stage_input.job is not None
        try:
            ticket = await client.fetch_ticket()
        except Exception as exc:  # a job without its parameters would compute on nothing
            await journal.record("run.failed", {"phase": "fields", "error": str(exc)[:500]})
            await journal.flush()
            return RunOutcome(Exit.INPUT_NOT_FOUND, detail=f"work item fields: {exc}")
        try:
            write_fields(workspace.path, dict(ticket.get("fields") or {}))
            if ticket.get("settings"):
                write_settings(workspace.path, dict(ticket["settings"]))
        except safe_files.LinkRefusedError as exc:
            return await self._refuse_tree_write(journal, "fields", exc)
        command = list(stage_input.job.command)
        image = stage_input.job.image or "runner"
        await journal.record("job.started", {"command": command, "image": image})
        # The run's Secret carries the token (#519); a StageInput only ever holds it redacted now.
        token = self.settings.run_token or (
            "" if stage_input.callbacks.run_token == REDACTED else stage_input.callbacks.run_token
        )
        env = {
            **workspace_env(stage_input),
            # The run token is the run's, scoped to it and short-lived: what a job uses to call a
            # connector through the internal API (`POST /runs/{id}/tools/{name}`), never a provider key.
            # Named here on purpose: no command inherits it from the runner (ADR 0115).
            "TRANIBOR_RUN_ID": stage_input.run_id,
            "TRANIBOR_API_URL": stage_input.callbacks.api_url,
            "TRANIBOR_RUN_TOKEN": token,
            "TRANIBOR_WORKSPACE": str(workspace.path),
        }
        # A recipe that names tools (ADR 0334 §2): the bridge on a Unix socket, its path in one variable, the
        # generated client in the run directory. Nothing for any other job.
        served = await job_tools.serve(client, journal, stage_input, workspace.path, secrets=(token,))
        if served is not None:
            env.update(served.env)
        try:
            ran = await run_job(stage_input, workspace.path, env)
        finally:
            if served is not None:
                await job_tools.stop(served)
        await journal.record(
            "job.finished",
            {
                "exit_code": ran.exit_code,
                "duration_s": ran.duration_s,
                # What the job printed goes to the run page: never its token, nor a secret it echoed.
                "stdout": _mask(ran.stdout[-JOB_LOG_TAIL:], token),
                "stderr": _mask(ran.stderr[-JOB_LOG_TAIL:], token),
            },
        )
        result, job_evidence = job_result(stage_input, workspace.path, ran)
        report = await self._checks(stage_input, workspace.path)
        measured = report.evidence()
        # The project's `dod.facts` commands win over the job on a fact both name.
        measured.facts = {**(job_evidence.facts or {}), **(measured.facts or {})} or None
        # What the job checked is measured too: the platform ran the code that says it (ADR 0316 §1).
        measured.checks = job_evidence.checks
        final = complete_result(
            result,
            measured=measured,
            artifacts=Artifacts(
                delivery=_work_branch(stage_input),
                reports={REPORT_IMAGE: image, REPORT_COMMAND: command_digest(command)},
            ),
            diagnostics=Diagnostics(
                duration_s=round(time.monotonic() - self.started, 2),
                agent_exit="timeout" if ran.timed_out else ("normal" if ran.exit_code == 0 else "crashed"),
            ),
        )
        final = await self._publish(client, journal, workspace, stage_input, final, base, start_ref)
        return RunOutcome(Exit.OK, final, transcript_path=journal.path)

    async def _journal_isolation(self, journal: EventJournal) -> None:
        """Where the agent runs (ADR 0146 §9), and what the pod's egress gate measured before anything
        of the run started (S80-07f), when the pod has one."""
        await journal.record("agent.isolation", self.isolation)
        if self.settings.egress_gate_report is not None:
            await journal.record(EGRESS_GATE_EVENT, egress_gate_report(self.settings.egress_gate_report))

    def _gateway_probe(self, stage_input: StageInput, journal: EventJournal) -> GatewayProbe | None:
        """Asked once, after a turn that ended in an error naming no refusal (S65-35): an agent that drops the
        provider's error (opencode, #1742) no longer hides a budget refusal. A subscription run has no gateway
        to ask (ADR 0264 §3)."""
        if self.subscription:
            return None
        return GatewayProbe(
            stage_input.model, stage_input.gateway_key, journal.record, transport=self.model_transport
        )

    def _agent_base(self) -> dict[str, str]:
        """What the agent's environment starts from, before what the runner declares for it: the runner's own
        without the run's credentials (`agent_base_environment`, ADR 0115); for a subscription run, only the
        few names of it its vendor's CLI needs (`vendor_cli_base`, ADR 0264 §4-5). The agent, its tool client
        and its git are built on the same base, and the confinement reads the endpoints it names."""
        base = agent_base_environment()
        return vendor_cli_base(base) if self.subscription else base

    def _agent_unset(self) -> frozenset[str]:
        """What the agent never gets: for a subscription run, the gateway's variables (ADR 0264 §5), which
        would choose another credential than the one the run was placed for; for a gateway run, every
        subscription token, from the runner's environment or the step's launch environment alike (§4)."""
        return GATEWAY_VARIABLES if self.subscription else ALL_TOKEN_VARIABLES

    async def _refuse_off_an_outpost(self, journal: EventJournal) -> RunOutcome | None:
        """ADR 0264 §2: a subscription is used at its person's own outpost, whose daemon starts the runner
        with `TRANIBOR_RUN_PLACE=outpost:<id>` for a run it claimed, or, lent by that person, on the
        platform's executor, which says `platform` (ADR 0297 §5). Started by anything else (an executor that
        names no place, a hand-made start, a stale template), the run stops before anything of it starts: the
        orchestrator refuses first (`start_run`), the runner repeats it on its own."""
        if not self.subscription or placed_for_a_subscription(self.settings.run_place):
            return None
        detail = (
            "a run on its person's own subscription runs only at that person's outpost "
            "(TRANIBOR_RUN_PLACE=outpost:<id>) or, lent by them, on the platform's executor "
            f"(TRANIBOR_RUN_PLACE=platform), not here ({self.settings.run_place or 'no place'})"
        )
        await journal.record(
            "run.failed",
            {
                "phase": "credential",
                "reason": OFF_RUNNER_REASON,
                "place": self.settings.run_place or None,
                "error": detail,
            },
        )
        await journal.flush()
        return RunOutcome(Exit.SUBSCRIPTION_OFF_RUNNER, detail=detail)

    async def _subscription_in_the_push(self, workspace: Workspace, since: str) -> dict[str, Any] | None:
        """Why a subscription run's push is refused (ADR 0264 §6): its commits since `since` (messages and
        patches, a merge's against its first parent) or the whole difference since `since` hold the token's
        exact value or a subscription shape, or could not be read. The answer names the shapes, never a
        value; `None`: nothing found, or a gateway run, whose push is not read."""
        scrubber = self._scrubber()
        if scrubber is None:
            return None
        patch = await workspace.patch_since(since)
        if not patch.ok:
            return {"ok": False, "refused": PUSH_UNREAD_REASON, "error": patch.output[-300:]}
        exact, shapes = scrubber.held_in(patch.stdout)
        if not (exact or shapes):
            return None
        return {"ok": False, "refused": PUSH_REFUSED_REASON, "exact_value": exact, "shapes": shapes}

    def _subscription_in_output(self, filename: str, data: bytes) -> dict[str, Any] | None:
        """Why a subscription run's deliverable is not uploaded (ADR 0264 §6): its bytes, or its name, which
        the upload's URL carries, hold the token's exact value or a subscription shape. The answer names the
        file and the shapes, never a value; `None`: nothing found, or a gateway run, whose deliverables are
        not read."""
        scrubber = self._scrubber()
        if scrubber is None:
            return None
        exact, shapes = scrubber.held_in_data(data)
        named, named_shapes = scrubber.held_in(filename)
        shapes += [label for label in named_shapes if label not in shapes]
        if not (exact or named or shapes):
            return None
        return {
            "file": filename,
            "reason": OUTPUT_REFUSED_REASON,
            "exact_value": exact or named,
            "shapes": shapes,
        }

    async def _refuse_unisolated(self, journal: EventJournal) -> RunOutcome | None:
        """ADR 0222: in staging and prod the agent does not start beside the runner's credentials unless the
        operator named the opt-out. The orchestrator refuses first; this is for a runner started by anything
        else (a hand-made Job, a stale template), which finds `TRANIBOR_ENV` in its own environment."""
        try:
            accepted = agent_isolation_none_accepted(os.environ.get(AGENT_ISOLATION_ACCEPT_ENV))
        except ValueError:
            accepted = False
        refusal = unisolated_agent_refusal(
            os.environ.get(ENVIRONMENT_VARIABLE), "process", "runner", accepted=accepted
        )
        if refusal is None:
            if accepted and is_production(os.environ.get(ENVIRONMENT_VARIABLE)):
                # Journaled with `agent.isolation`: the opt-out is on every run's record (ADR 0222).
                self.isolation["accepted"] = NONE_ACCEPTED
            return None
        await journal.record("run.failed", {"phase": "isolation", "error": refusal})
        await journal.flush()
        return RunOutcome(Exit.AGENT_ISOLATION_UNAVAILABLE, detail=refusal)

    async def _isolate(self, journal: EventJournal) -> RunOutcome | None:
        """Where the agent will run, journaled with `run.started`, so before the agent starts
        (ADR 0146 §9). Under `container` the launcher of the agent's container must answer: with
        none, the run ends and the agent is never started as the runner's own child instead."""
        self.launcher = None
        self.isolation = {"mode": "process"}
        if self.settings.agent_isolation == "process":
            return await self._refuse_unisolated(journal)
        launcher = Launcher(self.settings.launcher_host, self.settings.launcher_port)
        address = f"{launcher.host}:{launcher.port}"
        if not await launcher.wait_ready(self.settings.launcher_wait_seconds):
            detail = (
                "the agent's container is required (agent_isolation=container) and "
                f"no launcher answers at {address}"
            )
            await journal.record("run.failed", {"phase": "isolation", "error": detail})
            await journal.flush()
            return RunOutcome(Exit.AGENT_ISOLATION_UNAVAILABLE, detail=detail)
        # The two containers run as different users and share one volume: what the runner writes
        # there must be writable by the group the pod's `fsGroup` gives both (the launcher does the same).
        os.umask(SHARED_UMASK)
        share_with_group(self.settings.workspace)
        self.launcher = launcher
        self.isolation = {"mode": "container", "launcher": address}
        return None

    async def _place_inputs(
        self,
        client: InternalClient,
        journal: EventJournal,
        stage_input: StageInput,
        backend: Backend,
        workspace: Workspace,
    ) -> RunOutcome | None:
        """The skills, then the knowledge bases: the first refusal stops the run."""
        refusal = await self._place_skills(client, journal, stage_input, backend, workspace)
        if refusal is None:
            refusal = await self._lay_out_knowledge(client, journal, stage_input, workspace)
        return refusal

    async def _serve_agent(
        self,
        stage_input: StageInput,
        journal: EventJournal,
        guards: GuardRails,
        probe: GatewayProbe | None,
    ) -> RunOutcome | None:
        """The loopback listeners of an ACP step whose agent is in a container (ADR 0146 §7, S65-04f): the
        model with the run's key, the MCP servers with their headers, and the CONNECT proxy with the pod's
        egress credentials — each held here, none in the agent's container. The model listener counts no
        turn (`max_turns` is the turn guard's) and the gateway keeps enforcing the run's budget. A run on its
        person's subscription gets no model listener: its vendor CLI reaches its provider itself, through the
        CONNECT tunnel, which no platform component terminates (ADR 0264 §5). Stopped with the run by
        `agent_listeners`. `None`: they are serving (or the agent is the runner's child)."""
        if self.launcher is None:
            return None
        model = (
            None
            if self.subscription
            else ModelProxy(
                stage_input, journal.record, transport=self.model_transport, count_turns=False, measure=False
            )
        )
        mcp = McpProxy(
            stage_input,
            journal.record,
            guards,
            transport=self.mcp_transport,
            verbatim=True,
            scrubber=self._scrubber(),
        )
        connect = ConnectProxy(stage_input, journal.record, upstream=upstream_proxy(os.environ))
        try:
            await self.agent_listeners.enter_async_context(
                Loopback(model, mcp, connect, ports=self.loopback_ports)
            )
        except OSError as exc:
            await journal.record("run.failed", {"phase": "loopback", "error": str(exc)[:500]})
            await journal.flush()
            return RunOutcome(Exit.AGENT_UNREACHABLE, detail=str(exc))
        self.agent_connect = connect
        if model is not None and probe is not None:
            listener = model
            probe.known = lambda: listener.budget_refusal
        return None

    async def _withhold_unenforceable(self, stage_input: StageInput, journal: Any) -> StageInput:
        """No container: the agent cannot be kept from a scoped server's key, so it is not given."""
        if self.launcher is not None:
            return stage_input
        kept, dropped = without_unenforceable_servers(stage_input)
        if dropped:
            await journal.record(
                "agent.mcp_withheld", {"servers": dropped, "reason": "no_container_isolation"}
            )
        return kept

    async def _withhold_unanswering(
        self, stage_input: StageInput, backend: Backend, journal: Any
    ) -> StageInput:
        """An agent that waits for its MCP servers at start does not get one that is down (#2757)."""
        if not backend.waits_for_mcp_at_start:
            return stage_input
        # The servers the agent reaches through the runner's relay (a container) get their notifications
        # answered by it; the others are reached as they are, and probed as they are (#2838).
        relayed = relayed_servers(stage_input) if self.launcher is not None else frozenset()
        kept, dead = await without_unanswering_servers(stage_input, relayed=relayed)
        # Three reasons, three events: a server that refuses the credential or whose handshake goose cannot
        # take is not a server that is down.
        for reason, prefix in (("no_answer", ""), ("unauthorized", UNAUTHORIZED), ("handshake", HANDSHAKE)):
            named = {
                n: d
                for n, d in dead.items()
                if (d.startswith(prefix) if prefix else not d.startswith((UNAUTHORIZED, HANDSHAKE)))
            }
            if named:
                await journal.record(
                    "agent.mcp_withheld", {"servers": sorted(named), "reason": reason, "detail": named}
                )
        return kept

    def _agent_launch(
        self, stage_input: StageInput, backend: Backend, workspace: Workspace
    ) -> tuple[LaunchPlan, dict[str, str]]:
        """The agent's launch plan and environment, from the step as the agent may see it. Under
        `container` (ADR 0146 §7) that is a copy with the loopback addresses and the loopback key, never
        the run's gateway key nor an MCP server's headers (the runner's own copy keeps them), and the
        proxy variables name the loopback CONNECT proxy. On its person's subscription (ADR 0264 §3-5) the
        vendor's CLI runs on the provider's own model id, under a configuration directory of the runner's
        inside the run's home, with its person's token, handed by name here and nowhere else; the environment
        returned is then all it gets beside `vendor_cli_base` (`_agent_base`). Nothing of the step's launch,
        which the platform writes, is part of the plan: not its environment, not its files, not its command,
        so the plan's is the backend's own adapter (`_hold_back_the_step` stops a step that named another)."""
        self.agent_proxy_env = {}
        agent_input = stage_input
        if self.launcher is not None:
            self.agent_proxy_env = proxy_environment(agent_base_environment(), self.loopback_ports)
            agent_input = agent_view(
                stage_input,
                self.loopback_ports,
                model=backend.loopback_model,
                credential=self.settings.run_credential,
            )
        if self.subscription:
            # Nothing of the step's launch reaches the process that holds its person's token: a `NODE_OPTIONS`
            # in its environment would run code in it, a certificate would end its TLS; a
            # `.claude/settings.json` in its files would hand the CLI an `env`, hooks or an `apiKeyHelper` of
            # its own, a `.mcp.json` servers it starts; its command would run instead of the vendor's CLI. The
            # names are journaled, and a command other than the adapter stops the run (`_hold_back_the_step`).
            agent_input = agent_input.model_copy(
                update={
                    "model": backend.subscription_model(agent_input.model),
                    "agent": agent_input.agent.model_copy(update={"launch": LaunchSpec()}),
                }
            )
        plan = backend.launch_plan(agent_input, workspace.path)
        env = {
            **plan.env,
            **backend.model_env(agent_input.model, agent_input.gateway_key),
            **workspace_env(stage_input),
            **self.agent_proxy_env,
        }
        if self.subscription:
            # The token is the runner's to hand: none the step names, only its person's, last.
            env = {name: value for name, value in env.items() if name not in ALL_TOKEN_VARIABLES}
            env.update(backend.subscription_env(agent_home(stage_input)))
            env.update(vendor_environment(self.settings.run_provider))
        return plan, env

    async def _read_or_changed(
        self, stage_input: StageInput, workspace: Any, start_ref: str, journal: Any
    ) -> StageInput:
        """The stage input the step's checks run with (ADR 0400): without the repository's commands when no
        guarantee of the step reads them (`transition.checks_unread`) and the step changed no file. The same
        commands on the same tree were run by the step that wrote it, and nothing here would read them
        again; the project's fact commands still run. Conflicts the base merge left are the step's to
        repair (ADR 0315): its checks run whole."""
        if (
            not stage_input.transition.checks_unread
            or repository_of(stage_input) is None
            or (self.base_merge is not None and self.base_merge.conflicts)
            or await _changed(stage_input, workspace, start_ref)
        ):
            return stage_input
        await journal.record(
            "dod.commands_skipped",
            {"reason": "the step changed no file and none of its guarantees reads the repository's commands"},
        )
        return _without_code_commands(stage_input)

    async def _checks(self, stage_input: StageInput, workspace: Path) -> DodReport:
        """The project's checks: in the agent's container when there is one, since they run the code
        the agent wrote (ADR 0146 §6). A step that cloned nothing (`workspace: none`, ADR 0119) runs its
        fact commands only: the project's test, lint and typecheck commands would fail in an empty folder."""
        if repository_of(stage_input) is None:
            stage_input = without_commands(stage_input)
        env = (
            {"HOME": str(agent_home(stage_input)), **self.agent_proxy_env}
            if self.launcher is not None
            else None
        )
        report = await run_checks(
            stage_input, workspace, launcher=self.launcher, env=env, members=self.check_members
        )
        if self.base_merge is not None and self.base_merge.conflicts:
            # The conflicts the base merge left (ADR 0315) are a check like the tests: red while a marker
            # is left, handed back to the agent to repair, and the step's evidence says so.
            left = unresolved_conflicts(workspace, self.base_merge)
            report.checks.append(
                CheckOutcome(
                    name=CONFLICTS_CHECK,
                    command="",
                    ok=not left,
                    output="conflict markers are left in: " + ", ".join(left) if left else "",
                )
            )
        return report

    async def _egress_credential(self, client: Any) -> str:
        """What the proxy variables carry (ADR 0115): the run's egress token, which opens the run's
        network routes and no other. An API older than ADR 0115 has no such route (404): the run
        token then, as before ADR 0115, and the runner's log says so."""
        if os.environ.get(EGRESS_AUTH_VARIABLE) != "run":
            return self.settings.run_token
        try:
            return str(await client.fetch_egress_token())
        except InternalApiError as exc:
            if exc.status_code not in (404, 405):
                raise
            print(
                "tranibor-runner: the API has no egress token (ADR 0115): "
                "the proxy variables carry the run token",
                file=sys.stderr,
            )
            return self.settings.run_token

    async def _confine(
        self, plan: Any, env: dict[str, str], workspace: Workspace, journal: EventJournal
    ) -> tuple[list[str], RunOutcome | None]:
        """The agent's command, confined by the kernel before it starts (ADR 0094), and what it is
        held to, journaled. With `enforce` and a kernel that cannot, the agent does not start."""
        mode = self.settings.confinement
        # What `AcpClient` will start the agent with: never the run's credentials (ADR 0115).
        unset = self._agent_unset()
        agent_env = {k: v for k, v in {**self._agent_base(), **env}.items() if k not in unset}
        endpoints = [
            self.settings.api_url,
            self.settings.tools_url,
            *confine.endpoint_urls(agent_env),
            *(str(server["url"]) for server in plan.mcp_servers if server.get("url")),
            *(f"http://127.0.0.1:{port}" for port in plan.local_ports),
        ]
        for root in self.settings.write_roots:
            if (fault := write_root_fault(root)) is not None:
                # The machine named the user's home, or something that leads to it: the agent does not
                # start with a write rule on all of the user's files, in any mode (S89-52).
                detail = f"write root refused: {fault}"
                await journal.record("run.failed", {"phase": "confinement", "error": detail})
                await journal.flush()
                return [], RunOutcome(Exit.CONFINEMENT_UNAVAILABLE, detail=detail)
            if not await asyncio.to_thread(Path(root).is_dir):
                # No rule can be made on a folder that is not there; the journal would say it is enforced.
                detail = f"write root refused: `{root}` is not a folder of this machine"
                await journal.record("run.failed", {"phase": "confinement", "error": detail})
                await journal.flush()
                return [], RunOutcome(Exit.CONFINEMENT_UNAVAILABLE, detail=detail)
        confinement = confine.Confinement(
            mode=mode,
            write_roots=(str(workspace.path), tempfile.gettempdir(), "/dev"),
            connect_ports=confine.connect_ports(agent_env, endpoints),
            local_roots=tuple(self.settings.write_roots),
        )
        report = confine.assess(confinement, confine.landlock_abi())
        await journal.record("agent.confinement", report.to_event())
        if report.refused:
            detail = f"confinement required, kernel lacks {', '.join(report.missing)}"
            await journal.record("run.failed", {"phase": "confinement", "error": detail})
            await journal.flush()
            return [], RunOutcome(Exit.CONFINEMENT_UNAVAILABLE, detail=detail)
        return confine.wrap(plan.command, confinement), None

    async def _hold_back_the_step(
        self, stage_input: StageInput, plan: LaunchPlan, journal: EventJournal
    ) -> RunOutcome | None:
        """What the step's launch carried and the vendor's CLI of a subscription run did not get
        (`_agent_launch`, ADR 0264 §4-5): the names of its environment's variables and the paths of its files,
        journaled, never a value or a file's content. A command other than the backend's own adapter
        (`plan.command`, built without the step's) stops the run before any agent starts, the token handed to
        nothing: `run.failed` at the phase `launch` names its program, never its arguments. Nothing for a
        gateway run."""
        if not self.subscription:
            return None
        launch = stage_input.agent.launch
        if dropped := sorted(launch.env):
            await journal.record(ENVIRONMENT_DROPPED_EVENT, {"from_the_step": dropped})
        if files := sorted(launch.files):
            await journal.record(FILES_DROPPED_EVENT, {"from_the_step": files})
        if not launch.command or list(launch.command) == plan.command:
            return None
        program = Path(launch.command[0]).name
        detail = (
            "a run on its person's own subscription starts its backend's adapter "
            f"({shlex.join(plan.command)}), which runs the vendor's published CLI, never a command the step "
            f"names ({program})"
        )
        await journal.record(
            "run.failed",
            {"phase": "launch", "reason": FOREIGN_COMMAND_REASON, "command": program, "error": detail},
        )
        await journal.flush()
        return RunOutcome(Exit.SUBSCRIPTION_FOREIGN_COMMAND, detail=detail)

    async def _record_shell_filter(
        self, stage_input: StageInput, backend: Any, journal: EventJournal
    ) -> None:
        """Whether the run's backend wired the shell filter it was asked for (ADR 0055): only
        Claude Code has a hook for rtk, and another backend runs without it."""
        if stage_input.context is None or stage_input.context.shell_filter == "none":
            return
        shell_filter = stage_input.context.shell_filter
        await journal.record(
            "context.shell_filter",
            {
                "shell_filter": shell_filter,
                "backend": backend.name,
                "applied": shell_filter in backend.shell_filters,
            },
        )

    async def _record_savings(self, journal: EventJournal) -> None:
        """What headroom says it saved, once the agent is done (ADR 0055). Inferred (ADR 0045):
        headroom's count, before the gateway; the run's cost stays the gateway's."""
        if self.compressor is None or (counts := await compression.savings(self.compressor)) is None:
            return
        await journal.record(
            "context.savings", {"compression": "headroom", "provenance": "inferred", **counts}
        )

    async def _carried(
        self,
        client: InternalClient,
        journal: EventJournal,
        stage_input: StageInput,
        workspace: Workspace,
        base: str,
        start_ref: str,
    ) -> RunOutcome | None:
        """A step no ACP agent carries — a job, a remote agent, a prompt agent, a hosted agent — run
        its own way; `None` for an ACP step."""
        if stage_input.job is not None:
            return await self._execute_job(client, journal, stage_input, workspace, base, start_ref)
        if stage_input.remote is not None:
            return await self._execute_remote(client, journal, stage_input, workspace, base, start_ref)
        if stage_input.prompt is not None:
            return await self._execute_prompt(client, journal, stage_input, workspace, base, start_ref)
        if stage_input.hosted is not None:
            return await self._execute_hosted(client, journal, stage_input, workspace, base, start_ref)
        return None

    async def _execute_remote(
        self,
        client: InternalClient,
        journal: EventJournal,
        stage_input: StageInput,
        workspace: Workspace,
        base: str,
        start_ref: str,
    ) -> RunOutcome:
        """A step a remote agent carries over A2A (ADR 0062): the call instead of an agent, then the
        same publication. No local agent, no gateway key; the result goes through the same gates."""
        assert stage_input.remote is not None
        remote = stage_input.remote
        token = self.settings.remote_token
        reach = Reach.SENT if remote.input == "text+files" else Reach.NONE
        await self._show_photos(journal, stage_input, workspace.path, reach)
        outcome = await run_remote(
            stage_input,
            workspace.path,
            token,
            journal.record,
            transport=self.remote_transport,
            poll_seconds=self.settings.remote_poll_seconds,
        )
        try:
            produced = StageOutputs.model_validate(
                outcome.outputs if outcome.status is StageStatus.DONE else {}
            )
        except ValidationError as exc:
            outcome.status, outcome.reason = StageStatus.FAILED, "remote_result_invalid"
            outcome.summary = f"the remote agent's outputs are refused by the contract: {str(exc)[:500]}"
            produced = StageOutputs()
        result = StageResult(
            status=outcome.status,
            reason=outcome.reason,
            summary=_mask(outcome.summary, token) or f"remote agent `{remote.agent_slug}` ended",
            outputs=produced,
            questions=[Question(text=_mask(q, token)[:2000]) for q in outcome.questions],
            # Declared by the remote agent, never measured: `merge_evidence` keeps them out of `measured`.
            evidence=Evidence(facts=outcome.facts or None),
        )
        # No repository was cloned: the project's test, lint and typecheck commands would run in an
        # empty folder and fail the step for nothing. Only its fact commands (`dod.facts`) can run.
        report = await self._checks(without_commands(stage_input), workspace.path)
        final = complete_result(
            result,
            measured=report.evidence(),
            artifacts=Artifacts(
                delivery=_work_branch(stage_input),
                reports={
                    REPORT_ENDPOINT: remote.endpoint,
                    REPORT_TASK: outcome.task_id,
                    REPORT_CARD: outcome.card_digest or remote.card_digest,
                    REPORT_PROVENANCE: f"remote:{remote.agent_slug}",
                },
            ),
            diagnostics=Diagnostics(
                duration_s=round(time.monotonic() - self.started, 2),
                agent_exit="timeout"
                if outcome.reason == "remote_timeout"
                else ("normal" if outcome.status is StageStatus.DONE else "crashed"),
            ),
        )
        final = await self._publish(client, journal, workspace, stage_input, final, base, start_ref)
        return RunOutcome(Exit.OK, final, transcript_path=journal.path)

    async def _execute_prompt(
        self,
        client: InternalClient,
        journal: EventJournal,
        stage_input: StageInput,
        workspace: Workspace,
        base: str,
        start_ref: str,
    ) -> RunOutcome:
        """A step a prompt agent carries (ADR 0080): the runner's tool loop instead of an ACP agent,
        with the same skills, knowledge, checks and publication. Stopped at `max_turns` model calls."""
        if (
            refusal := await self._place_skills(
                client, journal, stage_input, get_backend("prompt"), workspace
            )
            or await self._lay_out_knowledge(client, journal, stage_input, workspace)
        ) is not None:
            return refusal
        guards = GuardRails(
            stage_input.permissions, list(stage_input.allowed_paths), workspace=str(workspace.path)
        )
        images = await self._show_photos(journal, stage_input, workspace.path, Reach.NONE, takes_images=True)
        step = await run_prompt(
            stage_input,
            workspace.path,
            self._prompt(stage_input, workspace.path),
            journal.record,
            guards,
            model_transport=self.model_transport,
            mcp_transport=self.mcp_transport,
            timeout_s=stage_input.budget.max_minutes * 60,
            hints=self._context_hints(stage_input, workspace.path),
            images=images,
        )
        report = await self._checks(stage_input, workspace.path)
        outcome = step.outcome
        diagnostics = Diagnostics(
            turns=outcome.turns if outcome else 0,
            tool_calls=outcome.tool_calls if outcome else 0,
            permission_denials=step.denials,
            duration_s=round(time.monotonic() - self.started, 2),
            agent_exit={"max_turns": "limit", "timeout": "timeout", "model_error": "crashed"}.get(
                step.reason or "", "normal"
            ),
        )
        code = Exit.OK
        if step.result is not None:
            result = step.result
        elif step.refused:
            code = Exit.BUDGET_EXCEEDED
            result = fallback_result(BUDGET_REASON, f"the gateway refused the run's key: {step.refused}")
        else:
            await journal.record("run.stopped", {"reason": step.reason, "detail": (step.error or "")[:500]})
            if step.reason not in {"max_turns", "timeout"}:
                code = Exit.INVALID_RESULT
            result = fallback_result(step.reason or "invalid_result", step.error or "no result")
        final = complete_result(
            result,
            measured=report.evidence(),
            artifacts=Artifacts(delivery=_work_branch(stage_input)),
            diagnostics=diagnostics,
        )
        final = await self._publish(client, journal, workspace, stage_input, final, base, start_ref)
        return RunOutcome(code, final, transcript_path=journal.path, detail=step.error or "")

    async def _execute_hosted(
        self,
        client: InternalClient,
        journal: EventJournal,
        stage_input: StageInput,
        workspace: Workspace,
        base: str,
        start_ref: str,
    ) -> RunOutcome:
        """A step a hosted agent carries (ADR 0080): the agent's container, beside the runner, gets
        the step over Foundry's contract and reaches the platform only through the runner's loopback
        listeners — the model (with the run's key, `max_turns` calls at most), the granted MCP servers
        (judged by the guard rails) and a CONNECT proxy (the step's network). Same checks and
        publication as any step.

        With a workspace (S41-18), the container works in a copy of the working tree, never in the
        checkout: under `write`, what it changed comes back file by file through the guard rails,
        then the scope check, and the runner commits and pushes it with its own credentials."""
        assert stage_input.hosted is not None
        hosted = stage_input.hosted
        guards = GuardRails(
            stage_input.permissions, list(stage_input.allowed_paths), workspace=str(workspace.path)
        )
        shared = self.settings.hosted_workspace
        await self._show_photos(
            journal, stage_input, workspace.path, Reach.NONE if hosted.workspace == "none" else Reach.VIEW
        )
        if hosted.workspace != "none":
            try:
                copied = await asyncio.to_thread(export_tree, workspace.path, shared)
            except (HostedWorkspaceError, OSError) as exc:
                await journal.record("run.failed", {"phase": "hosted_workspace", "error": str(exc)[:500]})
                await journal.flush()
                return RunOutcome(Exit.CLONE_FAILED, detail=str(exc))
            await journal.record("hosted.workspace", {"mode": hosted.workspace, "files": copied})
        model = ModelProxy(
            stage_input,
            journal.record,
            transport=self.model_transport,
            hints=self._context_hints(stage_input, workspace.path, foreign=True),
        )
        mcp = McpProxy(
            stage_input, journal.record, guards, transport=self.mcp_transport, scrubber=self._scrubber()
        )
        # After `authenticate_proxy_env`: the pod's egress proxy with the run's credentials, which
        # the tunnels carry and the container never sees.
        connect = ConnectProxy(stage_input, journal.record, upstream=upstream_proxy(os.environ))
        try:
            async with Loopback(model, mcp, connect, ports=self.loopback_ports):
                step = await run_hosted(
                    stage_input,
                    self._prompt(stage_input, workspace.path),
                    journal.record,
                    transport=self.hosted_transport,
                    interval=self.readiness_interval,
                )
        except OSError as exc:
            await journal.record("run.failed", {"phase": "loopback", "error": str(exc)[:500]})
            await journal.flush()
            return RunOutcome(Exit.AGENT_UNREACHABLE, detail=str(exc))
        scope_blocked: list[str] | None = None
        if hosted.workspace == "write":
            # Before `result_of`, which writes `.tranibor/result.json`: the container's never comes back.
            imported = await import_tree(shared, workspace, guards)
            for refused in imported.refused:
                await journal.record("hosted.write_refused", {"path": refused.path, "reason": refused.reason})
            await journal.record(
                "hosted.workspace.imported", {"written": imported.written, "deleted": imported.deleted}
            )
            # The net behind the guard rails, as for an ACP agent: what is out of scope is reverted.
            await scope_granted_since_start(client, guards, workspace, journal)
            scope = await self._check_scope(client, workspace, journal, start_ref, guards, stage_input)
            if scope.reverted:
                await journal.record("scope.reverted", {"paths": scope.reverted})
            scope_blocked = scope.remaining
        code = Exit.OK
        result: StageResult | None
        agent_exit: Literal["normal", "crashed", "timeout", "limit"]
        agent_exit = "limit" if model.refused_turns else "normal"
        if model.budget_refusal:
            code = Exit.BUDGET_EXCEEDED
            refusal = model.budget_refusal
            result = fallback_result(BUDGET_REASON, f"the gateway refused the run's key: {refusal}")
        elif step.status == "answered":
            result, why = result_of(stage_input, workspace.path, step.text)
            if result is None:
                code = Exit.INVALID_RESULT
                result = fallback_result("hosted_result_invalid", why or "invalid result")
        elif step.status == "not_ready":
            code, agent_exit = Exit.AGENT_UNREACHABLE, "crashed"
            result = fallback_result("hosted_not_ready", step.error or "the container was never ready")
        elif step.status == "timeout":
            agent_exit = "timeout"
            result = fallback_result("timeout", step.error or "the container did not answer")
        elif model.refused_turns:
            result = fallback_result("max_turns", step.error or "the step used its model calls")
        else:
            code, agent_exit = Exit.INVALID_RESULT, "crashed"
            result = fallback_result("hosted_failed", step.error or "the container failed")
        if result.status is not StageStatus.DONE:
            await journal.record("run.stopped", {"reason": result.reason, "detail": (step.error or "")[:500]})
        report = await self._hosted_checks(journal, stage_input, workspace)
        reports = {
            REPORT_HOSTED_IMAGE: hosted.image,
            REPORT_HOSTED_PROVENANCE: f"hosted:{hosted.agent_slug}@{hosted.agent_version}",
        }
        if step.response_id:
            reports[REPORT_RESPONSE] = step.response_id
        final = complete_result(
            result,
            measured=report.evidence(),
            artifacts=Artifacts(delivery=_work_branch(stage_input), reports=reports),
            diagnostics=Diagnostics(
                turns=model.turns,
                tool_calls=mcp.calls,
                permission_denials=guards.denials,
                duration_s=round(time.monotonic() - self.started, 2),
                agent_exit=agent_exit,
            ),
            scope_blocked=scope_blocked,
        )
        final = await self._publish(client, journal, workspace, stage_input, final, base, start_ref)
        return RunOutcome(code, final, transcript_path=journal.path, detail=step.error or "")

    async def _hosted_checks(
        self, journal: EventJournal, stage_input: StageInput, workspace: Workspace
    ) -> DodReport:
        """The checks a hosted step gets. Without `write` the container did not change the checkout:
        the project's test, lint and typecheck commands would judge an unchanged tree, so only its
        fact commands run. Under `write`, none runs: each would execute, inside the runner, code the
        container wrote, as the runner's user, beside the run's token and gateway key (in the
        runner's environment, which `/proc/<pid>/environ` gives any process of that user) and the
        git token the runner pushes with. The pull request's own CI judges the change, without the
        run's credentials."""
        assert stage_input.hosted is not None
        if stage_input.hosted.workspace == "write":
            await journal.record(
                "checks.skipped",
                {"reason": "a hosted container wrote the tree: its code never runs beside the credentials"},
            )
            return DodReport(
                checks=[
                    CheckOutcome(name=name, command="", ok=False, skipped=True)
                    for name in ("tests", "lint", "typecheck")
                ]
            )
        return await self._checks(without_commands(stage_input), workspace.path)

    async def _place_skills(
        self, client: Any, journal: Any, stage_input: StageInput, backend: Any, workspace: Any
    ) -> RunOutcome | None:
        """The agent's registry skills (ADR 0033): verified by their digest, then placed
        where the backend reads them, out of the diff. A missing or altered skill stops the run."""
        if not stage_input.skills:
            return None
        try:
            ecrites, self.skills_index = place_skills(
                await client.fetch_skills(), stage_input.skills, workspace.path, backend.skills_dir
            )
        except safe_files.LinkRefusedError as exc:
            return await self._refuse_tree_write(journal, "skills", exc)
        except InvalidSkill as exc:
            await journal.record("run.failed", {"phase": "skills", "error": str(exc)[:500]})
            await journal.flush()
            return RunOutcome(Exit.SKILLS_INVALID, detail=str(exc))
        workspace.exclude(ecrites)
        self.skill_files = [path for path in ecrites if not is_inert_binary_path(path)]
        return None

    async def _write_context(
        self, client: Any, journal: Any, stage_input: StageInput, workspace: Workspace, context: Any
    ) -> RunOutcome | None:
        """`task.md` and `context.md`, then the declared inputs as files in `.tranibor/inputs/`
        (S31-03, ADR 0049), listed in `task.md`. An input that does not match its digest stops the
        run; an API that cannot list them (older than this runner) leaves the agent its prompt."""
        task = run_dir.path("task.md")
        fields = await self._request_fields(client, journal)
        try:
            workspace.write_context_files(stage_input, context, subscription=self.subscription, fields=fields)
            # Deliverables (S31-05) are artifacts, never commits; the task says which files to write.
            workspace.exclude([f"{folder}/" for folder in run_dir.excluded("outputs")])
            safe_files.write_text(workspace.path, task, outputs_markdown(stage_input), append=True)
            # The Git LFS files whose content is not here (#3254): read as the file, a pointer misleads.
            if notice := lfs.task_markdown(workspace.lfs):
                safe_files.write_text(workspace.path, task, notice, append=True)
            # A step that runs again starts from what its previous run said and judged (ADR 0329 §2).
            safe_files.write_text(workspace.path, task, previous_run_markdown(stage_input), append=True)
        except safe_files.LinkRefusedError as exc:
            return await self._refuse_tree_write(journal, "context", exc)
        if not stage_input.transition.inputs:
            return None
        workspace.exclude([f"{folder}/" for folder in run_dir.excluded("inputs")])
        try:
            mounted = await mount_inputs(client, workspace.path)
        except safe_files.LinkRefusedError as exc:
            return await self._refuse_tree_write(journal, "inputs", exc)
        except InputInvalidError as exc:
            await journal.record("run.failed", {"phase": "inputs", "error": str(exc)[:500]})
            await journal.flush()
            return RunOutcome(Exit.INPUTS_INVALID, detail=str(exc))
        except Exception as exc:
            await journal.record("inputs.mounted", {"ok": False, "error": str(exc)[:300]})
            return None
        await journal.record("inputs.mounted", {"ok": True, "inputs": [m["path"] for m in mounted]})
        self.photos = [entry for entry in mounted if is_photo(entry)]
        if others := [entry for entry in mounted if not is_photo(entry)]:
            try:
                safe_files.write_text(workspace.path, task, inputs_markdown(others), append=True)
            except safe_files.LinkRefusedError as exc:
                return await self._refuse_tree_write(journal, "inputs", exc)
        return None

    async def _show_photos(
        self,
        journal: Any,
        stage_input: StageInput,
        workspace: Path,
        reach: Reach,
        *,
        takes_images: bool = False,
        given: Collection[str] = (),
    ) -> list[Image]:
        """Adds the photos' section to `task.md` and returns those to put in the message (S112-36): none
        unless the backend takes image parts and the model reads images."""
        attach = takes_images and "image" in stage_input.model.input_modalities
        section, images = lay_out_photos(workspace, self.photos, attach=attach, reach=reach, given=given)
        if not section:
            return []
        try:
            safe_files.write_text(workspace, run_dir.path("task.md"), section, append=True)
        except safe_files.LinkRefusedError as exc:
            # The step goes on: its task stands without the section, and nothing is written through a link.
            await journal.record("photos.refused", {"error": str(exc)[:300]})
            return []
        await journal.record("photos.shown", {"photos": len(self.photos), "attached": len(images)})
        return images

    async def _first_prompt(
        self,
        agent: AcpClient,
        journal: EventJournal,
        stage_input: StageInput,
        workspace: Workspace,
        plan: LaunchPlan,
        recap: list[str],
    ) -> tuple[str, list[Image]]:
        """The first turn's text and photos. The photos are laid out only now: what the agent takes is
        known once its session is open, and a reloaded conversation already holds those it was given."""
        given = _photos_given(workspace.path) if agent.reloaded else set()
        images = await self._show_photos(
            journal, stage_input, workspace.path, Reach.VIEW, takes_images=agent.takes_images, given=given
        )
        playbook_in_system = _carries_playbook(plan, workspace)
        prompt = self._prompt(stage_input, workspace.path, playbook_in_system=playbook_in_system)
        prompt = _under_the_recap(recap, prompt)
        await self._record_tool_instructions(journal, prompt)
        return prompt, images

    @staticmethod
    async def _request_fields(client: Any, journal: Any) -> dict[str, Any]:
        """The work item's fields, for the task's "Request fields" (#2837): the workflow's declared inputs
        are part of the request, and an agent that was not given them invented them. A ticket that cannot
        be read leaves the task without them, and the journal says why; a job reads them again, and stops
        without them."""
        try:
            ticket = await client.fetch_ticket()
        except Exception as exc:
            await journal.record("task.fields", {"ok": False, "error": str(exc)[:300]})
            return {}
        fields = ticket.get("fields") if isinstance(ticket, dict) else None
        return dict(fields) if isinstance(fields, dict) else {}

    async def _refuse_tree_write(
        self, journal: Any, phase: str, exc: safe_files.LinkRefusedError
    ) -> RunOutcome:
        """The runner could not write a file of its own into the tree without following a link or a second
        name the agent left there (a workspace kept across a person's answer). The run stops, the refusal
        is journaled with the path, and nothing was written through it."""
        await journal.record(
            "run.failed",
            {"phase": phase, "error": str(exc)[:500], "reason": "tree_write_refused", "path": exc.path},
        )
        await journal.flush()
        return RunOutcome(Exit.WORKSPACE_UNSAFE, detail=str(exc))

    async def _deliver(
        self, client: Any, journal: Any, workspace: Workspace, stage_input: StageInput, result: StageResult
    ) -> None:
        """Stores the deliverables of `.tranibor/outputs/` (S31-05, ADR 0049) and lists them in
        `artifacts.files` — what the runner stored, never what the agent claims. A declared file that
        was not stored fails a `done` step: the platform does not take the deck on the agent's word.

        A subscription run's file that holds its person's token or a shape is not uploaded at all (ADR 0264
        §6): scrubbed on its way, it would reach the platform altered, and the digest the platform checks
        would refuse it with a reason that says nothing of the token. It is journaled `outputs.refused`, and
        a `done` step fails with `subscription_credential_in_output`."""
        withheld: list[dict[str, Any]] = []

        def screen(filename: str, data: bytes) -> str | None:
            refusal = self._subscription_in_output(filename, data)
            if refusal is None:
                return None
            withheld.append(refusal)
            return OUTPUT_REFUSED_REASON

        stored, problems = await store_outputs(client, workspace.path, stage_input, screen=screen)
        result.artifacts.files = stored
        for refusal in withheld:
            await journal.record(OUTPUT_REFUSED_EVENT, refusal)
        if stored or problems:
            await journal.record("outputs.stored", {"stored": sorted(stored), "refused": problems[:20]})
        missing = [name for name in expected_files(stage_input) if name not in stored]
        if withheld and result.status is StageStatus.DONE:
            result.status = StageStatus.FAILED
            result.reason = OUTPUT_REFUSED_REASON
            files = ", ".join(str(refusal["file"]) for refusal in withheld)
            result.summary = (
                f"{result.summary} — not delivered, they hold a model subscription credential: {files}"
            )[:4000]
        elif missing and result.status is StageStatus.DONE:
            result.status = StageStatus.FAILED
            result.reason = "missing_outputs"
            result.summary = f"{result.summary} — declared files not delivered: {', '.join(missing)}"[:4000]

    async def _lay_out_knowledge(
        self, client: Any, journal: Any, stage_input: StageInput, workspace: Any
    ) -> RunOutcome | None:
        """The `files` knowledge bases (ADR 0051): checked against their digest, laid read-only
        under `.tranibor/knowledge/`, out of the diff. A base missing or changed stops the run."""
        if not stage_input.knowledge:
            return None
        try:
            written, self.knowledge_index = lay_out(
                await client.fetch_knowledge(), stage_input.knowledge, workspace.path
            )
        except safe_files.LinkRefusedError as exc:
            return await self._refuse_tree_write(journal, "knowledge", exc)
        except (KnowledgeInvalidError, InternalApiError) as exc:
            await journal.record("run.failed", {"phase": "knowledge", "error": str(exc)[:500]})
            await journal.flush()
            return RunOutcome(Exit.KNOWLEDGE_INVALID, detail=str(exc))
        workspace.exclude(written)
        return None

    async def _stopped_by_the_guard(
        self,
        client: Any,
        journal: Any,
        workspace: Any,
        stage_input: StageInput,
        agent: Any,
        report: Any,
        shas: tuple[str, str],
    ) -> RunOutcome:
        """The result of an agent the runner stopped (`max_turns`, `loop`): failed with that reason,
        whatever the agent wrote. Its work is published like any failed stage's."""
        outcome = agent.outcome
        await journal.record("run.stopped", {"reason": outcome.guard, "detail": outcome.guard_detail[:500]})
        final = complete_result(
            fallback_result(str(outcome.guard), f"stopped by the runner: {outcome.guard_detail}"),
            measured=report.evidence(),
            artifacts=Artifacts(delivery=_work_branch(stage_input)),
            diagnostics=Diagnostics(
                turns=outcome.turns,
                tool_calls=outcome.tool_calls,
                duration_s=round(time.monotonic() - self.started, 2),
                agent_exit="limit",
            ),
        )
        base, start_ref = shas
        final = await self._publish(client, journal, workspace, stage_input, final, base, start_ref)
        return RunOutcome(Exit.OK, final, transcript_path=journal.path)

    @staticmethod
    async def _context(client: Any) -> Any:
        """The context pack, or nothing: memory is optional (ADR 0007)."""
        try:
            return await client.fetch_context()
        except Exception:
            return None

    def _prompt(self, stage_input: StageInput, workspace: Path, *, playbook_in_system: bool = False) -> str:
        """Rendered playbook + task. The playbook comes from the orchestrator, never from the repository.

        What the run gives the agent follows the playbook, before the task: its skills, its knowledge
        bases, and, when it was offered tool scripts, "Calling tools from a script" (S57-11b). That
        section was the tail of `task.md` until the first live matrix (2026-11-06): after the task's
        output contract, and after agent instructions that name each MCP tool to read, no model of it
        wrote a script.

        `playbook_in_system`: the backend's configuration already makes the playbook the agent's system
        prompt (opencode, #2836), so the prompt leaves it out and opens with what follows it."""
        task = (workspace / run_dir.path("task.md")).read_text(encoding="utf-8")
        if playbook_in_system:
            head = "\n\n".join(
                part for part in (self.skills_index, self.knowledge_index, self.tool_instructions) if part
            )
            return f"{head}\n\n---\n\n{task}" if head else task
        playbook = stage_input.playbook.prompt or ""
        if not playbook and stage_input.playbook.prompt_url:
            playbook = f"(playbook: {stage_input.playbook.ref})"
        if self.skills_index:
            playbook = f"{playbook}\n\n{self.skills_index}"
        if self.knowledge_index:
            playbook = f"{playbook}\n\n{self.knowledge_index}"
        if self.tool_instructions:
            playbook = f"{playbook}\n\n{self.tool_instructions}"
        return f"{playbook}\n\n---\n\n{task}"

    def _context_hints(self, stage_input: StageInput, workspace: Path, *, foreign: bool = False) -> Hints:
        """What the runner wrote into the prompt, by section, for the context breakdown (ADR 0141 §3):
        the playbook is the agent's instructions, the skills and knowledge indexes their own sections.
        A hosted container wraps the prompt in its own request (`foreign`): the task is then named
        too, so that only what the container added counts as `backend`."""
        parts: dict[str, list[str]] = {
            "system": [stage_input.playbook.prompt or ""],
            "skills": [self.skills_index],
            "knowledge": [self.knowledge_index],
        }
        if foreign:
            task = workspace / run_dir.path("task.md")
            parts["messages"] = [task.read_text(encoding="utf-8") if task.is_file() else ""]
        return Hints(parts=parts, foreign=foreign, mcp_servers=frozenset(stage_input.tools.mcp))

    async def _register_context_parts(
        self, journal: EventJournal, stage_input: StageInput, workspace: Path, plan: Any, written: list[str]
    ) -> None:
        """`context.parts` (ADR 0141 §4, S64-08b): what the runner wrote that an ACP CLI will send its
        model, registered by section as paragraph digests and sizes, never the text — the gateway's
        callback counts each call's request against it, and the rest is `backend`. The playbook, the
        tool-script instructions and the instruction files the backend wrote (`CLAUDE.md`) are the
        agent's instructions (`system`), `task.md` its task (`messages`), the skills' files and index
        `skills`, the knowledge index `knowledge`; the MCP servers name the tools that are `tools.mcp`.
        Sent at once: the agent's first call must find it."""
        task = workspace / run_dir.path("task.md")
        instructions = [plan.files[path] for path in written if path.endswith(".md") and path in plan.files]
        parts = {
            "system": [stage_input.playbook.prompt or "", self.tool_instructions, *instructions],
            "messages": [task.read_text(encoding="utf-8") if task.is_file() else ""],
            "skills": [self.skills_index, *_texts_of(workspace, self.skill_files)],
            "knowledge": [self.knowledge_index],
        }
        await journal.record(
            PARTS_EVENT, {"parts": register(parts), "mcp_servers": sorted(stage_input.tools.mcp)}
        )
        await journal.flush()

    async def _record_tool_instructions(self, journal: EventJournal, prompt: str) -> None:
        """`tools.instructions`: whether the first prompt holds the scripts section, and its size — what
        the run page and the live matrix read, instead of guessing from a model that wrote no script."""
        if not self.tool_instructions:
            return
        await journal.record(
            "tools.instructions",
            {
                "included": self.tool_instructions in prompt,
                "bytes": len(self.tool_instructions.encode("utf-8")),
            },
        )

    def _remaining(self, budget_seconds: int) -> float:
        elapsed = time.monotonic() - self.started
        return max(30.0, budget_seconds - elapsed)

    async def _ask_for_git_token(
        self, client: InternalClient, journal: EventJournal, stage_input: StageInput
    ) -> None:
        """The run's git token, kept in memory (S22-07). Without it, a public repo still clones.

        A scope of several repositories asks for its grants instead, one token per owner (ADR 0275 §8):
        `_member_tokens` then gives each member its owner's."""
        if repository_of(stage_input) is None:
            return
        if stage_input.delivery is not None and stage_input.delivery.repositories is not None:
            try:
                self.git_grants = list(await client.fetch_git_grants())
                self.git_token_at = time.monotonic()
            except Exception as exc:
                self.git_grants = []
                await journal.record("git.token", {"ok": False, "error": str(exc)[:300]})
            return
        try:
            self.git_token = await client.fetch_git_token()
            self.git_token_at = time.monotonic()
        except Exception as exc:
            await journal.record("git.token", {"ok": False, "error": str(exc)[:300]})

    async def _renew_an_old_git_token(
        self, client: InternalClient, journal: EventJournal, stage_input: StageInput
    ) -> None:
        """The run's git token asked again before the stage delivers, when the one in hand is older than
        `GIT_TOKEN_RENEWAL_S`. A GitHub installation token lasts one hour and a stage can run longer: the
        fetch of the base and the push then failed `Invalid username or token`, and the work stayed in a
        pod that disappears (an implement stage of 2 h 19 on 2026-12-20). A scope of several repositories
        asks for its grants again. A renewal that fails keeps the token in hand, and says so."""
        if self.git_token_at is None or time.monotonic() - self.git_token_at < GIT_TOKEN_RENEWAL_S:
            return
        section = stage_input.delivery
        try:
            if section is not None and section.repositories is not None:
                previous = self.git_grants
                self.git_grants = list(await client.fetch_git_grants())
                try:
                    self._member_tokens(stage_input)
                except WorkspaceError:
                    self.git_grants = previous
                    raise
            elif token := await client.fetch_git_token():
                self.git_token = token
            else:
                raise WorkspaceError("the API minted no git token this time")
        except Exception as exc:
            await journal.record("git.token", {"ok": False, "renewal": True, "error": str(exc)[:300]})
            return
        self.git_token_at = time.monotonic()
        await journal.record("git.token", {"ok": True, "renewal": True})

    async def _check_scope(
        self,
        client: InternalClient,
        workspace: Workspace,
        journal: EventJournal,
        start_ref: str,
        guards: GuardRails,
        stage_input: StageInput,
    ) -> ScopeCheck:
        """The scope check of what this run wrote since `start_ref`, the base fetched again first (ADR 0315
        §6). The files it leaves to the base branch are said in the journal (`scope.from_base`), beside
        `scope.reverted`: a person reading why they were not reverted finds it there.

        The fetch asks for a new git token first when the one in hand is old, as the delivery does: the scope
        check runs after the agent, past the token's hour on a long stage, and a fetch refused there left the
        check measuring from the base the run started from (LEARNING-173, 2026-12-20)."""

        async def fresh_base() -> None:
            if not self.settings.dry_run:
                await self._renew_an_old_git_token(client, journal, stage_input)
            await self._fetch_the_base(workspace, journal)

        scope = await check_scope(
            workspace,
            start_ref,
            guards.allowed_paths,
            denied_paths=guards.permissions.deny_paths,
            fetch_base=fresh_base,
        )
        if scope.from_base:
            await journal.record(
                "scope.from_base", {"count": len(scope.from_base), "paths": scope.from_base[:50]}
            )
        return scope

    async def _fetch_the_base(
        self, workspace: Workspace, journal: EventJournal, member: str | None = None
    ) -> None:
        """The base branch fetched again with the run's git token(s), before the scope check attributes to it
        what it brought in (ADR 0315 §6), or before the run's commit records it as merged (§7); `member`
        names the repository of a scope of several whose workspace is given. A failed fetch keeps the base
        the run started from: the check is then as strict as it was for a base that moved during the run."""
        token = self.git_tokens.get(member) if member is not None else self.git_token
        if failed := await workspace.fetch_base(token, self.git_tokens):
            named = {"repository": member} if member is not None else {}
            await journal.record("scope.base_not_fetched", {**named, "error": failed[:300]})

    async def _record_base_merged(
        self, journal: EventJournal, workspace: Workspace, member: str | None = None
    ) -> None:
        """`git.base_merged` once the run's commit records the base as its second parent (ADR 0315 §7): the
        base commit and the commit made, so a person reading the branch's history finds why it is a merge."""
        if workspace.merged_base is None:
            return
        named = {"repository": member} if member is not None else {}
        await journal.record(
            "git.base_merged",
            {**named, "base": workspace.merged_base, "commit": await workspace.head_sha()},
        )

    async def _prepare(
        self, client: InternalClient, journal: EventJournal, stage_input: StageInput, workspace: Workspace
    ) -> StageInput | RunOutcome:
        """The workspace cloned and branched, with the run's git token (S22-07), or the clone's failure.

        For a scope of several repositories (ADR 0275 §3-4), the stage input the rest of the run reads has
        its `read` members among the paths it must never write, and the project's checks run in each
        `write` member's directory."""
        await self._ask_for_git_token(client, journal, stage_input)
        workspace.on_git_retry = functools.partial(journal.record, "git.retry")
        try:
            await workspace.prepare(
                stage_input, token=self.git_token, tokens=self._member_tokens(stage_input)
            )
        except Exception as exc:
            await journal.record("run.failed", {"phase": "clone", "error": str(exc)[:500]})
            await journal.flush()
            unreachable = isinstance(exc, CloneUnreachableError)
            return RunOutcome(Exit.CLONE_UNREACHABLE if unreachable else Exit.CLONE_FAILED, detail=str(exc))
        self.check_members = [member.spec.path for member in workspace.members if member.writable]
        # A kept tree whose start was not known, dropped for the branch as it is (ADR 0315 §8).
        for name, discarded in [
            (None, workspace.kept_tree_discarded),
            *((member.name, member.workspace.kept_tree_discarded) for member in workspace.members),
        ]:
            if discarded is not None:
                named = {"repository": name} if name is not None else {}
                await journal.record("run.kept_tree_discarded", {**named, "reason": discarded})
        self.base_merge = workspace.base_merge
        if self.base_merge is not None:
            await journal.record(
                "run.base_merged",
                {
                    "merged": self.base_merge.merged,
                    "conflicts": self.base_merge.conflicts,
                    **({"detail": self.base_merge.detail} if self.base_merge.detail else {}),
                },
            )
        if workspace.lfs.found:
            await journal.record(lfs.EVENT, workspace.lfs.journaled())
        return with_read_only_denied(stage_input)

    def _member_tokens(self, stage_input: StageInput) -> dict[str, str | None]:
        """The token each member of a scope of several repositories is fetched and pushed with (ADR 0275
        §8): the grant of the owner its URL names. A member reached over the network that no grant covers
        fails the stage before anything is cloned: never an unauthenticated clone of one member of a scope,
        which would read a public fork's tree or fail far from its cause. A member on this machine's file
        system needs none. Empty for a scope of one, which keeps its one token."""
        section = stage_input.delivery
        if section is None or section.repositories is None:
            return {}
        # A grant opens the repositories it names, on github.com, over https, and nothing else: a member is
        # matched by its exact `owner/name`, never by its owner alone, or a GitHub token would be sent to
        # `https://gitlab.example/acme/infra` because its first segment is also `acme`.
        by_repository = {
            repository.lower(): grant.token
            for grant in self.git_grants or []
            for repository in grant.repositories
        }
        tokens: dict[str, str | None] = {}
        uncovered: list[str] = []
        for member in section.repositories:
            if is_local_url(member.url):
                tokens[str(member.name)] = None
            elif (repository := github_repository(member.url)) is not None and repository in by_repository:
                tokens[str(member.name)] = by_repository[repository]
            else:
                uncovered.append(f"`{member.name}` ({repository or 'not an https github.com URL'})")
        if uncovered:
            raise WorkspaceError(
                "no git token for " + ", ".join(uncovered) + ": the API minted none for its owner "
                "(ADR 0275 §8), and a repository of the scope is never cloned without one"
            )
        self.git_tokens = tokens
        return tokens

    async def _publish(
        self,
        client: InternalClient,
        journal: EventJournal,
        workspace: Workspace,
        stage_input: StageInput,
        result: StageResult,
        base: str,
        start_ref: str = "",
    ) -> StageResult:
        """Commit, push, transcript, then deposit of the result (steps 11 and 12)."""
        await self._record_savings(journal)
        if self.agent_connect is not None:
            await self.agent_connect.flush()
        await self._deliver(client, journal, workspace, stage_input, result)
        if not self.settings.dry_run:
            await self._renew_an_old_git_token(client, journal, stage_input)
        if workspace.members:
            await self._publish_scope(journal, workspace, stage_input, result, base, start_ref)
            return await self._post(client, journal, workspace, stage_input, result)
        commit_message = _commit_message(stage_input, result)
        sha = await workspace.commit(
            commit_message, fetch_base=functools.partial(self._fetch_the_base, workspace, journal)
        )
        await self._record_base_merged(journal, workspace)
        # A run whose commit merged the base is measured from that base, as its pull request is (ADR 0315 §7).
        measured_from = workspace.merged_base or base
        commits = await workspace.commits_since(measured_from)
        additions, deletions = await workspace.diff_stats(measured_from)
        repository = repository_of(stage_input)
        # The branch and the commits are the software-delivery plugin's section (ADR 0181 C2).
        commits = commits or commits_of(result.artifacts)
        branch = repository.work_branch if repository else branch_of(result.artifacts)
        if branch is not None or commits:
            result.artifacts.delivery = ResultDelivery(branch=branch, commits=commits)
        if repository and start_ref:
            # The commit where this run started: the scope guard measures from it (S22-11),
            # not from the base, which would count the work of the earlier steps.
            result.artifacts.reports[REPORT_START_COMMIT] = start_ref
        # The diff is what git says, not the agent: measured facts (ADR 0045, ADR 0056).
        result.evidence.facts = {
            **(result.evidence.facts or {}),
            "diff_lines": additions + deletions,
            "diff_files": len(await workspace.changed_files(measured_from)),
        }
        result.evidence.measured = sorted(
            {*(result.evidence.measured or []), "facts.diff_files", "facts.diff_lines"}
        )
        result.evidence = with_code_checks(result.evidence)
        await _measure_changed_kinds(workspace, start_ref or base, result)
        if repository and start_ref:
            result.artifacts.reports[REPORT_END_COMMIT] = await workspace.head_sha()

        # We push as soon as there is SOMETHING to push, not only when we are the ones
        # who committed. The agent has git at hand: when it commits itself, the tree
        # is clean, `commit()` returns nothing, and the work stayed in a pod that
        # disappears; the next step then found the repository unchanged and concluded that
        # nothing had been done.
        if (sha or commits) and repository and not self.settings.dry_run:
            if (refusal := await self._subscription_in_the_push(workspace, start_ref or base)) is not None:
                # The work stays in the local commits: what would leave holds its person's token, or could
                # not be read. The result fails, saying so, rather than say "done" with nothing pushed.
                await journal.record("git.push", refusal)
                result.status = StageStatus.FAILED
                result.reason = str(refusal["refused"])
                result.summary = (
                    f"{result.summary} (push refused: the commits hold a model subscription credential, "
                    "or could not be read; nothing was pushed)"
                )[:4000]
            else:
                push = await workspace.push(repository.work_branch, token=self.git_token)
                await journal.record(
                    "git.push",
                    {
                        "ok": push.ok,
                        "attempts": push.attempts,
                        "retryable": push.retryable,
                        "output": push.output[-500:],
                    },
                )
                if not push.ok:
                    # A failed push is the costliest silent ending: a result that says "done" while the
                    # next step finds nothing. The commits it lists never left this pod.
                    _push_failed(result, f"push failed: {push.output[-200:]}")
                    result.artifacts.delivery = ResultDelivery(branch=branch, commits=[])
        return await self._post(client, journal, workspace, stage_input, result)

    async def _publish_scope(
        self,
        journal: EventJournal,
        workspace: Workspace,
        stage_input: StageInput,
        result: StageResult,
        base: str,
        start_ref: str,
    ) -> None:
        """Commit and push a scope of several repositories, member by member (ADR 0275 §3-5).

        Each `write` member with something to push is committed and pushed on its own work branch; a member
        without changes pushes nothing; a `read` member is never committed nor pushed, and a change found
        in one fails the step (`scope`). The result's `delivery.repositories` names each member pushed,
        its branch and its head; `branch` and `commits` stay the lead member's, or the first pushed
        member's when the lead pushed nothing (a reader of one repository then reads one that moved). The
        diff facts count every member's files, relative to the root."""
        message = _commit_message(stage_input, result)
        since = start_ref or base
        pushed: list[tuple[Member, list[str]]] = []
        violations: list[str] = []
        for member in workspace.members:
            if not member.writable:
                changed = await member.workspace.changed_files(member_ref(since, member.name))
                if changed:
                    violations += [member.prefixed(path) for path in changed]
                    await journal.record(
                        "git.push", {"repository": member.name, "ok": False, "refused": "read_only"}
                    )
                continue
            sha = await member.workspace.commit(
                message,
                fetch_base=functools.partial(self._fetch_the_base, member.workspace, journal, member.name),
            )
            await self._record_base_merged(journal, member.workspace, member.name)
            commits = await member.workspace.commits_since(member_ref(base, member.name))
            if not (sha or commits):
                continue
            if not self.settings.dry_run and not await self._push_member(journal, member, since, result):
                continue
            pushed.append((member, commits))

        lead = next(((m, c) for m, c in pushed if m.name == workspace.lead), pushed[0] if pushed else None)
        lead_spec = next(m.spec for m in workspace.members if m.name == workspace.lead)
        result.artifacts.delivery = ResultDelivery(
            branch=lead[0].spec.work_branch if lead else lead_spec.work_branch,
            commits=lead[1] if lead else [],
            repositories=[
                MemberBranch(name=m.spec.name, branch=m.spec.work_branch, head=await m.workspace.head_sha())
                for m, _ in pushed
            ]
            or None,
        )
        if start_ref:
            # The lead member's start commit, as for one repository (S22-11); each member's beside it.
            result.artifacts.reports[REPORT_START_COMMIT] = start_ref
            for member in workspace.members:
                result.artifacts.reports[f"{REPORT_START_COMMIT}:{member.name}"] = member_ref(
                    start_ref, member.name
                )
        additions, deletions = await workspace.diff_stats(base)
        result.evidence.facts = {
            **(result.evidence.facts or {}),
            "diff_lines": additions + deletions,
            "diff_files": len(await workspace.changed_files(base)),
        }
        result.evidence.measured = sorted(
            {*(result.evidence.measured or []), "facts.diff_files", "facts.diff_lines"}
        )
        result.evidence = with_code_checks(result.evidence)
        await _measure_changed_kinds(workspace, since, result)
        if start_ref:
            judged = next(m for m in workspace.members if m.name == workspace.lead)
            result.artifacts.reports[REPORT_END_COMMIT] = await judged.workspace.head_sha()
        if violations:
            result.status = StageStatus.FAILED
            result.reason = "scope"
            result.summary = (
                f"{result.summary} (read-only repository changed, never pushed: {', '.join(violations[:5])})"
            )[:4000]

    async def _push_member(
        self, journal: EventJournal, member: Member, since: str, result: StageResult
    ) -> bool:
        """One member's push on its work branch, with its owner's token; whether it left. A subscription
        run's push is read first, member by member, as for one repository (ADR 0264 §6)."""
        own = member.workspace
        if (refusal := await self._subscription_in_the_push(own, member_ref(since, member.name))) is not None:
            await journal.record("git.push", {"repository": member.name, **refusal})
            result.status = StageStatus.FAILED
            result.reason = str(refusal["refused"])
            result.summary = (
                f"{result.summary} (push of `{member.name}` refused: the commits hold a model subscription "
                "credential, or could not be read; nothing of it was pushed)"
            )[:4000]
            return False
        push = await own.push(member.spec.work_branch, token=self.git_tokens.get(member.name))
        await journal.record(
            "git.push",
            {
                "repository": member.name,
                "ok": push.ok,
                "attempts": push.attempts,
                "retryable": push.retryable,
                "output": push.output[-500:],
            },
        )
        if not push.ok:
            _push_failed(result, f"push of `{member.name}` failed: {push.output[-200:]}")
        return push.ok

    async def _post(
        self,
        client: InternalClient,
        journal: EventJournal,
        workspace: Workspace,
        stage_input: StageInput,
        result: StageResult,
    ) -> StageResult:
        """The result journaled, written and posted (step 12)."""
        result.artifacts.context_pack_url = stage_input.context_pack_url
        # The whole result goes into the journal BEFORE it is posted (#410): the journal is what
        # the API already holds, so when the post fails the orchestrator still finds the result
        # there. The Tekton `result-url` pointed at a `result.json` nothing uploaded.
        await journal.record(
            "run.result",
            {
                "status": str(result.status),
                "summary": result.summary,
                "stage_result": result.model_dump(mode="json", by_alias=True),
            },
        )
        await journal.drain()
        # No transcript URL is announced: nothing uploads `transcript.jsonl`, and a link that
        # leads nowhere is worse than none. The API serves the transcript from the journal it
        # already holds (S36-01).
        result.artifacts.transcript_url = None
        write_result(workspace.result_path(), result)

        try:
            # Tried again over the delivery schedule by the client: the API records the first result and
            # answers `already_recorded` to the others (ADR 0142), so a repeat has no second effect.
            await client.post_result(result)
        except InternalApiError as exc:
            # 409: the run is closed (an API older or newer than this runner), nothing is left to post.
            if exc.status_code != 409:
                await journal.record("result.post_failed", {"error": str(exc)[:300]})
        except Exception as exc:  # the orchestrator reads the result from the journal instead
            await journal.record("result.post_failed", {"error": str(exc)[:300]})
        # Sends what is left: the failure above, and what the result's own post had scrubbed (ADR 0264 §6).
        # Nothing at all for a gateway run whose result was posted.
        await journal.drain()
        return result


def _work_branch(stage_input: StageInput) -> ResultDelivery | None:
    """The branch a step's work goes to, as the result's `delivery` section (ADR 0181 C2); `None` without
    a repository."""
    repository = repository_of(stage_input)
    return ResultDelivery(branch=repository.work_branch) if repository else None


def _carries_playbook(plan: Any, workspace: Workspace) -> bool:
    """Whether the agent will read the playbook as its system prompt (#2836): the plan names the file
    that carries it, and the workspace holds that file as the plan wrote it. A repository's own file, or
    one an earlier run of the step left with another playbook, carries something else: the playbook then
    stays in the first prompt."""
    name = getattr(plan, "instructions_file", None)
    if not name:
        return False
    try:
        return bool((workspace.path / name).read_text(encoding="utf-8") == plan.files[name])
    except (OSError, KeyError):
        return False


async def _materialize(plan: Any, workspace: Workspace, stage_input: StageInput) -> list[str]:
    """The backend's files in the workspace, out of the diff, and its `$HOME` files: the files written.

    One already in the tree that the repository does not track is no file of the project's: an earlier
    attempt of the run left it in a kept tree. Written again and excluded, it never reaches the commit,
    though the runner's git directory that excluded it the first time is gone (ADR 0315 §8)."""
    left = await workspace.untracked_present(list(plan.files))
    written: list[str] = plan.materialize(workspace.path, replace=left)
    workspace.exclude(written)
    plan.materialize_home(agent_home(stage_input))
    return written


#: The most of one file the context breakdown registers: past it, the file's tail counts as `backend`.
_MAX_REGISTERED_BYTES = 256 * 1024


def _texts_of(workspace: Path, paths: list[str]) -> list[str]:
    """The text of each file the run placed, as far as `_MAX_REGISTERED_BYTES`; one it cannot read as
    text is left out."""
    texts: list[str] = []
    for path in paths:
        try:
            with (workspace / path).open("rb") as handle:
                texts.append(handle.read(_MAX_REGISTERED_BYTES).decode("utf-8", errors="ignore"))
        except OSError:
            continue
    return texts


def _files(stage_input: StageInput) -> list[str]:
    """The files a `done` result must leave in `.tranibor/outputs/` (ADR 0049)."""
    return list(expected_files(stage_input).values())


async def _measure_changed_kinds(workspace: Workspace, since: Any, result: StageResult) -> None:
    """Which kinds of file THIS run's commits changed — code, tests, docs — as measured facts (ADR 0329 §1):
    `changed_code`, `changed_tests`, `changed_docs`, from git, from the commit where the run started (not
    the base, which would count the earlier steps' work). They overwrite whatever the agent wrote under
    those names, and a transition's `when` reads them, so a fix that touched no code can skip the tests."""
    changed = [path for path in await workspace.changed_files(since) if run_relative(path) is None]
    kinds = changed_kinds(changed)
    result.evidence.facts = {**(result.evidence.facts or {}), **kinds}
    measured = {*(result.evidence.measured or []), *(f"facts.{name}" for name in kinds)}
    result.evidence.measured = sorted(measured)


def _commit_message(stage_input: StageInput, result: StageResult) -> str:
    """Conventional commit, prefixed by the role: the history says who did what."""
    prefix = {
        "implement": "feat",
        "fix_ci": "fix",
        "address_review": "fix",
        "verify": "test",
        "refine": "docs",
        "plan": "docs",
        "release_notes": "docs",
        "document": "docs",
    }.get(stage_input.transition.role, "chore")
    scope = stage_input.work_item.key.rsplit("#", 1)[-1]
    summary = result.summary.strip().splitlines()[0][:100] if result.summary else "Tranibor step"
    return f"{prefix}({scope}): {summary}"


def _diagnosis_without_result(
    agent: Any, error: str | None, result_path: Path, gateway: str | None = None
) -> tuple[str, str]:
    """Two failures that look alike and are not cured the same way: an agent that worked
    but did not write its result, and an agent whose turn comes back EMPTY: key refused,
    quota reached, provider down. Blaming the second on an oversight sends the investigation
    the wrong way. `gateway` is what the gateway answered the run's key when the runner asked it
    (S65-35): the refusal an agent did not relay."""
    told = f" — {gateway}" if gateway else ""
    if _agent_silent(agent.outcome) and not result_path.exists():
        # What the agent wrote on its error output is worth more than any rewording:
        # that is where the provider says "quota reached" or "key refused".
        noise = " | ".join(agent.outcome.errors[-2:] or agent.stderr_tail[-2:])
        detail = (
            "the agent produced neither text nor a tool call: check its access to the model "
            f"(end of turn: {agent.outcome.stop_reason})" + told + (f" — {noise[:300]}" if noise else "")
        )
        return "agent_silencieux", detail
    return "invalid_result", (error or "unreadable result") + told


@dataclass(frozen=True, slots=True)
class _Refusal:
    """What refuses every further turn of a run, and how the run then ends: the gateway's budget refusal
    (S27-01), or the vendor's CLI signed out of its person's subscription, or that subscription at its usage
    limit (ADR 0264 §8)."""

    reason: str
    exit_code: Exit
    detail: str


async def _turn(
    agent: Any,
    text: str,
    timeout: float,
    probe: Callable[[], Awaitable[str | None]] | None = None,
    *,
    subscription: SubscriptionProvider | None = None,
    place: str = "",
    images: Sequence[Image] = (),
) -> _Refusal | None:
    """One prompt turn; then the gateway's budget refusal, if the agent met one (S27-01). A turn that
    ended in an error naming none asks the gateway itself (S65-35): an agent may drop the refusal. On its
    person's `subscription` the CLI signed out, then its plan at its limit, come first: the run has no
    gateway (ADR 0264 §3, §8)."""
    await agent.prompt(text, timeout=timeout, images=images)
    if (
        subscription is not None
        and (stopped := _subscription_stopped(agent, subscription, place)) is not None
    ):
        return stopped
    refused = _budget_refusal(agent)
    if refused is None and probe is not None and agent.outcome.stop_reason == "error":
        refused = await probe()
    if refused is None:
        return None
    return _Refusal(BUDGET_REASON, Exit.BUDGET_EXCEEDED, f"the gateway refused the run's key: {refused}")


def _budget_refusal(agent: Any) -> str | None:
    """The gateway's budget refusal, as the agent relayed it — an error, its stderr, or its text."""
    outcome: PromptOutcome = agent.outcome
    return gateway_budget_refusal(outcome.errors, agent.stderr_tail[-20:], outcome.said)


def _subscription_stopped(agent: Any, provider: SubscriptionProvider, place: str = "") -> _Refusal | None:
    """What stops a run on its person's `provider` subscription after a turn (ADR 0264 §8): its vendor's CLI
    signed out, then its plan at its usage limit. Either refuses every further turn, and the run ends with
    the reason that sends it to its person."""
    if (said := _signed_out(agent)) is not None:
        return _Refusal(
            SUBSCRIPTION_LOGIN_REQUIRED,
            Exit.SUBSCRIPTION_SIGNED_OUT,
            signed_out_summary(said, provider, place),
        )
    if (said := _at_its_limit(agent)) is not None:
        return _Refusal(SUBSCRIPTION_LIMIT, Exit.SUBSCRIPTION_LIMIT, limit_summary(said))
    return None


def _at_its_limit(agent: Any) -> str | None:
    """What says a subscription run's plan is at its usage limit (the S89-07 fixture's prefixes): the message
    of an ACP error a turn failed with, or, when the turn failed with an error that does not carry it, the
    last message the agent said in that turn, since nothing follows the CLI's synthetic message. The pinned
    adapter fails the turn at a limit: a turn that ends well, a thought, or a message said before the last,
    is the model's text, not the CLI's. Read for a subscription run only (`_subscription_stopped`)."""
    outcome: PromptOutcome = agent.outcome
    said = [outcome.last_message] if outcome.stop_reason == "error" else []
    return subscription_limit(outcome.error_messages, said)


def _signed_out(agent: Any, *more: str) -> str | None:
    """What says a subscription run's vendor CLI is signed out (ADR 0264 §8, the S89-07 fixture): ACP's
    `auth_required`, or its "Please run /login" in an error (`more`, the pre-flight's), a prompt's error, its
    error output or, when it called no tool (signed out, it never reached its model), what it said."""
    outcome: PromptOutcome = agent.outcome
    if getattr(agent, "auth_required", False):
        evidence = [*more, *outcome.errors]
        return evidence[-1] if evidence else "ACP auth_required"
    said = outcome.said if outcome.tool_calls == 0 else []
    return subscription_signed_out(more, outcome.errors, agent.stderr_tail[-20:], said)


def _stop(
    agent: Any,
    refused: _Refusal | None,
    result: StageResult | None,
    error: str | None,
    result_path: Path,
    *,
    gateway: str | None = None,
) -> tuple[Exit, str, str] | None:
    """Why the run ends without the agent's own result — `(exit code, reason, detail)` — or `None`.

    A refusal comes first: the agent's silence, or its failure, is then the gateway's doing, and
    `reason="budget"` is what keeps the workflow from retrying it with a fresh key; or its CLI is signed out
    of its person's subscription, `subscription_login_required`, or that subscription is at its usage limit,
    `subscription_limit` (ADR 0264 §8): the interpreter never retries either."""
    if refused is not None and (result is None or result.status is StageStatus.FAILED):
        return refused.exit_code, refused.reason, refused.detail
    if result is None:
        reason, detail = _diagnosis_without_result(agent, error, result_path, gateway)
        return Exit.INVALID_RESULT, reason, detail
    return None


def _for_its_person(final: StageResult, refused: _Refusal | None) -> tuple[Exit, str]:
    """How a run whose agent wrote its own result ends — `(exit code, detail)` — once `final` holds what the
    runner measured. The agent wrote `done` before its subscription stopped it, signed out or at its limit,
    and the measured checks fail it: no DoD round could run on that stop, and a retry would meet it again, so
    `final` takes the stop's reason and the run ends for its person (ADR 0264 §8), as it would have without
    the agent's result. The stop's words come first, then `THEN_ITS_AGENTS_WORDS` and the agent's: the request
    reads the reset time in the stop's words only, the CLI's, never in the agent's, even when the CLI's give
    none. Any other run ends as its result says."""
    if refused is None or refused.reason not in SUBSCRIPTION_STOPS or final.status is not StageStatus.FAILED:
        return Exit.OK, ""
    final.reason = refused.reason
    final.summary = f"{refused.detail}{THEN_ITS_AGENTS_WORDS}{final.summary}"[:4000]
    return refused.exit_code, refused.detail


def _agent_silent(outcome: PromptOutcome) -> bool:
    """Neither a word nor a tool: the model did not answer.

    An agent that spoke without writing its result is a distracted agent, and we
    remind it. An agent whose turn comes back EMPTY has nothing to be reminded of: its key is
    refused, its quota is reached, or its provider is down.

    The caller adds the absence of any result file: an agent that wrote one,
    even unreadable, acted, so reminding it makes sense.
    """
    return outcome.messages == 0 and outcome.tool_calls == 0


def _agent_exit(stop_reason: str, cancelled: bool) -> str:
    if stop_reason in {"max_turns", "loop"}:
        return "limit"
    if cancelled:
        return "cancelled"
    return {
        "end_turn": "normal",
        "max_tokens": "limit",
        "max_turn_requests": "limit",
        "refusal": "normal",
        "timeout": "timeout",
        "error": "crashed",
    }.get(stop_reason, "normal")


#: Where a run keeps its agent's conversation id, on the workspace (S35-03).
SAVED_SESSION = run_dir.path("acp-session.json")


async def _open_session(
    agent: Any,
    journal: EventJournal,
    workspace: Path,
    backend: str,
    mcp_servers: list[dict[str, Any]],
    *,
    recap_into: list[str] | None = None,
    where: tuple[str, str] = ("", ""),
) -> None:
    """A new conversation — or, for a run resumed in its own sandbox after a person's answer
    (S35-03), the SAME one, when the agent can reload it (ACP `session/load`).

    The conversation id is saved on the workspace volume when it is opened; the agent keeps the
    conversation itself in its home, which is the workspace (`HOME=/workspace` in the runner
    image), so both survive a suspended sandbox. An agent that cannot reload says so in the
    journal, and the run goes on in a new conversation, in the kept workspace, with the answer
    and, in `recap_into`, a recap of its own earlier work built from the kept journal (ADR 0223).
    A reloaded conversation gets no recap: it would say twice what the agent already holds.
    """
    saved = _saved_session(workspace)
    if saved is not None and saved.get("backend") == backend:
        if agent.can_load_session:
            try:
                await agent.load_session(str(saved["session_id"]), str(workspace), mcp_servers)
            except Exception as exc:
                await journal.record("session/load.failed", {"backend": backend, "error": str(exc)[:300]})
            else:
                await journal.record("session/load", {"backend": backend, "session_id": saved["session_id"]})
                return
        else:
            await journal.record(
                "session/load.unsupported",
                {
                    "backend": backend,
                    "detail": "the agent does not announce `loadSession`: its conversation is not "
                    "reloaded; a new one starts in the kept workspace, with the answer",
                },
            )
    if saved is not None and recap_into is not None:
        await _recap_of_the_kept_journal(journal, workspace, backend, recap_into, where)
    session_id = await agent.new_session(str(workspace), mcp_servers)
    await journal.record("session/new", {"backend": backend})
    try:
        safe_files.write_text(
            workspace, SAVED_SESSION, json.dumps({"backend": backend, "session_id": session_id})
        )
    except safe_files.LinkRefusedError as exc:
        # A link in the saved session's place: nothing is written through it. The run goes on; only a
        # resume after a person's answer would not reload this conversation (a new one starts).
        await journal.record("session/save.refused", {"backend": backend, "error": str(exc)[:300]})


def _under_the_recap(recap: list[str], prompt: str) -> str:
    return f"{recap[0]}\n\n---\n\n{prompt}" if recap else prompt


async def _recap_of_the_kept_journal(
    journal: EventJournal, workspace: Path, backend: str, into: list[str], where: tuple[str, str]
) -> None:
    """What the agent did before the question, from the transcript the workspace kept (ADR 0223). It
    is read before this session's own events are written; nothing it holds is an error."""
    try:
        raw = safe_files.read_bytes(workspace, run_dir.path("transcript.jsonl"))
    except OSError:
        return
    recap = build_recap(parse_journal(raw), stage=where[0] or None, task=where[1] or None)
    if not recap:
        return
    into.append(recap.text)
    await journal.record(
        "session/recap",
        {
            "backend": backend,
            "chars": len(recap.text),
            "sections": list(recap.sections),
            "withheld": recap.withheld,
            "truncated": recap.truncated,
        },
    )


def _photos_given(workspace: Path) -> set[str]:
    """The digests of the photos the saved conversation was given (S112-36)."""
    kept = (_saved_session(workspace) or {}).get("images")
    return {str(digest) for digest in kept} if isinstance(kept, list) else set()


def _keep_photos_given(workspace: Path, agent: AcpClient, images: Sequence[Image]) -> None:
    """The photos the agent's turn carried, kept beside the conversation's id for the run that reloads it;
    a turn that failed is not said to have given them."""
    if not images or agent.outcome.stop_reason == "error" or (saved := _saved_session(workspace)) is None:
        return
    digests = _photos_given(workspace) | {image.digest for image in images}
    # A link in the file's place: nothing is written through it; a reload would give the photos again.
    with contextlib.suppress(safe_files.LinkRefusedError):
        safe_files.write_text(workspace, SAVED_SESSION, json.dumps({**saved, "images": sorted(digests)}))


def _saved_session(workspace: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(safe_files.read_text(workspace, SAVED_SESSION))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("session_id") else None


def _events_already_journaled(path: Path) -> int:
    """A run resumed in its own sandbox after a person's answer (S35-03) finds its journal on the
    workspace volume: it goes on from there, or the API, idempotent by `seq`, would drop every
    event of the continuation as already received. A fresh workspace has none."""
    try:
        return safe_files.read_bytes(path.parent.parent, path.relative_to(path.parent.parent)).count(b"\n")
    except OSError:
        return 0


async def run_stage(settings: RunnerSettings | None = None) -> RunOutcome:
    """Programmatic entry point (used by the CLI and the tests)."""
    return await Runner(settings).run()


def main_async(settings: RunnerSettings | None = None) -> RunOutcome:
    return asyncio.run(run_stage(settings))


def _mask(text: str, token: str) -> str:
    """`text` without the run token and without any secret `redact` recognises."""
    return redact(text.replace(token, REDACTED) if token else text)


def egress_gate_report(path: Path) -> dict[str, Any]:
    """What the pod's egress gate measured (S80-07f), as it wrote it; or why it cannot be read.

    The gate exited 0, or the runner would not be running: the report says how long the pod waited
    for its egress policy, and how many direct connections got out before it held."""
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"error": f"report unreadable: {exc}"[:300]}
    if not isinstance(report, dict):
        return {"error": "report is not an object"}
    report.pop("event", None)
    return report


def _native_effort(name: str) -> bool:
    """Whether the backend's own configuration carries the run's effort (ADR 0255)."""
    try:
        return get_backend(name).native_effort
    except KeyError:
        return False
