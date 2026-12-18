# SPDX-License-Identifier: Apache-2.0
"""The data model (docs/plan/01 §1.3), split by domain (S47-31).

A table holding project data has `project_id`, under PostgreSQL RLS (`SET app.current_org`) from the outset.

Every submodule is imported here: relationships refer to classes by name, and an extension registering its
models in the same `Base` needs the whole core first. Every name the single file exposed before the split,
SQLAlchemy's included, is re-exported, so no importer changes.
"""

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
    ConversationSource,
)
from .audit import AuditChainHead, AuditCheckpoint, AuditExportCursor, AuditLog, NetworkDecision
from .capabilities import RunCapabilityGrant
from .change_requests import CHANGE_REQUEST_STATES, ChangeRequest
from .chat import ChatEventRecord, EventProposal, EventRule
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
    MemoryFact,
    MemoryProfile,
    MemoryStore,
)
from .lent_accounts import LentAccount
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
from .tasks import Delegation, TaskEvent, TaskSubscription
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

ALL_TABLES = [
    Organization,
    User,
    Membership,
    Installation,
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


def is_core_object(obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any) -> bool:
    """Alembic's `include_object` filter: the core migrations describe only THEIR tables.

    An extension registers its models in the same `Base`, which is what puts them in `create_all()`,
    and creates its tables through its own migration branch (`tranibor.migrations`). Without this
    filter, an autogeneration run with an extension installed would put its tables in a core
    migration, and the models/migrations comparison of the core would see them as missing. A table
    belongs to the core if its class is defined in `tranibor_api`; an extension's tables do not.
    """
    if type_ != "table":
        return True
    return name in {
        mapper.class_.__tablename__
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("tranibor_api.")
    }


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
    "BackendRegistryRow",
    "Base",
    "BigInteger",
    "Boolean",
    "BudgetAlert",
    "ChangeRequest",
    "ChatEventRecord",
    "CheckConstraint",
    "ConnectedAccount",
    "Connector",
    "ConnectorOperation",
    "ConversationAction",
    "ConversationFeedback",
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
    "KnowledgeDistillationPart",
    "KnowledgeDocument",
    "KnowledgeGrant",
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
    "Run",
    "RunCapabilityGrant",
    "RunEvent",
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
