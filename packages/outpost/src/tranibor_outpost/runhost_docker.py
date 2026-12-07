# SPDX-License-Identifier: Apache-2.0
"""The docker host of a person's runner: each run's runner in a container, its agent in a container of its
own, its secrets by name (ADR 0262 §10, ADR 0146, #439).

It is `LocalDockerExecutor` (`tranibor_adapters.executor.local_docker`), used as it is for what it already
does: the runner's container on the runs network, every capability dropped and `no-new-privileges`; the
agent's own container (the launcher) in the runner's network namespace, as another uid, read-only, holding no
secret and no variable but `TMPDIR` and `HOME`; the two volumes they share, and only those; a container that
already exists is not started again. What this module adds:

- the offer turned into the executor's spec: the runner's image of the policy, the run's API at the offer's
  `api_url` (a run door, ADR 0262 §12), its maximum minutes, and the agent in its own container, always;
- every secret of the environment the daemon built for the run (`secrets.child_environment`) passed by name:
  the run token and the person's subscription token are named on `docker run`'s command line and their
  values travel in the `docker` process's own environment (`LocalDockerExecutor.run_secrets`), never in an
  argument, which anyone on the machine reads (`ps`). The runner's container holds them in its environment
  and hands the subscription token to the vendor's CLI over the launcher's connection; the agent's container
  never holds them in its configuration (ADR 0264 §4, as amended);
- a runs network that keeps the agent in: it must exist and be internal, so that a run reaches outside only
  through the egress proxy (ADR 0262 §10). `start` refuses another (`RunsNetworkError`, before anything is
  created), and `network_fault` says why, for the daemon to refuse to serve on it;
- the run's way out (ADR 0070, ADR 0264 §9): the runner is handed the policy's `egress_proxy` on that
  network, under every name a client reads, with the run's API and the loopback reached around it and
  `TRANIBOR_EGRESS_AUTH=run`, so that it presents its run's own credentials there; a proxy the offer named is
  dropped. The runner's loopback CONNECT listener holds the agent to the run's `Permissions` and hands what it
  lets through to that proxy, which asks the API what the run may reach (a subscription run's provider's
  hosts included): two walls, and no third way, since the agent's container shares the runner's network
  namespace on that internal network;
- an end that leaves nothing behind. Docker keeps every variable it gave a container in that container's
  configuration, where whoever holds the Docker socket reads it (`docker inspect`): once a run is over, its
  runner's container is removed, its agent's with it and their two volumes, as soon as its exit code is read
  (`state`). A container Docker did not remove is not reported removed (`HostUnavailableError`), and the
  daemon asks again at its next look. The run's own log is the platform's: nothing is kept for `docker logs`;
- a state that tells a Docker that does not answer (`HostUnavailableError`) from a container that is gone,
  and a stop that returns the exit code;
- `forget_subscription_copies`, for `personal logout`: the ended runs whose runner's container still holds a
  subscription token (one that ended while no daemon watched it) are removed, and those still running are
  named: they hold it until they end. An ended run a running daemon still holds is left to it: that daemon
  reads its exit code and removes it at its next look, and removed before, the run would be lost.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import urlsplit

from tranibor_adapters.executor.local_docker import (
    RUN_LABEL,
    LocalDockerExecutor,
    _shared_volumes,
    _sidecars,
)
from tranibor_contracts.enums import OfferKind
from tranibor_contracts.outpost import (
    DEFAULT_RUNS_EGRESS_PROXY,
    DEFAULT_RUNS_NETWORK,
    OutpostRun,
    OutpostRunsPolicy,
    RunnerMode,
)
from tranibor_core.domain import StageJobSpec
from tranibor_core.publishing import PUBLISHING

from . import __version__
from .runs import STOPPED_EXIT, HostState, HostUnavailableError
from .secrets import ALL_TOKEN_VARIABLES

#: Variables whose value is a secret: named on `docker run`, valued in the `docker` process's environment.
SECRET_VARIABLES: Final = frozenset({"TRANIBOR_RUN_TOKEN"}) | ALL_TOKEN_VARIABLES
#: What the executor sets itself, from the spec.
_FROM_THE_SPEC: Final = frozenset({"TRANIBOR_RUN_ID", "TRANIBOR_API_URL", "TRANIBOR_RUN_TOKEN"})
#: The label of a container that runs a conversation's turn (`serve-turn`), whose value is the offer's kind.
KIND_LABEL: Final = "tranibor.offer-kind"
#: How long a turn's container is given after SIGTERM before Docker kills it: `serve-turn` cancels the CLI and
#: posts the turn cancelled in that time.
TURN_STOP_GRACE_S: Final = 10
#: Where `serve-turn` keeps what it writes for one turn (the CLI's configuration directory, its home and
#: workspace): in the runner's container, which is removed at the turn's end, since a container's volume
#: would be owned by root and a person's runner has not proved one that the runner's user can write. A turn
#: therefore always opens a new CLI session and tells the model the history in a recap (ADR 0262 §11).
TURN_STATE_DIR: Final = "/tmp/tranibor-turns"  # noqa: S108 - the container's own
#: What `docker inspect` says of a container that does not exist.
_ABSENT: Final = ("no such object", "no such container")
#: A container's states that are over; any other (created, running, paused, restarting) still lives.
_OVER: Final = ("exited", "dead")
#: What tells the runner to present its run's own credentials to its egress proxy
#: (`tranibor_runner.egress.AUTH_VARIABLE`, ADR 0070, ADR 0115).
EGRESS_AUTH_VARIABLE: Final = "TRANIBOR_EGRESS_AUTH"
#: The names a client reads its proxy from, and the hosts it reaches around it.
_PROXY_NAMES: Final = ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy")
_NO_PROXY_NAMES: Final = ("NO_PROXY", "no_proxy")
_LOOPBACK: Final = ("localhost", "127.0.0.1", "::1")
#: What an offer may say of a way out, dropped from every run's runner whatever the policy says: the way out
#: is the policy's alone (`egress_environment`).
_OFFERED_WAY_OUT: Final = frozenset({*_PROXY_NAMES, *_NO_PROXY_NAMES})


def default_image(version: str | None = None) -> str:
    """The published runner image of the daemon's own release: what `runs.image` means when it is null."""
    version = version or __version__
    if "+" in version or version.startswith("0.0.0"):
        raise ValueError(
            f"this daemon's release is unknown ({version}): no published runner image matches it. Name the "
            "runner's image in the policy's `runs.image`"
        )
    return PUBLISHING.image(f"{PUBLISHING.image_prefix}-runner", version)


class RunsNetworkError(ValueError):
    """The runs network is not one a run may be started on: Docker does not keep it internal, or it is not
    there."""


def egress_environment(proxy: str | None, api_url: str) -> dict[str, str]:
    """The variables that send a run's way out through `proxy`: the proxy under every name a client reads, the
    run's API and the loopback reached around it (the run door is on the runs network itself), and the runner
    told to present its run's own credentials there. Empty without a proxy: the run then reaches nothing
    outside, its network being internal."""
    if not proxy:
        return {}
    api_host = urlsplit(api_url).hostname
    around = ",".join(dict.fromkeys([*([api_host] if api_host else []), *_LOOPBACK]))
    return {
        **dict.fromkeys(_PROXY_NAMES, proxy),
        **dict.fromkeys(_NO_PROXY_NAMES, around),
        EGRESS_AUTH_VARIABLE: "run",
    }


class _Executor(LocalDockerExecutor):
    """The local Docker executor, with the secrets of each run's offer beside its token."""

    def __init__(self, *, network: str, docker: str) -> None:
        super().__init__(network=network, docker=docker)
        #: What each run being started passes by name, beyond its token.
        self.secrets_of: dict[str, dict[str, str]] = {}

    def run_arguments(self, spec: StageJobSpec) -> list[str]:
        return ["--label", f"{KIND_LABEL}={OfferKind.CONVERSATION_TURN.value}"] if _is_turn(spec) else []

    def run_secrets(self, spec: StageJobSpec) -> dict[str, str]:
        return {**super().run_secrets(spec), **self.secrets_of.get(spec.run_id, {})}

    def container(self, run_id: str) -> str:
        return self._name(run_id)

    async def command(self, *args: str, timeout_s: float = 120.0) -> tuple[int, str, str]:
        return await self._run(*args, timeout=timeout_s)


class DockerRunHost:
    """Where a person's runner starts its runs in docker mode. Its containers outlive the daemon: a restarted
    daemon asks them how its runs are (`state`)."""

    def __init__(
        self,
        *,
        image: str | None = None,
        network: str = DEFAULT_RUNS_NETWORK,
        docker: str = "docker",
        egress_proxy: str | None = DEFAULT_RUNS_EGRESS_PROXY,
    ) -> None:
        self.image = image or default_image()
        self.network = network
        self.egress_proxy = egress_proxy
        self._executor = _Executor(network=network, docker=docker)

    @property
    def mode(self) -> RunnerMode:
        return "docker"

    @classmethod
    def of(cls, settings: OutpostRunsPolicy) -> DockerRunHost:
        """The host a policy's runs block describes."""
        return cls(image=settings.image, network=settings.network, egress_proxy=settings.egress_proxy)

    def spec(self, run: OutpostRun, environment: Mapping[str, str]) -> StageJobSpec:
        """What the executor launches for this offer. The variables that are not secret go by value, as an
        executor gives every run its own; the secrets are not in it, but in `run_secrets`. The way out is the
        policy's (`egress_environment`), never a proxy the offer named, with a policy proxy or without one: a
        proxy on the runner's own loopback means nothing in its container, and the runner would hand every
        agent tunnel to it, back into its own CONNECT listener when it names that port."""
        public = {
            name: value
            for name, value in environment.items()
            if name not in SECRET_VARIABLES and name not in _FROM_THE_SPEC and name not in _OFFERED_WAY_OUT
        }
        public.update(egress_environment(self.egress_proxy, run.api_url))
        if run.kind is OfferKind.CONVERSATION_TURN:
            return self._turn_spec(run, environment, public)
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

    def _turn_spec(
        self, run: OutpostRun, environment: Mapping[str, str], public: dict[str, str]
    ) -> StageJobSpec:
        """A conversation's turn: `serve-turn` in the runner's container, and no agent container beside it.
        The vendor's CLI is started by `serve-turn` itself, under a configuration of its own, with every
        built-in tool denied and the platform's tools on one loopback listener (ADR 0264 §10): it holds the
        person's token in that container, which is on the internal runs network behind the same two walls as
        a run's. The offer's token is a secret by name, as a run's."""
        return StageJobSpec(
            run_id=run.id,
            project_slug="",
            namespace="",
            runner_image=self.image,
            runner_command=["serve-turn"],
            api_url=run.api_url,
            run_token=environment.get("TRANIBOR_RUN_TOKEN", run.run_token),
            timeout_minutes=run.max_minutes,
            env={**public, "TRANIBOR_TURN_STATE_DIR": TURN_STATE_DIR},
            agent_isolation="process",
            agent_isolation_accepted=True,
            environment=environment.get("TRANIBOR_ENV", ""),
        )

    async def network_fault(self) -> str | None:
        """Why the runs network cannot carry a run, None when it can: it exists and is internal, so that the
        runner and its agent reach outside only through the egress proxy (ADR 0262 §10).
        `HostUnavailableError` when Docker cannot say."""
        code, stdout, stderr = await _command(self._executor, "network", "inspect", self.network)
        if code != 0:
            if "not found" in stderr.lower():
                return (
                    f"the runs network `{self.network}` does not exist: start the personal installation, "
                    "which makes it, or name its network in the policy's `runs.network`"
                )
            raise HostUnavailableError(f"docker network inspect: {stderr.strip()[:300]}")
        try:
            internal = json.loads(stdout)[0].get("Internal")
        except (ValueError, IndexError, AttributeError) as error:
            raise HostUnavailableError(
                "docker network inspect answered something that is not a network"
            ) from error
        if internal is not True:
            return (
                f"the runs network `{self.network}` is not internal: a run on it would reach the internet "
                "around its egress proxy. Name the personal installation's (`tranibor_runs`), or one created "
                "with `docker network create --internal`"
            )
        return None

    async def start(self, run: OutpostRun, environment: Mapping[str, str]) -> None:
        """Starts the run's runner and its agent's container, on an internal runs network only (refused with
        `RunsNetworkError` before anything is created); a run whose container exists is not started again
        (`LocalDockerExecutor.start`)."""
        if run.isolation != "container":
            raise ValueError(
                "docker mode runs the agent in a container of its own: an offer of `process` isolation is "
                "the native mode's"
            )
        fault = await self.network_fault()
        if fault is not None:
            raise RunsNetworkError(fault)
        spec = self.spec(run, environment)
        self._executor.secrets_of[run.id] = {
            name: value for name, value in environment.items() if name in SECRET_VARIABLES
        }
        try:
            await self._executor.start(spec)
        finally:
            self._executor.secrets_of.pop(run.id, None)

    async def _is_turn(self, run_id: str) -> bool:
        code, stdout, _stderr = await _command(
            self._executor,
            "inspect",
            "--format",
            f'{{{{index .Config.Labels "{KIND_LABEL}"}}}}',
            self._executor.container(run_id),
        )
        return code == 0 and stdout.strip() == OfferKind.CONVERSATION_TURN.value

    async def state(self, run_id: str) -> HostState:
        """Whether the run lives, or how it ended. Once it is over its containers are removed, and the secrets
        Docker kept in their configuration with them: asked again, the host has nothing of the run."""
        name = self._executor.container(run_id)
        state = await _inspect(self._executor, name)
        if state is None:
            return HostState()
        if _lives(state):
            return HostState(running=True)
        exit_code = min(max(int(state.get("ExitCode", 0)), 0), 255)
        await _remove(self._executor, name)
        return HostState(exit_code=exit_code)

    async def stop(self, run_id: str) -> int:
        """Stops the run, its agent with it, and removes what they shared. One that had ended keeps its exit
        code; one that was running is reported as a shell reports a process SIGKILL ended. A container Docker
        did not remove is not reported stopped: `HostUnavailableError`."""
        state = await self.state(run_id)
        if state.exit_code is not None:
            return state.exit_code
        if await self._is_turn(run_id):
            # SIGTERM first: `serve-turn` cancels the CLI and posts the turn cancelled, and its own exit code
            # is the answer. A turn that has not gone by the end of the grace is killed, as a run is.
            await _command(
                self._executor,
                "stop",
                "--time",
                str(TURN_STOP_GRACE_S),
                self._executor.container(run_id),
                timeout_s=TURN_STOP_GRACE_S + 30,
            )
            state = await self.state(run_id)
            if state.exit_code is not None:
                return state.exit_code
        await _remove(self._executor, self._executor.container(run_id))
        return STOPPED_EXIT


# ───────────────────────── what Docker holds of a run ─────────────────────────


def _is_turn(spec: StageJobSpec) -> bool:
    return spec.runner_command[:1] == ["serve-turn"]


async def _command(executor: _Executor, *args: str, timeout_s: float = 120.0) -> tuple[int, str, str]:
    try:
        return await executor.command(*args, timeout_s=timeout_s)
    except (OSError, TimeoutError) as error:
        raise HostUnavailableError(f"docker: {error}") from error


async def _inspect(executor: _Executor, name: str) -> dict[str, Any] | None:
    """The container's state, None when there is none; `HostUnavailableError` when Docker cannot say."""
    code, stdout, stderr = await _command(executor, "inspect", name)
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


def _lives(state: Mapping[str, Any]) -> bool:
    status = state.get("Status")
    return status not in _OVER and (status is not None or bool(state.get("Running")))


async def _remove(executor: _Executor, name: str) -> None:
    """Removes a run's runner container, its agent's and their two volumes. `HostUnavailableError` while the
    runner's container is still there: whoever asked asks again."""
    await _command(executor, "rm", "--force", name, *_sidecars(name))
    if await _inspect(executor, name) is not None:
        raise HostUnavailableError(f"docker did not remove {name}")
    with contextlib.suppress(HostUnavailableError):  # the working tree: no secret is kept there
        await _command(executor, "volume", "rm", "--force", *_shared_volumes(name))


@dataclass(frozen=True)
class Copies:
    """The runs' containers that held a subscription token in their configuration when a person signed out."""

    #: Ended, and removed with their agent's container and their volumes.
    removed: list[str] = field(default_factory=list)
    #: Still running: they hold it until they end, and the daemon removes each one as it ends.
    running: list[str] = field(default_factory=list)
    #: Ended, and held by the running daemon, which has yet to read their exit code: it removes each one as
    #: it reads it.
    left: list[str] = field(default_factory=list)


async def forget_subscription_copies(
    *, docker: str = "docker", held: Callable[[], Collection[str]] | None = None
) -> Copies:
    """Removes every ended run's container that still holds a subscription token, and names those still
    running. Only a run's runner container is looked at (`RUN_LABEL`), and only one whose configuration names
    a token variable: no other container of the machine is touched. `HostUnavailableError` when Docker cannot
    say.

    `held` gives the runs a running daemon holds (`journal.held_run_ids`): an ended one among them is left to
    that daemon, which reads its exit code before it removes it. It is asked once the containers are listed:
    a run that ended by then was taken in the journal before it started, so before it was listed."""
    executor = _Executor(network=DEFAULT_RUNS_NETWORK, docker=docker)
    names_only = "{{.Names}}"
    code, stdout, stderr = await _command(
        executor, "ps", "--all", "--filter", f"label={RUN_LABEL}", "--format", names_only
    )
    if code != 0:
        raise HostUnavailableError(f"docker ps: {stderr.strip()[:300]}")
    names = stdout.split()
    if not names:
        return Copies()
    # A container removed in between is missing from the answer, and named on its standard error.
    _code, stdout, _stderr = await _command(executor, "inspect", *names)
    try:
        described: list[dict[str, Any]] = json.loads(stdout) if stdout.strip() else []
    except ValueError as error:
        raise HostUnavailableError("docker inspect answered something that is not a container") from error
    daemons: Collection[str] = held() if held is not None else ()
    copies = Copies()
    for container in described:
        configuration = container.get("Config") or {}
        variables = configuration.get("Env") or []
        if not any(str(entry).split("=", 1)[0] in ALL_TOKEN_VARIABLES for entry in variables):
            continue
        name = str(container.get("Name", "")).lstrip("/")
        if _lives(container.get("State") or {}):
            copies.running.append(name)
        elif (configuration.get("Labels") or {}).get(RUN_LABEL) in daemons:
            copies.left.append(name)
        else:
            await _remove(executor, name)
            copies.removed.append(name)
    return copies


__all__ = [
    "EGRESS_AUTH_VARIABLE",
    "KIND_LABEL",
    "SECRET_VARIABLES",
    "Copies",
    "DockerRunHost",
    "HostUnavailableError",
    "RunsNetworkError",
    "default_image",
    "egress_environment",
    "forget_subscription_copies",
]
