# SPDX-License-Identifier: Apache-2.0
"""What a stage clones: the work item's scope (ADR 0124, ADR 0275), as its stage input's `delivery` section.

`stage` reads these helpers from here (S47-33 keeps it small); the scope itself is decided by
`tranibor_core.repositories` through `repositories`.
"""

from __future__ import annotations

from typing import Any

from tranibor_contracts import HostedCall
from tranibor_contracts.delivery import Repository, StageDelivery

from .plan import StagePlan
from .repositories import fix, scope_of, scope_or_none, stage_delivery


def _clones(workspace: str, *, remote: bool, hosted: HostedCall | None) -> bool:
    """Does the step clone its repositories? A remote agent edits none (ADR 0062), nor does a hosted one
    published with `workspace: none` (S41-18), nor any agent that declares `workspace: none` (ADR 0119)."""
    return not (workspace == "none" or remote or (hosted is not None and hosted.workspace == "none"))


def _scope_section(
    bundle: Any,
    item: Any,
    plan: StagePlan,
    workspace: str,
    members: list[Any],
    *,
    remote: bool,
    hosted: HostedCall | None,
) -> tuple[StageDelivery | None, Repository | None]:
    """The stage input's `delivery` section — what the runner clones, and the lead's commands — and its
    `repo`, the lead the runner clones, `None` when it clones nothing.

    Without `repo` the runner prepares an empty directory. A dummy repository, as we used to send, faked
    a workspace that did not exist and promised a branch nobody would read. What it clones is the work
    item's scope (ADR 0275): its lead alone, at the root, for a scope of one, as before; every member,
    each in its own directory, for a scope of several. The first stage that clones fixes the work item to
    its whole scope, unless it names the repository itself."""
    clones = bool(members) and _clones(workspace, remote=remote, hosted=hosted)
    if clones:
        fix(bundle, item, members[0], plan.outputs or [])
    section = stage_delivery(
        bundle.config,
        item.tracker_key,
        members,
        clones=clones,
        base_branch=None if plan.eval_cell is None else str(plan.eval_cell["base_branch"]),
    )
    return section, section.repo if section is not None else None


def _workspace_and_scope(bundle: Any, item: Any, agent: Any) -> tuple[str, list[Any]]:
    """The workspace the agent declares (ADR 0119) and the repositories the work item works on, its lead
    first (ADR 0124, ADR 0275): `RepositoryRefused` for one the project does not serve, unless nothing is
    cloned."""
    workspace = agent.spec.effective_workspace() if agent is not None else "write"
    return workspace, scope_of(bundle, item) if workspace != "none" else (scope_or_none(bundle, item) or [])
