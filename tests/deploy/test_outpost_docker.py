# SPDX-License-Identifier: Apache-2.0
"""OR-1210-outpost-docker: an outpost on Docker without Kubernetes, `deploy/outpost/` (ADR 0280).

What these tests hold by reading the files, and by asking `docker compose config` and `systemd-analyze
verify` when the machine has them (a CI runner has both). Starting the container against a door is
`test_outpost_docker_smoke.py`, which the CI job `outpost-docker` runs.

- the image is the release's, named from the publishing identity, by its version AND its digest, both
  required variables `outpost.env` holds;
- the container is locked down as the chart's pod is: uid 1000, read-only root filesystem, no capability,
  no new privileges, no port, no host network, no Docker socket; its only writable volume is the state,
  which the image creates for uid 1000 alone, and the policy and the credentials are mounted read-only;
- the enrolment token reaches the `enrol` service alone, from the environment, and is written nowhere;
  `enrol` skips an instance that has an identity, by the file the daemon writes at enrolment;
- the stop waits longer than the daemon's grace, and the health check is a command the daemon has;
- the unit enrols then runs the same compose file, keeps the token out of itself, restarts after a failure
  but never after the exit codes a restart does not mend, and stops within its own timeout.
"""

from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import typer.main
import yaml
from tranibor_core.publishing import PUBLISHING
from tranibor_outpost.cli import CANNOT_START, app
from tranibor_outpost.daemon import Exit
from tranibor_outpost.identity import ENROLMENT_FILE

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "deploy" / "outpost"
COMPOSE = BUNDLE / "compose.yaml"
UNIT = BUNDLE / "tranibor-outpost.service"
ENV_EXAMPLE = BUNDLE / "outpost.env.example"
DOCKERFILE = (ROOT / "docker" / "outpost.Dockerfile").read_text(encoding="utf-8")
#: Where the unit expects the compose file and its files (`docs/outpost-operator.md`).
DIRECTORY = "/etc/tranibor-outpost"
STATE = "/var/lib/tranibor-outpost"
POLICY = "/etc/tranibor-outpost/policy.yaml"
TOKEN = "TRANIBOR_OUTPOST_ENROLMENT_TOKEN"


@functools.cache
def _compose() -> dict[str, Any]:
    document: dict[str, Any] = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return document


def _services() -> dict[str, dict[str, Any]]:
    services: dict[str, dict[str, Any]] = _compose()["services"]
    return services


def _seconds(duration: str) -> float:
    found = re.fullmatch(r"(\d+)(s|min|m)?", duration.strip())
    assert found, f"not a duration this test reads: {duration}"
    return float(found.group(1)) * (60 if found.group(2) in ("m", "min") else 1)


def _unit() -> dict[str, dict[str, list[str]]]:
    """The unit's sections, each key with every value it was given (systemd allows a key more than once)."""
    sections: dict[str, dict[str, list[str]]] = {}
    current: dict[str, list[str]] | None = None
    for raw in UNIT.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1], {})
            continue
        assert current is not None, f"a line before any section: {raw}"
        key, _, value = line.partition("=")
        current.setdefault(key.strip(), []).append(value.strip())
    return sections


def _daemon_option_default(command: str, option: str) -> Any:
    group: Any = typer.main.get_command(app)
    (found,) = [p for p in group.commands[command].params if option in getattr(p, "opts", [])]
    return found.default


def test_the_image_is_the_release_s_by_its_version_and_its_digest() -> None:
    declared = _compose()["x-release-env"]
    assert declared == ["TRANIBOR_VERSION", "TRANIBOR_OUTPOST_DIGEST"]
    pattern = re.compile(
        re.escape(PUBLISHING.image_name("outpost"))
        + r":\$\{TRANIBOR_VERSION:\?[^}]+\}@\$\{TRANIBOR_OUTPOST_DIGEST:\?[^}]+\}"
    )
    for name, service in _services().items():
        assert pattern.fullmatch(service["image"]), f"{name}: {service['image']}"
        assert "build" not in service, f"{name}: an operator pulls the release, nothing is built"
    # The example names exactly what the compose file requires, and no secret.
    example = [
        line.split("=", 1)[0]
        for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]
    assert example == declared


@pytest.mark.parametrize("name", ["enrol", "outpost"])
def test_each_container_is_locked_down(name: str) -> None:
    service = _services()[name]
    assert service["user"] == "1000:1000"
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in service["security_opt"]
    for refused in ("ports", "expose", "privileged", "cap_add", "network_mode", "pid", "ipc", "devices"):
        assert refused not in service, f"{name}: `{refused}`"
    assert "env_file" not in service, f"{name}: nothing reaches the container that this file does not name"


@pytest.mark.parametrize("name", ["enrol", "outpost"])
def test_the_state_is_the_only_writable_place_and_the_image_gives_it_to_uid_1000_alone(name: str) -> None:
    service = _services()[name]
    assert service["environment"]["TRANIBOR_OUTPOST_STATE_DIR"] == STATE
    assert service["environment"]["TRANIBOR_OUTPOST_POLICY"] == POLICY
    writable = [v for v in service["volumes"] if not v.get("read_only")]
    assert writable == [{"type": "volume", "source": "state", "target": STATE}]
    assert "state" in _compose()["volumes"]
    # A named volume takes the ownership of the image's directory at its first mount.
    assert f"install -d -o 1000 -g 1000 -m 0700 {STATE}" in DOCKERFILE
    binds = {v["target"]: v for v in service["volumes"] if v["type"] == "bind"}
    assert set(binds) == {POLICY, f"{DIRECTORY}/credentials"}
    assert all(bind["read_only"] is True for bind in binds.values())
    assert not any("docker.sock" in str(v) for v in service["volumes"])
    assert set(service["tmpfs"]) == {"/tmp:size=16m,mode=1777"}


def test_the_token_reaches_the_enrolment_alone_from_the_environment() -> None:
    enrol, outpost = _services()["enrol"], _services()["outpost"]
    assert enrol["environment"][TOKEN] == "${" + TOKEN + ":-}"
    assert TOKEN not in outpost["environment"]
    assert enrol["profiles"] == ["enrol"], "`up` never starts the enrolment"
    assert enrol["restart"] == "no"
    # Nothing that looks like a token is written in the bundle.
    for path in (COMPOSE, UNIT, ENV_EXAMPLE):
        text = path.read_text(encoding="utf-8")
        assert not re.search(rf"{TOKEN}=[^<\s]", text), f"{path.name} holds a token"


def test_the_enrolment_skips_an_instance_that_has_an_identity_by_the_daemon_s_own_file() -> None:
    entrypoint = _services()["enrol"]["entrypoint"]
    assert entrypoint[:4] == ["/usr/bin/tini", "--", "/bin/sh", "-c"] and len(entrypoint) == 5
    script = entrypoint[4]
    # `$$` is compose's escape for a `$` the shell reads.
    assert f'"$${{TRANIBOR_OUTPOST_STATE_DIR}}/identity/{ENROLMENT_FILE}"' in script
    assert script.rstrip().endswith("exec tranibor-outpost enrol")
    assert "--token" not in script, "the daemon reads the token from its environment, never a command line"


def test_the_daemon_stops_after_its_grace_and_its_health_is_a_command_it_has() -> None:
    outpost = _services()["outpost"]
    assert outpost["command"] == ["run"]
    assert _seconds(outpost["stop_grace_period"]) > float(_daemon_option_default("run", "--grace"))
    test = outpost["healthcheck"]["test"]
    assert test[:2] == ["CMD", "tranibor-outpost"]
    group: Any = typer.main.get_command(app)
    assert test[2] in group.commands, f"`tranibor-outpost {test[2]}` is not a command of the daemon"
    # A long poll waits 25 s, and the check allows more than one of them before it says unhealthy.
    assert float(_daemon_option_default("health", "--max-age")) > 25
    assert outpost["restart"] == "${TRANIBOR_OUTPOST_RESTART:-unless-stopped}"


def test_the_unit_enrols_then_runs_the_same_compose_file() -> None:
    service = _unit()["Service"]
    compose = f"/usr/bin/docker compose --file {DIRECTORY}/compose.yaml"
    assert service["WorkingDirectory"] == [DIRECTORY]
    # A refused enrolment does not stop the unit there: `run` then exits 2, which is not restarted.
    assert service["ExecStartPre"] == [f"-{compose} run --rm enrol"]
    (start,) = service["ExecStart"]
    assert start.startswith(f"{compose} up ")
    assert "--exit-code-from outpost" in start and start.endswith(" outpost")
    assert "--detach" not in start and " -d" not in start, "the unit supervises a process in the foreground"
    assert service["ExecStop"] == [f"{compose} stop outpost"]
    assert service["Type"] == ["simple"]


def test_the_unit_keeps_the_token_in_a_root_only_file_and_never_in_itself() -> None:
    service = _unit()["Service"]
    assert service["EnvironmentFile"] == [f"{DIRECTORY}/outpost.env", f"-{DIRECTORY}/enrolment.env"]
    assert not any(TOKEN in value for value in service.get("Environment", []))
    environment = dict(value.split("=", 1) for value in service["Environment"])
    # systemd restarts the daemon, not Docker beside it: two supervisors would fight over one container.
    assert environment["TRANIBOR_OUTPOST_RESTART"] == "no"
    assert environment["TRANIBOR_OUTPOST_HOSTNAME"] == "%H"


def test_the_unit_never_restarts_what_a_restart_does_not_mend() -> None:
    unit = _unit()
    service = unit["Service"]
    assert service["Restart"] == ["on-failure"]
    prevented = {int(code) for code in service["RestartPreventExitStatus"][0].split()}
    assert prevented == {CANNOT_START, int(Exit.UPGRADE_REQUIRED), int(Exit.REVOKED)}
    assert int(Exit.CANNOT_RECORD) not in prevented, "a disk freed again is mended by a restart"
    assert _seconds(service["TimeoutStopSec"][0]) > _seconds(_services()["outpost"]["stop_grace_period"])
    assert unit["Unit"]["Requires"] == ["docker.service"]
    assert "docker.service" in unit["Unit"]["After"][0]
    assert unit["Install"]["WantedBy"] == ["multi-user.target"]


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker absent")
def test_docker_compose_reads_the_file_and_refuses_it_without_the_release(tmp_path: Path) -> None:
    (tmp_path / "credentials").mkdir()
    (tmp_path / "policy.yaml").write_text("{}\n", encoding="utf-8")
    shutil.copy(COMPOSE, tmp_path / "compose.yaml")
    shutil.copy(ENV_EXAMPLE, tmp_path / "outpost.env")

    def config(*more: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["docker", "compose", "--project-directory", str(tmp_path), "-f", str(tmp_path / "compose.yaml"),
             *more, "config", "--format", "json"],
            capture_output=True, text=True, check=False, env={"PATH": "/usr/bin:/bin:/usr/local/bin"},
        )  # fmt: skip

    refused = config()
    assert refused.returncode != 0 and "TRANIBOR_VERSION" in refused.stderr
    read = config("--env-file", str(tmp_path / "outpost.env"), "--profile", "enrol")
    assert read.returncode == 0, read.stderr
    services = json.loads(read.stdout)["services"]
    assert set(services) == {"enrol", "outpost"}
    image = f"{PUBLISHING.image_name('outpost')}:0.0.0@sha256:{'0' * 64}"
    assert {service["image"] for service in services.values()} == {image}
    assert services["outpost"]["restart"] == "unless-stopped"
    assert services["enrol"]["environment"][TOKEN] == ""


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="systemd-analyze absent")
def test_systemd_analyze_verifies_the_unit(tmp_path: Path) -> None:
    if not Path("/usr/bin/docker").exists():
        pytest.skip("the unit runs /usr/bin/docker, which this machine does not have")
    shutil.copy(UNIT, tmp_path / UNIT.name)
    # The unit requires Docker's: a stand-in, so that a machine whose Docker has no unit can verify it.
    (tmp_path / "docker.service").write_text("[Unit]\nDescription=Docker\n[Service]\nExecStart=/bin/true\n")
    verified = subprocess.run(
        [
            "systemd-analyze",
            "verify",
            "--man=no",
            str(tmp_path / UNIT.name),
            str(tmp_path / "docker.service"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    said = [line for line in (verified.stdout + verified.stderr).splitlines() if UNIT.name in line]
    assert verified.returncode == 0 and not said, verified.stdout + verified.stderr
