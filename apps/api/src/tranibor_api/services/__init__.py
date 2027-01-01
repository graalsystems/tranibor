# SPDX-License-Identifier: Apache-2.0
"""Services shared by the routers: queries, conversions, side effects.

The routers stay thin; all the logic that can be reused (by the CLI, the orchestrator or the
webhooks) lives here, in one module per subject, re-exported so that `tranibor_api.services.X`
stays the address of everything.
"""

from __future__ import annotations

from typing import Any

from ..tenant_host import org_base_url
from .artifacts import record_held_note
from .change_requests import members_with_change
from .costs import (
    estimate_cost,
    record_cost,
)
from .decision_ledger import (
    DecidedBy,
    record_decisions,
    record_human_verdict,
    record_reopened,
    record_reroute,
    record_routing,
    record_terminal_outcome,
    record_transition_taken,
)
from .definitions import (
    DEFAULT_POLICY_PRESET,
    DEFAULT_WORKFLOW,
    active_policy,
    active_workflow,
    active_workflow_named,
    closed_policy,
    default_workflow,
    effective_policy,
    effective_policy_and_clamps,
    ensure_defaults,
    policy_engine,
    policy_model,
    project_config,
    publish_workflow,
    report_unenforced_policy,
    require_active_workflows,
    work_item_workflow,
    workflow_model,
    workflow_yaml,
)
from .events import (
    persist_event,
)
from .human_requests import new_human_request
from .journey import journey, move_edge
from .memory import (
    MIN_WORK_ITEMS_PER_GROUP,
    _ab_verdict,
    _window_stats,
    memory_ab_comparison,
)
from .pending_requests import end_run_requests
from .projects import (
    first_pass_merge_rate,
    first_pass_merge_rates,
    project_dto,
    project_stats,
)
from .proposed_actions import awaited_actions, awaited_by_its_run, proposed_actions
from .recurrence import (
    came_back_since,
    reopen_work_item,
    restart_payload,
)
from .routing import (
    WorkItemBirth,
    choose_workflow,
    new_work_item,
    record_labels,
)
from .stopped_work import tell_the_work_stopped
from .tickets import (
    SOFTWARE_DOCUMENTS,
    _temporal_status,
    create_work_item,
    declared_by_the_run,
    human_request_dto,
    internal_work_item_key,
    outputs_to_store,
    run_dto,
    run_summary,
    store_outputs,
    timeline,
    timeline_page,
    tool_connectors_of,
    totals_from,
    tracker_is_internal,
    work_item_dto,
    work_item_dtos,
)
from .tracker_assignee import ForgeAssignees, offer_tracker_assignee


async def task_instruction_values(session: Any, item: Any) -> dict[str, Any] | None:
    """`config` and `preferences` of a task run of an installation (#1784), for the orchestrator's stage;
    imported on use, the assistant services importing this package."""
    from .conversation_instructions import task_instruction_values as values

    return await values(session, item)


async def unclaimed_owners(session: Any, org_id: str, urls: Any) -> list[str]:
    """The GitHub owners of a scope of several repositories its organisation did not claim, for the
    orchestrator's `prepare_stage` (ADR 0275 §8, `git_grants.unclaimed_owners`); imported on use."""
    from .git_grants import unclaimed_owners as unclaimed

    return await unclaimed(session, org_id, urls)


__all__ = [
    "DEFAULT_POLICY_PRESET",
    "DEFAULT_WORKFLOW",
    "MIN_WORK_ITEMS_PER_GROUP",
    "SOFTWARE_DOCUMENTS",
    "DecidedBy",
    "ForgeAssignees",
    "WorkItemBirth",
    "_ab_verdict",
    "_temporal_status",
    "_window_stats",
    "active_policy",
    "active_workflow",
    "active_workflow_named",
    "awaited_actions",
    "awaited_by_its_run",
    "came_back_since",
    "choose_workflow",
    "closed_policy",
    "create_work_item",
    "declared_by_the_run",
    "default_workflow",
    "effective_policy",
    "effective_policy_and_clamps",
    "end_run_requests",
    "ensure_defaults",
    "estimate_cost",
    "first_pass_merge_rate",
    "first_pass_merge_rates",
    "human_request_dto",
    "internal_work_item_key",
    "journey",
    "members_with_change",
    "memory_ab_comparison",
    "move_edge",
    "new_human_request",
    "new_work_item",
    "offer_tracker_assignee",
    "org_base_url",
    "outputs_to_store",
    "persist_event",
    "policy_engine",
    "policy_model",
    "project_config",
    "project_dto",
    "project_stats",
    "proposed_actions",
    "publish_workflow",
    "record_cost",
    "record_decisions",
    "record_held_note",
    "record_human_verdict",
    "record_labels",
    "record_reopened",
    "record_reroute",
    "record_routing",
    "record_terminal_outcome",
    "record_transition_taken",
    "reopen_work_item",
    "report_unenforced_policy",
    "require_active_workflows",
    "restart_payload",
    "run_dto",
    "run_summary",
    "store_outputs",
    "task_instruction_values",
    "tell_the_work_stopped",
    "timeline",
    "timeline_page",
    "tool_connectors_of",
    "totals_from",
    "tracker_is_internal",
    "unclaimed_owners",
    "work_item_dto",
    "work_item_dtos",
    "work_item_workflow",
    "workflow_model",
    "workflow_yaml",
]
