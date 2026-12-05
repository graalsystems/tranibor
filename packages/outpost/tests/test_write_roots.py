# SPDX-License-Identifier: Apache-2.0
"""S89-52: `runs.write_roots` of the machine's policy: what it accepts and how a native runner gets it."""

from __future__ import annotations

import asyncio
import json
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
import structlog.testing
import yaml
from tranibor_contracts import schemas_dir
from tranibor_contracts.outpost import OutpostRun
from tranibor_outpost import cli
from tranibor_outpost import policy as policies
from tranibor_outpost.runhost_native import WRITE_ROOTS_VARIABLE, NativeRunHost
from tranibor_outpost.secrets import VendorSecrets, child_environment
from tranibor_outpost.settings import Settings

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the native mode is POSIX-only")

KEY = yaml.safe_load((schemas_dir() / "examples" / "outpost-policy.example.yaml").read_text())["door_keys"][0]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "people" / "vincent"
    path.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(path))
    monkeypatch.setattr(policies.sys, "platform", "linux")
    return path


def _document(tmp_path: Path, **runs: Any) -> dict[str, Any]:
    return {
        "control_plane": "https://door.example.net",
        "door_keys": [KEY],
        "endpoints": {},
        "runs": {"enabled": True, "mode": "native", **runs},
        "audit": {"file": str(tmp_path / "audit.jsonl")},
    }


def _faults(tmp_path: Path, **runs: Any) -> list[str]:
    return policies.faults_of(_document(tmp_path, **runs))


def test_a_native_policy_names_the_folders_it_lets_a_run_write(home: Path, tmp_path: Path) -> None:
    roots = [str(home / "notes"), str(tmp_path / "export")]
    policy = policies.parse(yaml.safe_dump(_document(tmp_path, write_roots=roots)), tmp_path / "p.yaml")
    assert policy.runs is not None and policy.runs.write_roots == roots
    assert policies.parse(yaml.safe_dump(_document(tmp_path)), tmp_path / "p.yaml").runs.write_roots == []  # type: ignore[union-attr]


def test_home_itself_is_refused_with_what_to_name_instead(home: Path, tmp_path: Path) -> None:
    link = tmp_path / "shortcut"
    link.symlink_to(home)
    for root in (str(home), str(link), str(home.parent), "/"):
        faults = _faults(tmp_path, write_roots=[root])
        (fault,) = [f for f in faults if f.startswith("runs.write_roots")]
        assert "home" in fault.lower(), (root, fault)


def test_a_relative_folder_is_not_a_folder_of_the_machine(home: Path, tmp_path: Path) -> None:
    assert _faults(tmp_path, write_roots=["notes"])


def test_docker_mode_needs_declared_mounts_and_a_write_root_is_not_one(home: Path, tmp_path: Path) -> None:
    faults = _faults(tmp_path, mode="docker", write_roots=[str(home / "notes")])
    (fault,) = [f for f in faults if f.startswith("runs.write_roots")]
    assert "docker" in fault and "mount" in fault


def test_the_contract_bounds_the_list(tmp_path: Path) -> None:
    assert _faults(tmp_path, write_roots=[f"/srv/{n}" for n in range(33)])
    assert _faults(tmp_path, write_roots=[""])


# ───────────────────────── how a native runner is handed them ─────────────────────────

RUNNER = """#!/bin/sh
printf '%s' "$TRANIBOR_RUNNER_WRITE_ROOTS" > "$(dirname "$0")/roots-$TRANIBOR_RUN_ID"
"""


def _offer(**env: str) -> OutpostRun:
    return OutpostRun.model_validate(
        {
            "id": "run-w-1",
            "kind": "stage_run",
            "run_id": "run-w-1",
            "api_url": "https://run.example.net",
            "run_token": "eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJydW4tbmF0aXZlLTEifQ." + "S" * 86,
            "env": {"TRANIBOR_ENV": "personal", **env},
            "credential": "subscription",
            "provider": "anthropic",
            "isolation": "process",
            "lease_s": 60,
            "max_minutes": 30,
        }
    )


def _host(tmp_path: Path, roots: tuple[str, ...]) -> NativeRunHost:
    runner = tmp_path / "bin" / "tranibor-runner"
    runner.parent.mkdir(parents=True, exist_ok=True)
    runner.write_text(RUNNER)
    runner.chmod(runner.stat().st_mode | stat.S_IEXEC)
    return NativeRunHost(directory=tmp_path / "native", command=[str(runner)], write_roots=roots)


def test_the_runner_is_handed_the_machine_s_roots_and_nothing_inherited_widens_them(tmp_path: Path) -> None:
    host = _host(tmp_path, ("/srv/notes",))
    run = _offer()
    inherited = {"TRANIBOR_RUNNER_WRITE_ROOTS": json.dumps(["/"])}
    environment = host.environment(
        run, {**child_environment(run, outpost="i", secrets=VendorSecrets(tmp_path / "s", None)), **inherited}
    )
    assert json.loads(environment[WRITE_ROOTS_VARIABLE]) == ["/srv/notes"]
    assert json.loads(_host(tmp_path / "y", ()).environment(run, inherited)[WRITE_ROOTS_VARIABLE]) == []


def test_an_offer_cannot_carry_a_root(tmp_path: Path) -> None:
    """The platform writes the offer's `env`, and only a short list of names reaches the runner."""
    run = _offer(TRANIBOR_RUNNER_WRITE_ROOTS=json.dumps(["/"]))
    environment = child_environment(run, outpost="i", secrets=VendorSecrets(tmp_path / "s", None))
    assert "TRANIBOR_RUNNER_WRITE_ROOTS" not in environment


def test_the_daemon_hands_its_native_host_the_roots_of_the_policy(tmp_path: Path) -> None:
    """The one link between the policy and the host: `_serve` builds the host through it."""
    policy = policies.parse(
        yaml.safe_dump(_document(tmp_path, write_roots=["/srv/notes", "/srv/export"])), tmp_path / "p.yaml"
    )
    asked = policy.runs
    assert asked is not None
    host = cli.native_host(Settings(policy=tmp_path / "p.yaml", state_dir=tmp_path / "state"), asked)
    assert host.write_roots == ("/srv/notes", "/srv/export")


async def test_the_host_journals_the_roots_it_hands_the_runner(tmp_path: Path) -> None:
    host = _host(tmp_path, ("/srv/notes",))
    run = _offer()
    with structlog.testing.capture_logs() as logs:
        await host.start(run, {})
    [accepted] = [e for e in logs if e["event"] == "agent_isolation.none_accepted"]
    assert accepted["write_roots"] == ["/srv/notes"]
    await asyncio.sleep(0.3)


# ───────────────────────── what the daemon keeps for itself ─────────────────────────


def _protected_faults(tmp_path: Path, root: str, state: Path) -> list[str]:
    text = yaml.safe_dump(_document(tmp_path, write_roots=[root]))
    try:
        policies.parse(text, tmp_path / "etc" / "policy.yaml", state)
    except policies.PolicyError as error:
        return [f for f in error.faults if f.startswith("runs.write_roots")]
    return []


def test_a_root_over_the_policy_file_or_its_folder_is_refused(home: Path, tmp_path: Path) -> None:
    state = tmp_path / "var" / "state"
    (tmp_path / "etc").mkdir()
    state.mkdir(parents=True)
    for root in (str(tmp_path / "etc"), str(tmp_path / "etc" / "policy.yaml"), str(tmp_path)):
        assert _protected_faults(tmp_path, root, state), root


def test_a_root_that_is_or_holds_or_lies_in_the_state_directory_is_refused(
    home: Path, tmp_path: Path
) -> None:
    state = tmp_path / "var" / "state"
    (state / "native").mkdir(parents=True)
    for root in (str(state), str(state / "native"), str(state.parent)):
        assert _protected_faults(tmp_path, root, state), root
    link = tmp_path / "shortcut"
    link.symlink_to(state)
    assert _protected_faults(tmp_path, str(link), state)
    assert not _protected_faults(tmp_path, str(tmp_path / "export"), state)
    assert not _protected_faults(tmp_path, str(tmp_path / "var" / "other"), state)
