"""No test touches the runner's fixed git-directory root (#2011).

The production default is `/var/tmp/tranibor-git` (ADR 0146 section 5); on a shared machine another account
may own it. The root `conftest.py` points `TRANIBOR_RUNNER_GIT_DIR_ROOT` into a temporary directory for every
test; this file fails when that stops being true, or when a test names the fixed path or unsets the variable.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from tranibor_runner.workspace import DEFAULT_GIT_DIR_ROOT, GIT_DIR_ROOT_VARIABLE, git_dir_for

REPO = Path(__file__).resolve().parents[1]
THIS = Path(__file__).resolve()
#: Not collected by itself (its name is no test file's): run by the last test of this file.
PAIR = REPO / "tests" / "fixtures" / "git_dir_pair.py"
UNSET = re.compile(
    r"delenv\(\s*[\"']TRANIBOR_RUNNER_GIT_DIR_ROOT|environ\.pop\(\s*[\"']TRANIBOR_RUNNER_GIT_DIR_ROOT"
)


def test_a_test_resolves_its_git_dir_under_its_own_temporary_directory(_runner_git_dirs: Path) -> None:
    root = Path(os.environ[GIT_DIR_ROOT_VARIABLE])
    assert root == _runner_git_dirs
    assert not str(root).startswith(str(DEFAULT_GIT_DIR_ROOT))
    for workspace in (Path("/work/a"), Path("/work/b")):
        assert git_dir_for(workspace).parent == root


def test_no_test_names_the_fixed_root_or_unsets_the_variable() -> None:
    offenders = []
    for path in [
        *REPO.glob("apps/*/tests/**/*.py"),
        *REPO.glob("packages/*/tests/**/*.py"),
        *REPO.glob("tests/**/*.py"),
    ]:
        if path.resolve() == THIS or "/live/" in str(path):
            continue
        for number, text in enumerate(path.read_text().splitlines(), 1):
            if "/var/tmp/tranibor-git" in text or UNSET.search(text):
                offenders.append(f"{path.relative_to(REPO)}:{number}")
    assert not offenders, f"a test would touch the fixed git-dir root: {offenders}"


def test_a_test_leaves_neither_its_git_dir_nor_a_git_config_of_its_own(tmp_path: Path) -> None:
    """What a test leaves is only seen by the test after it, so the pair runs in a session of its own: in this
    one, pytest-xdist may hand its two halves to two workers, and the second then has nothing to compare."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_"))}
    done = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-p", "no:xdist", "-p", "no:cacheprovider"),
            f"--basetemp={tmp_path / 'session'}",
            str(PAIR),
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 passed" in done.stdout, done.stdout
