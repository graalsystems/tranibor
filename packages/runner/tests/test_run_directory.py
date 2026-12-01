"""The run directory is `.tranibor/`, and only that one since 0.32.0 (ADR 0226, R9a).

The runner wrote a copy of what an agent or a job reads under the former `.choregos/`, read what they
wrote there, and took over a journal or a session a runner of 0.29 left there, for the window. It does none
of this any more: `.choregos/` is a repository folder like any other, judged by the scope and the policy,
and an agent built on an SDK before 0.30.0 that writes its result there is told where to write it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageStatus
from tranibor_runner import run_dir
from tranibor_runner.outputs import collect
from tranibor_runner.result import load_result
from tranibor_runner.runner import Runner, _events_already_journaled, _saved_session
from tranibor_runner.scope import config_files_touched
from tranibor_runner.workspace import RUNNER_FILES, Workspace

from .conftest import FakeInternalClient, agent_script, valid_result


def _write(root: Path, relative: str, data: str | bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)


def test_the_former_name_s_mechanisms_are_gone() -> None:
    for gone in ("FORMER_DIRECTORY", "DIRECTORIES", "MIRRORED", "mirror", "found", "adopt"):
        assert not hasattr(run_dir, gone), f"`run_dir.{gone}` came back: the window closed in 0.32.0"
    assert run_dir.excluded("result.json") == [".tranibor/result.json"]


# ─── what an agent or a job writes ───────────────────────────────────────────────────────────────────


def test_a_result_under_the_former_name_only_is_missing_and_the_agent_is_told(tmp_path: Path) -> None:
    _write(tmp_path, ".choregos/result.json", '{"status": "done", "summary": "ok"}')
    path = Workspace(tmp_path).result_path()
    assert path == tmp_path / ".tranibor/result.json"
    load = load_result(path)
    assert not load.ok
    assert load.error is not None and "is missing" in load.error
    assert "`.choregos/result.json` is not read since 0.32.0: write `.tranibor/result.json`" in load.error


def test_without_a_former_result_the_agent_is_told_only_that_it_is_missing(tmp_path: Path) -> None:
    load = load_result(Workspace(tmp_path).result_path())
    assert load.error == "`result.json` is missing: write it before you finish."


def test_a_result_with_the_former_schema_id_goes_back_to_the_agent(tmp_path: Path) -> None:
    _write(
        tmp_path,
        ".tranibor/result.json",
        '{"schema": "choregos/StageResult/v1", "status": "done", "summary": "ok"}',
    )
    load = load_result(tmp_path / ".tranibor/result.json")
    assert not load.ok
    assert load.error is not None and "`tranibor/StageResult/v1`" in load.error and "0.32.0" in load.error
    _write(tmp_path, ".tranibor/result.json", '{"status": "done", "summary": "ok"}')
    assert load_result(tmp_path / ".tranibor/result.json").ok, "no `schema`: the runner fills it in"


def test_deliverables_under_the_former_folder_are_not_collected(
    tmp_path: Path, stage_input: StageInput
) -> None:
    stage_input.transition.outputs = ["deck"]
    stage_input.transition.output_types = {"deck": "pptx"}
    _write(tmp_path, ".choregos/outputs/deck.pptx", b"former deck")
    assert collect(tmp_path, stage_input) == ([], [])
    _write(tmp_path, ".tranibor/outputs/deck.pptx", b"new deck")
    kept, refused = collect(tmp_path, stage_input)
    assert not refused
    assert [(name, path.relative_to(tmp_path).as_posix()) for name, _, path in kept] == [
        ("deck", ".tranibor/outputs/deck.pptx")
    ]


# ─── the runner's own files ──────────────────────────────────────────────────────────────────────────


def test_a_journal_or_a_session_under_the_former_name_is_not_taken_over(tmp_path: Path) -> None:
    _write(tmp_path, ".choregos/transcript.jsonl", "{}\n{}\n")
    _write(tmp_path, ".choregos/acp-session.json", '{"backend": "fake", "session_id": "s-old"}')
    assert _events_already_journaled(tmp_path / run_dir.path("transcript.jsonl")) == 0
    assert _saved_session(tmp_path) is None
    _write(tmp_path, ".tranibor/acp-session.json", '{"backend": "fake", "session_id": "s-new"}')
    assert _saved_session(tmp_path) == {"backend": "fake", "session_id": "s-new"}


def test_only_the_run_directory_is_the_runner_s() -> None:
    for name in ("task.md", "result.json", "fields.json", "job.json", "transcript.jsonl"):
        assert f".tranibor/{name}" in RUNNER_FILES
    assert not [path for path in RUNNER_FILES if not path.startswith(".tranibor/")]
    assert config_files_touched([".choregos/task.md", ".tranibor/allowed_paths.txt", "src/a.py"], Path()) == [
        ".tranibor/allowed_paths.txt"
    ], "a change under `.choregos/` is the repository's, judged by the scope"


# ─── end to end: an agent built on an SDK before 0.30.0 ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_an_agent_that_knows_only_the_former_directory_is_not_done(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path
) -> None:
    """It looks for `.choregos/task.md` and writes its result in `.choregos/result.json`: the runner laid
    nothing there and reads nothing from there, so the step is not done on that result."""
    agent_script(
        {
            "turns": [
                {
                    "reads": [".choregos/task.md", ".tranibor/task.md"],
                    "result_dir": ".choregos",
                    "result": valid_result("written under the former name"),
                }
            ]
        },
        stage_input,
        runner_settings.workspace,
    )
    client = FakeInternalClient(stage_input)
    await Runner(runner_settings, client).execute(stage_input, client)  # type: ignore[arg-type]

    workspace = runner_settings.workspace
    assert (workspace / ".tranibor" / "task.md").is_file()
    assert not (workspace / ".choregos" / "task.md").exists(), "the runner lays nothing there"
    assert not (workspace / ".choregos" / "context.md").exists()
    assert not any(
        result.status is StageStatus.DONE and result.summary == "written under the former name"
        for result in client.results
    ), "the former result was read"
