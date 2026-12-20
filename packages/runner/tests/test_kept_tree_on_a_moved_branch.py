# SPDX-License-Identifier: Apache-2.0
"""A run resumed in its kept workspace after the branch moved commits its own changes only (ADR 0315 §8).

A run that asks a person a question waits in its sandbox; the person answers hours later, and the run
resumes in the same volume, in a new pod. Meanwhile the branch it will push to moved: here the work branch
was never pushed, so the resumed run starts from `main`, which merged other work. The runner used to point
the work branch at that new head and keep the tree as it was, so every file `main` changed since the run
started showed as a change of the run's, and its commit put the old tree back on the new head: in the
`learning` project, `2886ccd` (LEARNING-173) and `918a7ea` (LEARNING-182) deleted work merged in between.

The kept tree is now carried onto the new head: what the run changed since the commit it started from is
kept, what the branch changed since then is taken, and a file both changed is merged as text or refused. A
tree whose start is not recorded (a runner before the fix) is dropped for the branch as it is. The backend's
files the earlier attempt left (`.mcp.json`, the scope hook), which both commits also carried, are written
again and excluded. Real git, a local bare origin.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_runner import run_dir
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner
from tranibor_runner.workspace import Workspace, WorkspaceError, git_dir_for

from .conftest import FakeInternalClient, agent_script, git, valid_result

pytestmark = pytest.mark.asyncio

SPEC = "# Spec\n\nServe the content from a sibling origin.\n"


def _git_out(repository: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "--git-dir", str(repository), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _move_main(origin: Path, tmp_path: Path, files: dict[str, str | None]) -> str:
    """`main` takes a commit of someone else's (`None` deletes the file); its new head."""
    clone = tmp_path / "elsewhere"
    if not clone.exists():
        git("clone", str(origin), str(clone), cwd=tmp_path)
        git("config", "user.email", "dev@test", cwd=clone)
        git("config", "user.name", "dev", cwd=clone)
    git("pull", "-q", "origin", "main", cwd=clone)
    for name, content in files.items():
        target = clone / name
        if content is None:
            target.unlink()
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    git("add", "-A", cwd=clone)
    git("commit", "-qm", "merged meanwhile", cwd=clone)
    git("push", "-q", "origin", "main", cwd=clone)
    return _git_out(origin, "rev-parse", "refs/heads/main")


def _the_run_works(workspace_path: Path) -> None:
    """What the agent wrote before its question: a change, a new file, a deletion."""
    (workspace_path / "src" / "orders.py").write_text(
        "def total(lines):\n    return sum(lines) - credits(lines)\n", encoding="utf-8"
    )
    (workspace_path / "docs").mkdir()
    (workspace_path / "docs" / "spec.md").write_text(SPEC, encoding="utf-8")
    (workspace_path / "Makefile").unlink()


def _in_a_new_pod(workspace_path: Path, pod: str) -> None:
    """The volume outlives its pod; the runner's git directory, in the container, does not."""
    if pod == "new":
        shutil.rmtree(git_dir_for(workspace_path))


def _committed(workspace_path: Path, ref: str) -> list[str]:
    return _git_out(git_dir_for(workspace_path), "ls-tree", "-r", "--name-only", ref).splitlines()


def _show(workspace_path: Path, spec: str) -> str:
    return _git_out(git_dir_for(workspace_path), "show", spec)


@pytest.mark.parametrize("pod", ["new", "same"])
async def test_a_resumed_run_commits_its_own_changes_on_the_moved_head(
    stage_input: StageInput, runner_settings: object, toy_repo: Path, tmp_path: Path, pod: str
) -> None:
    workspace_path = Path(runner_settings.workspace)  # type: ignore[attr-defined]
    await Workspace(workspace_path).prepare(stage_input)
    _the_run_works(workspace_path)
    # A person answers hours later; `main` merged other work meanwhile.
    head = _move_main(
        toy_repo,
        tmp_path,
        {"src/clients.py": "CLIENTS = []\n", "src/billing.py": "RATE = 0.5\n"},
    )
    _in_a_new_pod(workspace_path, pod)

    resumed = Workspace(workspace_path)
    await resumed.prepare(stage_input)
    sha = await resumed.commit("docs(1): wrote the specification")

    assert sha is not None
    assert _show(workspace_path, "HEAD^") == _show(workspace_path, head), "the parent is the moved head"
    changed = _git_out(git_dir_for(workspace_path), "diff", "--name-only", head, "HEAD").splitlines()
    assert sorted(changed) == ["Makefile", "docs/spec.md", "src/orders.py"], "the run's changes, no others"
    files = _committed(workspace_path, "HEAD")
    assert "src/clients.py" in files, "a file merged meanwhile is kept"
    assert _show(workspace_path, "HEAD:src/billing.py") == "RATE = 0.5", "a change merged meanwhile is kept"
    assert "credits(lines)" in _show(workspace_path, "HEAD:src/orders.py"), "the run's change is kept"
    assert _show(workspace_path, "HEAD:docs/spec.md") == SPEC.strip(), "the run's new file is kept"
    assert "Makefile" not in files, "the run's deletion is kept"
    assert run_dir.path("start_commit").as_posix() not in files, "the runner's record is never committed"


async def test_a_file_both_changed_on_other_lines_is_merged(
    stage_input: StageInput, runner_settings: object, toy_repo: Path, tmp_path: Path
) -> None:
    workspace_path = Path(runner_settings.workspace)  # type: ignore[attr-defined]
    await Workspace(workspace_path).prepare(stage_input)
    (workspace_path / "src" / "orders.py").write_text(
        "def total(lines):\n    return sum(lines)\n\n\ndef credits(lines):\n    return 0\n", encoding="utf-8"
    )
    _move_main(toy_repo, tmp_path, {"src/orders.py": "# Orders.\ndef total(lines):\n    return sum(lines)\n"})
    _in_a_new_pod(workspace_path, "new")

    resumed = Workspace(workspace_path)
    await resumed.prepare(stage_input)

    merged = (workspace_path / "src" / "orders.py").read_text(encoding="utf-8")
    assert merged.startswith("# Orders.\n"), "the branch's line is kept"
    assert "def credits(lines):" in merged, "the run's lines are kept"


async def test_a_file_both_changed_on_the_same_line_is_refused(
    stage_input: StageInput, runner_settings: object, toy_repo: Path, tmp_path: Path
) -> None:
    workspace_path = Path(runner_settings.workspace)  # type: ignore[attr-defined]
    await Workspace(workspace_path).prepare(stage_input)
    (workspace_path / "src" / "billing.py").write_text("RATE = 0.3\n", encoding="utf-8")
    _move_main(toy_repo, tmp_path, {"src/billing.py": "RATE = 0.5\n"})
    _in_a_new_pod(workspace_path, "new")

    with pytest.raises(WorkspaceError, match=r"src/billing\.py"):
        await Workspace(workspace_path).prepare(stage_input)
    assert (workspace_path / "src" / "billing.py").read_text(encoding="utf-8") == "RATE = 0.3\n", (
        "nothing of the run's is overwritten"
    )


async def test_a_kept_tree_whose_start_is_unknown_is_discarded_for_the_branch(
    stage_input: StageInput, runner_settings: object, toy_repo: Path, tmp_path: Path
) -> None:
    """A tree kept by a runner that recorded no start (0.33.4 and before): whether the branch moved under it
    cannot be told. Refused, the resumed run failed its preparation and the work item parked again; the
    tree is dropped instead and the branch checked out fresh, the run directory kept."""
    workspace_path = Path(runner_settings.workspace)  # type: ignore[attr-defined]
    await Workspace(workspace_path).prepare(stage_input)
    _the_run_works(workspace_path)
    (workspace_path / run_dir.path("start_commit")).unlink()
    (workspace_path / run_dir.path("transcript.jsonl")).write_text("{}\n", encoding="utf-8")
    head = _move_main(toy_repo, tmp_path, {"src/clients.py": "CLIENTS = []\n"})
    _in_a_new_pod(workspace_path, "new")

    resumed = Workspace(workspace_path)
    await resumed.prepare(stage_input)

    assert resumed.kept_tree_discarded is not None
    assert (workspace_path / "src" / "clients.py").is_file(), "the branch as it is now"
    assert (workspace_path / "Makefile").is_file() and not (workspace_path / "docs").exists()
    assert (workspace_path / run_dir.path("transcript.jsonl")).is_file(), "the run's journal is kept"
    (workspace_path / "tests").mkdir()
    (workspace_path / "tests" / "test_total.py").write_text("def test_total():\n    pass\n", encoding="utf-8")
    assert await resumed.commit("feat(1): fix applied") is not None
    assert _show(workspace_path, "HEAD^") == _show(workspace_path, head)
    changed = _git_out(git_dir_for(workspace_path), "diff", "--name-only", head, "HEAD").splitlines()
    assert changed == ["tests/test_total.py"], "nothing of the branch is reverted"


#: What an earlier attempt's backend left in the tree: `.mcp.json` and a scope hook (claude-code's), files
#: the repository does not track. The runner's git directory that excluded them is gone with its pod.
LEFT_BY_THE_BACKEND = {".mcp.json": '{"mcpServers": {}}\n', ".tranibor/hooks/check_scope.sh": "#!/bin/sh\n"}


def _with_the_backend_files(stage_input: StageInput) -> StageInput:
    """The step's backend writes a scope hook beside `.mcp.json`; its scope is the whole repository, as a
    specifying step's was, so that no scope check reverts what the commit would carry."""
    stage_input.agent.launch.files = {".tranibor/hooks/check_scope.sh": "#!/bin/sh\nexit 0\n"}
    stage_input.allowed_paths = ["**"]
    stage_input.permissions.write_paths = ["**"]
    return stage_input


async def _resume(stage_input: StageInput, settings: object) -> tuple[Any, FakeInternalClient]:
    turn = {"writes": [{"path": "tests/test_total.py", "content": "def test_total():\n    pass\n"}]}
    agent_script({"turns": [{**turn, "result": valid_result()}]}, stage_input, settings.workspace)  # type: ignore[attr-defined]
    client = FakeInternalClient(stage_input)
    outcome = await Runner(settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    return outcome, client


@pytest.mark.parametrize("record", ["kept", "missing"])
async def test_a_resumed_run_pushes_neither_a_revert_nor_the_runner_s_files(
    stage_input: StageInput, runner_settings: object, toy_repo: Path, tmp_path: Path, record: str
) -> None:
    """The whole resumed run, from `execute` to the push, as on 2026-12-20: the earlier attempt's backend
    files are in the tree, `main` moved, the pod is new. With its start recorded the run's earlier change is
    carried onto `main`; without (a runner before ADR 0315 §8) the tree is dropped. Either way the pushed
    commit sits on `main`'s head, reverts nothing of it, and carries none of the runner's files."""
    stage_input = _with_the_backend_files(stage_input)
    workspace_path = Path(runner_settings.workspace)  # type: ignore[attr-defined]
    await Workspace(workspace_path).prepare(stage_input)
    (workspace_path / "src" / "orders.py").write_text("def total(lines):\n    return 0\n", encoding="utf-8")
    for name, content in LEFT_BY_THE_BACKEND.items():
        (workspace_path / name).parent.mkdir(parents=True, exist_ok=True)
        (workspace_path / name).write_text(content, encoding="utf-8")
    if record == "missing":
        (workspace_path / run_dir.path("start_commit")).unlink()
    head = _move_main(toy_repo, tmp_path, {"src/clients.py": "CLIENTS = []\n"})
    _in_a_new_pod(workspace_path, "new")

    outcome, client = await _resume(stage_input, runner_settings)

    assert outcome.exit_code is Exit.OK, outcome.detail
    branch = f"refs/heads/{stage_input.delivery.repo.work_branch}"
    assert _git_out(toy_repo, "rev-parse", f"{branch}^") == head, "the pushed commit sits on main's head"
    changed = _git_out(toy_repo, "diff", "--name-only", head, branch).splitlines()
    expected = ["src/orders.py", "tests/test_total.py"] if record == "kept" else ["tests/test_total.py"]
    assert sorted(changed) == expected, "the run's changes, no revert, no runner file"
    discarded = [e for e in client.events if e["type"] == "run.kept_tree_discarded"]
    assert bool(discarded) is (record == "missing")


async def test_a_branch_that_did_not_move_keeps_the_tree_as_it_is(
    stage_input: StageInput, runner_settings: object, toy_repo: Path
) -> None:
    workspace_path = Path(runner_settings.workspace)  # type: ignore[attr-defined]
    await Workspace(workspace_path).prepare(stage_input)
    _the_run_works(workspace_path)
    _in_a_new_pod(workspace_path, "new")

    resumed = Workspace(workspace_path)
    await resumed.prepare(stage_input)
    await resumed.commit("docs(1): wrote the specification")

    main = _git_out(toy_repo, "rev-parse", "refs/heads/main")
    changed = _git_out(git_dir_for(workspace_path), "diff", "--name-only", main, "HEAD").splitlines()
    assert sorted(changed) == ["Makefile", "docs/spec.md", "src/orders.py"]
