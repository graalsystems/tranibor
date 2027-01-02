# SPDX-License-Identifier: Apache-2.0
"""ADR 0400: a step that changed no file runs the repository's commands only when a guarantee reads them.

Measured on an operator's production instance on 2026-12-22: a review that wrote nothing ran 1 960 tests
no guarantee of its transition read, and so did the triage, the specification, the plan, the security
review and the check of the deployment: about six minutes each, on a change of two lines.

Not proved here: the time saved on a real repository, and a step run by a prompt, a job or a hosted
agent, whose checks are unchanged.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_contracts.delivery import Commands, ScopeMember
from tranibor_runner import dod

from .conftest import valid_result
from .test_runner_flow import execute

#: A command that leaves a trace when it runs, and is green.
RAN = "touch ../ran-{name}; echo '3 passed'"
WROTE = {"writes": [{"path": "src/orders.py", "content": "x = 1\n"}], "result": valid_result("coded")}
READ = {"messages": ["read"], "result": valid_result("reviewed")}


def _commands(stage_input: StageInput) -> None:
    stage_input.delivery.commands = Commands(  # type: ignore[union-attr]
        test=RAN.format(name="tests"), lint=RAN.format(name="lint"), typecheck="-"
    )
    stage_input.project.fact_commands = {"reviewed": "true"}


def _ran(settings: Any) -> set[str]:
    return {path.name for path in settings.workspace.parent.glob("ran-*")} | {
        path.name for path in settings.workspace.glob("ran-*")
    }


async def test_an_unchanged_step_nobody_reads_the_checks_of_does_not_run_them(
    stage_input: StageInput, runner_settings: Any
) -> None:
    _commands(stage_input)
    stage_input.transition.checks_unread = True
    outcome, client = await execute(stage_input, runner_settings, {"turns": [READ]})
    assert outcome.result.status == "done", outcome.result.summary
    evidence = outcome.result.evidence
    assert "facts.tests_passed" not in evidence.measured, "not run, so neither green nor red"
    assert evidence.value("lint") == "skipped", "said as skipped, never as passed"
    assert not _ran(runner_settings), "no command of the repository ran"
    assert evidence.facts["reviewed"] is True, "the project's fact commands still run"
    assert "dod.commands_skipped" in [event["type"] for event in client.events]


async def test_the_language_s_own_commands_do_not_run_in_their_place(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found in production: the commands left out came back as the language's (`make test`), twelve minutes
    of a suite nobody asked for, and a triage that had changed nothing failed on it."""
    _commands(stage_input)
    red = {name: f"touch ../ran-{name}; exit 1" for name in ("test", "lint", "typecheck")}
    monkeypatch.setattr(dod, "LANGUAGE_DEFAULTS", dict.fromkeys([*dod.LANGUAGE_DEFAULTS, "other"], red))
    stage_input.transition.checks_unread = True
    outcome, _ = await execute(stage_input, runner_settings, {"turns": [READ]})
    assert outcome.result.status == "done", outcome.result.summary
    assert outcome.result.evidence.value("lint") == "skipped"
    assert not _ran(runner_settings), "neither the project's commands nor the language's"


@pytest.mark.parametrize("marker", ["pyproject.toml", "package.json", "go.mod", "pom.xml", "global.json"])
def test_no_command_is_left_in_a_repository_of_any_language(
    stage_input: StageInput, tmp_path: Path, marker: str
) -> None:
    from tranibor_runner.runner import _without_code_commands

    (tmp_path / marker).touch()
    _commands(stage_input)
    assert set(dod.commands_for(_without_code_commands(stage_input), tmp_path).values()) == {""}


@pytest.mark.parametrize(
    ("marker", "program"), [("pyproject.toml", "make"), ("package.json", "npm")], ids=["python", "node"]
)
async def test_the_checks_of_a_real_repository_run_nothing_once_left_out(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, marker: str, program: str
) -> None:
    """`run_checks` itself, in a repository whose language has commands: none starts once they are left out,
    at the root and in each repository of a scope; a project that declares none still gets the language's."""
    from tranibor_runner.runner import _without_code_commands

    tools, trace = tmp_path / "bin", tmp_path / "trace"
    tools.mkdir()
    (tools / program).write_text(f"#!/bin/sh\necho ran >> {trace}\n")
    (tools / program).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    root = tmp_path / "repo"
    for folder in (root, root / "api"):
        folder.mkdir()
        (folder / marker).touch()
    section = stage_input.delivery
    assert section is not None and section.repo is not None
    member = ScopeMember(**section.repo.model_dump(), name="api", path="api", commands=Commands())
    stage_input.delivery = section.model_copy(update={"commands": Commands(), "repositories": [member]})
    blank = _without_code_commands(stage_input)

    for members in ((), ("api",)):
        report = await dod.run_checks(blank, root, members=members)
        assert [check.skipped for check in report.checks] == [True, True, True]
        assert report.ok
    assert not trace.exists(), "a command of the language ran"

    await dod.run_checks(stage_input, root)
    assert trace.read_text().split() == ["ran"] * 3, "a project that declares nothing keeps the language's"


async def test_an_unchanged_step_held_to_a_guarantee_that_reads_them_runs_them(
    stage_input: StageInput, runner_settings: Any
) -> None:
    """The default, and what an orchestrator built before the field sends: the commands run."""
    _commands(stage_input)
    outcome, client = await execute(stage_input, runner_settings, {"turns": [READ]})
    evidence = outcome.result.evidence
    assert evidence.value("tests_passed") is True and "facts.tests_passed" in evidence.measured
    assert _ran(runner_settings) == {"ran-tests", "ran-lint"}
    assert "dod.commands_skipped" not in [event["type"] for event in client.events]


async def test_a_step_that_changed_a_file_runs_them_whoever_reads_them(
    stage_input: StageInput, runner_settings: Any
) -> None:
    _commands(stage_input)
    stage_input.transition.checks_unread = True
    outcome, client = await execute(stage_input, runner_settings, {"turns": [WROTE]})
    evidence = outcome.result.evidence
    assert evidence.value("tests_passed") is True and "facts.tests_passed" in evidence.measured
    assert "dod.commands_skipped" not in [event["type"] for event in client.events]


async def test_a_changed_step_is_still_sent_back_to_repair_red_checks(
    stage_input: StageInput, runner_settings: Any
) -> None:
    stage_input.delivery.commands.test = "echo '0 passed, 1 failed'; exit 1"  # type: ignore[union-attr]
    stage_input.transition.checks_unread = True
    _, client = await execute(
        stage_input, runner_settings, {"turns": [WROTE, {"messages": ["again"], "result": valid_result("b")}]}
    )
    assert "dod.retry" in [event["type"] for event in client.events]


def test_the_commands_a_repository_of_a_scope_declares_are_left_out_too(
    stage_input: StageInput, tmp_path: Path
) -> None:
    from tranibor_runner.runner import _without_code_commands

    section = stage_input.delivery
    assert section is not None and section.repo is not None
    own = Commands(test="make own-test", lint="make own-lint", typecheck="make own-types")
    members = [
        ScopeMember(**section.repo.model_dump(), name="api", path="api", commands=own),
        ScopeMember(**section.repo.model_dump(), name="web", path="web"),
    ]
    stage_input.delivery = section.model_copy(update={"repositories": members})
    blank = _without_code_commands(stage_input)
    for member in ("api", "web"):
        (tmp_path / "pyproject.toml").touch()
        assert set(dod.commands_for(blank, tmp_path, member).values()) == {""}, member


def test_a_step_without_a_repository_gets_no_command_of_the_files_it_wrote(
    stage_input: StageInput, tmp_path: Path
) -> None:
    """`workspace: none`, a remote agent, a hosted container that reads: no `delivery`, or one whose commands
    are left out, and a manifest in the folder never brings the language's commands in."""
    from tranibor_runner.runner import _without_code_commands

    (tmp_path / "package.json").touch()
    for delivery in (None, stage_input.delivery):
        step = stage_input.model_copy(update={"delivery": delivery})
        assert set(dod.commands_for(_without_code_commands(step), tmp_path).values()) == {""}
