"""`tools/local_install_pin.py` (#3713): what `docker compose up` pulls moves once a release published it.

The repository's own `compose.yaml` and `.env.example` are copied, so a default the tool no longer matches
is red here. The pull request is played against a git repository with a bare `origin` and a fake `gh`: what
only a real release proves is the job's token, the checkout of `main` and GitHub's acceptance of the request.
"""

from __future__ import annotations

import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
from types import ModuleType

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
NAMES = ("compose.yaml", ".env.example")
GIT = shutil.which("git") or "git"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PIN = _load("local_install_pin")


def _copy(to: pathlib.Path) -> None:
    for name in NAMES:
        shutil.copy(ROOT / name, to / name)


def _defaults(root: pathlib.Path) -> list[str]:
    text = "".join((root / name).read_text(encoding="utf-8") for name in NAMES)
    return re.findall(r"TRANIBOR(?:_RUNNER)?_VERSION(?::-|=)(\d[^}\n]*)", text)


def test_the_bump_before_the_tag_leaves_the_local_install_alone() -> None:
    """The images of the version it writes are published hours later: a visitor would pull nothing."""
    bumped = {path for path, _ in _load("bump_version")._files()}
    assert not bumped & {ROOT / name for name in NAMES}


def test_every_default_of_the_local_install_moves(tmp_path: pathlib.Path) -> None:
    _copy(tmp_path)
    before = _defaults(tmp_path)

    assert PIN.move("999.0.0", tmp_path) == list(NAMES)

    assert len(before) > 1 and _defaults(tmp_path) == ["999.0.0"] * len(before)


@pytest.mark.parametrize("version", ["0.0.1", "999.0.0-rc1", "999.0"])
def test_an_older_release_or_a_pre_release_moves_nothing(tmp_path: pathlib.Path, version: str) -> None:
    _copy(tmp_path)

    assert PIN.move(version, tmp_path) == []

    for name in NAMES:
        assert (tmp_path / name).read_bytes() == (ROOT / name).read_bytes()


def test_a_file_that_lost_its_default_stops_the_tool(tmp_path: pathlib.Path) -> None:
    _copy(tmp_path)
    (tmp_path / ".env.example").write_text("# nothing\n", encoding="utf-8")
    with pytest.raises(SystemExit, match=r"\.env\.example"):
        PIN.move("999.0.0", tmp_path)


def _git(cwd: pathlib.Path, *args: str) -> str:
    return subprocess.run([GIT, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize(("state", "verb"), [("", "create"), ("MERGED", "create"), ("OPEN", "edit")])
def test_the_new_default_is_proposed_and_main_is_left_alone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, state: str, verb: str
) -> None:
    for name, value in {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}.items():
        monkeypatch.setenv(name, value)
    origin, work, fake = tmp_path / "origin.git", tmp_path / "work", tmp_path / "bin"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(work))
    _copy(work)
    _git(work, "add", *NAMES)
    _git(work, "-c", "user.name=a", "-c", "user.email=a@acme.test", "commit", "-q", "-m", "base")
    _git(work, "push", "-q", "origin", "HEAD:main")
    main = _git(origin, "rev-parse", "main")
    fake.mkdir()
    calls = tmp_path / "gh.calls"
    (fake / "gh").write_text(
        f'#!/bin/sh\nif [ "$2" = view ]; then echo {state}; else echo "$2 $3 $4 $5 $6" >> "{calls}"; fi\n',
        encoding="utf-8",
    )
    (fake / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")

    assert PIN.main(["999.0.0", "--pull-request"], root=work) == 0

    assert _git(origin, "rev-parse", "main") == main, "the default reaches main through the pull request"
    assert _git(origin, "diff", "--name-only", "main", PIN.BRANCH).split() == sorted(NAMES)
    message = _git(origin, "log", "-1", "--format=%an%n%B", PIN.BRANCH)
    assert message.startswith("github-actions[bot]\nchore(release): the local install pulls 999.0.0")
    assert "Signed-off-by: github-actions[bot]" in message
    [asked] = calls.read_text(encoding="utf-8").splitlines()
    assert asked.split()[0] == verb


def test_nothing_to_move_pushes_nothing(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _copy(tmp_path)

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"no command is run when there is nothing to move: {args}")

    monkeypatch.setattr(PIN.subprocess, "run", refuse)
    assert PIN.main(["0.0.1", "--pull-request"], root=tmp_path) == 0
