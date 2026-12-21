# SPDX-License-Identifier: Apache-2.0
"""S89-25: the docker host starts a run's runner with its agent in a container of its own (ADR 0146, ADR 0262
§10), and passes every secret by name (#439).

The runner's container joins the runs network; the agent's container (the launcher) joins the runner's
network namespace and holds nothing of the run's. The run token and the person's subscription token are named
on Docker's command line and their values travel in the `docker` process's own environment: a value on a
command line is readable by anyone on the machine (`ps`). The first tests drive a scripted `docker` that
records what it was given (`_docker.py`); the last one runs a real container of a trivial image when a Docker
daemon answers, and is skipped with the reason otherwise.

A run's end leaves nothing behind: Docker keeps every variable it gave a container in its configuration, where
whoever holds the Docker socket reads it, so an ended run's containers and volumes are removed as soon as its
exit code is read. The runs network must be internal, and a `docker run` given up on is killed.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from tranibor_adapters.executor import local_docker
from tranibor_adapters.executor.separate_agent import AGENT_UID
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_contracts.outpost import OutpostRun, OutpostRunsPolicy
from tranibor_outpost import runhost_docker
from tranibor_outpost.runhost_docker import DockerRunHost, HostUnavailableError
from tranibor_outpost.secrets import VendorSecrets, child_environment

from ._docker import LEGACY_RUN_TOKEN, NETWORK, WATCHED, Docker

TOKEN = "sk-ant-oat01-" + "Kc3" * 30
RUN_TOKEN = "eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJydW4tZG9ja2VyLTEifQ." + "S" * 86


def _offer(run_id: str = "run-docker-1", **changed: Any) -> OutpostRun:
    return OutpostRun.model_validate(
        {
            "id": run_id,
            "kind": "stage_run",
            "run_id": run_id,
            "api_url": "http://edge.runs.internal:8080",
            "run_token": RUN_TOKEN,
            "env": {"TRANIBOR_ENV": "personal"},
            "credential": "subscription",
            "provider": "anthropic",
            "isolation": "container",
            "lease_s": 60,
            "max_minutes": 30,
            **changed,
        }
    )


def _environment(tmp_path: Path, run: OutpostRun) -> dict[str, str]:
    secrets = VendorSecrets(tmp_path / "state", None)
    secrets.store(SubscriptionProvider.ANTHROPIC, TOKEN)
    return child_environment(run, outpost="instance-1", secrets=secrets)


def _pairs(argv: list[str]) -> list[str]:
    """The values of every `--env` of a command line."""
    return [argv[index + 1] for index, arg in enumerate(argv[:-1]) if arg == "--env"]


async def test_the_secrets_are_named_never_valued_on_the_command_line(tmp_path: Path) -> None:
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(
        image="registry.example/tranibor-runner:0.29.5", network="tranibor_runs", docker=str(docker.path)
    )
    run = _offer()
    await host.start(run, _environment(tmp_path, run))

    every_argument = "\n".join(" ".join(call["argv"]) for call in docker.calls())
    assert RUN_TOKEN not in every_argument and TOKEN not in every_argument
    runner = next(call for call in docker.runs() if "launcher" not in call["argv"])
    agent = next(call for call in docker.runs() if "launcher" in call["argv"])
    name = runner["argv"][runner["argv"].index("--name") + 1]
    assert name == host._executor.container("run-docker-1")
    # Named on the command line; the values are in docker's own environment, and only the runner's start
    # has them.
    named = _pairs(runner["argv"])
    assert {"TRANIBOR_RUN_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"} <= set(named)
    # The former name is no longer given (ADR 0176 R4, 0.34.0).
    assert LEGACY_RUN_TOKEN not in named
    assert runner["env"] == {
        "TRANIBOR_RUN_TOKEN": RUN_TOKEN,
        LEGACY_RUN_TOKEN: None,
        "CLAUDE_CODE_OAUTH_TOKEN": TOKEN,
    }
    # What is not secret is given by value: where the run is, what pays for its model, where its API is.
    for pair in (
        "TRANIBOR_RUN_ID=run-docker-1",
        "TRANIBOR_API_URL=http://edge.runs.internal:8080",
        "TRANIBOR_RUN_PLACE=outpost:instance-1",
        "TRANIBOR_RUN_CREDENTIAL=subscription",
        "TRANIBOR_RUN_PROVIDER=anthropic",
        "TRANIBOR_ENV=personal",
        "TRANIBOR_RUNNER_AGENT_ISOLATION=container",
    ):
        assert pair in named, pair
    argv = runner["argv"]
    assert argv[argv.index("--network") + 1] == "tranibor_runs"
    assert argv[-2:] == ["registry.example/tranibor-runner:0.29.5", "run"]
    # The agent's own container: in the runner's network namespace, holding nothing of the run's.
    assert agent["argv"][agent["argv"].index("--network") + 1] == f"container:{name}"
    assert agent["env"] == dict.fromkeys(WATCHED)
    assert not [pair for pair in _pairs(agent["argv"]) if pair.split("=")[0] not in ("TMPDIR", "HOME")]


async def test_a_gateway_run_gets_no_subscription_token(tmp_path: Path) -> None:
    """The lane refuses a gateway offer in phase A (`test_daemon_runs.py`); the host, given one all the same,
    still names no subscription token for it."""
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    run = _offer(credential="gateway", provider=None)
    await host.start(run, _environment(tmp_path, run))
    runner = docker.runs()[0]
    assert (
        "CLAUDE_CODE_OAUTH_TOKEN" not in _pairs(runner["argv"])
        and runner["env"]["CLAUDE_CODE_OAUTH_TOKEN"] is None
    )


async def test_the_host_reads_a_runs_state_and_stops_it(tmp_path: Path) -> None:
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    for run_id in ("run-a", "run-b"):
        run = _offer(run_id)
        await host.start(run, _environment(tmp_path, run))
    assert (await host.state("run-a")).running
    # A run that ended keeps its code when it is stopped; one that runs is stopped, its agent with it.
    docker.set(host._executor.container("run-a"), Status="exited", Running=False, ExitCode=3)
    assert await host.stop("run-a") == 3
    assert await host.stop("run-b") == 137
    stopped = host._executor.container("run-b")
    assert any(stopped in argv and f"{stopped}-agent" in argv for argv in docker.argvs("rm"))
    # It leaves no volume behind: the working tree and the exchange directory go with it.
    assert ["volume", "rm", "--force", f"{stopped}-tree", f"{stopped}-exchange"] in docker.argvs("volume")
    assert docker.containers() == {} and docker.world()["volumes"] == []
    gone = await host.state("run-b")
    assert gone.gone and not gone.running
    # A Docker that does not answer is not a run that is gone.
    os.environ["FAKE_DOCKER_DOWN"] = "1"
    try:
        with pytest.raises(HostUnavailableError):
            await host.state("run-a")
    finally:
        del os.environ["FAKE_DOCKER_DOWN"]


async def test_a_run_that_ended_leaves_no_container_that_holds_a_secret(tmp_path: Path) -> None:
    """Docker keeps every variable it gave a container in its configuration, where `docker inspect` reads it:
    once the run is over, its runner's container goes, the subscription token with it, and its agent's
    container and their two volumes with them."""
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    run = _offer("run-a")
    await host.start(run, _environment(tmp_path, run))
    name = host._executor.container("run-a")
    assert docker.holding_a_secret() == [name], "while it runs, the runner holds them: it needs them"
    docker.set(name, Status="exited", Running=False, ExitCode=3)
    ended = await host.state("run-a")
    assert (ended.running, ended.exit_code) == (False, 3)
    assert docker.holding_a_secret() == [] and docker.containers() == {}
    assert any(name in argv and f"{name}-agent" in argv for argv in docker.argvs("rm"))
    assert docker.world()["volumes"] == []
    # Asked again, it has nothing of the run: its end was read once, and the lane journaled it.
    assert (await host.state("run-a")).gone


async def test_a_container_docker_did_not_remove_is_not_reported_removed(tmp_path: Path) -> None:
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    for run_id in ("run-a", "run-b"):
        run = _offer(run_id)
        await host.start(run, _environment(tmp_path, run))
    docker.set(host._executor.container("run-a"), Status="exited", Running=False, ExitCode=3)
    os.environ["FAKE_DOCKER_RM_FAILS"] = "1"
    try:
        # A stop whose `docker rm` failed: the run still lives, and the lane asks again at its next look.
        with pytest.raises(HostUnavailableError):
            await host.stop("run-b")
        # An end whose container stays: not read as over until it is gone, so that it is removed.
        with pytest.raises(HostUnavailableError):
            await host.state("run-a")
    finally:
        del os.environ["FAKE_DOCKER_RM_FAILS"]
    assert set(docker.containers()) >= {host._executor.container("run-a"), host._executor.container("run-b")}
    assert await host.stop("run-b") == 137
    assert (await host.state("run-a")).exit_code == 3
    assert docker.holding_a_secret() == []


async def test_a_docker_run_that_outlives_its_time_is_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A `docker run` given up on and left running could still start the runner's container, with both
    tokens, after the daemon reported the run as not started."""
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    monkeypatch.setattr(local_docker, "PULL_TIMEOUT_S", 0.5)
    monkeypatch.setenv("FAKE_DOCKER_RUN_SLEEP", "20")
    run = _offer()
    with pytest.raises(TimeoutError):
        await host.start(run, _environment(tmp_path, run))
    (started,) = docker.runs()
    with pytest.raises(ProcessLookupError):
        os.kill(started["pid"], 0)
    assert docker.containers() == {}


async def test_the_runs_network_must_be_internal(tmp_path: Path) -> None:
    """The agent's container shares the runner's network: on a network that reaches outside, it would
    reach outside without the egress proxy (ADR 0262 §10)."""
    docker = Docker(tmp_path / "docker")
    docker.network("outside", internal=False)
    assert await DockerRunHost(network=NETWORK, image="r:1", docker=str(docker.path)).network_fault() is None
    missing = await DockerRunHost(network="nowhere", image="r:1", docker=str(docker.path)).network_fault()
    assert missing is not None and "nowhere" in missing and "does not exist" in missing
    host = DockerRunHost(network="outside", image="r:1", docker=str(docker.path))
    reaches_out = await host.network_fault()
    assert reaches_out is not None and "internal" in reaches_out
    run = _offer()
    with pytest.raises(ValueError, match="internal"):
        await host.start(run, _environment(tmp_path, run))
    assert docker.runs() == [], "nothing was started on it"
    os.environ["FAKE_DOCKER_DOWN"] = "1"
    try:
        with pytest.raises(HostUnavailableError):
            await host.network_fault()
    finally:
        del os.environ["FAKE_DOCKER_DOWN"]


def test_the_host_of_a_policy_is_on_its_network_with_its_image() -> None:
    settings = OutpostRunsPolicy(enabled=True, network="my_runs", image="registry.example/runner:7")
    host = DockerRunHost.of(settings)
    assert (host.network, host._executor.network, host.image) == (
        "my_runs",
        "my_runs",
        "registry.example/runner:7",
    )


def test_an_unknown_release_has_no_default_image(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runhost_docker, "__version__", "0.0.0+local")
    with pytest.raises(ValueError, match=r"runs\.image"):
        DockerRunHost.of(OutpostRunsPolicy(enabled=True))


async def test_signing_out_removes_the_ended_runs_that_still_hold_the_token(tmp_path: Path) -> None:
    """A run that ended while no daemon watched it keeps its runner's container, and the token in its
    configuration: `personal logout claude` removes it. One still running keeps it until it ends."""
    from tranibor_outpost.runhost_docker import forget_subscription_copies

    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    for run_id in ("run-ended", "run-live"):
        run = _offer(run_id)
        await host.start(run, _environment(tmp_path, run))
    run = _offer("run-gateway", credential="gateway", provider=None)
    await host.start(run, _environment(tmp_path, run))
    ended, live, gateway = (host._executor.container(r) for r in ("run-ended", "run-live", "run-gateway"))
    docker.set(ended, Status="exited", Running=False, ExitCode=0)
    docker.set(gateway, Status="exited", Running=False, ExitCode=0)
    copies = await forget_subscription_copies(docker=str(docker.path))
    assert (copies.removed, copies.running) == ([ended], [live])
    assert ended not in docker.containers() and f"{ended}-tree" not in docker.world()["volumes"]
    assert {live, gateway} <= set(docker.containers()), "a run still running, and a gateway run, are kept"
    os.environ["FAKE_DOCKER_DOWN"] = "1"
    try:
        with pytest.raises(HostUnavailableError):
            await forget_subscription_copies(docker=str(docker.path))
    finally:
        del os.environ["FAKE_DOCKER_DOWN"]


async def test_the_agent_runs_in_a_container_of_its_own_or_not_at_all(tmp_path: Path) -> None:
    """The outpost executor's `separate_agent` (S89-17, ADR 0146 §9, ADR 0262 §10), where it holds: the
    daemon's docker host starts a `container` offer's agent in a container of its own, beside the runner's
    and not in it (its network namespace only, another user, read-only, none of the run's secrets), and
    refuses a `process` offer before Docker is asked anything."""
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    run = _offer()
    await host.start(run, _environment(tmp_path, run))

    runner, agent = docker.runs()
    name = runner["argv"][runner["argv"].index("--name") + 1]
    apart = agent["argv"]
    assert apart[apart.index("--name") + 1] != name, "the agent's container is not the runner's"
    assert apart[apart.index("--network") + 1] == f"container:{name}"
    assert "--read-only" in apart and apart[apart.index("--user") + 1].startswith(f"{AGENT_UID}:")
    assert agent["env"] == dict.fromkeys(WATCHED), "the agent's container is given no secret"

    native = _offer("run-native", isolation="process")
    with pytest.raises(ValueError, match="docker"):
        await host.start(native, _environment(tmp_path, native))
    assert len(docker.runs()) == 2, "a `process` offer starts nothing"


async def test_the_host_refuses_a_native_offer(tmp_path: Path) -> None:
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    run = _offer(isolation="process")
    with pytest.raises(ValueError, match="docker"):
        await host.start(run, _environment(tmp_path, run))
    assert not docker.log.exists(), "docker was not even asked"


# ───────────────────────── the run's way out (S89-24) ─────────────────────────

PROXY = "http://egress:3128"
PROXY_NAMES = ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy")


def _named(argv: list[str]) -> dict[str, str]:
    """The variables a command line gives by value."""
    return dict(pair.split("=", 1) for pair in _pairs(argv) if "=" in pair)


async def test_a_run_reaches_out_through_the_policy_s_egress_proxy_and_nowhere_else(tmp_path: Path) -> None:
    """ADR 0264 §9, plan decision D6: a subscription run's vendor CLI reaches its provider through an egress
    the runner controls. The runner is handed the policy's proxy on the runs network, under every name a
    client reads, with the run door and the loopback around it, and told to present its run's own
    credentials there (`TRANIBOR_EGRESS_AUTH=run`); a proxy the offer named on the runner's loopback, which
    means nothing in its container, does not stay. The agent's container gets none of it: its way out is the
    runner's loopback CONNECT listener, which holds it to the run's `Permissions`."""
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(
        image="registry.example/runner:1",
        network=NETWORK,
        docker=str(docker.path),
        egress_proxy=PROXY,
    )
    run = _offer(env={"TRANIBOR_ENV": "personal", "HTTPS_PROXY": "http://127.0.0.1:3128", "NO_PROXY": "::1"})

    await host.start(run, _environment(tmp_path, run))

    verbs = [call["argv"][:2] for call in docker.calls()]
    assert verbs.index(["network", "inspect"]) < next(i for i, v in enumerate(verbs) if v[0] == "run"), (
        "the runs network is read before anything is started on it"
    )
    runner = next(call for call in docker.runs() if "launcher" not in call["argv"])
    given = _named(runner["argv"])
    assert {name: given.get(name) for name in PROXY_NAMES} == dict.fromkeys(PROXY_NAMES, PROXY)
    assert given["NO_PROXY"] == given["no_proxy"] == "edge.runs.internal,localhost,127.0.0.1,::1"
    assert given["TRANIBOR_EGRESS_AUTH"] == "run"
    assert "127.0.0.1:3128" not in " ".join(runner["argv"]), "the offer's loopback proxy does not stay"
    agent = next(call for call in docker.runs() if "launcher" in call["argv"])
    assert not [pair for pair in _pairs(agent["argv"]) if pair.split("=")[0] not in ("TMPDIR", "HOME")]


async def test_the_default_policy_names_the_personal_installation_s_proxy(tmp_path: Path) -> None:
    """A runner's policy that leaves `runs.egress_proxy` out hands its runs the personal installation's
    `egress` service, as `runs.network` names its `runs` network (`tests/deploy/test_personal_compose.py`
    holds the bundle to both); `null` hands them no proxy at all, and they reach nothing outside. A proxy the
    offer named on the runner's loopback does not stay either: in the runner's container it would hand every
    agent tunnel to the runner's own loopback, its CONNECT listener's port included."""
    assert OutpostRunsPolicy().egress_proxy == PROXY
    assert DockerRunHost.of(OutpostRunsPolicy(image="registry.example/runner:1")).egress_proxy == PROXY
    docker = Docker(tmp_path / "docker")
    closed = DockerRunHost.of(
        OutpostRunsPolicy(image="registry.example/runner:1", network=NETWORK, egress_proxy=None)
    )
    closed._executor.docker = str(docker.path)
    offered = {
        "HTTPS_PROXY": "http://127.0.0.1:3128",
        "HTTP_PROXY": "http://localhost:3128",
        "NO_PROXY": "::1",
    }
    run = _offer(env={"TRANIBOR_ENV": "personal", **offered})
    environment = _environment(tmp_path, run)
    assert {name: environment.get(name) for name in offered} == offered, "the offer's proxy reaches the host"
    await closed.start(run, environment)
    argv = docker.runs()[0]["argv"]
    given = _named(argv)
    proxy_names = (*PROXY_NAMES, "NO_PROXY", "no_proxy", "TRANIBOR_EGRESS_AUTH")
    assert not [name for name in proxy_names if name in given], given
    assert ":3128" not in " ".join(argv), "the offer's loopback proxy does not stay"
    assert given["TRANIBOR_ENV"] == "personal", "the rest of the offer's environment does"


@pytest.mark.parametrize(("internal", "why"), [(False, "is not internal"), (None, "does not exist")])
async def test_no_run_is_started_on_a_network_docker_does_not_keep_internal(
    tmp_path: Path, internal: bool | None, why: str
) -> None:
    """No run gets an unrestricted network (D6): on a network Docker does not keep internal, the runner and
    the agent in its network namespace would reach the internet around the proxy and the run's
    `Permissions`. The host refuses before anything is started, and the daemon reports the run not started
    (125)."""
    from tranibor_outpost.runhost_docker import RunsNetworkError

    docker = Docker(tmp_path / "docker")
    if internal is not None:
        docker.network("bridge", internal=internal)
    host = DockerRunHost(image="registry.example/runner:1", network="bridge", docker=str(docker.path))
    run = _offer()
    with pytest.raises(RunsNetworkError, match=why) as refused:
        await host.start(run, _environment(tmp_path, run))
    assert "`bridge`" in str(refused.value)
    assert docker.runs() == [], "nothing was started"
    assert not [call for call in docker.calls() if call["argv"][0] == "volume"], "nothing was created"


# ───────────────────────── a real container ─────────────────────────

TRIVIAL_IMAGE = "tranibor-s89-25-trivial-runner:1"
#: A stand-in for the runner's image, with its two verbs: `run` checks that the secrets arrived by name and
#: ends with 7; `launcher` waits, as the agent's container does.
DOCKERFILE = """FROM alpine:3.20
RUN mkdir -p /workspace /exchange && printf '%s\\n' '#!/bin/sh' \\
  'case "$1" in' \\
  '  run) sleep 2' \\
  '    [ -n "$CLAUDE_CODE_OAUTH_TOKEN" ] && [ -n "$TRANIBOR_RUN_TOKEN" ] || exit 1' \\
  '    [ "$TRANIBOR_RUN_PLACE" = outpost:instance-1 ] && exit 7; exit 1;;' \\
  '  launcher) exec sleep 600;;' \\
  'esac' 'exit 2' > /entry && chmod 755 /entry
ENTRYPOINT ["/entry"]
"""


def _docker_answers() -> str | None:
    """Why a real container cannot be run here, or None when it can."""
    if shutil.which("docker") is None:
        return "no docker command on this machine"
    try:
        answered = subprocess.run(["docker", "info"], capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"the Docker daemon does not answer ({error})"
    if answered.returncode != 0:
        return "the Docker daemon does not answer: " + answered.stderr.decode(errors="replace")[:200]
    built = subprocess.run(
        ["docker", "build", "--quiet", "--tag", TRIVIAL_IMAGE, "-"],
        input=DOCKERFILE.encode(),
        capture_output=True,
        timeout=300,
        check=False,
    )
    if built.returncode != 0:
        return (
            "the trivial image could not be built (alpine:3.20 unreachable?): "
            + built.stderr.decode(errors="replace")[:200]
        )
    return None


def _docker(*arguments: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["docker", *arguments], capture_output=True, check=False)


async def test_a_real_docker_runs_a_trivial_runner_with_its_secrets_by_name(tmp_path: Path) -> None:
    why = await asyncio.to_thread(_docker_answers)
    if why is not None:
        pytest.skip(why)
    run = _offer(f"run-s89-25-{os.getpid()}")
    # An internal network, as the personal installation's `runs`: the host starts nothing on another.
    network = f"tranibor-s89-25-{os.getpid()}"
    assert _docker("network", "create", "--internal", network).returncode == 0
    host = DockerRunHost(image=TRIVIAL_IMAGE, network=network)
    name = host._executor.container(run.id)
    try:
        await host.start(run, _environment(tmp_path, run))
        inspected = json.loads(_docker("inspect", name).stdout)[0]
        # While it runs, Docker keeps its environment, as it must; its command line holds no secret.
        assert f"CLAUDE_CODE_OAUTH_TOKEN={TOKEN}" in inspected["Config"]["Env"]
        assert TOKEN not in json.dumps(inspected["Args"]) and RUN_TOKEN not in json.dumps(inspected["Args"])
        assert inspected["HostConfig"]["CapDrop"] == ["ALL"]
        assert list(inspected["NetworkSettings"]["Networks"]) == [network]
        async with asyncio.timeout(60):
            while (state := await host.state(run.id)).running:
                await asyncio.sleep(0.5)
        assert state.exit_code == 7, "the runner did not find its secrets"
        # Once it ended, nothing of it is left for `docker inspect` to read: no container, no volume.
        for container in (name, f"{name}-agent"):
            assert _docker("inspect", container).returncode != 0, f"{container} is still there"
        for volume in (f"{name}-tree", f"{name}-exchange"):
            assert _docker("volume", "inspect", volume).returncode != 0, f"{volume} is still there"
    finally:
        await host.stop(run.id)
        _docker("rm", "--force", name, f"{name}-agent")
        _docker("volume", "rm", "--force", f"{name}-tree", f"{name}-exchange")
        _docker("network", "rm", network)
