# SPDX-License-Identifier: Apache-2.0
"""The run directory: where the runner keeps a step's files in its sandbox (ADR 0226, R9a).

It is `.tranibor/`. What the runner lays down for an agent or a job to read (`task.md`, `context.md`,
`allowed_paths.txt`, `fields.json`, `inputs/`), what they write (`result.json`, `job.json`, `outputs/`) and
the runner's own files (the journal, the agent's session, the knowledge bases, the skills, the hooks) are
all under it. Every one of these paths is the runner's: it never enters a commit or a pull request
(`excluded`), the scope check does not charge it to the agent, and the guard rails let an agent write only
`result.json` and `outputs/` there.

Its former name, `.choregos/`, is neither laid down nor read since 0.32.0: under that name a folder is the
repository's, and the default policy denies it to agents (`scope.deny_paths`).
"""

from __future__ import annotations

from pathlib import Path

from tranibor_contracts.wire import RUN_DIRECTORY, run_path

#: `.tranibor`, the directory the runner writes.
DIRECTORY = RUN_DIRECTORY


def path(name: str) -> Path:
    """`.tranibor/<name>`, relative to the workspace: where the runner writes."""
    return Path(DIRECTORY) / name


def excluded(name: str) -> list[str]:
    """`[.tranibor/<name>]`: what a commit must never carry."""
    return [run_path(name)]
