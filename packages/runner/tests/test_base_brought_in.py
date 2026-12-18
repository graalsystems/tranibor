# SPDX-License-Identifier: Apache-2.0
"""What the base branch brought in is charged to no run's scope (ADR 0315 §6).

The work branch was cut from an older `main` and carries an earlier step's change to `src/orders.py`;
`main` then changed `src/billing.py` and added `src/tax.py`, which the work item may not touch. During the
run the agent brings `main` into its branch — a merge or a rebase, in its own copy of the repository —
then writes its fix. The scope check measures every file changed since the run started: `main`'s files
must not be judged out of scope and reverted, unless the agent changed them on top of `main`'s version.
Real git, a local bare origin, the agent's own shell.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageStatus
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner

from .conftest import FakeInternalClient, agent_script, git, valid_result

pytestmark = pytest.mark.asyncio

WORK = "tranibor/1-total"
FIX = "def total(lines):\n    return sum(lines) - credits(lines)\n"
ON_BASE = {"src/billing.py": "RATE = 0.21\n", "src/tax.py": "VAT = 0.2\n"}


def _clone(origin: Path, tmp_path: Path, name: str) -> Path:
    clone = tmp_path / name
    git("clone", str(origin), str(clone), cwd=tmp_path)
    git("config", "user.email", "dev@test", cwd=clone)
    git("config", "user.name", "dev", cwd=clone)
    return clone


def _behind(origin: Path, tmp_path: Path) -> None:
    """The work branch, cut from `main`, changes `src/orders.py`; then `main` moves on elsewhere."""
    clone = _clone(origin, tmp_path, "behind")
    git("checkout", "-b", WORK, cwd=clone)
    (clone / "src" / "orders.py").write_text(
        "def total(lines):\n    return sum(lines) - 1\n", encoding="utf-8"
    )
    git("commit", "-am", "earlier step: credits", cwd=clone)
    git("push", "origin", WORK, cwd=clone)
    git("checkout", "main", cwd=clone)
    for path, content in ON_BASE.items():
        (clone / path).write_text(content, encoding="utf-8")
    git("add", "-A", cwd=clone)
    git("commit", "-m", "main: rate and tax", cwd=clone)
    git("push", "origin", "main", cwd=clone)


def _show(origin: Path, path: str) -> str:
    return subprocess.run(
        ["git", "--git-dir", str(origin), "show", f"refs/heads/{WORK}:{path}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _write(path: str, content: str) -> list[str]:
    """A shell command of the agent's that writes `path` (its shell asks no permission, ADR 0094)."""
    return [sys.executable, "-c", f"open({path!r}, 'w').write({content!r})"]


def _on_the_branch(stage_input: StageInput) -> StageInput:
    assert stage_input.delivery is not None and stage_input.delivery.repo is not None
    stage_input.delivery.repo.work_branch = WORK
    return stage_input


async def _run(
    stage_input: StageInput, settings: Any, script: dict[str, Any]
) -> tuple[Any, FakeInternalClient]:
    agent_script(script, stage_input, settings.workspace)
    client = FakeInternalClient(stage_input)
    outcome = await Runner(settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    return outcome, client


def _events(client: FakeInternalClient, kind: str) -> list[dict[str, Any]]:
    return [event["payload"] for event in client.events if event["type"] == kind]


MERGE = [["git", "fetch", "origin", "main"], ["git", "merge", "--no-edit", "origin/main"]]
REBASE = [["git", "fetch", "origin", "main"], ["git", "-c", "core.editor=true", "rebase", "origin/main"]]


@pytest.mark.parametrize("bring", [MERGE, REBASE], ids=["merge", "rebase"])
async def test_the_base_s_files_brought_in_by_the_agent_are_charged_to_nobody(
    bring: list[list[str]], stage_input: StageInput, runner_settings: Any, toy_repo: Path, tmp_path: Path
) -> None:
    _behind(toy_repo, tmp_path)
    outcome, client = await _run(
        _on_the_branch(stage_input),
        runner_settings,
        {"turns": [{"shell": [*bring, _write("src/orders.py", FIX)], "result": valid_result()}]},
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    assert outcome.result is not None and outcome.result.status is StageStatus.DONE, outcome.result
    assert not _events(client, "scope.reverted"), "main's files are not the run's"
    assert _events(client, "scope.from_base") == [{"count": 2, "paths": ["src/billing.py", "src/tax.py"]}]
    for path, content in ON_BASE.items():
        assert _show(toy_repo, path) == content, f"{path} keeps main's version on the pushed branch"
    assert _show(toy_repo, "src/orders.py") == FIX


async def test_a_base_s_file_changed_on_top_of_the_base_is_still_the_run_s(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path, tmp_path: Path
) -> None:
    _behind(toy_repo, tmp_path)
    outcome, client = await _run(
        _on_the_branch(stage_input),
        runner_settings,
        {
            "turns": [
                {
                    "shell": [*MERGE, _write("src/orders.py", FIX), _write("src/billing.py", "RATE = 0.3\n")],
                    "result": valid_result(),
                },
                {"result": valid_result()},
            ]
        },
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    assert _events(client, "scope.reverted") == [{"paths": ["src/billing.py"]}], "the agent's own change"
    assert _events(client, "scope.from_base")[-1] == {"count": 1, "paths": ["src/tax.py"]}
    assert _show(toy_repo, "src/billing.py") == "RATE = 0.2\n", "reverted as before: to where the run started"
    assert _show(toy_repo, "src/tax.py") == ON_BASE["src/tax.py"]


async def test_a_base_that_moved_during_the_run_is_fetched_before_the_check(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path, tmp_path: Path
) -> None:
    """Another work item merged into `main` while the run worked: the agent fetched and merged it in its own
    copy, which the runner never reads. The runner fetches the base again before it judges the scope."""
    _behind(toy_repo, tmp_path)
    late = _clone(toy_repo, tmp_path, "late")
    (late / "src" / "late.py").write_text("LATE = True\n", encoding="utf-8")
    git("add", "-A", cwd=late)
    git("commit", "-m", "main: merged during the run", cwd=late)
    outcome, client = await _run(
        _on_the_branch(stage_input),
        runner_settings,
        {
            "turns": [
                {
                    "shell": [
                        ["git", "-C", str(late), "push", "origin", "main"],
                        *MERGE,
                        _write("src/orders.py", FIX),
                    ],
                    "result": valid_result(),
                }
            ]
        },
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    assert not _events(client, "scope.reverted")
    [attributed] = _events(client, "scope.from_base")
    assert attributed["paths"] == ["src/billing.py", "src/late.py", "src/tax.py"]
    assert _show(toy_repo, "src/late.py") == "LATE = True\n"


async def test_without_a_base_change_an_out_of_scope_file_is_reverted_as_before(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path
) -> None:
    outcome, client = await _run(
        _on_the_branch(stage_input),
        runner_settings,
        {
            "turns": [
                {
                    "shell": [*MERGE, _write("src/orders.py", FIX), _write("src/billing.py", "RATE = 0.3\n")],
                    "result": valid_result(),
                },
                {"result": valid_result()},
            ]
        },
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    assert _events(client, "scope.reverted") == [{"paths": ["src/billing.py"]}]
    assert not _events(client, "scope.from_base")
    assert _show(toy_repo, "src/billing.py") == "RATE = 0.2\n"
    assert _show(toy_repo, "src/orders.py") == FIX


async def test_in_a_scope_of_several_only_a_write_member_s_base_is_charged_to_nobody(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path
) -> None:
    """Each member's base is fetched and compared on its own (ADR 0275 §3). A `read` member is never changed,
    whoever brought the change: what its base brought in is reverted like any other change there."""
    from tranibor_runner.scope import check_scope
    from tranibor_runner.workspace import Workspace, git_dir_for

    from .test_multi_repository_workspace import _origin, _scope

    origins = {"api": _origin(tmp_path, "api", "A = 1\n"), "web": _origin(tmp_path, "web", "W = 1\n")}
    scoped = _scope(stage_input, origins, web_access="read")
    root = Path(runner_settings.workspace)
    workspace = Workspace(root, git_dir=git_dir_for(root))
    await workspace.prepare(scoped)
    start = await workspace.head_sha()
    for name, origin in origins.items():
        clone = _clone(origin, tmp_path, f"{name}-moved")
        (clone / "docs").mkdir()
        (clone / "docs" / "notes.md").write_text("moved on\n", encoding="utf-8")
        git("add", "-A", cwd=clone)
        git("commit", "-m", "main moved on", cwd=clone)
        git("push", "origin", "main", cwd=clone)
        # The agent's own git, in the member's directory: the runner's repository never sees this fetch.
        git("fetch", "origin", "main", cwd=root / name)
        git("merge", "--ff-only", "origin/main", cwd=root / name)

    check = await check_scope(
        workspace, start, list(scoped.allowed_paths), denied_paths=["web/**"], fetch_base=workspace.fetch_base
    )

    assert check.from_base == ["api/docs/notes.md"]
    assert check.reverted == ["web/docs/notes.md"]
    assert check.clean
    assert (root / "api" / "docs" / "notes.md").read_text(encoding="utf-8") == "moved on\n"
    assert not (root / "web" / "docs" / "notes.md").exists()
