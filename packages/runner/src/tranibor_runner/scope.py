# SPDX-License-Identifier: Apache-2.0
"""Scope check: what the agent really modified.

The refused permission is a shortcut; the guarantee is here: we look at the diff,
we revert what goes beyond, we ask again once, and if some remains we block.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from tranibor_contracts import StageInput
from tranibor_contracts.wire import run_relative
from tranibor_core import matches_any
from tranibor_core.repositories import in_every_member

from .workspace import RUNNER_FILES, Workspace


@dataclass
class ScopeCheck:
    """Result of a scope check."""

    changed: list[str] = field(default_factory=list)
    out_of_scope: list[str] = field(default_factory=list)
    reverted: list[str] = field(default_factory=list)
    remaining: list[str] = field(default_factory=list)
    #: Changed, beyond the scope, and brought in by the base branch the agent merged or rebased onto (ADR
    #: 0315 §6): charged to nobody, never reverted.
    from_base: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.remaining

    def prompt(self) -> str:
        return "\n".join(
            [
                "Files outside the allowed paths, or under a path the project's policy forbids "
                "(scope.deny_paths), were changed; I reverted them:",
                *[f"- `{path}`" for path in self.reverted],
                "",
                "If one of them is essential, call `request_scope_change(paths, justification)`.",
                "If it is a problem you noticed on the way, call `report_finding(...)`.",
                "Then resume your work within the allowed paths, and update `.tranibor/result.json`.",
            ]
        )


def read_only_paths(stage_input: StageInput) -> list[str]:
    """The directories of a scope's `read` members (ADR 0275 §4), as patterns relative to the workspace's
    root: the agent reads them and never changes them, so a change there is out of scope like a path the
    policy forbids. Empty for a scope of one, and for a scope whose members are all written to."""
    section = stage_input.delivery
    members = (section.repositories if section is not None else None) or []
    return [f"{member.path}/**" for member in members if member.access == "read"]


def with_read_only_denied(stage_input: StageInput) -> StageInput:
    """`stage_input` with its read members' directories added to the paths it must never write
    (`permissions.deny_paths`): the agent's guard refuses a write there, the task names them, and the scope
    check reverts what got through. In a scope of several, the policy's denied paths, written from a
    repository's root, are denied under every member's directory too (`client/.github/workflows/ci.yml`).
    The same stage input when it has none."""
    section = stage_input.delivery
    members = [str(m.path) for m in (section.repositories if section is not None else None) or []]
    denied = in_every_member(stage_input.permissions.deny_paths, members)
    extra = [
        path
        for path in [*denied, *read_only_paths(stage_input)]
        if path not in stage_input.permissions.deny_paths
    ]
    extra = list(dict.fromkeys(extra))
    if not extra:
        return stage_input
    permissions = stage_input.permissions.model_copy(
        update={"deny_paths": [*stage_input.permissions.deny_paths, *extra]}
    )
    return stage_input.model_copy(update={"permissions": permissions})


def outside_scope(path: str, allowed_paths: list[str], denied_paths: list[str]) -> bool:
    """Whether a changed file is beyond the scope: under a path the policy forbids
    (`scope.deny_paths`, C2), whatever the allowed paths say, or outside the allowed paths when
    there are some."""
    if matches_any(path, denied_paths):
        return True
    return bool(allowed_paths) and not matches_any(path, allowed_paths)


async def check_scope(
    workspace: Workspace,
    base: str,
    allowed_paths: list[str],
    *,
    revert: bool = True,
    denied_paths: list[str] | None = None,
    fetch_base: Callable[[], Awaitable[object]] | None = None,
) -> ScopeCheck:
    """Compare the diff to the authorised scope and revert the overflows.

    What the base branch brought in is no overflow (ADR 0315 §6): an agent that merged or rebased its branch
    onto the base leaves in the tree every file the base changed, which the run did not write. Those files
    keep the base's version, are listed in `from_base`, and are never reverted; one the agent changed on top
    of the base's version is the run's, as before. `fetch_base` gets the freshest base first (the agent's own
    fetch never reaches the runner's repository), and only when something lies beyond the scope."""
    changed = await workspace.changed_files(base)
    ignored = set(RUNNER_FILES)
    denied = list(denied_paths or [])
    candidates = [path for path in changed if path not in ignored]
    if not allowed_paths and not denied:
        return ScopeCheck(changed=candidates)
    outside = [path for path in candidates if outside_scope(path, allowed_paths, denied)]
    # What the base holds is no write of the run's: reverting it undid `main` (LEARNING-107).
    from_base: list[str] = []
    if outside:
        if fetch_base is not None:
            await fetch_base()
        from_base = await workspace.brought_from_the_base(outside, base)
    out_of_scope = [path for path in outside if path not in from_base]
    check = ScopeCheck(changed=candidates, out_of_scope=out_of_scope, from_base=from_base)
    if out_of_scope and revert:
        check.reverted = await workspace.revert_paths(out_of_scope, base)
        still = await workspace.changed_files(base)
        check.remaining = [
            path
            for path in still
            if path not in ignored and path not in from_base and outside_scope(path, allowed_paths, denied)
        ]
    elif out_of_scope:
        check.remaining = list(out_of_scope)
    return check


def config_files_touched(changed: list[str], workspace_path: Path) -> list[str]:
    """Tranibor configuration files modified: always suspect, never silent. The run directory under
    either name (ADR 0226, R9a), its result excepted."""
    return [
        path
        for path in changed
        if (inside := run_relative(path)) not in (None, "") and inside != "result.json"
    ]
