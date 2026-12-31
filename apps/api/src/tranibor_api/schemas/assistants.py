# SPDX-License-Identifier: Apache-2.0
"""Assistant installations (ADR 0133): the DTOs of `/orgs/{org}/assistants`, as the contract declares them."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .agents import AgentAccessModel, AgentGuardrails
from .assistant_catalogue import AssistantMemorySpace, AssistantNeed, AssistantTaskDecl
from .base import Dto

SLUG = r"^[a-z0-9][a-z0-9-]{0,62}$"
NEED = r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$"
Channel = Literal["stable", "candidate"]
Status = Literal["incomplete", "ready", "suspended"]
#: The most bases one knowledge need is bound to (ADR 0159).
MAX_BOUND_BASES = 20
BASE_SLUG = r"^[a-z0-9][a-z0-9-]{0,62}$"
KnowledgeBases = Annotated[list[Annotated[str, Field(pattern=BASE_SLUG)]], Field(max_length=MAX_BOUND_BASES)]


class AssistantInstall(Dto):
    plugin: str = Field(pattern=SLUG)
    assistant: str = Field(pattern=SLUG)
    slug: str | None = Field(default=None, pattern=SLUG)
    config: dict[str, Any] = Field(default_factory=dict)
    owner_groups: list[str] = Field(default_factory=list)
    audience_groups: list[str] = Field(default_factory=list)
    channel: Channel = "stable"
    #: Knowledge needs bound at install, each to the slugs of existing bases (ADR 0159).
    knowledge_bindings: dict[str, KnowledgeBases] = Field(default_factory=dict)


class AssistantUpdate(Dto):
    config: dict[str, Any] | None = None
    owner_groups: list[str] | None = None
    audience_groups: list[str] | None = None
    channel: Channel | None = None
    policy_overrides: dict[str, Any] | None = None


class AssistantBind(Dto):
    connector: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    #: A write's approval, raised above the manifest's (`inline` to `console`), never below it (S63-10).
    approval: Literal["inline", "console"] | None = None


#: The most operations one need switches off (a need declares a handful).
MAX_DISABLED_OPERATIONS = 200


class AssistantNeedOperations(Dto):
    """The operations of a bound need switched off for this installation (OR-1210, ADR 0281): the whole
    list, empty to switch every one back on. A restriction only: an operation left out is still under the
    connector's own rule, which a switch here never opens."""

    disabled: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=128)]], Field(max_length=MAX_DISABLED_OPERATIONS)
    ] = Field(default_factory=list)


class AssistantKnowledgeBind(Dto):
    """The whole list of bases a knowledge need is bound to; empty unbinds it (ADR 0159)."""

    bases: KnowledgeBases


class AssistantKnowledgeBinding(Dto):
    name: str
    bases: list[str]
    enabled: bool


class AssistantBinding(Dto):
    need: str
    connector: str
    operations: list[str]
    identity: Literal["service", "user_exchange", "user_consent"]
    approval: Literal["none", "inline", "console"] | None = None
    enabled: bool
    #: The operations switched off for this installation (OR-1210, ADR 0281).
    disabled_operations: list[str] = Field(default_factory=list)


class AssistantStop(Dto):
    """Who stopped the assistant, when and why (ADR 0142 §4 bis)."""

    at: datetime
    by: str
    reason: str


class AssistantLaunchBind(Dto):
    """Where a launch is bound (ADR 0158): a team's project of the organisation and one of its workflows."""

    project: str = Field(pattern=SLUG)
    workflow: str = Field(min_length=1, max_length=64)
    enabled: bool = True


class AssistantLaunch(Dto):
    """A launch the manifest declares, with its binding when it has one (ADR 0158)."""

    name: str
    description: str
    required: bool
    input_schema: dict[str, Any] = Field(default_factory=dict)
    project: str | None = None
    workflow: str | None = None
    enabled: bool
    bound_by: str | None = None


class Assistant(Dto):
    id: str
    slug: str
    plugin: str
    plugin_version: str
    assistant_name: str
    display_name: str | None = None
    config: dict[str, Any]
    owner_groups: list[str]
    audience_groups: list[str]
    channel: Channel
    status: Status
    #: Set while a person has stopped the assistant: `status` then reads `suspended`.
    stopped: AssistantStop | None = None
    policy_overrides: dict[str, Any]
    bindings: list[AssistantBinding]
    #: The workflows the assistant may propose to start, and where each is bound (ADR 0158).
    launches: list[AssistantLaunch] = Field(default_factory=list)
    knowledge_bindings: list[AssistantKnowledgeBinding] = Field(default_factory=list)
    created_by: str | None = None
    created_at: datetime


class AssistantMadeOfAgent(Dto):
    """The agent an installation's conversations run (S63-88): the plugin ships it, so it changes only with a
    new plugin version."""

    slug: str
    #: The version a conversation of the caller loads now; None when it could not be resolved.
    version: int | None = None
    #: The model the agent asks for and the one the gateway resolves, in the caller's own space.
    model: AgentAccessModel | None = None
    #: The ceiling of one turn, in dollars (`spec.budget.run_usd`).
    run_budget_usd: float | None = None
    #: Why the version could not be resolved, when it could not.
    refused: str | None = None


class AssistantMadeOf(Dto):
    """What an installed assistant is made of, and where each part is changed (S63-88): the plugin (its
    agent, its manifest), the installation (bindings, settings, overrides), the organisation (its policy)."""

    plugin: str
    plugin_version: str
    agent: AssistantMadeOfAgent | None = None
    #: The budget caps in force: the manifest's `policy.budget`, then the installation's overrides.
    caps: dict[str, float] = Field(default_factory=dict)
    #: The conversation limits in force (`max_turns`, `retention_days`, `idle_close_minutes`).
    conversation: dict[str, int] = Field(default_factory=dict)
    #: The project the model and the guardrails were read in: the caller's own space, where their
    #: conversations run. None while the caller has no space yet (their first conversation creates it).
    space: str | None = None
    #: The guardrails a conversation runs under there, each with the level it comes from.
    guardrails: AgentGuardrails | None = None


class AssistantNotStopped(Dto):
    kind: Literal["turn"] = "turn"
    id: str
    detail: str


class AssistantStopResult(Dto):
    """What stopping an assistant did (`POST /orgs/{org}/assistants/{slug}/stop`, ADR 0142 §4 bis)."""

    slug: str
    status: Literal["suspended"] = "suspended"
    #: Turns in flight whose cancel was requested: each settles at its next model or tool call.
    turns_cancelled: int
    not_stopped: list[AssistantNotStopped] = Field(default_factory=list)


class AssistantList(Dto):
    items: list[Assistant]


class AssistantReadinessItem(Dto):
    kind: Literal[
        "assistant_missing",
        "config_missing",
        "need_unbound",
        "need_not_served",
        "identity_unsupported",
        "need_closed",
        "need_unreachable",
        "web_not_offered",
        "web_engine_not_used",
        "knowledge_not_offered",
        "launch_unbound",
        "launch_workflow_missing",
        "launch_inputs_mismatch",
        "knowledge_unbound",
    ]
    need: str | None = None
    #: The launch, for the `launch_*` kinds (ADR 0158).
    launch: str | None = None
    key: str | None = None
    message: str
    fix_by: Literal["owners", "org_admin"]
    groups: list[str]
    #: An administrator fixes it by binding the need again to the connector it is bound to (S63-89): a
    #: `need_unreachable` warning for a binding that does not lift its connector's `selected_projects`
    #: restriction. The console offers that gesture beside the warning.
    rebind: bool = False


class AssistantReadiness(Dto):
    status: Status
    items: list[AssistantReadinessItem]
    #: What leaves some conversations without a tool the assistant declares but does not hold the
    #: installation back (S63-89): an optional need's closed operations, the web the organisation's governed
    #: search does not serve to a personal space, the knowledge a house assistant older than 0.3.3 does not
    #: reach. Never changes `status`.
    warnings: list[AssistantReadinessItem] = Field(default_factory=list)


class MyAssistant(Dto):
    """An assistant the caller may talk to: the installations whose audience holds them (S63-15)."""

    org: str
    slug: str
    name: str
    display_name: str | None = None
    description: str | None = None
    status: Status
    memory_spaces: list[AssistantMemorySpace] = Field(default_factory=list)
    tasks: list[AssistantTaskDecl] = Field(default_factory=list)
    needs: list[AssistantNeed] = Field(default_factory=list)
    #: The scopes this assistant is the organisation's default for (ADR 0230 section 4); a scope with none
    #: falls back to the first assistant of the list.
    default_for: list[Literal["organisation", "project", "work_item"]] = Field(default_factory=list)
    #: The caller administers the organisation's assistants or is in the installation's owner groups: the
    #: console links the card to the installation's page (S63-88).
    can_manage: bool = False


class AssistantDefaults(Dto):
    """The installed assistant (its slug) that answers a discussion about each scope (ADR 0230)."""

    organisation: str | None = Field(default=None, pattern=SLUG)
    project: str | None = Field(default=None, pattern=SLUG)
    work_item: str | None = Field(default=None, pattern=SLUG)


class MyAssistantList(Dto):
    items: list[MyAssistant]


class ConversationScope(Dto):
    """The subject of a discussion: `project` names a project by its slug (`org:slug` or `slug`), `work_item`
    names a work item by its id or its key; `organisation` has no `ref`. A work item's key may be qualified
    by its organisation, `org:KEY` (`northwind:REC-12`), which names the organisation when the same key exists
    in two of the person's (S63-95)."""

    kind: Literal["organisation", "project", "work_item"]
    ref: str | None = Field(
        default=None,
        max_length=255,
        description=(
            "A project: its slug, `org:slug` or its id. A work item: its id, its key (`REC-12`) or the "
            "key qualified by its organisation, `org:KEY` (`northwind:REC-12`), which settles a key that "
            "exists in two of the person's organisations. Absent for `organisation`."
        ),
    )

    @model_validator(mode="after")
    def _ref_follows_kind(self) -> ConversationScope:
        if (self.kind == "organisation") != (self.ref is None):
            raise ValueError("`ref` is given for a project and a work item, and only for them")
        return self


class MyConversationOpen(Dto):
    """What opens a discussion about something, without naming an assistant (ADR 0236 point 4): the platform
    resolves it. `org` is optional for a person of one organisation; `about` absent is everything;
    `reuse: latest_open` returns the latest discussion with the same focus and assistant that was active in
    the last 24 hours instead of opening another (answered 200; a new one is 201)."""

    org: str | None = Field(default=None, pattern=SLUG)
    about: ConversationScope | None = None
    reuse: Literal["latest_open"] | None = None
    #: The model of the discussion (S63-92, ADR 0327), set on the one opened or reused; `null` goes back to
    #: the assistant version's, on a reused one too (as `PATCH` does); absent leaves a reused one's choice as
    #: it is. Refused `422 model_not_choosable` when the organisation does not allow it.
    model: str | None = Field(default=None, min_length=1, max_length=200)


class AssistantConversationOpen(Dto):
    """What opens an assistant's conversation: an optional context, validated against the manifest's
    `surfaces.embed.context_schema` and given to the agent as data, never as a resolved subject."""

    context: dict[str, Any] | None = None
    #: What the discussion is about (ADR 0230); absent is everything. A project or a work item the person
    #: cannot read is answered 404, as the console answers it.
    scope: ConversationScope | None = None


class AssistantEmbed(Dto):
    """The origins that may frame the installation's embedded component (`config.embed_origins`)."""

    embed_origins: list[str]


class EmbedToken(Dto):
    """The frame token of the embedded component (S63-12): short-lived, one person, one installation."""

    token: str
    expires_in: int
