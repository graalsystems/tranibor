# SPDX-License-Identifier: Apache-2.0
"""S89-52: the folders a native run may write beyond its own are named on the machine (ADR 0262, ADR 0094).

`runs.write_roots` of the machine's policy reaches the runner as `TRANIBOR_RUNNER_WRITE_ROOTS` (set by the
daemon alone) and becomes Landlock write rules of the agent's process. Where the kernel has no Landlock
(macOS, an old kernel, gVisor) the roots are journaled as not enforced; the user's home itself is never a
root, whatever names it; and nothing the run's plan or the stage carries adds one.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_core.write_roots import write_root_fault
from tranibor_runner import confine
from tranibor_runner.config import RunnerSettings
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner
from tranibor_runner.workspace import agent_home

from .conftest import FakeInternalClient, agent_script, valid_result

needs_landlock = pytest.mark.skipif(confine.landlock_abi() < 1, reason="no Landlock in this kernel")


@pytest.fixture
def folders() -> Iterator[tuple[Path, Path]]:
    """Two directories outside the temporary directory: the one the machine names, and another."""
    base = Path.cwd()
    if str(base).startswith(tempfile.gettempdir()):
        pytest.skip("the working directory is under the temporary directory")
    named = Path(tempfile.mkdtemp(prefix=".named-", dir=base))
    other = Path(tempfile.mkdtemp(prefix=".other-", dir=base))
    try:
        yield named, other
    finally:
        shutil.rmtree(named, ignore_errors=True)
        shutil.rmtree(other, ignore_errors=True)


@pytest.fixture
def own_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    own = tmp_path / "tmp"
    own.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(own))


async def _run(
    stage_input: StageInput, settings: Any, turn: dict[str, Any]
) -> tuple[Any, FakeInternalClient]:
    agent_script({"turns": [{**turn, "result": valid_result()}]}, stage_input, settings.workspace)
    client = FakeInternalClient(stage_input)
    outcome = await Runner(settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    return outcome, client


def _confinement_event(client: FakeInternalClient) -> dict[str, Any]:
    [event] = [e["payload"] for e in client.events if e["type"] == "agent.confinement"]
    return event


# ───────────────────────── the runner reads the roots from its own environment only ─────────────────────────


def test_the_roots_are_read_from_the_runner_s_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_RUNNER_WRITE_ROOTS", json.dumps(["/srv/notes", "/srv/export"]))
    settings = RunnerSettings(run_id="r", api_url="http://x", run_token="t")
    assert settings.write_roots == ["/srv/notes", "/srv/export"]
    monkeypatch.delenv("TRANIBOR_RUNNER_WRITE_ROOTS")
    assert RunnerSettings(run_id="r", api_url="http://x", run_token="t").write_roots == []


# ───────────────────────── the kernel ─────────────────────────


@needs_landlock
@pytest.mark.usefixtures("own_tmp")
async def test_a_named_folder_is_writable_by_the_agent_and_its_sibling_is_not(
    stage_input: StageInput, runner_settings: Any, folders: tuple[Path, Path]
) -> None:
    """The named test: without the setting the agent's write to the named folder is refused by the kernel;
    with it that write goes through and a folder nobody named stays refused."""
    named, other = folders
    runner_settings.write_roots = [str(named)]
    unasked = [{"write": str(named / "note.md")}, {"write": str(other / "note.md")}]
    outcome, client = await _run(stage_input, runner_settings, {"unasked": unasked})
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert json.loads((agent_home(stage_input) / "unasked.json").read_text()) == ["ok", "PermissionError"]
    assert (named / "note.md").read_text() == "unasked\n"
    assert not (other / "note.md").exists()
    event = _confinement_event(client)
    assert event["local_write_roots"] == [str(named)] and event["local_write_roots_enforced"] is True


@needs_landlock
@pytest.mark.usefixtures("own_tmp")
async def test_with_no_named_folder_the_agent_writes_only_where_it_always_did(
    stage_input: StageInput, runner_settings: Any, folders: tuple[Path, Path]
) -> None:
    named, _ = folders
    outcome, client = await _run(stage_input, runner_settings, {"unasked": [{"write": str(named / "n.md")}]})
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert json.loads((agent_home(stage_input) / "unasked.json").read_text()) == ["PermissionError"]
    assert _confinement_event(client)["local_write_roots"] == []


@needs_landlock
@pytest.mark.usefixtures("own_tmp")
async def test_what_the_stage_carries_never_names_a_root(
    stage_input: StageInput, runner_settings: Any, folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The platform cannot widen: the stage's launch environment never reaches the setting."""
    named, _ = folders
    stage_input.agent.launch.env["TRANIBOR_RUNNER_WRITE_ROOTS"] = json.dumps([str(named)])
    outcome, client = await _run(stage_input, runner_settings, {"unasked": [{"write": str(named / "n.md")}]})
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert json.loads((agent_home(stage_input) / "unasked.json").read_text()) == ["PermissionError"]
    assert _confinement_event(client)["local_write_roots"] == []


# ───────────────────────── where there is no Landlock ─────────────────────────


@pytest.mark.usefixtures("own_tmp")
async def test_without_landlock_the_roots_are_journaled_as_not_enforced(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch, folders: tuple[Path, Path]
) -> None:
    """macOS has no Landlock: `best_effort` starts the agent and says that the roots hold nothing."""
    named, _ = folders
    monkeypatch.setattr(confine, "landlock_abi", lambda: 0)
    runner_settings.write_roots = [str(named)]
    outcome, client = await _run(stage_input, runner_settings, {})
    assert outcome.exit_code is Exit.OK, outcome.detail
    event = _confinement_event(client)
    assert event["local_write_roots"] == [str(named)]
    assert event["local_write_roots_enforced"] is False and event["files"] is False


@pytest.mark.usefixtures("own_tmp")
async def test_with_confinement_off_the_roots_are_journaled_as_not_enforced(
    stage_input: StageInput, runner_settings: Any, folders: tuple[Path, Path]
) -> None:
    named, _ = folders
    runner_settings.confinement = "off"
    runner_settings.write_roots = [str(named)]
    outcome, client = await _run(stage_input, runner_settings, {})
    assert outcome.exit_code is Exit.OK, outcome.detail
    event = _confinement_event(client)
    assert event["local_write_roots"] == [str(named)] and event["local_write_roots_enforced"] is False


def test_the_kernel_of_macos_has_no_landlock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    assert confine.landlock_abi() == 0
    report = confine.assess(confine.Confinement("best_effort", ("/w",), local_roots=("/srv/n",)), 0)
    assert report.to_event()["local_write_roots"] == ["/srv/n"]
    assert report.to_event()["local_write_roots_enforced"] is False


@pytest.mark.usefixtures("own_tmp")
async def test_enforce_without_landlock_does_not_start_an_agent_that_was_promised_a_root(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch, folders: tuple[Path, Path]
) -> None:
    named, _ = folders
    monkeypatch.setattr(confine, "landlock_abi", lambda: 0)
    runner_settings.confinement = "enforce"
    runner_settings.write_roots = [str(named)]
    outcome, _ = await _run(stage_input, runner_settings, {})
    assert outcome.exit_code is Exit.CONFINEMENT_UNAVAILABLE


# ───────────────────────── HOME itself ─────────────────────────


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "people" / "vincent"
    path.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(path))
    return path


def test_home_itself_a_link_to_it_and_what_holds_it_are_refused(home: Path, tmp_path: Path) -> None:
    link = tmp_path / "shortcut"
    link.symlink_to(home)
    for root in (str(home), f"{home}/", f"{home}/../vincent", str(link), str(home.parent), "/"):
        assert write_root_fault(root, str(home)), root
    # A home that is itself a link (`/home/u` -> `/data/u`): the real folder, the link and its parent.
    real = tmp_path / "data" / "u"
    real.mkdir(parents=True)
    linked_home = tmp_path / "homes" / "u"
    linked_home.parent.mkdir()
    linked_home.symlink_to(real)
    for root in (str(real), str(linked_home), str(real.parent), str(tmp_path)):
        assert write_root_fault(root, str(linked_home)), root
    assert write_root_fault(str(real / "notes"), str(linked_home)) is None
    assert write_root_fault("relative/notes", str(home)) is not None
    assert write_root_fault(str(home / "notes"), str(home)) is None
    assert write_root_fault(str(tmp_path / "elsewhere"), str(home)) is None


@pytest.mark.usefixtures("own_tmp")
@pytest.mark.parametrize("which", ["home", "link", "parent"])
async def test_a_root_that_is_home_does_not_start_the_agent(
    stage_input: StageInput, runner_settings: Any, home: Path, tmp_path: Path, which: str
) -> None:
    link = tmp_path / "shortcut"
    link.symlink_to(home)
    runner_settings.write_roots = [{"home": str(home), "link": str(link), "parent": str(home.parent)}[which]]
    outcome, client = await _run(stage_input, runner_settings, {})
    assert outcome.exit_code is Exit.CONFINEMENT_UNAVAILABLE
    [failed] = [e["payload"] for e in client.events if e["type"] == "run.failed"]
    assert failed["phase"] == "confinement" and "home" in failed["error"].lower()
    assert client.results == []
    assert os.path.isdir(home)


@pytest.mark.usefixtures("own_tmp")
async def test_a_root_that_is_not_there_does_not_start_the_agent(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path
) -> None:
    """A rule cannot be made on a missing folder, and the journal would still say that it is enforced."""
    runner_settings.write_roots = [str(tmp_path / "nowhere")]
    outcome, client = await _run(stage_input, runner_settings, {})
    assert outcome.exit_code is Exit.CONFINEMENT_UNAVAILABLE
    [failed] = [e["payload"] for e in client.events if e["type"] == "run.failed"]
    assert failed["phase"] == "confinement" and "nowhere" in failed["error"]
    assert client.results == []
    assert not [e for e in client.events if e["type"] == "agent.confinement"]
