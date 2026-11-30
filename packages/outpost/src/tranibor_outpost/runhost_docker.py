# SPDX-License-Identifier: Apache-2.0
"""The docker host of a person's runner: each run's runner in a container, its agent in a container of its
own, its secrets by name (ADR 0240 §10, ADR 0146, #439).

It is `LocalDockerExecutor` (`tranibor_adapters.executor.local_docker`), used as it is for what it already
does: the runner's container on the runs network, every capability dropped and `no-new-privileges`; the
agent's own container (the launcher) in the runner's network namespace, as another uid, read-only, holding no
secret and no variable but `TMPDIR` and `HOME`; the two volumes they share, and only those; a container that
already exists is not started again; the ten newest finished runs are kept for `docker logs`. What this
module adds:

- the offer turned into the executor's spec: the runner's image of the policy, the run's API at the offer's
  `api_url` (a run door, ADR 0240 §12), its maximum minutes, and the agent in its own container, always;
- every secret of the environment the daemon built for the run (`secrets.child_environment`) passed by name:
  the run token and the person's subscription token are named on `docker run`'s command line and their
  values travel in the `docker` process's own environment (`LocalDockerExecutor.run_secrets`), never in an
  argument, which anyone on the machine reads (`ps`). Docker keeps them in the container's configuration, as
  it keeps every variable it gives a container;
- what a daemon needs and an orchestrator did not: a state that tells a Docker that does not answer
  (`HostUnavailableError`) from a container that is gone, and a stop that returns the exit code and leaves no
  volume behind.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Final

from tranibor_adapters.executor.local_docker import LocalDockerExecutor, _shared_volumes, _sidecars
from tranibor_contracts.outpost import DEFAULT_RUNS_NETWORK, OutpostRun, OutpostRunsPolicy, RunnerMode
from tranibor_core.domain import ExecRef, StageJobSpec
from tranibor_core.publishing import PUBLISHING

from . import __version__
from .runs import STOPPED_EXIT, HostState, HostUnavailableError
from .secrets import ALL_TOKEN_VARIABLES

#: Variables whose value is a secret: named on `docker run`, valued in the `docker` process's environment.
SECRET_VARIABLES: Final = frozenset({"TRANIBOR_RUN_TOKEN"}) | ALL_TOKEN_VARIABLES
#: What the executor sets itself, from the spec.
_FROM_THE_SPEC: Final = frozenset({"TRANIBOR_RUN_ID", "TRANIBOR_API_URL", "TRANIBOR_RUN_TOKEN"})
#: What `docker inspect` says of a container that does not exist.
_ABSENT: Final = ("no such object", "no such container")
#: A container's states that are over; any other (created, running, paused, restarting) still lives.
_OVER: Final = ("exited", "dead")


def default_image(version: str = __version__) -> str:
    """The published runner image of the daemon's own release: what `runs.image` means when it is null."""
    if "+" in version or version.startswith("0.0.0"):
        raise ValueError(
            f"this daemon's release is unknown ({version}): no published runner image matches it. Name the "
            "runner's image in the policy's `runs.image`"
        )
    return PUBLISHING.image(f"{PUBLISHING.image_prefix}-runner", version)


class _Executor(LocalDockerExecutor):
    """The local Docker executor, with the secrets of each run's offer beside its token."""

    def __init__(self, *, network: str, docker: str) -> None:
        super().__init__(network=network, docker=docker)
        #: What each run being started passes by name, beyond its token.
        self.secrets_of: dict[str, dict[str, str]] = {}

    def run_secrets(self, spec: StageJobSpec) -> dict[str, str]:
        return {**super().run_secrets(spec), **self.secrets_of.get(spec.run_id, {})}

    def container(self, run_id: str) -> str:
        return self._name(run_id)

    async def command(self, *args: str) -> tuple[int, str, str]:
        return await self._run(*args)


class DockerRunHost:
    """Where a person's runner starts its runs in docker mode. Its containers outlive the daemon: a restarted
    daemon asks them how its runs are (`state`)."""

    def __init__(
        self, *, image: str | None = None, network: str = DEFAULT_RUNS_NETWORK, docker: str = "docker"
    ) -> None:
        self.image = image or default_image()
        self.network = network
        self._executor = _Executor(network=network, docker=docker)

    @property
    def mode(self) -> RunnerMode:
        return "docker"

    @classmethod
    def of(cls, settings: OutpostRunsPolicy) -> DockerRunHost:
        """The host a policy's runs block describes."""
        return cls(image=settings.image, network=settings.network)

    def spec(self, run: OutpostRun, environment: Mapping[str, str]) -> StageJobSpec:
        """What the executor launches for this offer. The variables that are not secret go by value, as an
        executor gives every run its own; the secrets are not in it, but in `run_secrets`."""
        public = {
            name: value
            for name, value in environment.items()
            if name not in SECRET_VARIABLES and name not in _FROM_THE_SPEC
        }
        return StageJobSpec(
            run_id=run.id,
            project_slug="",
            namespace="",
            runner_image=self.image,
            api_url=run.api_url,
            run_token=environment.get("TRANIBOR_RUN_TOKEN", run.run_token),
            timeout_minutes=run.max_minutes,
            env=public,
            agent_isolation="container",
            environment=environment.get("TRANIBOR_ENV", ""),
        )

    async def start(self, run: OutpostRun, environment: Mapping[str, str]) -> None:
        """Starts the run's runner and its agent's container; a run whose container exists is not started
        again (`LocalDockerExecutor.start`)."""
        if run.isolation != "container":
            raise ValueError(
                "docker mode runs the agent in a container of its own: an offer of `process` isolation is "
                "the native mode's"
            )
        spec = self.spec(run, environment)
        self._executor.secrets_of[run.id] = {
            name: value for name, value in environment.items() if name in SECRET_VARIABLES
        }
        try:
            await self._executor.start(spec)
        finally:
            self._executor.secrets_of.pop(run.id, None)

    async def _inspect(self, name: str) -> dict[str, Any] | None:
        """The container's state, None when there is none; `HostUnavailableError` when Docker cannot say."""
        try:
            code, stdout, stderr = await self._executor.command("inspect", name)
        except (OSError, TimeoutError) as error:
            raise HostUnavailableError(f"docker: {error}") from error
        if code != 0:
            if any(absent in stderr.lower() for absent in _ABSENT):
                return None
            raise HostUnavailableError(f"docker inspect: {stderr.strip()[:300]}")
        try:
            described: list[dict[str, Any]] = json.loads(stdout)
            state: dict[str, Any] = described[0].get("State", {})
        except (ValueError, IndexError, AttributeError) as error:
            raise HostUnavailableError("docker inspect answered something that is not a container") from error
        return state

    async def state(self, run_id: str) -> HostState:
        name = self._executor.container(run_id)
        state = await self._inspect(name)
        if state is None:
            return HostState()
        status = state.get("Status")
        if status not in _OVER and (status is not None or state.get("Running")):
            return HostState(running=True)
        # The runner is done: its agent's container is stopped, as Kubernetes stops a sidecar.
        await self._executor.command("rm", "--force", *_sidecars(name))
        return HostState(exit_code=min(max(int(state.get("ExitCode", 0)), 0), 255))

    async def stop(self, run_id: str) -> int:
        """Stops the run, its agent with it, and removes what they shared. One that had ended keeps its exit
        code; one that was running is reported as a shell reports a process SIGKILL ended."""
        state = await self.state(run_id)
        if state.exit_code is not None:
            return state.exit_code
        name = self._executor.container(run_id)
        await self._executor.cancel(ExecRef(kind=self._executor.kind, name=name, run_id=run_id))
        await self._executor.command("volume", "rm", "--force", *_shared_volumes(name))
        return STOPPED_EXIT


__all__ = ["SECRET_VARIABLES", "DockerRunHost", "HostUnavailableError", "default_image"]
