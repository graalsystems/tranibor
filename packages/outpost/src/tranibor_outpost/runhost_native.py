# SPDX-License-Identifier: Apache-2.0
"""The native host of a person's runner: each run's runner a process of the daemon's user, its agent that
runner's child, confined by Landlock where the kernel gives it (ADR 0262 §10, ADR 0094, ADR 0222).

It is the mode of a person who has no Docker and accepts what that costs, and it is named twice:

- by the person, in the daemon's own policy (`runs.mode: native`), which the control plane cannot write;
  the same file names, in `runs.write_roots`, the folders beyond its own that the agent may write (S89-52),
  and nothing else adds one;
- by the organisation, in `sandbox.personal_runner.native: accepted`, without which placement offers this
  runner nothing (`native_not_accepted`) and no offer of `process` isolation is ever made for it.

This host refuses any offer that is not `process` (`start`), as the docker host refuses any that is not
`container`, and the lane's own check (`ISOLATION_OF_MODE`) comes first.

**What it is not.** The agent is not in a container of its own: it runs as the same user as the runner, which
holds the run token and the person's subscription token in its environment. Landlock
(`tranibor_runner.confine`)
keeps the agent's *writes* to its workspace, its temporary directory and the policy's `write_roots`, and a
Landlock domain cannot `ptrace` a process outside it, so the agent cannot read the runner's memory or
`/proc/<runner>/environ`; it can still
read what the user can read, and nothing observes its egress (no proxy: `egress: not observed`, ADR 0262 §12).
On macOS there is no Landlock: the agent is unconfined. Windows is refused (`policy.runner_faults`), the
journal and the launcher being POSIX-only.

**How a run lives.** Each run has a directory under the host's own (`0700`): its `workspace`, its `tmp`, the
runner's `pid` and, once the runner ends, its `exit` code, written by the small shell that started it so
that a
daemon that restarted still reads it. The runner is started in a session of its own: stopping the daemon
leaves
the runs, as it leaves docker's containers. Once the exit code is read the directory is removed with the
workspace, and the host then has nothing of the run: no token was ever written to it (the runner's environment
is the process's, and nothing is put in a file).
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import json
import os
import re
import shutil
import signal
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from tranibor_contracts.outpost import OutpostRun, RunnerMode
from tranibor_core.agent_isolation import AGENT_ISOLATION_ACCEPT_ENV, NONE_ACCEPTED

from .logs import get_logger
from .runs import STOPPED_EXIT, HostState, HostUnavailableError

log = get_logger()

#: The runner's own variables for a native run: the agent is its child, confined where the kernel allows.
AGENT_ISOLATION_VARIABLE: Final = "TRANIBOR_RUNNER_AGENT_ISOLATION"
CONFINEMENT_VARIABLE: Final = "TRANIBOR_RUNNER_CONFINEMENT"
#: The folders beyond its own that the agent may write: the machine's policy (`runs.write_roots`) is their
#: only source, set after everything else so that nothing inherited, nor an offer, adds one (S89-52).
WRITE_ROOTS_VARIABLE: Final = "TRANIBOR_RUNNER_WRITE_ROOTS"
#: A run id is a directory name: nothing else.
_RUN_ID: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
#: Runs the runner and records its exit code. `$1` is the file, the rest the runner's command. The code is
#: written whole and moved into place, so that a reader never sees half of it.
_SUPERVISOR: Final = (
    'exit_file="$1"; shift; "$@"; code=$?; '
    'printf "%s" "$code" > "$exit_file.tmp" && mv "$exit_file.tmp" "$exit_file"'
)


class NativeUnavailableError(ValueError):
    """This machine cannot run a native run: there is no runner to start, or the platform is Windows."""


def runner_command(explicit: Sequence[str] | None = None) -> list[str]:
    """The command that starts a runner: the one given, else `tranibor-runner` beside this daemon's Python
    or on
    its `PATH`. `NativeUnavailableError` when there is none: a native run never starts a runner that is not
    this machine's own."""
    if explicit:
        return list(explicit)
    beside = Path(sys.executable).parent / "tranibor-runner"
    if beside.is_file() and os.access(beside, os.X_OK):
        return [str(beside)]
    found = shutil.which("tranibor-runner")
    if found:
        return [found]
    raise NativeUnavailableError(
        "no `tranibor-runner` on this machine: install the runner next to the daemon (`pip install "
        "tranibor-runner`) for the native mode, or run in docker mode (ADR 0262 §10)"
    )


def _starttime(pid: int) -> str:
    """The kernel's start time of a process (Linux `/proc`), '' where there is none: told apart from another
    process that reuses the pid."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return fields[19]
    except (OSError, IndexError):
        return ""


def _alive(pid: int, starttime: str) -> bool:
    try:
        os.kill(pid, 0)
    except OSError as error:
        return error.errno == errno.EPERM
    return not starttime or _starttime(pid) in ("", starttime)


class NativeRunHost:
    """Where a person's runner starts its runs in native mode. Its runs outlive the daemon: a restarted daemon
    asks the directory of each (`state`)."""

    def __init__(
        self,
        *,
        directory: Path,
        command: Sequence[str] | None = None,
        confinement: str = "best_effort",
        write_roots: Sequence[str] = (),
    ) -> None:
        if sys.platform == "win32":
            raise NativeUnavailableError(
                "the native mode is refused on Windows (the daemon's journal and the launcher are "
                "POSIX-only): use WSL2 or the docker mode (ADR 0262 §10)"
            )
        self.directory = directory
        self._command = command
        self.confinement = confinement
        self.write_roots = tuple(write_roots)

    @property
    def mode(self) -> RunnerMode:
        return "native"

    def check(self) -> None:
        """Raises `NativeUnavailableError` when no runner can be started: the daemon refuses to serve then."""
        runner_command(self._command)

    # ───────────────────────── where a run lives ─────────────────────────

    def _home(self, run_id: str) -> Path:
        if not _RUN_ID.fullmatch(run_id):
            raise ValueError("a run's id is a plain name: no path, no space")
        return self.directory / run_id

    @staticmethod
    def _read(path: Path) -> str | None:
        try:
            return path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            return None

    def environment(self, run: OutpostRun, environment: Mapping[str, str]) -> dict[str, str]:
        """The runner's environment: the daemon's (`secrets.child_environment`) and the mode's own. The
        agent is
        the runner's child, the opt-out of ADR 0222 is named because the offer is of `process` isolation
        (which
        only an organisation's `native: accepted` places) and the daemon's policy says `native`, and its
        temporary directory is the run's own, which the confinement lets the agent write."""
        home = self._home(run.id)
        runner = runner_command(self._command)
        beside = str(Path(runner[0]).resolve().parent)
        path = environment.get("PATH", "")
        return {
            **environment,
            # The agent's adapter is installed beside the runner, as the runner is: this machine's own.
            "PATH": f"{beside}:{path}" if path else beside,
            "TMPDIR": str(home / "tmp"),
            AGENT_ISOLATION_VARIABLE: "process",
            AGENT_ISOLATION_ACCEPT_ENV: NONE_ACCEPTED,
            CONFINEMENT_VARIABLE: self.confinement,
            WRITE_ROOTS_VARIABLE: json.dumps(list(self.write_roots)),
        }

    # ───────────────────────── the host's three verbs ─────────────────────────

    async def start(self, run: OutpostRun, environment: Mapping[str, str]) -> None:
        """Starts the run's runner as a process of its own session; one that already has a directory is not
        started again."""
        if run.isolation != "process":
            raise ValueError(
                "native mode runs the agent as the runner's child: an offer of `container` isolation is the "
                "docker mode's"
            )
        home = self._home(run.id)
        command = runner_command(self._command)
        env = self.environment(run, environment)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            home.mkdir(mode=0o700)
        except FileExistsError:
            return  # taken before: its directory says so
        for name in ("workspace", "tmp"):
            (home / name).mkdir(mode=0o700)
        exit_file = home / "exit"
        try:
            process = await asyncio.create_subprocess_exec(
                "/bin/sh",
                "-c",
                _SUPERVISOR,
                "sh",
                str(exit_file),
                *command,
                "run",
                "--run-id",
                run.run_id or run.id,
                "--api-url",
                run.api_url,
                "--workspace",
                str(home / "workspace"),
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
                cwd=home / "workspace",
            )
        except OSError as error:
            shutil.rmtree(home, ignore_errors=True)
            raise HostUnavailableError(f"the runner did not start: {error.strerror or error}") from error
        (home / "pid").write_text(f"{process.pid} {_starttime(process.pid)}", encoding="ascii")
        log.warning(
            "agent_isolation.none_accepted",
            run_id=run.id,
            mode="native",
            confinement=self.confinement,
            write_roots=list(self.write_roots),
            egress="not observed",
            detail="the agent runs beside the runner as this user; its writes are confined where the kernel "
            "allows (Landlock), its egress is not observed (ADR 0222, ADR 0262 §10)",
        )
        # The supervisor is reaped by the loop that started it, or by init once the daemon is gone.
        asyncio.get_running_loop().create_task(self._reap(process))

    @staticmethod
    async def _reap(process: asyncio.subprocess.Process) -> None:
        with contextlib.suppress(Exception):
            await process.wait()

    async def state(self, run_id: str) -> HostState:
        """Whether the run lives, or how it ended: once its exit code is read its directory is removed, and
        asked again the host has nothing of it. A directory with no runner behind it is gone."""
        home = self._home(run_id)
        if not home.is_dir():
            return HostState()
        code = self._read(home / "exit")
        if code is not None:
            shutil.rmtree(home, ignore_errors=True)
            if home.exists():
                raise HostUnavailableError(f"{home} could not be removed")
            return HostState(exit_code=min(max(int(code), 0), 255) if code.isdigit() else 1)
        pid_text = self._read(home / "pid")
        if pid_text is None:
            return HostState(running=True)  # started a moment ago: the pid is not written yet
        pid, _, starttime = pid_text.partition(" ")
        if _alive(int(pid), starttime):
            return HostState(running=True)
        # The runner is gone and left no exit code: killed with its shell. Reported as stopped by force.
        shutil.rmtree(home, ignore_errors=True)
        return HostState(exit_code=STOPPED_EXIT)

    async def stop(self, run_id: str) -> int:
        """Stops the runner and its agent, which share its session, and removes what it made. One that had
        ended keeps its exit code; one that was running is reported as a shell reports a process SIGKILL
        ended."""
        state = await self.state(run_id)
        if state.exit_code is not None:
            return state.exit_code
        home = self._home(run_id)
        pid_text = self._read(home / "pid")
        if pid_text is not None:
            pid, _, starttime = pid_text.partition(" ")
            if _alive(int(pid), starttime):
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(int(pid), signal.SIGKILL)
        shutil.rmtree(home, ignore_errors=True)
        if home.exists():
            raise HostUnavailableError(f"{home} could not be removed")
        return STOPPED_EXIT


__all__ = ["NativeRunHost", "NativeUnavailableError", "runner_command"]
