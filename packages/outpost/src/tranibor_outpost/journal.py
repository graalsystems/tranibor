# SPDX-License-Identifier: Apache-2.0
"""The daemon's journal of call ids, persisted on disk (ADR 0149 §5, ADR 0148 §13).

One decision per call id. The first thing the daemon decides for an id, to make the call or to
refuse it, is written here and stands for every later envelope under that id, whoever sent it:

- an id that was refused is refused again with the same code;
- a call under way or done is answered from the journal, and its server is not called again;
- a write that was begun and left without an answer (the daemon was killed in the middle) is
  reported `unanswered`, and is never executed again.

A record reaches the disk before the daemon acts on it (`fsync`): a write's id is recorded before
the write is executed, and its answer after. What cannot be recorded is not done: every method
raises `JournalError` when the disk refuses, and the daemon then refuses the call (`daemon.py`).

Where it lives, under the journal directory (`<state dir>/journal`):

- `journal.jsonl`: one JSON line per step of a call (`refuse`, `take`, `begin`, `finish`, `ack`),
  folded into one entry per id when the file is read. It holds ids, names and digests, never
  arguments or results;
- `answers/<call id>`: the answer of a call, sealed to that call's `answer_key`, so that an id seen
  again before its deadline is answered from here. Only the platform can open it. It is deleted
  once the call's deadline has passed: the door takes no answer after it;
- `lock`: held by the daemon while it runs. Two daemons on one journal would each rewrite what the
  other recorded, so the second one does not start. `personal logout` takes it too, without waiting
  (`take_lock`): while a daemon holds it, the ended runs the journal holds are that daemon's to read and
  remove (`held_run_ids`); when none does, it is kept while their containers are removed, so that no daemon
  starts meanwhile and asks after a run whose container is going.

How it is bounded. An entry stands until its call's deadline, or 300 seconds after it was received
when its envelope was never opened; past that it is dropped, and the file is rewritten without it.
The one exception is a write that was begun: its id is kept for as long as the journal lives, so
that no later clock, set back by mistake or on purpose, can have it executed twice.

**Runs** (door protocol 2, ADR 0240 §4; `x-run-lease`, `journal`) have a file of their own beside it,
`runs.jsonl`, under the same lock: one line per step of an offer (`run_refuse`, `run_take`, `run_start`,
`run_end`, `run_lose`, `run_report`), folded into one `RunEntry` per offer id. An offer is taken, on disk,
before it is started: a restarted daemon never starts an id it holds, whatever envelope carries it again;
what it took and never saw started is not started, and what it started is asked of its host. A line holds
the offer's id, its kind, the key that signed it and the exit code, never its envelope or its token. An
offer that is no longer held is kept until its token has lapsed, then `RUN_KEEP_AFTER_S` more, so that a
replay of its envelope starts nothing even once the run is long over.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tranibor_contracts.enums import OutpostAnswerOutcome, OutpostRefusalCode
from tranibor_contracts.outpost import MAX_LEASE_S, OUTPOST_ID_PATTERN

FILE = "journal.jsonl"
RUNS_FILE = "runs.jsonl"
ANSWERS = "answers"
LOCK = "lock"
#: How long an id is kept when its envelope was not opened, so that its deadline is unknown.
UNOPENED_KEEP_S = MAX_LEASE_S
#: An entry that no longer stands is dropped this long after: a margin for a clock that moves.
DROP_AFTER_S = 60.0
#: The file is rewritten, one line per standing entry, once this many lines were appended to it.
COMPACT_EVERY = 2000

REFUSED, TAKEN, BEGUN, DONE = "refused", "taken", "begun", "done"
#: The states of an offer: refused; taken (recorded, its start not confirmed); started; ended (its exit code
#: known); lost (its end unknown: a former process left it and its host no longer has it).
RUN_REFUSED, RUN_TAKEN, RUN_STARTED, RUN_ENDED, RUN_LOST = "refused", "taken", "started", "ended", "lost"
#: How long an offer's id is kept once it is no longer held, beyond the lifetime of its token.
RUN_KEEP_AFTER_S = 7 * 86400.0


class JournalError(Exception):
    """The journal cannot be read, or the disk refused a record. Nothing is executed on top of it."""


@dataclass
class Entry:
    """What the journal holds for one call id."""

    id: str
    state: str
    #: Until when the entry stands, in seconds since the epoch: the call's deadline, or the moment it
    #: was received plus `UNOPENED_KEEP_S` when its envelope was not opened.
    keep_until: float
    refusal: str | None = None
    outcome: str | None = None
    #: What the outpost read from its own server: the tool does not declare itself read-only.
    write: bool | None = None
    #: The key the call's answer is sealed to: what lets a restarted daemon report `unanswered`.
    answer_key: str | None = None
    kind: str | None = None
    endpoint: str | None = None
    tool: str | None = None
    arguments_sha256: str | None = None
    signed_by: str | None = None
    #: A sealed answer is held under `answers/`.
    held: bool = False
    #: The door recorded the answer or the refusal.
    acknowledged: bool = False

    @property
    def permanent(self) -> bool:
        """A write that was begun: its id is never dropped."""
        return self.write is True and self.state in (BEGUN, DONE)

    @property
    def under_way(self) -> bool:
        return self.state in (TAKEN, BEGUN)

    def stands(self, now: float) -> bool:
        """Whether this entry still decides what a later envelope under its id gets."""
        return self.permanent or self.under_way or now < self.keep_until


_FIELDS = {field.name for field in fields(Entry)}


@dataclass
class RunEntry:
    """What the journal holds for one offer of the runs lane."""

    id: str
    state: str
    #: Until when its token may still be used, in seconds since the epoch: when it was received plus the
    #: run's maximum minutes and the token's margin; when it was received plus `UNOPENED_KEEP_S` for an
    #: offer whose envelope did not open or did not read.
    keep_until: float
    kind: str | None = None
    signed_by: str | None = None
    refusal: str | None = None
    exit_code: int | None = None
    #: The door took a poll that reported its end.
    reported: bool = False

    @property
    def held(self) -> bool:
        """Taken or started, and not ended: what this daemon still answers for."""
        return self.state in (RUN_TAKEN, RUN_STARTED)

    def kept(self, now: float) -> bool:
        return self.held or now < self.keep_until + RUN_KEEP_AFTER_S


_RUN_FIELDS = {field.name for field in fields(RunEntry)}
_RUN_BORN = {"run_take": RUN_TAKEN, "run_refuse": RUN_REFUSED}


def _fold_run(entries: dict[str, RunEntry], record: dict[str, Any]) -> None:
    """Applies one line of the runs' file to their entries."""
    operation, run_id = record.get("op"), record.get("id")
    if not isinstance(run_id, str) or not re.fullmatch(OUTPOST_ID_PATTERN, run_id):
        raise ValueError("a record without an offer id")
    known = {
        name: value for name, value in record.items() if name in _RUN_FIELDS and name not in ("id", "state")
    }
    if operation == "run_entry" or operation in _RUN_BORN:
        state = _RUN_BORN[str(operation)] if operation in _RUN_BORN else str(record["state"])
        if operation == "run_refuse":
            known["refusal"] = str(record["refusal"])
        entries[run_id] = RunEntry(id=run_id, state=state, **known)
        return
    entry = entries.get(run_id)
    if entry is None:
        if operation == "run_report":
            return  # reported once it was dropped: nothing is left to mark
        raise ValueError(f"`{operation}` for an offer that was never taken")
    if operation == "run_start":
        entry.state = RUN_STARTED
    elif operation == "run_end":
        code = record.get("exit_code")
        entry.state, entry.exit_code = RUN_ENDED, int(code) if code is not None else None
    elif operation == "run_lose":
        entry.state = RUN_LOST
    elif operation == "run_report":
        entry.reported = True
    else:
        raise ValueError(f"unknown operation `{operation}`")


def _fold(entries: dict[str, Entry], record: dict[str, Any]) -> None:
    """Applies one line of the file to the entries."""
    operation, call_id = record.get("op"), record.get("id")
    if not isinstance(call_id, str) or not re.fullmatch(OUTPOST_ID_PATTERN, call_id):
        raise ValueError("a record without a call id")
    known = {name: value for name, value in record.items() if name in _FIELDS and name not in ("id", "state")}
    if operation in ("entry", "take"):
        state = str(record["state"]) if operation == "entry" else TAKEN
        entries[call_id] = Entry(id=call_id, state=state, **known)
        return
    if operation == "refuse":
        former = entries.get(call_id)
        kept = asdict(former) if former is not None and former.under_way else {"id": call_id}
        entries[call_id] = Entry(**{**kept, **known, "state": REFUSED, "refusal": str(record["refusal"])})
        return
    entry = entries.get(call_id)
    if entry is None:
        if operation == "ack":
            return  # the door confirmed what was dropped meanwhile: nothing is left to mark
        raise ValueError(f"`{operation}` for a call that was never taken")
    if operation == "begin":
        entry.state, entry.write = BEGUN, bool(record["write"])
    elif operation == "finish":
        entry.state, entry.outcome, entry.held = DONE, str(record["outcome"]), bool(record.get("held"))
    elif operation == "ack":
        entry.acknowledged = True
    else:
        raise ValueError(f"unknown operation `{operation}`")


def take_lock(directory: Path) -> int | None:
    """The journal's lock, taken without waiting: its descriptor, which the caller closes to let go of it, or
    None while another process holds it (a running daemon). `OSError` when the lock cannot be opened."""
    descriptor = os.open(directory / LOCK, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return None
    except OSError:
        os.close(descriptor)
        raise
    return descriptor


def held_run_ids(directory: Path) -> frozenset[str]:
    """The offers the journal holds, taken or started and not ended, read without its lock: what the daemon
    that holds it still has to ask its host about. Its runs' file is only appended to, or replaced whole, so a
    reader sees whole lines but perhaps the last: a last line without its newline was not acted on yet (the
    daemon acts once a line is written), and is left out. `JournalError` when it cannot be read."""
    runs: dict[str, RunEntry] = {}
    path = directory / RUNS_FILE
    try:
        Journal._replay(path, lambda record: _fold_run(runs, record))
    except OSError as error:
        raise JournalError(f"{path}: {error.strerror or error}") from error
    return frozenset(entry.id for entry in runs.values() if entry.held)


class Journal:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.path = directory / FILE
        self.runs_path = directory / RUNS_FILE
        self._answers = directory / ANSWERS
        self._entries: dict[str, Entry] = {}
        self._runs: dict[str, RunEntry] = {}
        self._appended = 0
        self._held: int | None = None
        #: Whether the file ended on a record the disk never confirmed when it was read.
        self.torn = False
        self._lock = asyncio.Lock()

    # ───────────────────────── reading ─────────────────────────

    def _take_lock(self) -> None:
        descriptor = take_lock(self.directory)
        if descriptor is None:
            raise JournalError(
                f"{self.directory} is held by another daemon, or for a moment by `personal logout`: one "
                "instance, one journal. Stop the other one, or give this one a state directory and an "
                "identity of its own."
            )
        self._held = descriptor

    def close(self) -> None:
        """Lets go of the journal, so that another process may hold it."""
        if self._held is not None:
            os.close(self._held)
            self._held = None

    def _read(self, now: float | None) -> None:
        self._answers.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        if self._held is None:
            self._take_lock()
        entries: dict[str, Entry] = {}
        torn = self._replay(self.path, lambda record: _fold(entries, record))
        runs: dict[str, RunEntry] = {}
        torn_runs = self._replay(self.runs_path, lambda record: _fold_run(runs, record))
        for entry in entries.values():
            entry.held = entry.held and (self._answers / entry.id).exists()
        # An answer no entry holds any more (its call was taken again and refused, or a write of it
        # was cut short) is nobody's: it is not kept.
        for kept in self._answers.iterdir():
            holder = entries.get(kept.name)
            if holder is None or not holder.held:
                kept.unlink()
        self._entries = entries
        self._runs = runs
        if now is not None:
            self._drop(now)
        # Rewritten at once: one line per entry that is kept, and the torn line, if any, is gone.
        self.torn = bool(torn or torn_runs)
        self._rewrite()

    @staticmethod
    def _replay(path: Path, fold: Callable[[dict[str, Any]], None]) -> str:
        """Applies every line of `path` with `fold`; returns its torn last line, if any."""
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        lines = text.split("\n")
        # A last line without its newline is a record the disk never confirmed: whatever it announced
        # was not done, since the daemon acts only once a record is written.
        torn = lines.pop() if lines else ""
        for number, line in enumerate(lines, start=1):
            try:
                fold(json.loads(line))
            except (ValueError, KeyError, TypeError) as error:
                raise JournalError(
                    f"{path}, line {number}: not a journal record ({error}). The journal says which "
                    "writes were made and which runs were started: it is not guessed at. Restore the "
                    "file, or enrol a new instance."
                ) from error
        return torn

    def _rewrite(self) -> None:
        """One line per entry, written beside each file and moved over it. The runs' file is written once
        there is a run to keep, or once it exists: an outpost of tools never has one."""
        self._write_lines(self.path, [{"op": "entry", **asdict(entry)} for entry in self._entries.values()])
        if self._runs or self.runs_path.exists():
            runs = [{"op": "run_entry", **asdict(run)} for run in self._runs.values()]
            self._write_lines(self.runs_path, runs)
        self._sync_directory(self.directory)
        self._appended = 0

    @staticmethod
    def _write_lines(path: Path, records: list[dict[str, Any]]) -> None:
        temporary = path.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            for record in records:
                file.write(json.dumps(record, separators=(",", ":")) + "\n")
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)

    @staticmethod
    def _sync_directory(directory: Path) -> None:
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    async def open(self, now: float | None = None) -> None:
        """Reads what a former process left, without what lapsed before `now`; `JournalError` when the
        journal cannot be read, written, or is another daemon's."""
        async with self._lock:
            try:
                await asyncio.to_thread(self._read, now)
            except OSError as error:
                raise JournalError(f"{self.directory}: {error.strerror or error}") from error

    def get(self, call_id: str) -> Entry | None:
        return self._entries.get(call_id)

    def standing(self, call_id: str, now: float) -> Entry | None:
        """The entry that decides for this id, or None when the id is new or its entry lapsed."""
        entry = self._entries.get(call_id)
        return entry if entry is not None and entry.stands(now) else None

    def under_way(self) -> list[Entry]:
        """Calls taken or begun and not finished: at start, what a former process left in the middle."""
        return [entry for entry in self._entries.values() if entry.under_way]

    def unsettled(self, now: float) -> list[Entry]:
        """Answers held and refusals that the door never confirmed, for calls whose deadline is still
        ahead: what a restarted daemon sends again."""
        return [
            entry
            for entry in self._entries.values()
            if not entry.acknowledged
            and now < entry.keep_until
            and (entry.state == REFUSED or (entry.state == DONE and entry.held))
        ]

    def __len__(self) -> int:
        return len(self._entries)

    # ───────────────────────── writing ─────────────────────────

    def _append(self, record: dict[str, Any], path: Path | None = None) -> None:
        line = json.dumps({"at": datetime.now(UTC).isoformat(), **record}, separators=(",", ":")) + "\n"
        descriptor = os.open(path or self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(descriptor, line.encode("utf-8"))
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    async def _record(self, record: dict[str, Any]) -> Entry:
        """Writes a record to the disk, then applies it: never the other way round."""
        async with self._lock:
            try:
                await asyncio.to_thread(self._append, record)
            except OSError as error:
                raise JournalError(
                    f"{self.path}: the record could not be written ({error.strerror or error})"
                ) from error
            _fold(self._entries, record)
            self._appended += 1
            return self._entries[str(record["id"])]

    def _known(self, call_id: str) -> None:
        """A step of a call the journal does not hold is a fault of the daemon, caught before it is
        written: a line the next start could not read would stop the outpost."""
        if call_id not in self._entries:
            raise JournalError(
                f"{self.path}: no call `{call_id}` was taken: nothing is recorded on top of it"
            )

    async def refuse(
        self, call_id: str, code: OutpostRefusalCode, *, keep_until: float, **known: Any
    ) -> Entry:
        """The decision to refuse an id: it is refused again with this code while the entry stands."""
        record = {"op": "refuse", "id": call_id, "refusal": code.value, "keep_until": keep_until}
        return await self._record(
            {**record, **{name: value for name, value in known.items() if value is not None}}
        )

    async def take(self, call_id: str, *, keep_until: float, **known: Any) -> Entry:
        """The decision to make a call: from here on, no other envelope under this id is made."""
        return await self._record({"op": "take", "id": call_id, "keep_until": keep_until, **known})

    async def begin(self, call_id: str, *, write: bool) -> Entry:
        """Recorded before the endpoint's server is called. For a write, this line is what keeps a
        restarted daemon from executing it again."""
        self._known(call_id)
        return await self._record({"op": "begin", "id": call_id, "write": write})

    async def finish(self, call_id: str, outcome: OutpostAnswerOutcome, *, sealed: str | None) -> Entry:
        """Recorded after the server was called: the outcome, and the sealed answer to give again."""
        self._known(call_id)
        held = sealed is not None
        if sealed is not None:
            async with self._lock:
                try:
                    await asyncio.to_thread(self._hold, call_id, sealed)
                except OSError as error:
                    raise JournalError(
                        f"{self._answers}: the answer could not be kept ({error.strerror or error})"
                    ) from error
        return await self._record({"op": "finish", "id": call_id, "outcome": outcome.value, "held": held})

    async def acknowledge(self, call_id: str) -> None:
        """The door took the answer or the refusal. An entry that lapsed meanwhile needs no mark."""
        if call_id in self._entries:
            await self._record({"op": "ack", "id": call_id})

    def _hold(self, call_id: str, sealed: str) -> None:
        temporary = self._answers / f"{call_id}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as file:
            file.write(sealed)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(self._answers / call_id)

    async def answer(self, call_id: str) -> str | None:
        """The sealed answer held for this id, or None when none is held any more."""
        entry = self._entries.get(call_id)
        if entry is None or not entry.held:
            return None
        try:
            return await asyncio.to_thread((self._answers / call_id).read_text, "ascii")
        except OSError:
            return None

    # ───────────────────────── runs ─────────────────────────

    def run(self, run_id: str, now: float | None = None) -> RunEntry | None:
        """The entry that decides for this offer id, or None when the id is new, or long forgotten."""
        entry = self._runs.get(run_id)
        return entry if entry is not None and (now is None or entry.kept(now)) else None

    def held_runs(self) -> list[RunEntry]:
        """Offers taken or started and not ended: at start, what a former process left with its host."""
        return [entry for entry in self._runs.values() if entry.held]

    def unreported_runs(self) -> list[RunEntry]:
        """Runs that ended and whose end no poll the door took has carried yet."""
        return [entry for entry in self._runs.values() if entry.state == RUN_ENDED and not entry.reported]

    async def _record_run(self, record: dict[str, Any]) -> None:
        """Writes a record to the runs' file, then applies it: never the other way round."""
        async with self._lock:
            try:
                await asyncio.to_thread(self._append, record, self.runs_path)
            except OSError as error:
                raise JournalError(
                    f"{self.runs_path}: the record could not be written ({error.strerror or error})"
                ) from error
            _fold_run(self._runs, record)
            self._appended += 1

    def _known_run(self, run_id: str) -> None:
        if run_id not in self._runs:
            raise JournalError(
                f"{self.runs_path}: no offer `{run_id}` was taken: nothing is recorded on top of it"
            )

    async def refuse_run(
        self, run_id: str, code: OutpostRefusalCode, *, keep_until: float, **known: Any
    ) -> None:
        """The decision not to start an offer: no other envelope under its id is started either."""
        record = {"op": "run_refuse", "id": run_id, "refusal": code.value, "keep_until": keep_until}
        await self._record_run(
            {**record, **{name: value for name, value in known.items() if value is not None}}
        )

    async def take_run(self, run_id: str, *, keep_until: float, **known: Any) -> None:
        """The decision to start an offer, on disk before it is started: from here on no envelope under this
        id is started again, after a restart too."""
        record = {"op": "run_take", "id": run_id, "keep_until": keep_until}
        await self._record_run(
            {**record, **{name: value for name, value in known.items() if value is not None}}
        )

    async def start_run(self, run_id: str) -> None:
        """Its host started it, or holds it: what a restart asks its host about."""
        self._known_run(run_id)
        await self._record_run({"op": "run_start", "id": run_id})

    async def end_run(self, run_id: str, exit_code: int) -> None:
        """It ended with this exit code: the next poll reports it."""
        self._known_run(run_id)
        await self._record_run({"op": "run_end", "id": run_id, "exit_code": exit_code})

    async def lose_run(self, run_id: str) -> None:
        """How it ended is unknown: it is not reported, and its lease lapses."""
        self._known_run(run_id)
        await self._record_run({"op": "run_lose", "id": run_id})

    async def report_runs(self, run_ids: list[str]) -> None:
        """The door took a poll that carried these ends."""
        for run_id in run_ids:
            if run_id in self._runs:
                await self._record_run({"op": "run_report", "id": run_id})

    # ───────────────────────── bounding ─────────────────────────

    def _drop(self, now: float) -> None:
        """Deletes the answers whose deadline has passed, and forgets the entries that lapsed."""
        for entry in self._entries.values():
            if entry.held and not entry.under_way and now >= entry.keep_until:
                with contextlib.suppress(FileNotFoundError):
                    (self._answers / entry.id).unlink()
                entry.held = False
        lapsed = [
            call_id
            for call_id, entry in self._entries.items()
            if not entry.stands(now) and now >= entry.keep_until + DROP_AFTER_S
        ]
        for call_id in lapsed:
            del self._entries[call_id]
        for run_id in [run_id for run_id, run in self._runs.items() if not run.kept(now)]:
            del self._runs[run_id]

    def _sweep(self, now: float) -> None:
        self._drop(now)
        if self._appended >= COMPACT_EVERY:
            self._rewrite()

    async def sweep(self, now: float) -> None:
        """Deletes the answers whose deadline has passed, drops the entries that no longer stand, and
        rewrites the file when it has grown. A write that was begun is never dropped."""
        async with self._lock:
            try:
                await asyncio.to_thread(self._sweep, now)
            except OSError as error:
                raise JournalError(f"{self.directory}: {error.strerror or error}") from error
