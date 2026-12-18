# SPDX-License-Identifier: Apache-2.0
"""What the base holds is no write of the run's (LEARNING-107).

A work branch cut before `main` merged another work item had to be rebased: its spec said so. The agent
rebased in its own repository, and the tree then held `main`'s README, migration and ADR. The runner
measures the run's writes from the commit the run started on, saw those files changed outside the
allowed paths, and reverted them: the branch was left with uncommitted deletions that would undo the
merged work item. A file whose content is the base's own is the base's, not the run's.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from tranibor_runner.scope import check_scope
from tranibor_runner.workspace import Workspace

pytestmark = pytest.mark.asyncio


async def _git(workspace: Workspace, *args: str) -> str:
    done = await workspace.git(*args)
    assert done.ok, done.output
    return done.stdout.strip()


def _write(workspace: Workspace, path: str, text: str) -> None:
    target = workspace.path / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


async def _behind_its_base(tmp_path: Path) -> tuple[Workspace, str]:
    """A work branch cut from `main`, with one step's work on it; then `main` merges another item that
    changes the README, adds a migration and deletes a file. The work branch is checked out, behind."""
    workspace = Workspace(tmp_path / "ws")
    workspace.path.mkdir(parents=True)
    await _git(workspace, "init", "--initial-branch", "main")
    await _git(workspace, "config", "user.email", "test@test")
    await _git(workspace, "config", "user.name", "test")
    _write(workspace, "README.md", "v1\n")
    _write(workspace, "old.txt", "gone on main\n")
    _write(workspace, "src/app.py", "x = 1\n")
    await _git(workspace, "add", "-A")
    await _git(workspace, "commit", "-m", "init")
    await _git(workspace, "checkout", "-b", "work")
    _write(workspace, "src/app.py", "x = 2\n")
    await _git(workspace, "commit", "-am", "the earlier step")
    await _git(workspace, "checkout", "main")
    _write(workspace, "README.md", "v2, after the other item\n")
    _write(workspace, "migrations/0002.py", "up = True\n")
    (workspace.path / "old.txt").unlink()
    await _git(workspace, "add", "-A")
    await _git(workspace, "commit", "-m", "the other item, merged")
    await _git(workspace, "checkout", "work")
    workspace.base_branch = "main"
    return workspace, await _git(workspace, "rev-parse", "HEAD")


def _bring_the_base_in(workspace: Workspace) -> None:
    """What the agent's rebase leaves in the tree the runner reads: `main`'s files, the branch's work."""
    _write(workspace, "README.md", "v2, after the other item\n")
    _write(workspace, "migrations/0002.py", "up = True\n")
    (workspace.path / "old.txt").unlink()


async def test_after_the_rebase_the_base_s_files_are_kept_and_the_run_s_own_overflow_reverted(
    tmp_path: Path,
) -> None:
    workspace, start = await _behind_its_base(tmp_path)
    _bring_the_base_in(workspace)
    _write(workspace, "src/app.py", "x = 3\n")
    _write(workspace, "unasked.txt", "the run's own, outside the scope\n")

    check = await check_scope(workspace, start, ["src/**"])

    assert sorted(check.from_base) == ["README.md", "migrations/0002.py", "old.txt"]
    assert check.reverted == ["unasked.txt"]
    assert check.clean, check.remaining
    assert (workspace.path / "README.md").read_text(encoding="utf-8") == "v2, after the other item\n"
    assert (workspace.path / "migrations" / "0002.py").exists()
    assert not (workspace.path / "old.txt").exists()
    assert (workspace.path / "src" / "app.py").read_text(encoding="utf-8") == "x = 3\n"
    assert not (workspace.path / "unasked.txt").exists()


async def test_a_file_that_differs_from_the_base_is_still_the_run_s(tmp_path: Path) -> None:
    """The README rewritten beyond `main`'s: neither the base's nor allowed, so reverted."""
    workspace, start = await _behind_its_base(tmp_path)
    _write(workspace, "README.md", "v2, after the other item\nand the run's line\n")

    check = await check_scope(workspace, start, ["src/**"])

    assert check.from_base == []
    assert check.reverted == ["README.md"]
    assert (workspace.path / "README.md").read_text(encoding="utf-8") == "v1\n"


async def test_a_branch_holding_its_base_keeps_the_old_rule(tmp_path: Path) -> None:
    """Level with `main`, a file put back to the base's content undoes the earlier step: the run's."""
    workspace, _ = await _behind_its_base(tmp_path)
    await _git(workspace, "merge", "--no-edit", "main")
    start = await _git(workspace, "rev-parse", "HEAD")
    _write(workspace, "src/app.py", "x = 1\n")

    check = await check_scope(workspace, start, ["docs/**"])

    assert check.from_base == []
    assert check.reverted == ["src/app.py"]
    assert (workspace.path / "src" / "app.py").read_text(encoding="utf-8") == "x = 2\n"


async def test_without_a_base_branch_nothing_is_taken_for_the_base(tmp_path: Path) -> None:
    workspace, start = await _behind_its_base(tmp_path)
    workspace.base_branch = None
    _bring_the_base_in(workspace)

    check = await check_scope(workspace, start, ["src/**"])

    assert check.from_base == []
    assert "README.md" in check.reverted


async def test_a_new_file_the_base_does_not_hold_is_the_run_s(tmp_path: Path) -> None:
    workspace, start = await _behind_its_base(tmp_path)
    shutil.rmtree(workspace.path / "src")
    _write(workspace, "migrations/0003.py", "the run's own migration\n")

    check = await check_scope(workspace, start, ["src/**"])

    assert check.from_base == []
    assert "migrations/0003.py" in check.reverted
