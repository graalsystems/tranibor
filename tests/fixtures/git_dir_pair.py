"""Two tests in their order, run in their own session by `tests/test_runner_git_dir_in_tests.py` (#2798)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

_SEEN: dict[str, str] = {}


def test_the_git_dir_root_and_the_git_config_are_recorded(_runner_git_dirs: Path) -> None:
    assert _runner_git_dirs.is_dir()
    _SEEN["root"] = str(_runner_git_dirs)
    _SEEN["config"] = os.environ["GIT_CONFIG_GLOBAL"]


def test_the_test_before_left_neither_its_git_dir_nor_a_git_config(
    _runner_git_dirs: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Pytest's retention policy only knows `tmp_path`: the runner's git directory and the git configuration
    each test used to get from `mktemp` stayed on disk, two directories per test, and filled a shared
    machine's /tmp (#2798). The root is removed when its test ends; the configuration is one file per
    session."""
    assert str(_runner_git_dirs) != _SEEN["root"]
    assert not Path(_SEEN["root"]).exists()
    assert os.environ["GIT_CONFIG_GLOBAL"] == _SEEN["config"]
    assert Path(os.environ["GIT_CONFIG_GLOBAL"]).is_file()
    base = tmp_path_factory.getbasetemp()
    configs = [p.name for p in base.glob("git-config*") if not p.is_symlink()]
    assert configs == [Path(_SEEN["config"]).parent.name]
