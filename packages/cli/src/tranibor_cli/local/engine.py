# SPDX-License-Identifier: Apache-2.0
"""The container engine, by subprocess only (ADR 0243 §2): Docker Engine or Podman's Docker socket.

Every call is `docker compose …` (Compose v2) run as a child process with an argument list and no shell.
There is no Docker SDK here, and no server module: the CLI starts the installation and reads what Compose
says of it.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import bundle
from .paths import Layout, Settings


class LocalError(Exception):
    """Something the person can fix, said in one message; the command exits 1."""


@dataclass(frozen=True)
class Engine:
    docker: str
    kind: str  # "docker" | "podman"
    compose_version: str
    #: `DOCKER_HOST` to set for the calls, when only Podman's own socket answered.
    host: str | None = None


def run(
    argv: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    capture: bool = True,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """One child process. A program that is not there answers 127, as a shell does, never an exception."""
    try:
        return subprocess.run(  # noqa: S603 - an argument list, no shell; the programs are docker and cosign
            list(argv),
            check=False,
            capture_output=capture,
            text=True,
            env=dict(env) if env is not None else None,
            timeout=timeout,
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(list(argv), 127, "", f"{argv[0]}: not found")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(list(argv), 124, "", f"{argv[0]}: timed out")


def _podman_socket() -> str | None:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    candidates = [Path(runtime) / "podman" / "podman.sock"] if runtime else []
    candidates.append(Path("/run/podman/podman.sock"))
    return next((f"unix://{c}" for c in candidates if c.exists()), None)


def find() -> Engine:
    """The engine that answers, or a `LocalError` saying what is missing (`doctor` shows the same words)."""
    docker = shutil.which("docker")
    if docker is None:
        raise LocalError(
            "no container engine: `docker` is not on the PATH. Install Docker Engine, or Podman with its "
            "Docker-compatible socket (`systemctl --user enable --now podman.socket`)."
        )
    compose = run([docker, "compose", "version", "--short"])
    if compose.returncode != 0:
        if shutil.which("docker-compose"):
            raise LocalError(
                "only Compose v1 (`docker-compose`) was found: Compose v2 (`docker compose`) is required."
            )
        raise LocalError("`docker compose` (Compose v2) is not installed: install the Compose plugin.")
    version = compose.stdout.strip().lstrip("v")
    found = re.match(r"(\d+)\.", version)
    if found is None or int(found.group(1)) < 2:
        raise LocalError(f"Compose {version or '?'} found: Compose v2 is required.")
    host: str | None = None
    answer = run([docker, "version", "--format", "{{json .}}"])
    if answer.returncode != 0 and not os.environ.get("DOCKER_HOST") and (socket := _podman_socket()):
        host = socket
        answer = run([docker, "version", "--format", "{{json .}}"], env={**os.environ, "DOCKER_HOST": host})
    if answer.returncode != 0:
        raise LocalError("the container engine does not answer: start Docker, or Podman's socket.")
    kind = "podman" if "podman" in answer.stdout.lower() else "docker"
    return Engine(docker=docker, kind=kind, compose_version=version, host=host)


def environment(layout: Layout, settings: Settings, engine: Engine | None = None) -> dict[str, str]:
    """What compose is given as its environment: the person's own, minus every variable the bundle names.

    Compose reads a shell variable before an env file, so a `TRANIBOR_*` of another installation, or a
    provider key exported for something else, would win over `secrets.env`. None reaches it: the bundle's
    variables come from the two files and from the three below, which `up` sets itself. Nor does any
    `COMPOSE_*` (`COMPOSE_PROFILES` would start the runner, which mounts the Docker socket;
    `COMPOSE_PROJECT_NAME` would rename the project): the bundle's own `name:` and its profiles decide.
    """
    named = bundle.referenced_variables()
    env = {
        k: v for k, v in os.environ.items() if k not in named and not k.startswith(("TRANIBOR_", "COMPOSE_"))
    }
    if engine and engine.host:
        env["DOCKER_HOST"] = engine.host
    env.update(own_variables(layout, settings))
    return env


def own_variables(layout: Layout, settings: Settings) -> dict[str, str]:
    """The variables `up` sets itself (the data directory, what `init` was told), checked like the files."""
    return {
        "TRANIBOR_DATA_DIR": str(layout.root),
        "TRANIBOR_OWNER_EMAIL": settings.owner_email,
        "TRANIBOR_LOOPBACK_PORT": str(settings.loopback_port),
    }


def compose_args(engine: Engine, layout: Layout) -> list[str]:
    """The arguments before the verb, for `up`, `down`, `ps` and `logs` alike: the bundle written under the
    data directory, `secrets.env` first and `release.env` second (`x-release-env`)."""
    return [
        engine.docker,
        "compose",
        "-f",
        str(layout.compose_file),
        "--env-file",
        str(layout.secrets_env),
        "--env-file",
        str(layout.release_env),
    ]
