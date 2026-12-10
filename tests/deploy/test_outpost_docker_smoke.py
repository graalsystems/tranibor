# SPDX-License-Identifier: Apache-2.0
"""OR-1210-outpost-docker: the outpost's compose file started for real against a door (ADR 0280).

The CI job `outpost-docker` builds the outpost's image from this commit, pushes it to a registry on the
runner (so that it has a digest, which `compose.yaml` requires) and runs this file; a skip there is a
failure. Elsewhere it runs when `TRANIBOR_OUTPOST_DOCKER_E2E=1` and `TRANIBOR_OUTPOST_DOCKER_REF` names
such an image, `<registry>/<name>:<tag>`, already pushed.

The door is the contract's fake (`tranibor_outpost.fakes.FakeDoor`, ADR 0005) served over HTTP by this
process; the container reaches it under a name Docker maps to the host. The shipped `compose.yaml` is used
as it is, with one override file beside it that changes two things only: where the image is pulled from (the
runner's registry instead of the release's) and that name of the door.

What it proves: `enrol` without a token says so and exits 1; with one it enrols, prints the fingerprint the
door recorded and sends the host name it was given; a second `enrol` does nothing; `up` starts the daemon
as uid 1000 on a read-only root filesystem with no capability; the pending instance is healthy by the
health check; once approved it keeps polling; `stop` ends it with code 0 within its grace.

What it does not prove: systemd driving it (no unit runs on a CI runner's systemd here), journald, a real
platform's door, TLS, a proxy, a tool call to an MCP server, the host's firewall.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from tranibor_contracts.outpost import FINGERPRINT_PATTERN
from tranibor_outpost.fakes import FakeDoor

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "outpost" / "compose.yaml"
IMAGE = os.environ.get("TRANIBOR_OUTPOST_DOCKER_REF", "")
#: The door's name inside the containers, mapped by Docker to the host this test serves it on.
DOOR_HOST = "door.outpost-smoke.test"
HOSTNAME = "smoke-host"
FINGERPRINT = re.compile(FINGERPRINT_PATTERN.strip("^$"))

pytestmark = pytest.mark.skipif(
    os.environ.get("TRANIBOR_OUTPOST_DOCKER_E2E") != "1" or not IMAGE or shutil.which("docker") is None,
    reason="the outpost on Docker: TRANIBOR_OUTPOST_DOCKER_E2E=1, TRANIBOR_OUTPOST_DOCKER_REF and Docker",
)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("0.0.0.0", 0))  # the container reaches the door through the host's bridge
        port: int = probe.getsockname()[1]
    return port


class ServedDoor:
    """The fake door over HTTP on every address of the host, in a thread with its own event loop."""

    def __init__(self, door: FakeDoor, port: int) -> None:
        import uvicorn

        self.door = door
        self.loop = asyncio.new_event_loop()
        config = uvicorn.Config(door, host="0.0.0.0", port=port, lifespan="off", log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(
            target=self.loop.run_until_complete, args=(self.server.serve(),), daemon=True
        )
        self.thread.start()
        deadline = time.monotonic() + 15
        while not self.server.started:
            assert time.monotonic() < deadline, "the door did not start"
            time.sleep(0.05)

    def call[Result](self, function: Callable[[], Result]) -> Result:
        """Runs `function` on the door's loop, where its state lives."""

        async def inside() -> Result:
            return function()

        return asyncio.run_coroutine_threadsafe(inside(), self.loop).result(timeout=10)

    def close(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)


class Outpost:
    """The bundle in a directory of its own, and `docker compose` on it under a project of its own."""

    def __init__(self, root: Path, door: FakeDoor) -> None:
        repository, _, tag = IMAGE.rpartition(":")
        digest = _repo_digest(IMAGE)
        self.root = root
        self.project = f"outpost-smoke-{uuid.uuid4().hex[:8]}"
        shutil.copy(COMPOSE, root / "compose.yaml")
        (root / "credentials").mkdir(mode=0o755)
        (root / "credentials").chmod(0o755)
        policy = {
            "control_plane": door.origin,
            "door_keys": [door.public_key],
            "endpoints": {},
            "audit": {"file": "/var/lib/tranibor-outpost/audit/audit.jsonl"},
        }
        (root / "policy.yaml").write_text(yaml.safe_dump(policy), encoding="utf-8")
        (root / "policy.yaml").chmod(0o644)
        # Two changes, no more: the runner's registry instead of the release's, and the door's name.
        override = {
            "services": {
                name: {
                    "image": f"{repository}:${{TRANIBOR_VERSION}}@${{TRANIBOR_OUTPOST_DIGEST}}",
                    "extra_hosts": [f"{DOOR_HOST}:host-gateway"],
                }
                for name in ("enrol", "outpost")
            }
        }
        (root / "compose.override.yaml").write_text(yaml.safe_dump(override), encoding="utf-8")
        self.environment = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": os.environ.get("HOME", str(root)),
            "TRANIBOR_VERSION": tag,
            "TRANIBOR_OUTPOST_DIGEST": digest,
            "TRANIBOR_OUTPOST_HOSTNAME": HOSTNAME,
        }
        for name in ("DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CONTEXT"):
            if name in os.environ:
                self.environment[name] = os.environ[name]

    def compose(self, *arguments: str, timeout: float = 300, **more: str) -> subprocess.CompletedProcess[str]:
        files = ["-f", str(self.root / "compose.yaml"), "-f", str(self.root / "compose.override.yaml")]
        return subprocess.run(
            ["docker", "compose", "-p", self.project, *files, *arguments],
            capture_output=True, text=True, check=False, timeout=timeout,
            env={**self.environment, **more}, cwd=self.root,
        )  # fmt: skip

    def container(self) -> dict[str, Any]:
        found = self.compose("ps", "--all", "--format", "json", "outpost")
        assert found.returncode == 0, found.stderr
        lines = [json.loads(line) for line in found.stdout.splitlines() if line.strip()]
        (entry,) = lines if lines and isinstance(lines[0], dict) else json.loads(found.stdout)
        inspected = subprocess.run(
            ["docker", "inspect", entry["ID"]],
            capture_output=True,
            text=True,
            check=True,
            env=self.environment,
        )
        (document,) = json.loads(inspected.stdout)
        return dict(document)

    def logs(self) -> str:
        return self.compose("logs", "--no-color", "--no-log-prefix", "outpost").stdout


def _repo_digest(image: str) -> str:
    """The digest the registry gave `image` when it was pushed: what the compose file pins."""
    pulled = subprocess.run(["docker", "pull", "-q", image], capture_output=True, text=True, check=False)
    assert pulled.returncode == 0, f"{image} cannot be pulled: {pulled.stderr}"
    inspected = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image],
        capture_output=True,
        text=True,
        check=True,
    )
    repository = image.rpartition(":")[0]
    digests = [d for d in json.loads(inspected.stdout) if d.startswith(f"{repository}@")]
    assert digests, f"{image} has no digest from {repository}: push it to a registry first"
    return str(digests[0].rpartition("@")[2])


@pytest.fixture
def served(tmp_path: Path) -> Iterator[tuple[ServedDoor, Outpost]]:
    port = _free_port()
    door = FakeDoor(origin=f"http://{DOOR_HOST}:{port}")
    served = ServedDoor(door, port)
    outpost = Outpost(tmp_path, door)
    try:
        yield served, outpost
    finally:
        if os.environ.get("TRANIBOR_OUTPOST_DOCKER_KEEP") != "1":
            outpost.compose("--profile", "enrol", "down", "--volumes", "--remove-orphans", timeout=120)
        served.close()


def _until(condition: Callable[[], bool], timeout_s: float, what: str) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        assert time.monotonic() < deadline, what
        time.sleep(1)


def test_the_compose_file_enrols_once_runs_the_daemon_and_stops_it_within_its_grace(
    served: tuple[ServedDoor, Outpost],
) -> None:
    door_server, outpost = served
    door = door_server.door

    # Without a token: it says what to do, and enrols nothing.
    missing = outpost.compose("run", "--rm", "enrol")
    assert missing.returncode == 1, missing.stdout + missing.stderr
    assert "no enrolment token was given" in missing.stderr
    assert door_server.call(lambda: len(door.instances)) == 0

    # With one, from the environment of the command: the fingerprint printed is the one the door holds.
    token = door_server.call(door.enrolment_token)
    enrolled = outpost.compose("run", "--rm", "enrol", TRANIBOR_OUTPOST_ENROLMENT_TOKEN=token)
    assert enrolled.returncode == 0, enrolled.stdout + enrolled.stderr
    (printed,) = FINGERPRINT.findall(enrolled.stdout)
    (instance,) = door_server.call(lambda: list(door.instances.values()))
    assert instance.fingerprint == printed and instance.status == "pending"
    assert instance.facts["hostname"] == HOSTNAME
    assert token not in enrolled.stdout + enrolled.stderr

    # Once: a second start enrols nothing, with or without a token.
    again = outpost.compose("run", "--rm", "enrol", TRANIBOR_OUTPOST_ENROLMENT_TOKEN="spent")
    assert again.returncode == 0, again.stdout + again.stderr
    assert "already enrolled, nothing to do" in again.stdout
    assert door_server.call(lambda: len(door.instances)) == 1

    # Then it runs, locked down, and the pending instance is healthy: the door answers it.
    started = outpost.compose("up", "--detach", "outpost")
    assert started.returncode == 0, started.stdout + started.stderr
    container = outpost.container()
    assert container["Config"]["User"] == "1000:1000"
    assert container["HostConfig"]["ReadonlyRootfs"] is True
    assert container["HostConfig"]["CapDrop"] == ["ALL"]
    assert not container["HostConfig"].get("PortBindings")
    _until(lambda: door_server.call(lambda: door.polls) >= 1, 60, "the daemon never polled the door")
    _until(
        lambda: outpost.container()["State"].get("Health", {}).get("Status") == "healthy",
        90,
        f"the container never became healthy: {outpost.logs()[-2000:]}",
    )

    # A person approves it against the fingerprint: it keeps polling, now served.
    door_server.call(lambda: door.approve(instance.id, printed))
    polls = door_server.call(lambda: door.polls)
    _until(lambda: door_server.call(lambda: door.polls) > polls, 60, "the approved daemon stopped polling")

    # Stopped: within the container's grace, and by the daemon's own way out (code 0).
    began = time.monotonic()
    stopped = outpost.compose("stop", "outpost", timeout=120)
    assert stopped.returncode == 0, stopped.stderr
    assert time.monotonic() - began < 30
    state = outpost.container()["State"]
    assert state["ExitCode"] == 0, outpost.logs()[-2000:]
    events = [json.loads(line).get("event") for line in outpost.logs().splitlines() if line.startswith("{")]
    assert "outpost.started" in events and "outpost.stopped" in events
