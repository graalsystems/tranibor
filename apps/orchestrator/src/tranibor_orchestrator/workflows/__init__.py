# SPDX-License-Identifier: Apache-2.0
"""Workflows Temporal de Tranibor."""

from __future__ import annotations

from ..activities.interpretation import (
    escalation_context,
    load_context,
    record_migration,
    record_platform_wait,
    record_workflow_failure,
    work_item_values,
)
from .account_check import AccountCheck
from .action import ActionWorkflow
from .agent_build import HostedImageBuild
from .agent_session import AgentSessionPod
from .app_rollout import AppRollout
from .evals import EvalMatrix
from .findings import FindingsTriage
from .interpreter import WorkflowInterpreter
from .knowledge import KnowledgeSync
from .knowledge_audit import KnowledgeAudit
from .knowledge_distill import KnowledgeDistill
from .lent_turn import LentTurn
from .memory import MemoryIngestion
from .provisioning import ProjectProvisioning
from .reconciliation import TrackerReconciliation
from .render_check import RenderCheck
from .run_cancellation import RunCancellation
from .trial import AgentTrial

ALL_WORKFLOWS = [
    WorkflowInterpreter,
    ActionWorkflow,
    FindingsTriage,
    ProjectProvisioning,
    MemoryIngestion,
    EvalMatrix,
    TrackerReconciliation,
    AgentTrial,
    KnowledgeSync,
    KnowledgeAudit,
    KnowledgeDistill,
    HostedImageBuild,
    AgentSessionPod,
    RunCancellation,
    AccountCheck,
    LentTurn,
    RenderCheck,
    AppRollout,
]

WORKFLOW_ACTIVITIES = [
    load_context,
    record_workflow_failure,
    record_migration,
    record_platform_wait,
    escalation_context,
    work_item_values,
]

__all__ = [
    "ALL_WORKFLOWS",
    "WORKFLOW_ACTIVITIES",
    "AccountCheck",
    "ActionWorkflow",
    "AgentSessionPod",
    "AgentTrial",
    "AppRollout",
    "EvalMatrix",
    "FindingsTriage",
    "HostedImageBuild",
    "KnowledgeAudit",
    "KnowledgeDistill",
    "KnowledgeSync",
    "LentTurn",
    "MemoryIngestion",
    "ProjectProvisioning",
    "RenderCheck",
    "RunCancellation",
    "TrackerReconciliation",
    "WorkflowInterpreter",
]
