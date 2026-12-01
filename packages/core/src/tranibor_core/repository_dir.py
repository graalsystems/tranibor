# SPDX-License-Identifier: Apache-2.0
"""The directory a repository keeps the platform's files in: `.tranibor/` (ADR 0226 R5).

A repository declares its workflow and its policy there (`.tranibor/workflow.yaml`,
`.tranibor/policy.yaml`), and the scaffold a template opens as a pull request writes them there. The
former directory, `.choregos/`, was read when the new one was absent through 0.31.x (the window of ADR
0226 §1); since 0.32.0 it is never read, and a caller that finds only it says so (`former_file`). A
policy still keeps agents out of both (`deny_paths`, round R9a's to decide).
"""

from __future__ import annotations

from pathlib import Path

#: The directory, from the root of a repository.
DIRECTORY = ".tranibor"
#: Its former name: neither read nor written since 0.32.0, only named in a refusal.
FORMER_DIRECTORY = ".choregos"
#: Both, the current one first: what a policy keeps agents out of.
DIRECTORIES = (DIRECTORY, FORMER_DIRECTORY)


def repository_file(root: Path, name: str) -> Path:
    """`<root>/.tranibor/<name>`, whether or not it exists: what a caller reads, writes or names."""
    return root / DIRECTORY / name


def former_file(root: Path, name: str) -> Path | None:
    """`<root>/.choregos/<name>` when the repository still has it and not `.tranibor/<name>`; else None.

    Never read: a caller names it in its refusal, so a repository that kept the former directory is told
    to move it rather than finding its file silently ignored.
    """
    former = root / FORMER_DIRECTORY / name
    return former if former.exists() and not repository_file(root, name).exists() else None
