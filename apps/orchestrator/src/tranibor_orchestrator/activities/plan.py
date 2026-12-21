# SPDX-License-Identifier: Apache-2.0
"""What the interpreter hands to the activities of a step: the plan of a run."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class StagePlan:
    """What the interpreter hands to the activities to prepare a run."""

    project_id: str
    work_item_id: str
    transition_id: str
    role: str
    from_state: str
    to_state: str
    actor: str
    attempt: int
    backend: str | None = None
    model_request: str = "profile:by_size"
    #: The step's reasoning effort (ADR 0255); wins over the agent version's, absent means `auto`.
    effort: str | None = None
    fresh_context: bool = False
    max_turns: int | None = None
    max_minutes: int | None = None
    playbook: str | None = None
    outputs: list[str] | None = None
    #: The outputs the step writes when they apply (ADR 0331, amendment of 2026-12-21); absent for a step that
    #: declares none, so a plan recorded before the field reads the same.
    optional_outputs: list[str] | None = None
    inputs: list[str] | None = None
    #: The declared type of each output (ADR 0049).
    output_types: dict[str, str] | None = None
    #: An agent of the registry (ADR 0033): `slug` or `slug@version`.
    agent: str | None = None
    #: A trial (S32-03): the draft version to run, unpublished — it stands in for a registry agent —
    #: and the budget cap of the trial, which only tightens the run's.
    trial_spec: dict[str, Any] | None = None
    trial_budget_usd: float | None = None
    #: A job step (ADR 0056): `{"command": [...], "image": name | None}`; no model, no key.
    job: dict[str, Any] | None = None
    #: An eval cell's run (S37-10, ADR 0055): `context` (the cell's reduction, still under the
    #: deployment's kill switch), `base_branch` (the toy repository's branch), `facts` (the
    #: ticket's assertions, measured by the runner) and, since S57-09 (ADR 0122), `tools`: the cell's
    #: door, `{max_concurrent_calls}` for `scripts`, `None` or absent for `mcp`, still under the
    #: deployment's kill switch. Nothing else ever sets it.
    eval_cell: dict[str, Any] | None = None
    #: The step's last run was offered to its work owner's runner under `preferred` and withdrawn unclaimed at
    #: `prefer_wait_minutes` (#2664): this one is placed on the platform. Set by the interpreter only.
    runner_unclaimed: bool = False
    #: The spec and the plan reach the prompt only when `inputs` names them (#909, ADR 0077 §4). Set by the
    #: interpreter for a work item whose interpreter started after `prompt-documents-declared`; false, every
    #: step's prompt embeds them as before.
    documents_declared: bool = False
