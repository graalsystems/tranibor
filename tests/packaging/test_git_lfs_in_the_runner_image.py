"""Does the runner image carry git-lfs, with its filter unregistered? (#3254)

The runner fetches the Git LFS files a project's `lfs_fetch` names with `git lfs fetch`, so the image
needs the program. Debian's package also writes `filter.lfs.*` into /etc/gitconfig, marked required:
the agent's own git would then run git-lfs on every checkout and fail without the run's token. The
image removes that registration and checks it is gone, which a later edit must not drop.

Building the image is the CI's job; these tests read the Dockerfile.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "docker/runner.Dockerfile"


def _runtime() -> str:
    text = DOCKERFILE.read_text(encoding="utf-8")
    return text[text.index(" AS runtime") :]


def test_the_runtime_installs_git_lfs() -> None:
    assert re.search(r"apt-get install -y --no-install-recommends \\\s+[^\n]*\bgit-lfs\b", _runtime())


def test_the_system_filter_is_removed_and_checked_gone() -> None:
    runtime = _runtime()
    assert "git lfs uninstall --system" in runtime
    assert "! git config --system --get-regexp '^filter\\.lfs\\.'" in runtime
    assert "git lfs install" not in runtime, "the filter is never registered"
