"""The clone and the fetches that the network cut are tried again, a refusal never is (TRANIBOR-23).

The egress proxy cuts its open tunnels when the platform restarts: a `git fetch` that dies with "Could not
resolve host" a minute later would have worked. The tests cut the first calls of a real workspace over a real
local remote, by wrapping `run_command`; the pauses are zero.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_runner import workspace as workspace_module
from tranibor_runner.git_retry import FETCH_BASE_RETRY_DELAYS, GIT_RETRY_DELAYS
from tranibor_runner.workspace import CloneUnreachableError, CommandResult, Workspace, WorkspaceError

from .conftest import git
from .test_multi_repository_workspace import _origin, _scope

CUT = "fatal: unable to access 'https://github.com/acme/api.git/': Could not resolve host: github.com"
REFUSED = (
    "remote: Invalid username or token.\nfatal: Authentication failed for 'https://github.com/acme/api.git/'"
)
TOKEN = "ghs_s3cret"  # gitleaks:allow


class Network:
    """`run_command` with the first `cuts` git calls that name `verb` failing with `output`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, verb: str, cuts: int, output: str = CUT) -> None:
        self.verb, self.cuts, self.output = verb, cuts, output
        self.calls = 0
        self.real = workspace_module.run_command
        monkeypatch.setattr(workspace_module, "run_command", self._run)

    async def _run(self, command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and self.verb in command and "origin" in command:
            self.calls += 1
            if self.calls <= self.cuts:
                return CommandResult(128, "", self.output)
        return await self.real(command, **kwargs)


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Workspace, "git_retry_delays", (0.0,) * len(GIT_RETRY_DELAYS))
    monkeypatch.setattr(Workspace, "base_retry_delays", (0.0,) * len(FETCH_BASE_RETRY_DELAYS))


def _workspace(tmp_path: Path) -> tuple[Workspace, list[dict[str, Any]]]:
    told: list[dict[str, Any]] = []

    async def on_retry(event: dict[str, Any]) -> None:
        told.append(event)

    workspace = Workspace(tmp_path / "ws")
    workspace.on_git_retry = on_retry
    return workspace, told


def _push_work_branch(toy_repo: Path, tmp_path: Path) -> None:
    """The work branch already on the remote, one commit past `main` (a replay, a second step)."""
    clone = tmp_path / "elsewhere"
    git("clone", str(toy_repo), str(clone), cwd=tmp_path)
    git("config", "user.email", "a@test", cwd=clone)
    git("config", "user.name", "a", cwd=clone)
    git("checkout", "-b", "tranibor/1-total", cwd=clone)
    (clone / "NOTES").write_text("earlier step\n", encoding="utf-8")
    git("add", "-A", cwd=clone)
    git("commit", "-m", "earlier step", cwd=clone)
    git("push", "origin", "tranibor/1-total", cwd=clone)


async def test_a_base_fetch_the_network_cut_is_tried_again(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    network = Network(monkeypatch, "fetch", cuts=2)
    workspace, told = _workspace(tmp_path)

    await workspace.prepare(stage_input)

    assert (workspace.path / "Makefile").exists(), "the repository was cloned in the end"
    assert [(e["phase"], e["attempt"]) for e in told] == [("fetch", 1), ("fetch", 2)]
    assert network.calls == 3


async def test_a_refused_fetch_is_tried_once_and_is_no_unreachable_clone(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    network = Network(monkeypatch, "fetch", cuts=99, output=REFUSED)
    workspace, told = _workspace(tmp_path)

    with pytest.raises(WorkspaceError, match="Authentication failed") as caught:
        await workspace.prepare(stage_input)

    assert not isinstance(caught.value, CloneUnreachableError)
    assert network.calls == 1
    assert told == []


async def test_a_fetch_the_network_keeps_cutting_ends_as_an_unreachable_clone(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    network = Network(monkeypatch, "fetch", cuts=99)
    workspace, told = _workspace(tmp_path)

    with pytest.raises(CloneUnreachableError, match="Could not resolve host"):
        await workspace.prepare(stage_input)

    assert network.calls == 1 + len(GIT_RETRY_DELAYS), "every pause of the schedule was spent"
    assert len(told) == len(GIT_RETRY_DELAYS)


async def test_the_listing_of_the_work_branch_is_tried_again(
    stage_input: StageInput, toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the retry, a cut listing read as "the branch is not there" and the run started from the base:
    its push was then refused as a non-fast-forward, or worse, it forked the branch."""
    _push_work_branch(toy_repo, tmp_path)
    Network(monkeypatch, "ls-remote", cuts=1)
    workspace, told = _workspace(tmp_path)

    await workspace.prepare(stage_input)

    assert (workspace.path / "NOTES").exists(), "the work branch of the earlier step was the one checked out"
    assert [e["phase"] for e in told] == ["ls-remote"]


async def test_a_listing_the_network_keeps_cutting_is_not_read_as_an_absent_branch(
    stage_input: StageInput, toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _push_work_branch(toy_repo, tmp_path)
    Network(monkeypatch, "ls-remote", cuts=99)
    workspace, _ = _workspace(tmp_path)

    with pytest.raises(CloneUnreachableError):
        await workspace.prepare(stage_input)


async def test_a_refused_listing_fails_the_clone_instead_of_starting_from_the_base(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    network = Network(monkeypatch, "ls-remote", cuts=99, output=REFUSED)
    workspace, told = _workspace(tmp_path)

    with pytest.raises(WorkspaceError, match="list the remote's branches") as caught:
        await workspace.prepare(stage_input)

    assert not isinstance(caught.value, CloneUnreachableError)
    assert (network.calls, told) == (1, [])


async def test_the_fetch_of_the_work_branch_is_tried_again(
    stage_input: StageInput, toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _push_work_branch(toy_repo, tmp_path)
    real = workspace_module.run_command

    async def cut_the_work_fetch(command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and "fetch" in command and "tranibor/1-total" in command:
            cut_the_work_fetch.calls += 1  # type: ignore[attr-defined]
            if cut_the_work_fetch.calls == 1:  # type: ignore[attr-defined]
                return CommandResult(128, "", "fatal: early EOF")
        return await real(command, **kwargs)

    cut_the_work_fetch.calls = 0  # type: ignore[attr-defined]
    monkeypatch.setattr(workspace_module, "run_command", cut_the_work_fetch)
    workspace, told = _workspace(tmp_path)

    await workspace.prepare(stage_input)

    assert (workspace.path / "NOTES").exists()
    assert [e["phase"] for e in told] == ["fetch-work"]


async def test_a_refused_fetch_of_the_work_branch_fails_the_clone_instead_of_starting_from_the_base(
    stage_input: StageInput, toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _push_work_branch(toy_repo, tmp_path)
    real = workspace_module.run_command

    async def refuse_the_work_fetch(command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and "fetch" in command and "tranibor/1-total" in command:
            return CommandResult(128, "", REFUSED)
        return await real(command, **kwargs)

    monkeypatch.setattr(workspace_module, "run_command", refuse_the_work_fetch)
    workspace, _ = _workspace(tmp_path)

    with pytest.raises(WorkspaceError, match="tranibor/1-total") as caught:
        await workspace.prepare(stage_input)

    assert not isinstance(caught.value, CloneUnreachableError)


async def test_what_a_retry_tells_the_journal_holds_no_token(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Network(monkeypatch, "fetch", cuts=1, output=f"{CUT}\nfatal: Authorization: Bearer {TOKEN}")
    workspace, told = _workspace(tmp_path)

    await workspace.prepare(stage_input, token=TOKEN)

    assert told, "the retry was told"
    assert TOKEN not in str(told)


async def test_the_scope_member_the_network_cut_is_an_unreachable_clone_named_after_it(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    origins = {"api": _origin(tmp_path, "api", "A = 1\n"), "web": _origin(tmp_path, "web", "W = 1\n")}
    scoped = _scope(stage_input, origins)
    real = workspace_module.run_command

    async def cut_web(command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and "fetch" in command and Path(kwargs["cwd"]).name == "web":
            return CommandResult(128, "", CUT)
        return await real(command, **kwargs)

    monkeypatch.setattr(workspace_module, "run_command", cut_web)
    workspace, told = _workspace(tmp_path)

    with pytest.raises(CloneUnreachableError, match="`web`"):
        await workspace.prepare(scoped)

    assert {e.get("repository") for e in told} == {"web"}, "each retry names the repository it concerns"


async def test_a_refused_scope_member_stays_a_failed_clone(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    origins = {"api": _origin(tmp_path, "api", "A = 1\n"), "web": _origin(tmp_path, "web", "W = 1\n")}
    scoped = _scope(stage_input, origins)
    real = workspace_module.run_command

    async def refuse_web(command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and "fetch" in command and Path(kwargs["cwd"]).name == "web":
            return CommandResult(128, "", REFUSED)
        return await real(command, **kwargs)

    monkeypatch.setattr(workspace_module, "run_command", refuse_web)
    workspace, _ = _workspace(tmp_path)

    with pytest.raises(WorkspaceError, match="`web`") as caught:
        await workspace.prepare(scoped)

    assert not isinstance(caught.value, CloneUnreachableError)


async def test_the_base_fetched_again_after_the_agent_is_tried_again_on_a_shorter_schedule(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace, told = _workspace(tmp_path)
    await workspace.prepare(stage_input)
    network = Network(monkeypatch, "fetch", cuts=2)

    failed = await workspace.fetch_base(None)

    assert failed is None
    assert workspace.base_fetched
    assert [(e["phase"], e["attempt"]) for e in told] == [("fetch-base", 1), ("fetch-base", 2)]
    assert network.calls == 3


async def test_a_base_the_network_keeps_cutting_is_said_after_the_short_schedule(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace, _ = _workspace(tmp_path)
    await workspace.prepare(stage_input)
    network = Network(monkeypatch, "fetch", cuts=99, output=f"{CUT} {TOKEN}")

    failed = await workspace.fetch_base(TOKEN)

    assert failed is not None
    assert "Could not resolve host" in failed
    assert TOKEN not in failed
    assert not workspace.base_fetched
    assert network.calls == 1 + len(FETCH_BASE_RETRY_DELAYS)


async def test_a_refused_base_fetch_is_not_tried_again(
    stage_input: StageInput, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace, told = _workspace(tmp_path)
    await workspace.prepare(stage_input)
    network = Network(monkeypatch, "fetch", cuts=99, output=REFUSED)

    failed = await workspace.fetch_base(None)

    assert failed is not None
    assert network.calls == 1
    assert told == []
