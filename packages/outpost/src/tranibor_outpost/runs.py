# SPDX-License-Identifier: Apache-2.0
"""The runs lane of a person's runner: what its daemon announces, and each offer verified, opened,
journaled, started, watched, stopped and reported (door protocol 2, ADR 0262 §3-§5, §10).

**What it announces.** A policy whose `runs` is enabled makes the daemon speak protocol 2 and announce
`runs`, and nothing else (`protocol_of`, `capabilities_of`; ADR 0262 §1). Each poll says what it takes
(`runner`): its mode, the providers whose sign-in it holds at that moment (`secrets.runner_block`), the
kinds it runs (a stage's run and a conversation's turn) and the room it has left, which a turn takes
as a run does.

**One decision per offer id**, in the contract's order (`x-run-signature`, `checks`):

1. the journal decides first: an id it holds is not started again, whoever sent the envelope, and the
   audit log says `replayed`;
2. the door's signature is verified under the keys the policy file pins, before the envelope is opened.
   A failure is `signature_refused`: one audit line, which names nothing of the envelope, and nothing is
   journaled, since nothing shows the door sent it;
3. the envelope is opened with the instance's sealing key under the offer's id, and must hold an
   `OutpostRun` whose id and kind are the offer's (`call_unreadable` otherwise); its kind must be one the
   runner announced, its isolation its mode's (`container` for `docker`), its credential `subscription` (in
   phase A a runner takes no gateway run, ADR 0262 §9) and its provider one whose sign-in the runner holds
   now (`unsupported_kind` otherwise); and there must be room (`busy`). A refusal of this step is
   journaled: the door did send it;
4. it is journaled, on disk, and only then started.

A refused offer is never listed in `runs_running`: its lease lapses and the platform closes the run as
lost (ADR 0262 §5). The codes are the audit log's closed list, each naming a class and never the check
that failed (ADR 0147 §10).

**While it lives** it is listed in `runs_running`, and each poll that lists it renews its lease. Its host
is looked at every `watch_every_s`. When it has ended, its exit code is journaled and the next poll reports
it in `runs_ended` and no longer lists it: no poll forgets it in between. `cancel_runs` stops it, its agent
with it, and it is reported 137, as a shell reports a process SIGKILL ended. A run its host could not start
is reported 125, Docker's own code for a `docker run` that failed, once its host has removed whatever the
start made. A stop or a removal Docker did not carry out is asked again at the next look, never at once,
and the run is not reported before it is carried out.

**After a restart** nothing is started again: an offer the journal says was taken is asked of its host,
which outlives the daemon as containers do. One that still lives is held again and listed; one that ended
is reported; one its host does not have is lost: neither listed nor reported, and its lease lapses.
**Awake** (`awake.py`): while the lane holds a run the machine is kept awake, one inhibitor for all of
them, released when the last ends. **Stopping** the daemon leaves the runs with their host, for the next
start to take back while their lease runs.

**What never reaches a file**: the run token and the person's subscription token. The journal and the audit
log hold the offer's id, its kind, the key that signed it and the exit code. The run token is remembered as
a secret as soon as the envelope opens, so that the daemon's log masks it wherever a line would carry it
(`logs.py`); the subscription token is remembered when it is read (`secrets.py`).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import time
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, Protocol

from pydantic import ValidationError
from tranibor_adapters import sealing
from tranibor_contracts.enums import (
    OfferKind,
    OutpostAnswerOutcome,
    OutpostAuditEvent,
    OutpostRefusalCode,
    RunCredential,
)
from tranibor_contracts.outpost import (
    MAX_RUNS_RUNNING,
    AnnouncedCapability,
    OutpostPolicy,
    OutpostRun,
    OutpostRunEnded,
    OutpostRunner,
    OutpostRunsPolicy,
    OutpostSealedRun,
    RunnerMode,
)
from tranibor_core.redaction import remember_secret

from . import PROTOCOL, RUNS_PROTOCOL, __version__
from .audit import AuditLog, AuditWriteError
from .awake import Awake
from .calls import run_signed_by
from .identity import Identity
from .journal import RUN_STARTED, UNOPENED_KEEP_S, Journal, JournalError, RunEntry
from .logs import get_logger
from .secrets import VendorSecrets, announced, child_environment, runner_block

log = get_logger()

#: The kinds of offer this daemon runs: a stage's run, and a conversation's turn (ADR 0262 §11), which the
#: docker host starts as `serve-turn` (`runhost_docker.py`). An offer of any other kind is refused
#: `unsupported_kind` and never started.
OFFER_KINDS: Final = (OfferKind.STAGE_RUN, OfferKind.CONVERSATION_TURN)
#: Where each mode runs a run's agent (ADR 0262 §10): an offer's isolation must be its mode's.
ISOLATION_OF_MODE: Final[Mapping[str, str]] = MappingProxyType({"docker": "container", "native": "process"})
#: The modes this daemon serves: `docker`, and `native` (the runner a process and the agent its child,
#: `runhost_native.py`), which a policy names on purpose and the organisation must accept too (ADR 0262 §10).
SERVED_MODES: Final[tuple[RunnerMode, ...]] = ("docker", "native")
#: Docker's own networks, which a run's containers never join (ADR 0262 §10): `host` is the machine's (its
#: loopback, where the door and the internal API listen), `none` reaches nothing, not even the run's API, and
#: `bridge` and `default` reach outside without the egress proxy. Any other must be internal, which the
#: docker host checks at start (`runhost_docker.DockerRunHost.network_fault`).
REFUSED_NETWORKS: Final = frozenset({"host", "none", "bridge", "default"})
#: The minutes a run token outlives its run's maximum: the door mints it for both (ADR 0262 §4).
TOKEN_MARGIN_MINUTES: Final = 15
#: How often the host of a run is asked whether it still lives.
WATCH_EVERY_S: Final = 2.0
#: The exit code of a run this daemon stopped: 128 plus SIGKILL's number.
STOPPED_EXIT: Final = 137
#: The exit code of a run its host could not start: Docker's own, for a `docker run` that failed.
NOT_STARTED_EXIT: Final = 125


def runs_on(policy: OutpostPolicy) -> OutpostRunsPolicy | None:
    """The policy's runs block, when it enables runs: the outpost is then a person's runner."""
    return policy.runs if policy.runs is not None and policy.runs.enabled else None


def protocol_of(policy: OutpostPolicy) -> int:
    """The protocol the daemon speaks: 2 for a person's runner, 1 for an outpost of tools, byte for byte as
    before (ADR 0262 §3)."""
    return RUNS_PROTOCOL if runs_on(policy) is not None else PROTOCOL


def capabilities_of(policy: OutpostPolicy) -> list[AnnouncedCapability]:
    """What the instance announces, at enrolment and at every poll: `runs` and nothing else for a person's
    runner, `tools` for an organisation's outpost (ADR 0262 §1)."""
    return ["runs"] if runs_on(policy) is not None else ["tools"]


# ───────────────────────── where a run is started ─────────────────────────


class HostUnavailableError(Exception):
    """The host cannot say now (Docker does not answer): not a run that is gone."""


@dataclass(frozen=True)
class HostState:
    """What a host says of one run: it runs, it ended with an exit code, or it has nothing of it."""

    running: bool = False
    exit_code: int | None = None

    @property
    def gone(self) -> bool:
        return not self.running and self.exit_code is None


class RunHost(Protocol):
    """Where a person's runner starts its runs: Docker in docker mode (`runhost_docker.py`). Its runs outlive
    the daemon, and each is named by its offer's id."""

    @property
    def mode(self) -> RunnerMode: ...

    async def start(self, run: OutpostRun, environment: Mapping[str, str]) -> None:
        """Starts the run's runner with this environment; one already there is not started again."""

    async def state(self, run_id: str) -> HostState:
        """Whether it runs, how it ended, or that there is none; `HostUnavailableError` when it cannot say."""

    async def stop(self, run_id: str) -> int:
        """Stops it, its agent with it, and returns its exit code: its own when it had ended. A conversation's
        turn is sent SIGTERM first, which `serve-turn` answers by posting the turn cancelled."""


# ───────────────────────── the lane ─────────────────────────


@dataclass(frozen=True)
class _Facts:
    """What the audit log says of an offer: its kind and the key that signed it, never its content."""

    kind: str | None = None
    signed_by: str | None = None

    def line(self) -> dict[str, Any]:
        return {"kind": self.kind, "signed_by": self.signed_by}

    @classmethod
    def of(cls, entry: RunEntry | None) -> _Facts:
        return cls(entry.kind, entry.signed_by) if entry is not None else cls()


class RunLane:
    def __init__(  # noqa: PLR0913 - one keyword per part of the daemon the lane works with
        self,
        *,
        settings: OutpostRunsPolicy,
        door_keys: Sequence[str],
        identity: Identity,
        instance_id: str,
        journal: Journal,
        audit: AuditLog,
        host: RunHost,
        secrets: VendorSecrets,
        accepting: Callable[[], bool],
        cannot_record: Callable[[str], None],
        awake: Awake | None = None,
        now: Callable[[], float] = time.time,
        watch_every_s: float = WATCH_EVERY_S,
    ) -> None:
        if host.mode != settings.mode:
            raise ValueError(f"a host of `{host.mode}` runs cannot serve a policy of `{settings.mode}` runs")
        self.settings = settings
        self.door_keys = list(door_keys)
        self.identity = identity
        self.instance_id = instance_id
        self.journal = journal
        self.audit = audit
        self.host = host
        self.secrets = secrets
        self.watch_every_s = watch_every_s
        self._accepting = accepting
        self._cannot_record = cannot_record
        self._now = now
        self._awake = awake
        #: The runs this daemon holds: their task (start, then watch) and what stops each.
        self._held: dict[str, asyncio.Task[None]] = {}
        self._stops: dict[str, asyncio.Event] = {}
        self._said: set[str] = set()

    # ───────────────────────── what a poll says ─────────────────────────

    def free(self) -> int:
        """How many more runs it takes now."""
        return max(0, self.settings.max_concurrent - len(self._held)) if self._accepting() else 0

    def runner(self) -> OutpostRunner:
        """What this poll says it takes: computed at each poll, the providers from the sign-ins there now."""
        return runner_block(
            self.secrets,
            version=__version__,
            modes=[self.settings.mode],
            offer_kinds=OFFER_KINDS,
            run_capacity=self.free(),
        )

    def running(self) -> list[str]:
        """The runs it holds and whose end it does not know: listing one renews its lease."""
        alive = [
            run_id
            for run_id in sorted(self._held)
            if (entry := self.journal.run(run_id)) is None or entry.held
        ]
        return alive[:MAX_RUNS_RUNNING]

    def ended(self) -> list[OutpostRunEnded]:
        """The runs that ended and that no poll the door took has reported yet."""
        ends = [
            OutpostRunEnded(id=entry.id, exit_code=entry.exit_code)
            for entry in self.journal.unreported_runs()
            if entry.exit_code is not None
        ]
        return ends[:MAX_RUNS_RUNNING]

    async def reported(self, ended: Sequence[OutpostRunEnded]) -> None:
        """The door took a poll that carried these ends: they are not reported again."""
        if ended:
            await self._journalled(self.journal.report_runs([each.id for each in ended]))

    # ───────────────────────── recording ─────────────────────────

    async def _line(self, event: OutpostAuditEvent, run_id: str, **fields: Any) -> bool:
        """Writes an audit line. A line the disk refuses goes to the daemon's own log, and the daemon stops
        serving."""
        try:
            await self.audit.append(event, run_id, **{name: value for name, value in fields.items() if value})
        except AuditWriteError as error:
            log.error("audit.line_lost", line=error.line, reason=str(error))
            self._cannot_record(str(error))
            return False
        return True

    async def _journalled(self, step: Coroutine[Any, Any, None]) -> bool:
        try:
            await step
        except JournalError as error:
            self._cannot_record(str(error))
            return False
        return True

    # ───────────────────────── one offer ─────────────────────────

    async def receive(self, handed: OutpostSealedRun) -> None:
        """One offer of a poll's answer, decided in the contract's order; started in the background."""
        now = self._now()
        entry = self.journal.run(handed.id, now)
        if entry is not None:
            # The journal decides first: an id this runner decided starts nothing, whoever sent it again.
            await self._line(OutpostAuditEvent.REPLAYED, handed.id, **_Facts.of(entry).line())
            log.info(
                "run.replayed", run_id=handed.id, state=entry.state, detail="already decided: not started"
            )
            return
        key = run_signed_by(handed, pinned=self.door_keys, instance_id=self.instance_id)
        if key is None:
            # Not opened, not started, not journaled: nothing shows the door sent it.
            await self._line(
                OutpostAuditEvent.REFUSED, handed.id, refusal=OutpostRefusalCode.SIGNATURE_REFUSED
            )
            log.warning("run.refused", run_id=handed.id, refusal=OutpostRefusalCode.SIGNATURE_REFUSED.value)
            return
        run = self._opened(handed)
        facts = _Facts(run.kind.value if run is not None else None, key)
        keep_until = (
            now + (run.max_minutes + TOKEN_MARGIN_MINUTES) * 60 if run is not None else now + UNOPENED_KEEP_S
        )
        if not await self._line(OutpostAuditEvent.RECEIVED, handed.id, **facts.line()):
            return  # what was not recorded as received is not started
        code = self._refusal_of(run)
        if code is not None:
            await self._journalled(
                self.journal.refuse_run(handed.id, code, keep_until=keep_until, **facts.line())
            )
            await self._line(OutpostAuditEvent.REFUSED, handed.id, refusal=code, **facts.line())
            log.info("run.refused", run_id=handed.id, refusal=code.value)
            return
        assert run is not None
        # On disk before it is started: a restarted daemon never starts this id again.
        if not await self._journalled(self.journal.take_run(run.id, keep_until=keep_until, **facts.line())):
            await self._line(
                OutpostAuditEvent.REFUSED, run.id, refusal=OutpostRefusalCode.CANNOT_RECORD, **facts.line()
            )
            return
        self._hold(run.id, functools.partial(self._launch, run, facts))

    def _opened(self, handed: OutpostSealedRun) -> OutpostRun | None:
        """The offer an envelope holds, or None when it does not open or is not this offer."""
        try:
            run = OutpostRun.model_validate(self.identity.open(handed.id, handed.sealed))
        except (sealing.SealError, ValidationError):
            return None
        # A token is masked in the daemon's log from the moment it is known.
        remember_secret(run.run_token)
        return run if run.id == handed.id and run.kind == handed.kind else None

    def _refusal_of(self, run: OutpostRun | None) -> OutpostRefusalCode | None:
        """What this runner refuses of an offer the door signed for it, before anything is started."""
        if run is None:
            return OutpostRefusalCode.CALL_UNREADABLE
        if run.kind not in OFFER_KINDS or run.isolation != ISOLATION_OF_MODE[self.settings.mode]:
            return OutpostRefusalCode.UNSUPPORTED_KIND
        # In phase A a runner takes subscription runs only: an offer carries no gateway key (ADR 0262 §9).
        if run.credential is not RunCredential.SUBSCRIPTION or run.provider not in announced(self.secrets):
            return OutpostRefusalCode.UNSUPPORTED_KIND
        if self.free() <= 0:
            return OutpostRefusalCode.BUSY
        return None

    def _hold(self, run_id: str, work: Callable[[asyncio.Event], Coroutine[Any, Any, None]]) -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(self._kept_awake(work, stop))
        self._held[run_id], self._stops[run_id] = task, stop
        task.add_done_callback(functools.partial(self._let_go, run_id))

    async def _kept_awake(
        self, work: Callable[[asyncio.Event], Coroutine[Any, Any, None]], stop: asyncio.Event
    ) -> None:
        """Runs `work` with the machine kept awake: from the run's hold to its end (S89-53)."""
        if self._awake is None:
            await work(stop)
            return
        await self._awake.acquire()
        try:
            await work(stop)
        finally:
            await asyncio.shield(self._awake.release())

    def _let_go(self, run_id: str, task: asyncio.Task[None]) -> None:
        if self._held.get(run_id) is task:
            del self._held[run_id]
            self._stops.pop(run_id, None)
        if not task.cancelled() and task.exception() is not None:
            log.error("run.failed", run_id=run_id, error=repr(task.exception()))

    async def _launch(self, run: OutpostRun, facts: _Facts, stop: asyncio.Event) -> None:
        started = time.monotonic()
        environment = child_environment(run, outpost=self.instance_id, secrets=self.secrets)
        try:
            await self.host.start(run, environment)
        except asyncio.CancelledError:
            raise  # the daemon stops: the journal says it was taken, and the next start asks its host
        except Exception as error:  # the host did not start it: the platform hears it soon, not at the lapse
            log.error("run.not_started", run_id=run.id, reason=str(error)[:300])
            # A start cut short may still have made the runner's container, its secrets with it: the run is
            # reported only once its host has removed whatever it made.
            await self._until_stopped(run.id)
            await self._end(run.id, NOT_STARTED_EXIT, OutpostAnswerOutcome.ERROR, facts, started)
            return
        if not await self._journalled(self.journal.start_run(run.id)):
            return
        log.info(
            "run.started",
            run_id=run.id,
            mode=self.settings.mode,
            credential=run.credential.value,
            provider=run.provider.value if run.provider else None,
        )
        await self._watch(run.id, facts, started, stop)

    async def _watch(self, run_id: str, facts: _Facts, started: float, stop: asyncio.Event) -> None:
        """Asks its host until it ends, or stops it when the door waits for it no more."""
        while not stop.is_set():
            state = await self._state(run_id)
            if state is not None and state.exit_code is not None:
                await self._end(run_id, state.exit_code, OutpostAnswerOutcome.RESULT, facts, started)
                return
            if state is not None and state.gone:
                await self._lose(run_id, facts, started)
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self.watch_every_s)
        code = await self._until_stopped(run_id)
        await self._end(run_id, code, OutpostAnswerOutcome.RESULT, facts, started)

    async def _until_stopped(self, run_id: str) -> int:
        """Stops the run and returns its exit code. A stop Docker did not carry out is asked again at the next
        look, never at once: the run's stop event is set by then, and waiting on it would not wait."""
        while True:
            code = await self._stopped(run_id)
            if code is not None:
                return code
            await asyncio.sleep(self.watch_every_s)

    async def _state(self, run_id: str) -> HostState | None:
        try:
            return await self.host.state(run_id)
        except HostUnavailableError as error:
            if "host" not in self._said:
                self._said.add("host")
                log.warning("run.host_unavailable", run_id=run_id, reason=str(error)[:300])
            return None

    async def _stopped(self, run_id: str) -> int | None:
        try:
            code = await self.host.stop(run_id)
        except Exception as error:  # Docker does not answer: asked again at the next look, said once
            if f"stop:{run_id}" not in self._said:
                self._said.add(f"stop:{run_id}")
                log.warning("run.not_stopped", run_id=run_id, reason=str(error)[:300])
            return None
        self._said.discard(f"stop:{run_id}")
        log.info("run.stopped", run_id=run_id, exit_code=code)
        return code

    async def _end(
        self, run_id: str, code: int, outcome: OutpostAnswerOutcome, facts: _Facts, started: float
    ) -> None:
        if not await self._journalled(self.journal.end_run(run_id, code)):
            return
        duration_ms = int((time.monotonic() - started) * 1000)
        await self._line(
            OutpostAuditEvent.EXECUTED, run_id, outcome=outcome, duration_ms=duration_ms, **facts.line()
        )
        log.info("run.ended", run_id=run_id, exit_code=code, duration_ms=duration_ms)

    async def _lose(self, run_id: str, facts: _Facts, started: float | None = None) -> None:
        if not await self._journalled(self.journal.lose_run(run_id)):
            return
        duration_ms = int((time.monotonic() - started) * 1000) if started is not None else None
        outcome = OutpostAnswerOutcome.UNANSWERED
        await self._line(
            OutpostAuditEvent.EXECUTED, run_id, outcome=outcome, duration_ms=duration_ms, **facts.line()
        )
        log.warning(
            "run.lost",
            run_id=run_id,
            detail="its host has nothing of this run, and how it ended is unknown: it is not started again, "
            "and the platform closes it when its lease lapses",
        )

    # ───────────────────────── what the door says ─────────────────────────

    def cancel(self, run_id: str) -> None:
        """The door waits for this run no more: it is stopped, its agent with it, and reported."""
        stop = self._stops.get(run_id)
        if stop is None:
            log.info("run.cancel_unheld", run_id=run_id)
            return
        log.info("run.cancelled", run_id=run_id)
        stop.set()

    # ───────────────────────── after a restart, before a stop ─────────────────────────

    async def recover(self) -> None:
        """What a former process left: each offer it took is asked of its host, and none is started."""
        for entry in self.journal.held_runs():
            facts = _Facts.of(entry)
            try:
                state: HostState | None = await self.host.state(entry.id)
            except HostUnavailableError as error:
                log.warning("run.host_unavailable", run_id=entry.id, reason=str(error)[:300])
                state = None
            if state is not None and state.exit_code is not None:
                await self._end(
                    entry.id, state.exit_code, OutpostAnswerOutcome.RESULT, facts, time.monotonic()
                )
            elif state is not None and state.gone:
                await self._lose(entry.id, facts)
            else:
                # It lives, or its host cannot say yet: it is this daemon's again, listed and watched.
                if entry.state != RUN_STARTED and state is not None:
                    await self._journalled(self.journal.start_run(entry.id))
                log.info(
                    "run.adopted", run_id=entry.id, detail="started by a former process: held, not restarted"
                )
                self._hold(entry.id, functools.partial(self._watch, entry.id, facts, time.monotonic()))

    async def drain(self) -> None:
        """Lets go of the runs: they go on with their host, and the next start takes them back."""
        tasks = list(self._held.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


__all__ = [
    "ISOLATION_OF_MODE",
    "NOT_STARTED_EXIT",
    "OFFER_KINDS",
    "REFUSED_NETWORKS",
    "SERVED_MODES",
    "STOPPED_EXIT",
    "HostState",
    "HostUnavailableError",
    "RunHost",
    "RunLane",
    "capabilities_of",
    "protocol_of",
    "runs_on",
]
