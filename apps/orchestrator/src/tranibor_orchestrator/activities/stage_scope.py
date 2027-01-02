# SPDX-License-Identifier: Apache-2.0
"""What a stage clones: the work item's scope (ADR 0124, ADR 0275), as its stage input's `delivery` section.

`stage` reads these helpers from here (S47-33 keeps it small); the scope itself is decided by
`tranibor_core.repositories` through `repositories`.
"""

from __future__ import annotations

from typing import Any

import structlog
from tranibor_contracts import HostedCall, Workflow
from tranibor_contracts.delivery import DiffBound, DiffBounds, Repository, StageDelivery, declared_bound
from tranibor_core import known_gates

from .base import work_item_workflow
from .plan import StagePlan
from .repositories import fix, scope_of, scope_or_none, stage_delivery

logger = structlog.get_logger(__name__)

#: The guarantee whose bound the agent is told (`delivery.diff_bound`).
DIFF_SIZE_GATE = "diff_size_max"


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
        fix(bundle, item, members[0], [*(plan.outputs or []), *(plan.optional_outputs or [])])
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


def diff_bound_of(
    workflow: Workflow, transition_id: str, scope: DiffBounds, size: str | None
) -> DiffBound | None:
    """The bound on the work item's diff a step is told, as `diff_size_max` will hold it: the declaration on
    the step's own transition when it has one (an audit step's `files: 0` included), else the strictest of
    the workflow's other declarations that let a change through (`files` above 0: a step that must change
    nothing bounds that step, not the work item). `None` when the workflow declares none."""
    declared = [
        (t.id, gate.params) for t in workflow.transitions for gate in t.gates if gate.name == DIFF_SIZE_GATE
    ]
    policy = scope.for_size(size)
    own = [declared_bound(params, policy, size) for tid, params in declared if tid == transition_id]
    others = [declared_bound(params, policy, size) for tid, params in declared if tid != transition_id]
    bounds = own or [bound for bound in others if bound.files > 0]
    if not bounds:
        return None
    return DiffBound(
        files=min(bound.files for bound in bounds),
        lines=min(bound.lines for bound in bounds),
        size=size if size in ("S", "M", "L", "XL") else None,
        exclude=scope.excluded(),
    )


async def with_diff_bound(
    session: Any, bundle: Any, item: Any, plan: StagePlan, section: StageDelivery | None
) -> StageDelivery | None:
    """The `delivery` section with the bound on the work item's diff the agent is told, for a step that
    clones a repository (it writes the change the bound holds). The bound serves the agent's planning: a
    workflow that cannot be read here costs the step nothing, the section is returned as it was."""
    if section is None or section.repo is None or DIFF_SIZE_GATE not in known_gates():
        # Without the software-delivery plugin no `diff_size_max` is judged: there is no bound to tell.
        return section
    try:
        workflow = await work_item_workflow(session, item)
    except Exception:
        logger.exception("diff bound not told: the workflow could not be read", work_item=item.tracker_key)
        return section
    bound = diff_bound_of(workflow, plan.transition_id, bundle.policy.delivery.scope, item.size)
    return section.model_copy(update={"diff_bound": bound}) if bound is not None else section
