# SPDX-License-Identifier: Apache-2.0
"""Git LFS in a run's workspace (#3254).

A project's repository kept a 380 MB archive in Git LFS; its agents only ever saw the pointer file, and
nothing told them. By default the pointers stay pointers and the agent's task lists them. A project's
`lfs_fetch` has the runner download the objects it names, put them in place of their pointers, and
never commit their content.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_contracts.delivery import Repository, StageDelivery
from tranibor_runner import lfs
from tranibor_runner.runner import Runner
from tranibor_runner.workspace import Workspace

from .conftest import FakeInternalClient, agent_script, git, valid_result

#: The content an LFS object stands for in these tests, and its pointer as git-lfs writes it.
CONTENT = os.urandom(5000)
OID = hashlib.sha256(CONTENT).hexdigest()
POINTER = f"version https://git-lfs.github.com/spec/v1\noid sha256:{OID}\nsize {len(CONTENT)}\n"
#: The filters off, whatever this machine's global configuration installs: the seed commits a pointer.
NO_FILTER = ["-c", "filter.lfs.clean=", "-c", "filter.lfs.smudge=", "-c", "filter.lfs.process=",
             "-c", "filter.lfs.required=false"]  # fmt: skip
needs_git_lfs = pytest.mark.skipif(shutil.which("git-lfs") is None, reason="git-lfs is not installed here")


def _repository(tmp_path: Path, *, with_object: bool) -> Path:
    """A bare origin whose `main` holds `assets/data.zip` in LFS, `src/app.py`, and `.gitattributes`; with
    `with_object`, the origin's LFS store holds the object too (as a forge's LFS server would)."""
    origin = tmp_path / "lfs-origin"
    origin.mkdir()
    git("init", "--bare", "--initial-branch=main", cwd=origin)
    seed = tmp_path / "lfs-seed"
    (seed / "assets").mkdir(parents=True)
    (seed / "src").mkdir()
    git("init", "--initial-branch=main", cwd=seed)
    git("config", "user.email", "seed@test", cwd=seed)
    git("config", "user.name", "seed", cwd=seed)
    (seed / ".gitattributes").write_text("*.zip filter=lfs diff=lfs merge=lfs -text\n", encoding="utf-8")
    (seed / "assets" / "data.zip").write_text(POINTER, encoding="utf-8")
    (seed / "src" / "app.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", *NO_FILTER, "add", "-A"], cwd=seed, check=True, capture_output=True)
    subprocess.run(["git", *NO_FILTER, "commit", "-qm", "init"], cwd=seed, check=True, capture_output=True)
    git("remote", "add", "origin", str(origin), cwd=seed)
    subprocess.run(
        ["git", *NO_FILTER, "push", "-q", "origin", "main"], cwd=seed, check=True, capture_output=True
    )
    if with_object:
        stored = origin / "lfs" / "objects" / OID[:2] / OID[2:4] / OID
        stored.parent.mkdir(parents=True)
        stored.write_bytes(CONTENT)
    return origin


def _stage(stage_input: StageInput, origin: Path, lfs_fetch: list[str] | None = None) -> StageInput:
    repo = Repository(url=str(origin), base_branch="main", work_branch="tranibor/1-lfs", lfs_fetch=lfs_fetch)
    assert stage_input.delivery is not None
    return stage_input.model_copy(
        update={"delivery": StageDelivery(repo=repo, commands=stage_input.delivery.commands)}
    )


async def _prepared(tmp_path: Path, stage: StageInput) -> Workspace:
    workspace = Workspace(tmp_path / "ws", git_dir=tmp_path / "gits" / "ws")
    await workspace.prepare(stage)
    return workspace


async def test_a_pointer_stays_a_pointer_and_the_task_says_its_content_is_not_here(
    tmp_path: Path, stage_input: StageInput
) -> None:
    workspace = await _prepared(tmp_path, _stage(stage_input, _repository(tmp_path, with_object=True)))

    assert (workspace.path / "assets" / "data.zip").read_text(encoding="utf-8") == POINTER, (
        "nothing downloaded"
    )
    assert [(p.path, p.oid, p.size) for p in workspace.lfs.pointers] == [("assets/data.zip", OID, 5000)]
    assert workspace.lfs.fetched == [] and workspace.lfs.asked == [] and workspace.lfs.unavailable is None
    said = lfs.task_markdown(workspace.lfs)
    assert "These files are Git LFS pointers: their content is not here." in said
    assert "- `assets/data.zip` (5.0 KB)" in said
    big = lfs.LfsState(pointers=[lfs.LfsPointer("release/bundle.zip", OID, 380_000_000)])
    assert "- `release/bundle.zip` (380.0 MB)" in lfs.task_markdown(big)


async def test_a_repository_without_lfs_says_nothing(tmp_path: Path, stage_input: StageInput) -> None:
    workspace = Workspace(tmp_path / "ws", git_dir=tmp_path / "gits" / "ws")
    await workspace.prepare(stage_input)
    assert not workspace.lfs.found and lfs.task_markdown(workspace.lfs) == ""


async def test_asked_on_an_image_without_git_lfs_it_says_so_and_goes_on(
    tmp_path: Path, stage_input: StageInput, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lfs, "git_lfs_available", lambda: False)
    origin = _repository(tmp_path, with_object=True)
    workspace = await _prepared(tmp_path, _stage(stage_input, origin, ["*"]))

    assert (workspace.path / "assets" / "data.zip").read_text(encoding="utf-8") == POINTER
    assert workspace.lfs.unavailable == "this runner's image has no git-lfs"
    assert "they were not fetched (this runner's image has no git-lfs)" in lfs.task_markdown(workspace.lfs)
    assert workspace.lfs.journaled()["unavailable"] == "this runner's image has no git-lfs"


@needs_git_lfs
@pytest.mark.parametrize("asked", [["*"], ["assets/*.zip"]])
async def test_asked_objects_are_fetched_in_place_and_never_committed(
    tmp_path: Path, stage_input: StageInput, asked: list[str]
) -> None:
    workspace = await _prepared(tmp_path, _stage(stage_input, _repository(tmp_path, with_object=True), asked))

    assert workspace.lfs.unavailable is None
    assert (workspace.path / "assets" / "data.zip").read_bytes() == CONTENT
    assert workspace.lfs.fetched == ["assets/data.zip"] and workspace.lfs.pointers == []
    assert "their content is here, to read" in lfs.task_markdown(workspace.lfs)
    # The agent changes a file; the runner commits the tree as it finds it, and the archive stays a pointer.
    (workspace.path / "src" / "app.py").write_text("print('changed')\n", encoding="utf-8")
    assert await workspace.changed_files("main") == ["src/app.py"]
    assert await workspace.commit("change") is not None
    blob = await workspace.git("show", "HEAD:assets/data.zip")
    assert blob.stdout == POINTER, "the runner never commits an LFS file's content"
    agent_copy = subprocess.run(
        ["git", "--git-dir", str(workspace.path / ".git"), "ls-files", "-v", "assets/data.zip"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert agent_copy.stdout.startswith("S "), "the agent's own copy knows the file is not its pointer"


@needs_git_lfs
async def test_a_pattern_that_names_another_path_fetches_nothing(
    tmp_path: Path, stage_input: StageInput
) -> None:
    workspace = await _prepared(
        tmp_path, _stage(stage_input, _repository(tmp_path, with_object=True), ["docs/**"])
    )
    assert (workspace.path / "assets" / "data.zip").read_text(encoding="utf-8") == POINTER
    assert workspace.lfs.fetched == [] and [p.path for p in workspace.lfs.pointers] == ["assets/data.zip"]


@needs_git_lfs
async def test_an_object_the_server_does_not_have_leaves_the_pointer_and_says_why(
    tmp_path: Path, stage_input: StageInput
) -> None:
    workspace = await _prepared(
        tmp_path, _stage(stage_input, _repository(tmp_path, with_object=False), ["*"])
    )
    assert (workspace.path / "assets" / "data.zip").read_text(encoding="utf-8") == POINTER
    assert (workspace.lfs.unavailable or "").startswith("git lfs fetch failed")


def test_an_object_whose_digest_is_not_the_pointer_s_is_never_written(tmp_path: Path) -> None:
    store = tmp_path / "store"
    (store / OID[:2] / OID[2:4]).mkdir(parents=True)
    (store / OID[:2] / OID[2:4] / OID).write_bytes(b"something else")
    (tmp_path / "tree").mkdir()
    (tmp_path / "tree" / "data.zip").write_text(POINTER, encoding="utf-8")
    assert not lfs._place(tmp_path / "tree", lfs.LfsPointer("data.zip", OID, 5000), store)
    assert (tmp_path / "tree" / "data.zip").read_text(encoding="utf-8") == POINTER
    assert sorted(p.name for p in (tmp_path / "tree").iterdir()) == ["data.zip"], "no temporary left"


def test_a_link_is_never_read_as_a_pointer(tmp_path: Path) -> None:
    (tmp_path / "real").write_text(POINTER, encoding="utf-8")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    assert lfs.read_pointer(tmp_path / "real") is not None
    assert lfs.read_pointer(tmp_path / "link") is None


def test_the_token_goes_to_the_repository_s_host_and_lfs_api_only() -> None:
    url = "https://github.com/acme/api"
    assert lfs.lfs_endpoint(url) == "https://github.com/acme/api.git/info/lfs"
    assert lfs.lfs_endpoint("https://github.com/acme/api.git/") == "https://github.com/acme/api.git/info/lfs"
    assert lfs.lfs_endpoint("/srv/git/api") is None and lfs.lfs_endpoint("git@github.com:acme/api") is None
    flags = lfs.scoped_auth(url, "t0ken")
    assert flags[0] == "-c" and flags[1].startswith(
        "http.https://github.com/.extraHeader=Authorization: Basic "
    )
    assert lfs.scoped_auth(url, None) == [] and lfs.scoped_auth("/srv/git/api", "t0ken") == []


async def test_the_run_journals_the_pointers_and_the_agent_s_task_lists_them(
    tmp_path: Path, stage_input: StageInput, runner_settings: Any
) -> None:
    stage = _stage(stage_input, _repository(tmp_path, with_object=True))
    agent_script({"turns": [{"result": valid_result()}]}, stage, runner_settings.workspace)
    client = FakeInternalClient(stage)
    await Runner(runner_settings, client).execute(stage, client)  # type: ignore[arg-type]

    [event] = [e for e in client.events if e["type"] == lfs.EVENT]
    assert event["payload"] == {"pointers": 1, "fetched": 0, "paths": ["assets/data.zip"]}
    task = (runner_settings.workspace / ".tranibor" / "task.md").read_text(encoding="utf-8")
    assert "## Git LFS files" in task and "`assets/data.zip` (5.0 KB)" in task
