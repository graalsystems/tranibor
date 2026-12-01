"""The workflow a repository declares is `.tranibor/workflow.yaml`; the former directory is no longer read.

ADR 0226 R5: `tranibor workflow validate|show|push` without a path read the new directory. A repository
that still has only the former one was read through 0.31.x; since 0.32.0 it is refused with the move to make.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tranibor_core.repository_dir import DIRECTORIES, former_file, repository_file
from typer.testing import CliRunner

WORKFLOW = """apiVersion: choregos/v1
kind: Workflow
metadata: {name: NAME, version: 1}
actors:
  dev: {type: human, group: devs}
states:
  todo: {display: To do, kind: wait}
  done: {display: Done, terminal: true}
transitions:
  - {id: t-do, from: todo, to: done, by: dev}
"""


def _write(root: Path, directory: str, name: str) -> Path:
    path = root / directory / "workflow.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(WORKFLOW.replace("NAME", name), encoding="utf-8")
    return path


def _run(*args: str) -> tuple[int, str]:
    from tranibor_cli.main import app

    result = CliRunner().invoke(app, list(args))
    return result.exit_code, result.output


def test_the_directory_is_named_tranibor_and_the_former_one_is_still_known() -> None:
    assert DIRECTORIES == (".tranibor", ".choregos")


def test_the_new_directory_is_the_one_read_and_the_former_one_is_only_named(tmp_path: Path) -> None:
    current = tmp_path / ".tranibor" / "workflow.yaml"
    assert (
        repository_file(tmp_path, "workflow.yaml") == current
        and former_file(tmp_path, "workflow.yaml") is None
    )
    former = _write(tmp_path, ".choregos", "former")
    assert repository_file(tmp_path, "workflow.yaml") == current
    assert former_file(tmp_path, "workflow.yaml") == former
    _write(tmp_path, ".tranibor", "current")
    assert former_file(tmp_path, "workflow.yaml") is None


def test_validate_without_a_path_reads_the_repository_s_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _write(tmp_path, ".tranibor", "delivery")
    code, output = _run("workflow", "validate")
    assert code == 0, output
    assert ".tranibor/workflow.yaml is valid" in output


@pytest.mark.parametrize("command", ["validate", "show"])
def test_a_repository_with_only_the_former_directory_is_refused_with_the_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """ADR 0226 R5, closed in 0.32.0: a former directory's workflow alone is not read; the CLI says so."""
    monkeypatch.chdir(tmp_path)
    _write(tmp_path, ".choregos", "delivery")
    code, output = _run("workflow", command)
    assert code == 1, output
    assert ".choregos/workflow.yaml is no longer read" in output
    assert "git mv .choregos .tranibor" in output


def test_show_without_a_path_reads_the_new_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".tranibor").mkdir()
    (tmp_path / ".tranibor" / "workflow.yaml").write_text(
        WORKFLOW.replace("NAME", "current").replace("To do", "Fresh"), encoding="utf-8"
    )
    code, output = _run("workflow", "show")
    assert code == 0, output
    assert "Fresh" in output and "To do" not in output


def test_without_either_directory_the_error_names_the_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_cli.main import DEFAULT_WORKFLOW, app, workflow_file

    monkeypatch.chdir(tmp_path)
    assert workflow_file(DEFAULT_WORKFLOW) == Path(".tranibor") / "workflow.yaml"
    result = CliRunner().invoke(app, ["workflow", "validate"])
    assert result.exit_code != 0
    assert ".tranibor/workflow.yaml" in str(result.exception)
