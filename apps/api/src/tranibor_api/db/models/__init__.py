# SPDX-License-Identifier: Apache-2.0
"""The data model (docs/plan/01 §1.3), split by domain (S47-31). A table holding project data has
`project_id`, under PostgreSQL RLS (`SET app.current_org`) from the outset. Every submodule is imported here:
relationships name classes, and an extension on the same `Base` needs the whole core first. Every name the
former single file exposed, SQLAlchemy's included, is re-exported."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..base import Base, Json, PkMixin, TimestampMixin, utcnow, uuid7
from .agent_sessions import AgentSessionEvent, AgentSessionRecord, ConversationFeedback
from .agent_social import AgentNotification, AgentStar, AgentWatch
from .agents import (
    Agent,
    AgentCredential,
    AgentEvaluation,
    AgentRelease,
    AgentVersion,
    HostedBuildRecord,
    ProjectAgent,
)
from .artifact_records import ArtifactDataRecord, ArtifactPageOpening
from .artifact_sharing import ArtifactGrant, ArtifactRead, ArtifactSchedule, OutputPublication
from .assistant_launches import AssistantLaunchBinding
from .assistant_reads import AssistantRead
from .assistants import (
    AssistantInstallation,
    AssistantKnowledgeBinding,
    AssistantToolBinding,
    ConnectedAccount,
    ConversationAction,
    ConversationInterface,
    ConversationSource,
)
from .audit import AuditChainHead, AuditCheckpoint, AuditExportCursor, AuditLog, NetworkDecision
from .automation_grants import AutomationGrant
from .capabilities import RunCapabilityGrant
from .change_requests import CHANGE_REQUEST_STATES, ChangeRequest
from .chat import ChatEventRecord, EventProposal, EventRule
from .code_sessions import CodeSession
from .connectors import (
    ConnectorOperation,
    GitHubAppRegistration,
    GitHubInstallation,
    McpServerRequest,
    OrgConnector,
    OrgConnectorProject,
    OrgEgressRule,
    ProjectOperationPolicy,
)
from .core_objects import is_core_object
from .costs import BudgetAlert, CostLedger
from .erased_projects import ErasedProject
from .gateway import BackendRegistryRow, GatewayKeyRow, ModelCatalogueRow
from .identity import (
    ApiToken,
    DeviceAuthorization,
    LinkedAccount,
    MachineAccount,
    Membership,
    Organization,
    OrgGroup,
    OrgGroupMember,
    OrgSlugAlias,
    OwnerTicket,
    User,
    UserAvatar,
    UserSession,
)
from .installation import Installation
from .knowledge import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDistillationPart,
    KnowledgeDocument,
    KnowledgeGrant,
    KnowledgeSource,
    KnowledgeUpdateProposal,
)
from .knowledge_conflicts import KnowledgeConflict
from .knowledge_ocr import KnowledgeOcrPage
from .lent_accounts import LentAccount
from .memory import MemoryFact, MemoryProfile, MemoryStore
from .memory_ingestion import MemoryIngestionRecord
from .notices import NoticeChannel, PersonalNotice, PlaceNotice
from .offered_knowledge import KnowledgeSeedTombstone
from .outposts import Outpost, OutpostCall, OutpostEnrolment, OutpostInstance, OutpostRun
from .passkeys import Passkey, PasskeyChallenge
from .plugins import OrgPlugin, OrgPluginApproval, OrgPluginFile
from .projects import Connector, ModelProfileRow, OrgWorkflow, PolicyDef, Project, Template, WorkflowDef
from .providers import ModelProviderRow
from .push import PushDelivery, PushSubscription
from .releases import Deployment, Release
from .retention import RetentionPass
from .runner_capacity import RunnerCapacityReport
from .runs import (
    A2aPushConfig,
    Action,
    ActionEffect,
    ArtifactHead,
    ArtifactRecord,
    DecisionRecordRow,
    HandOffReceipt,
    ReceivedEvent,
    TriggerToken,
    WebhookDelivery,
)
from .saml import OrgSamlIdp, SamlConsumedAssertion
from .secrets import OrgSecret, RemoteCredential, TemporalDataKey
from .skills import Skill, SkillVersion
from .spaces import OrgSpacePolicy as OrgSpacePolicy  # re-exported: the index is at its 400 lines
from .tasks import Delegation, TaskEvent, TaskSubscription
from .tool_offers import ToolOffer
from .usage import UsageActivity as UsageActivity
from .usage import UsageMonthRow as UsageMonthRow
from .work_item_dependencies import WorkItemDependency
from .work_items import (
    PERSON_SESSION_CREDENTIALS,
    RESPONSIBILITY_AUDIT_ACTIONS,
    RESPONSIBILITY_GESTURES,
    RESPONSIBLE_SOURCES,
    RESPONSIBLE_STATES,
    Event,
    Finding,
    HumanRequest,
    Run,
    RunEvent,
    WorkItem,
    WorkItemResponsibility,
)
from .write_batches import WriteBatch, WriteBatchLine

ALL_TABLES = [
    Organization,
    User,
    Membership,
    Installation,
    RunnerCapacityReport,
    Project,
    MachineAccount,
    OrgGroup,
    OrgGroupMember,
    AssistantInstallation,
    AssistantRead,
    AssistantLaunchBinding,
    AssistantToolBinding,
    TaskSubscription,
    TaskEvent,
    ChatEventRecord,
    EventProposal,
    EventRule,
    Delegation,
    ConnectedAccount,
    Connector,
    NoticeChannel,
    PersonalNotice,
    PlaceNotice,
    WorkflowDef,
    PolicyDef,
    ModelProfileRow,
    Template,
    WorkItem,
    Run,
    RunEvent,
    HumanRequest,
    Event,
    Finding,
    ChangeRequest,
    WorkItemDependency,
    Release,
    Deployment,
    CostLedger,
    AuditLog,
    AuditChainHead,
    AuditCheckpoint,
    AuditExportCursor,
    ApiToken,
    MemoryFact,
    WebhookDelivery,
    BackendRegistryRow,
    GatewayKeyRow,
    Agent,
    AgentVersion,
    ProjectAgent,
    Skill,
    SkillVersion,
    AgentCredential,
    KnowledgeBase,
    AssistantKnowledgeBinding,
    KnowledgeDocument,
    KnowledgeSeedTombstone,
    KnowledgeUpdateProposal,
    KnowledgeChunk,
    KnowledgeSource,
    OrgPlugin,
    OrgPluginFile,
    OrgPluginApproval,
    Outpost,
    OutpostInstance,
    OutpostEnrolment,
    OutpostCall,
]


__all__ = [
    "ALL_TABLES",
    "CHANGE_REQUEST_STATES",
    "PERSON_SESSION_CREDENTIALS",
    "RESPONSIBILITY_AUDIT_ACTIONS",
    "RESPONSIBILITY_GESTURES",
    "RESPONSIBLE_SOURCES",
    "RESPONSIBLE_STATES",
    "A2aPushConfig",
    "Action",
    "ActionEffect",
    "Agent",
    "AgentCredential",
    "AgentEvaluation",
    "AgentNotification",
    "AgentRelease",
    "AgentSessionEvent",
    "AgentSessionRecord",
    "AgentStar",
    "AgentVersion",
    "AgentWatch",
    "Any",
    "ApiToken",
    "ArtifactDataRecord",
    "ArtifactGrant",
    "ArtifactHead",
    "ArtifactPageOpening",
    "ArtifactRead",
    "ArtifactRecord",
    "ArtifactSchedule",
    "AssistantInstallation",
    "AssistantKnowledgeBinding",
    "AssistantLaunchBinding",
    "AssistantRead",
    "AssistantToolBinding",
    "AuditChainHead",
    "AuditCheckpoint",
    "AuditExportCursor",
    "AuditLog",
    "AutomationGrant",
    "BackendRegistryRow",
    "Base",
    "BigInteger",
    "Boolean",
    "BudgetAlert",
    "ChangeRequest",
    "ChatEventRecord",
    "CheckConstraint",
    "CodeSession",
    "ConnectedAccount",
    "Connector",
    "ConnectorOperation",
    "ConversationAction",
    "ConversationFeedback",
    "ConversationInterface",
    "ConversationSource",
    "CostLedger",
    "DateTime",
    "DecisionRecordRow",
    "Delegation",
    "Deployment",
    "DeviceAuthorization",
    "ErasedProject",
    "Event",
    "EventProposal",
    "EventRule",
    "Finding",
    "Float",
    "ForeignKey",
    "GatewayKeyRow",
    "GitHubAppRegistration",
    "GitHubInstallation",
    "HandOffReceipt",
    "HostedBuildRecord",
    "HumanRequest",
    "Index",
    "Installation",
    "Integer",
    "Json",
    "KnowledgeBase",
    "KnowledgeChunk",
    "KnowledgeConflict",
    "KnowledgeDistillationPart",
    "KnowledgeDocument",
    "KnowledgeGrant",
    "KnowledgeOcrPage",
    "KnowledgeSeedTombstone",
    "KnowledgeSource",
    "KnowledgeUpdateProposal",
    "LargeBinary",
    "LentAccount",
    "LinkedAccount",
    "MachineAccount",
    "Mapped",
    "McpServerRequest",
    "Membership",
    "MemoryFact",
    "MemoryIngestionRecord",
    "MemoryProfile",
    "MemoryStore",
    "ModelCatalogueRow",
    "ModelProfileRow",
    "ModelProviderRow",
    "NetworkDecision",
    "NoticeChannel",
    "OrgConnector",
    "OrgConnectorProject",
    "OrgEgressRule",
    "OrgGroup",
    "OrgGroupMember",
    "OrgPlugin",
    "OrgPluginApproval",
    "OrgPluginFile",
    "OrgSamlIdp",
    "OrgSecret",
    "OrgSlugAlias",
    "OrgWorkflow",
    "Organization",
    "Outpost",
    "OutpostCall",
    "OutpostEnrolment",
    "OutpostInstance",
    "OutpostRun",
    "OutputPublication",
    "OwnerTicket",
    "Passkey",
    "PasskeyChallenge",
    "PersonalNotice",
    "PkMixin",
    "PlaceNotice",
    "PolicyDef",
    "Project",
    "ProjectAgent",
    "ProjectOperationPolicy",
    "PushDelivery",
    "PushSubscription",
    "ReceivedEvent",
    "Release",
    "RemoteCredential",
    "RetentionPass",
    "Run",
    "RunCapabilityGrant",
    "RunEvent",
    "RunnerCapacityReport",
    "SamlConsumedAssertion",
    "Skill",
    "SkillVersion",
    "String",
    "TaskEvent",
    "TaskSubscription",
    "Template",
    "TemporalDataKey",
    "Text",
    "TimestampMixin",
    "ToolOffer",
    "TriggerToken",
    "UniqueConstraint",
    "User",
    "UserAvatar",
    "UserSession",
    "WebhookDelivery",
    "WorkItem",
    "WorkItemDependency",
    "WorkItemResponsibility",
    "WorkflowDef",
    "WriteBatch",
    "WriteBatchLine",
    "datetime",
    "false",
    "func",
    "is_core_object",
    "mapped_column",
    "relationship",
    "text",
    "utcnow",
    "uuid7",
]
