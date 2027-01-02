# SPDX-License-Identifier: Apache-2.0
"""A person talking to an agent directly (S41-09, ADR 0080 §10): the DTOs of `openapi.yaml`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr
from tranibor_contracts import Effort
from tranibor_core.subscription_usage import MAX_COUNT

from .base import Dto, PageMeta, absent
from .conversation_actions import Phrase
from .lent_subscriptions import AccountCheckWindow
from .tickets import ContextBreakdownDto

SLUG = r"^[a-z0-9][a-z0-9-]{0,62}$"


class AgentInputMessage(Dto):
    role: Literal["user"] = "user"
    content: str = Field(min_length=1, max_length=65_536)


class AgentResponseCreate(Dto):
    """One turn of a conversation: a new session when `session_id` is absent, the next turn of it
    otherwise. The agent's own spec decides the model, the instructions and the tools."""

    #: The project the session works in: its budget pays, its rights bound the tools.
    project: str = Field(pattern=SLUG)
    input: str | list[AgentInputMessage] = Field(min_length=1)
    session_id: str | None = None
    #: Answer as server-sent events rather than one JSON body.
    stream: bool = False
    #: A cap of the caller's on the whole session; the project's budgets still apply. Only when it opens.
    max_usd: float | None = Field(default=None, gt=0, le=100)


class AgentOutputText(Dto):
    type: Literal["output_text"] = "output_text"
    text: str


class AgentOutputMessage(Dto):
    type: Literal["message"] = "message"
    role: Literal["assistant"] = "assistant"
    content: list[AgentOutputText]


class AgentResponseError(Dto):
    #: `budget_exceeded`, `model_error`, `max_turns`, `tool_calls_exceeded`.
    code: str
    message: str


class AgentResponseUsage(Dto):
    input_tokens: int = 0
    output_tokens: int = 0
    turns: int = 0
    tool_calls: int = 0


class AgentTurnUsage(Dto):
    """What one answer cost (S63-87): the model, the tokens, the tool calls, the money and the time of the
    turn that gave it, journaled as numbers and labels only (`turn.usage`)."""

    #: The model the conversation calls (its profile or alias, as the gateway knows it).
    model: str | None = None
    #: The provider's model behind it: the catalogue's `provider_model`, else what the gateway reported.
    provider_model: str | None = None
    #: The prompt tokens of every call of the turn, added up; of them, the cache's reads and writes (S63-140,
    #: null on a turn that predates them).
    input_tokens: int = 0
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    output_tokens: int = 0
    model_calls: int | None = None
    tool_calls: int = 0
    #: The turn's spend as the gateway booked it; null when it could not be read back.
    cost_usd: float | None = None
    #: `subscription`: the turn was answered on its person's own AI account, theirs to pay for: no money is
    #: told. Null: the organisation's gateway.
    credential: Literal["subscription"] | None = None
    #: From the turn's start to its settlement, in seconds.
    duration_s: float | None = None
    #: S63-161: the turn ended with nothing to show (it failed, or completed with an empty answer) and was
    #: still paid for and counted in the spend; the console says so beside the cost.
    without_result: bool = False
    #: What filled the context at the turn's last measured call (ADR 0141): read from the journal's
    #: `context.breakdown` rows, never written in `turn.usage`.
    context: ContextBreakdownDto | None = None


class AgentCitation(BaseModel):
    """A passage or document a knowledge tool returned in the turn (ADR 0139 §3)."""

    model_config = ConfigDict(extra="allow")

    document_id: str
    title: str | None = None
    version: str | None = None
    base: str | None = None


class AgentPendingAction(Dto):
    """A write the assistant proposed that the person has not decided: decided in the console."""

    id: str
    summary: str
    confirm_url: str
    #: The proposal in plain English, without JSON or slugs (S63-126): what the MCP door tells the person.
    title: str | None = Field(default=None, exclude_if=absent)


class AgentMissingAccount(Dto):
    need: str
    connect_url: str


StepKind = Literal["read", "search", "knowledge", "web", "file", "propose", "research"]
SourceKind = Literal["work_item", "run", "artifact", "document", "web", "file"]
#: What a client may ask a streamed turn to add (`ConversationMessageCreate.events`).
StreamedEvent = Literal["steps", "sources", "proposals"]


class AgentStep(Dto):
    """One thing the assistant did during a turn, as plain words (S63-52, ADR 0235): a label, never the
    tool's name nor what it returned. The `step` event and `messages[].steps[]` carry the same shape."""

    id: str
    kind: StepKind
    label: str
    #: The console's catalogue key that says `label` in the person's language, and what fills its
    #: `{placeholders}` (S63-97). `label` stays, in English, for a client that does not know the key and for
    #: journal rows written before the key existed (both fields absent there).
    label_key: str | None = None
    params: dict[str, str] | None = None
    url: str | None = None
    state: Literal["started", "done", "failed"] = "done"
    #: A step that could not read a source because the person has not connected her own account there
    #: (S63-67): the connector, and the console page that starts the connection. Absent otherwise.
    connector: str | None = None
    connect_url: str | None = None


class AgentSource(Dto):
    """A numbered source of the answer: what the turn read and may cite as `[n]`."""

    n: int
    kind: SourceKind
    title: str
    #: The console's catalogue key that says `title` in the person's language, and what fills its
    #: `{placeholders}` (S63-94, as `AgentStep.label_key` in S63-97): set on the titles the server words
    #: itself (a list read: "What waits for you", "Project {project}"); absent on a title that is the thing's
    #: own name (a ticket's key and title, an artefact, a web page) and on journal rows from before the key.
    #: `title` stays, in English, for a client that does not know the key.
    title_key: str | None = None
    params: dict[str, str] | None = None
    version: str | None = None
    url: str
    read_at: datetime


class AgentDecision(Dto):
    """A request the assistant left a draft for in this turn (S63-64, ADR 0163 amended): the console reads the
    work item and shows the draft, labelled to review, under the decision bar. Ids only."""

    work_item: str
    request: str


class AgentReach(Dto):
    """What the turn actually read, counted by the server (not by the model): `Searched: 3 projects,
    5 bases`. Every count is of distinct things read."""

    projects: int = 0
    work_items: int = 0
    bases: int = 0
    web_pages: int = 0


class UsageNotice(Dto):
    """A usage rule of the organisation, as the person reads it (ADR 0406)."""

    rule: str
    version: int = 1
    says: str


class UsageAck(Dto):
    """The person goes on past a usage rule (ADR 0406 §3)."""

    #: `usage.ack` of the 409 `usage_confirm`, for the same message in the same discussion.
    ack: str = Field(min_length=1, max_length=2000)
    reason: Literal["for_work", "agreed", "one_time"] | None = None


class AgentResponse(Dto):
    """The Responses API's shape, the part a client reads."""

    id: str
    object: Literal["response"] = "response"
    session_id: str
    status: Literal["completed", "failed"]
    output: list[AgentOutputMessage] = Field(default_factory=list)
    output_text: str = ""
    usage: AgentResponseUsage = Field(default_factory=AgentResponseUsage)
    error: AgentResponseError | None = None
    #: The model the conversation called for this answer (S63-87); null outside a conversation's turn.
    model: str | None = None
    #: The memory spaces the turn wrote or proposed in (a conversation with an assistant).
    memory_updated: list[str] = Field(default_factory=list)
    #: What the MCP door's answer carries for the same turn (S67-08, ADR 0154 §4, G1): read from the turn's
    #: journal by `conversation_signals`, so the two surfaces cannot say different things.
    citations: list[AgentCitation] = Field(default_factory=list)
    pending_actions: list[AgentPendingAction] = Field(default_factory=list)
    missing_accounts: list[AgentMissingAccount] = Field(default_factory=list)
    #: The numbered sources the turn read (S63-52): `[n]` in the text is `sources[n - 1]`. `citations` stays.
    sources: list[AgentSource] = Field(default_factory=list)
    reach: AgentReach = Field(default_factory=AgentReach)
    #: S63-161: what the turn cost, on the answer of a turn that ended without a result (a failure, an empty
    #: text) once its spend is booked; null otherwise, and when the gateway had not written the spend yet.
    turn_usage: AgentTurnUsage | None = None
    #: What a usage rule says beside the answer (ADR 0406); null when none spoke. Not kept with the message.
    usage_notice: UsageNotice | None = None
    #: What the loop summed from its calls' `usage`, cache keys included (ADR 0289): never on the wire, kept
    #: for the settlement of a turn whose gateway has not written its spend yet.
    _measured: dict[str, int] = PrivateAttr(default_factory=dict)

    @property
    def measured(self) -> dict[str, int]:
        return self._measured


class AgentDelta(Dto):
    """A `response.output_text.delta` event: one chunk of what the model streamed (a turn of a durable
    conversation); a `/responses` session sends the whole text in one."""

    type: Literal["response.output_text.delta"] = "response.output_text.delta"
    response_id: str
    delta: str


class AgentSessionEventDto(Dto):
    seq: int
    type: str
    ts: datetime
    payload: dict[str, Any] = Field(default_factory=dict)


class AgentSession(Dto):
    id: str
    agent: str
    agent_version: int
    project: str
    status: Literal["open", "idle", "closed", "failed"]
    reason: str | None = None
    model: str
    responses: int
    tool_calls: int
    cost_usd: float
    created_at: datetime
    expires_at: datetime
    closed_at: datetime | None = None
    events: list[AgentSessionEventDto] = Field(default_factory=list)


# ───────────── a durable conversation (S63-04, ADR 0134) ─────────────


class ConversationSummary(Dto):
    """A row of the caller's conversations."""

    id: str
    #: Generated from the first exchange; null before it.
    title: str | None = None
    agent: str
    agent_version: int
    #: The installation of the assistant, when it is one.
    installation_id: str | None = None
    #: What it is about (ADR 0230): everything (`organisation`), one project or one work item.
    scope_kind: Literal["organisation", "project", "work_item"] = "organisation"
    #: The project's id or the work item's id, never a name or a key (they can be renamed).
    scope_ref: str | None = None
    #: The project's name or the work item's title, for a list; null for `organisation`.
    scope_name: str | None = None
    #: Actions this conversation proposed that wait for the person's Confirm or Cancel.
    pending_proposals: int = 0
    #: What the discussion started and follows (S63-65): work items it filed that wait for a person's decision
    #: now, and that are not as the discussion last saw them. The person's own rights apply (an unreadable
    #: item counts for nothing).
    followed_waiting: int = 0
    followed_changed: int = 0
    #: The slug of the organisation the conversation belongs to, and of the assistant's installation in it:
    #: with them a screen reaches the assistant's memory and the organisation's routes from any conversation.
    org: str | None = None
    assistant: str | None = None
    #: `idle` is a conversation inactive past its `idle_close_minutes`: a new message reopens it.
    status: Literal["open", "idle", "closed", "failed"]
    turns: int
    cost_usd: float
    max_usd: float | None = None
    #: The conversation's reasoning effort (ADR 0255), over the agent version's, for this conversation only;
    #: null: the version's.
    effort: Effort | None = None
    #: The model its person chose for this conversation (S63-92, ADR 0327); null: the agent version's.
    model: str | None = None
    #: The model its turns call: the chosen one, or the agent version's as resolved when it was last set.
    resolved_model: str | None = None
    created_at: datetime
    last_activity_at: datetime
    #: Where the turns run, recorded at the opening for the conversation's whole life (ADR 0262 §11): the
    #: platform, or its owner's own runner. A conversation opened before it was recorded is `platform`.
    placement: Literal["platform", "personal_runner"] = "platform"
    #: Kept at the top of the person's list (S63-55).
    pinned: bool = False
    #: An action this conversation proposed waits for the person's Confirm or Cancel (`pending_proposals`).
    needs_ok: bool = False
    #: Whole days before the retention loop erases the discussion, counted from its last turn; null before it
    #: has a date. `retention_days` is the policy it was counted with.
    retention_days_left: int | None = None
    retention_days: int | None = None


class ConversationUpdate(Dto):
    """What a person changes of their own discussion (S63-55): its title and whether it is pinned; and its
    reasoning effort (S91-15, ADR 0255), from the next turn on. An effort sent as `null` goes back to the
    agent version's; one left out is untouched."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    pinned: bool | None = None
    effort: Effort | None = None
    #: The model of the discussion from its next turn on (S63-92, ADR 0327), among
    #: `GET /me/conversations/models`; `null` goes back to the agent version's; left out is untouched.
    #: Refused `422 model_not_choosable` when the organisation or the rules do not allow it.
    model: str | None = Field(default=None, min_length=1, max_length=200)


class ConversationReport(Dto):
    """What a finished research left in the discussion (S63-78): the Summary and the numbered Sources the
    run's agent wrote, and the link to the full report. The text is untrusted data (it may come from pages the
    run read): a client shows it as data, with links only to safe addresses. Never the person's own words."""

    summary: str
    sources: list[AgentSource] = Field(default_factory=list)
    link: str


class MessageArtifact(Dto):
    """A version of an artifact an answer's turn wrote (S95-03, ADR 0295 §5): where to read it, never its
    content."""

    #: The artifact's id: `GET /artifacts/{id}`.
    id: str
    #: The name the discussion knows it by, and the title the person reads.
    name: str
    title: str | None = None
    #: The version this answer wrote; the artifact may have later ones.
    version: int
    layout: Literal["document", "slides", "sheet", "page", "diagram"] | None = None
    #: Whether that version is restricted (S95-05, ADR 0295 §10): written after a restricted read.
    restricted: bool = False


class MessageInterface(Dto):
    """An MCP server's own interface for a call an answer's turn made (ADR 0353): what the console opens with
    `POST …/interfaces/{id}/open`, never its content."""

    id: str
    #: The connector's name, and the one people read.
    connector: str
    connector_title: str
    operation: str
    #: The tool's title as its server announces it, else the operation's name.
    title: str


#: What `@` names, in the order its groups follow (ADR 0362 §8).
MentionKind = Literal[
    "project",
    "work_item",
    "artifact",
    "knowledge_base",
    "run",
    "workflow",
    "document",
    "agent",
    "assistant",
    "skill",
    "connector",
    "member",
    "group",
    "discussion",
    "automation",
    "decision",
    "finding",
    "plugin",
    "file",
]


class ConversationMention(Dto):
    """An object a message is about (S63-170, ADR 0361 §4)."""

    model_config = ConfigDict(extra="forbid")

    kind: MentionKind
    ref: str = Field(min_length=1, max_length=512)


class ConversationMessageMention(Dto):
    """A mention of a stored message, with the title to draw it with."""

    kind: MentionKind
    ref: str
    title: str
    #: A skill's version, the one the message followed; left out for any other kind (S109-05).
    version: int | None = Field(default=None, exclude_if=absent)


class ConversationMessage(Dto):
    #: `note`: a line the platform wrote (a work item the discussion started moved, S63-65), shown apart.
    role: Literal["user", "assistant", "note"]
    content: str
    #: What the assistant did to answer, and the sources it numbered (S63-52): on an answer only.
    steps: list[AgentStep] = Field(default_factory=list)
    sources: list[AgentSource] = Field(default_factory=list)
    #: The answer's number for `POST …/feedback` (S63-54): its 1-based position among the conversation's
    #: responses, which a replaced turn (Retry, Edit last) keeps counting. Null when it cannot be told.
    response: int | None = None
    #: What that turn read, counted by the server, for the line `Searched: 3 projects, 5 bases` (S63-54):
    #: from the turn's `turn.reach` row, on an answer only; null when the turn read nothing or is unknown.
    reach: AgentReach | None = None
    #: The requests this answer left a draft for (S63-64): the console shows each under the decision bar.
    decisions: list[AgentDecision] = Field(default_factory=list)
    #: The artifacts this answer's turn wrote (S95-03, ADR 0295 §5), at the version it wrote, those that still
    #: exist; `GET /artifacts/{id}` lists the versions, `…/versions/{n}/export` serves each as a file.
    artifacts: list[MessageArtifact] = Field(default_factory=list)
    #: The interfaces the servers this answer's turn called show of their result (ADR 0353), in call order.
    interfaces: list[MessageInterface] = Field(default_factory=list)
    #: On the notice a finished task posted (S63-78): its report, read from the quoted message the transcript
    #: itself leaves out. Null on every other message.
    report: ConversationReport | None = None
    #: The discussion's images this message of the person attached (S63-93): ids of `GET …/files`, whose
    #: `…/files/{id}/content` serves the image.
    images: list[str] = Field(default_factory=list)
    #: What this message of the person mentions (S63-170).
    mentions: list[ConversationMessageMention] = Field(default_factory=list)
    #: What the turn that gave this answer cost (S63-87): model, tokens, tool calls, money, time; from its
    #: `turn.usage` row, on an answer only; null when the turn did not settle or predates it.
    usage: AgentTurnUsage | None = None
    #: The server's own sentence on a note (S63-65) or on the notice of a finished task (S63-75) as a stable
    #: key and parameters (S63-110): the console says it in the person's language, `content` stays English as
    #: the fallback. Null on every other message.
    phrase: Phrase | None = None
    #: When the message was written: a question, when the person sent it; an answer, when it was complete.
    #: From the journal's rows; null when unknown (a conversation older than its journal).
    at: datetime | None = None


class ConversationBudget(Dto):
    """What a discussion has spent against the caps its turns are checked against (S102-28), read by the
    code that refuses the turn: a figure here is the one that refuses it.

    The discussion's cap is always there: its `max_usd`, set at the opening, lowered by the installation's
    current `per_conversation_usd`, plus what the person added (S102-29). The month is the person's on the
    installation, counted only when the installation caps it (`per_user_month_usd`), with what their turns
    running now reserved."""

    conversation_spent_usd: float
    conversation_cap_usd: float
    #: Null when the installation sets no `per_user_month_usd`, or the discussion is no assistant's.
    month_spent_usd: float | None = None
    month_cap_usd: float | None = None
    #: What `POST …/extend` would add to the discussion's cap; null when the person's month is spent, which
    #: extending would not change.
    extension_usd: float | None = None
    #: ADR 0389: set while the discussion answers with the cheaper model because the installation's month is
    #: nearly spent: the model answering, and the one it goes back to.
    reduced_model: str | None = Field(default=None, exclude_if=absent)
    reduced_from: str | None = Field(default=None, exclude_if=absent)


class ConversationExtend(Dto):
    """The cap the person was shown (`budget.conversation_cap_usd`): a gesture sent twice adds once."""

    seen_cap_usd: float = Field(ge=0)


class Conversation(ConversationSummary):
    """A conversation with what was said in it (the system message and the tool traffic are not shown)."""

    context: dict[str, Any] | None = None
    #: S102-28: what it spent against its caps, and the person's month; on a single conversation, not a list.
    budget: ConversationBudget | None = None
    messages: list[ConversationMessage] = Field(default_factory=list)
    #: Set while a turn holds the conversation, to the time its hold runs out (S63-54): a client that cannot
    #: follow the turn here (another replica runs it) reads this conversation again until it is past.
    turn_lease_until: datetime | None = None


class ConversationPage(Dto):
    items: list[ConversationSummary]
    meta: PageMeta


class ConversationMessageCreate(Dto):
    """One turn: what the person says, answered whole or as server-sent events."""

    input: str = Field(min_length=1, max_length=65_536)
    stream: bool = False
    #: The turn keeps running, and is booked once, when the client that sent it goes away (ADR 0154 §4, G2).
    detach: bool = False
    #: Extra events a streamed turn sends (S63-52, ADR 0235): `step`, `source` and `proposal`. Without it the
    #: stream is what it always was.
    events: list[StreamedEvent] | None = None
    #: Retry and Edit last (S63-54): the conversation is cut back to its last message of the person before the
    #: turn, and `input` replaces it. The journal and the ledger keep the old turn. Refused with 409 while a
    #: turn runs.
    replace_last: bool = False
    #: Files of this discussion (`POST …/files`) the person attaches to the message: the turn is told each
    #: one's name, title and outline, never its bytes (S63-69, ADR 0237). Additive and optional.
    files: list[str] | None = Field(default=None, max_length=20)
    #: What the message is about (S63-170, ADR 0361 §4), each read as the person. Absent with `replace_last`:
    #: those of the replaced message are kept; `[]`: none.
    mentions: list[ConversationMention] | None = Field(default=None, max_length=10)
    #: Goes on past a usage rule that asked to confirm (409 `usage_confirm`, ADR 0406): the person's session
    #: only.
    usage_ack: UsageAck | None = None
    #: Sets the conversation's reasoning effort from this turn on (ADR 0255); absent leaves it as it is.
    effort: Effort | None = None
    #: Sets the conversation's model from this turn on (S63-92, ADR 0327), as `PATCH` does: `null` goes back
    #: to the agent version's; absent leaves it as it is.
    model: str | None = Field(default=None, min_length=1, max_length=200)


class ConversationModel(Dto):
    """A model a discussion may be given (S63-92, ADR 0327)."""

    #: What `model` names on a conversation, a message or `PATCH`.
    name: str
    #: The catalogue's display name, else the name in words (a tier alias: the model it calls).
    label: str
    #: One line for a person: the catalogue's note, else what `profile` says.
    description: str | None = None
    #: `fast`, `balanced` or `most_capable`: the organisation's tier, else read from the name; null: unknown.
    profile: Literal["fast", "balanced", "most_capable"] | None = None
    provider: str = ""
    #: Reads images, as the gateway says.
    vision: bool = False
    #: Takes a reasoning effort (ADR 0255); null when the gateway does not say.
    reasoning: bool | None = None
    #: The one the discussion's assistant version calls when nothing is chosen.
    default: bool = False
    #: The data classes the organisation's rules admit the model for, whatever the policy's mode.
    allowed_classes: list[Literal["public", "internal", "secret"]] = Field(default_factory=list)
    #: With a discussion: whether the rules admit the model for what its assistant can reach. Null when no
    #: context was asked, or when the organisation's data policy is `off`.
    allowed: bool | None = None
    #: Why not, when `allowed` is false; null when no context was asked, or when the policy is `off`.
    refusal: str | None = None


class ConversationModelList(Dto):
    items: list[ConversationModel]
    #: The model the discussion's assistant version calls when nothing is chosen; without `conversation`, the
    #: one the assistant Ask opens would call, null when none can be resolved.
    default: str | None = None


class ConversationSource(Dto):
    """One MCP server Ask may use in a discussion, as the person's own (S63-118, ADR 0277)."""

    connector: str
    #: The name people read (ADR 0292): the organisation's own, else its server's title, else `connector`.
    title: str
    #: Where the person opens the application behind the source (ADR 0292), when there is an address.
    website_url: str | None = None
    #: How Ask calls it for this person.
    identity: Literal["user_exchange", "user_consent", "member_secret"]
    #: `ready`; `connect` (no account yet, or the sign-in no longer reaches it); `reconnect` (an account whose
    #: source's settings changed or whose grant the source ended).
    state: Literal["ready", "connect", "reconnect"]
    #: Where the person goes to connect, when `state` is not `ready`.
    connect_url: str | None = None
    #: The tools of this source a turn offers.
    tools: int


class ConversationSourceList(Dto):
    items: list[ConversationSource]


class ConversationFile(Dto):
    """One file of a discussion (S63-69, ADR 0237): `state` is `ready`, or `failed` with `error`."""

    id: str
    filename: str
    size: int
    created_at: datetime
    state: Literal["ready", "failed"]
    title: str | None = None
    error: str | None = None
    #: `image` (S63-93): a PNG, JPEG, WebP or GIF, re-encoded, shown to a model that reads images and served
    #: at `…/files/{id}/content`; `document` otherwise.
    kind: Literal["document", "image"] = "document"


class ConversationFileList(Dto):
    items: list[ConversationFile]


class ConversationJobCreate(Dto):
    """The Research switch (S63-77, ADR 0239), or a make (S97-08, ADR 0309 §5): `task` is the house
    assistant's task. A make runs the `script` it is given (the one the assistant wrote and the person read).
    """

    task: Literal["research", "make"] = "research"
    question: str = Field(min_length=1, max_length=2000)
    #: Ask the person to check the plan before anything is gathered (off by default; research only).
    check_plan: bool = False
    #: The script a make runs on the discussion's files (required for a make, ignored otherwise).
    script: str | None = Field(default=None, max_length=60000)
    #: A make's form (ADR 0334 §5, S102-05): the parameters its script reads in `params.json`, in the closed
    #: subset of `tranibor_core.recipe_parameters`, and their values (422 `params_refused` otherwise).
    parameters: dict[str, Any] | None = None
    params: dict[str, Any] | None = None


class ConversationJobCounts(Dto):
    """Counts taken from the run's journal, no model call."""

    steps: int
    sources_read: int
    searches: int


class ConversationJob(Dto):
    """One background job of a discussion: its work item's state and step, counts and elapsed time. Stop is
    `POST /work-items/{id}/actions` `{stop}`, the person's own."""

    id: str
    key: str
    task: str
    state: str
    status: Literal["running", "paused", "ended"]
    step: str
    counts: ConversationJobCounts
    started_at: datetime
    ended_at: datetime | None = None
    elapsed_seconds: int
    budget_usd: float | None = None


class ConversationJobList(Dto):
    items: list[ConversationJob]


class ConversationFeedbackCreate(Dto):
    """A thumb on one answer of a session (S63-17, ADR 0140)."""

    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=2000)
    #: The answer, by its 1-based position among the session's responses; absent: the latest.
    response: int | None = Field(default=None, ge=1)


class ConversationFeedbackDto(Dto):
    id: str
    session_id: str
    agent: str
    #: The agent revision that gave the answer.
    agent_version: int
    response: int
    rating: Literal["up", "down"]
    comment: str | None = None
    #: `proposed` when the thumb down proposed a candidate case to the agent's owners.
    candidate_status: str | None = None
    created_at: datetime


class ConversationCandidate(Dto):
    """A candidate eval case a thumb down proposed, as the agent's owners read it: pseudonymised, with no
    author and no raw comment. It is in no suite until an owner adds it."""

    id: str
    agent: str
    agent_version: int
    status: Literal["proposed", "accepted", "dismissed"]
    #: `{case, observed, comment}`: a `conversation-evals` case without assertions, what the agent did.
    candidate: dict[str, Any]
    created_at: datetime


class ConversationCandidatePage(Dto):
    """One page of the candidate eval cases proposed for an agent, newest first (ADR 0206)."""

    items: list[ConversationCandidate]
    meta: PageMeta


class ConversationCandidateAccept(Dto):
    """What an owner adds to a candidate to make it a case of the agent's suites: the assertions (without
    them a case passes whatever the agent says), and optionally the scripted tool results and the context."""

    assertions: dict[str, Any] = Field(min_length=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    tool_results: dict[str, Any] | None = None
    context: dict[str, Any] | None = None


# ───────────── a hosted session's pod, on the internal API (S41-11) ─────────────


class AgentSessionHistoryMessage(Dto):
    """One message of a conversation's history, as a runner-placed turn carries it: what was said, without the
    system message and the tool traffic."""

    role: Literal["user", "assistant"]
    text: str = Field(max_length=200_000)


class AgentSessionTurnLimits(Dto):
    """What bounds a runner-placed turn, which no USD budget does (ADR 0264 §7)."""

    #: The platform's tool calls the turn may make; 0 is the policy's "no ceiling".
    max_tool_calls: int = Field(ge=0)
    max_minutes: int = Field(ge=1)
    builtin_web_tools: bool


class AgentSessionTurn(Dto):
    """A response the person asked for, waiting for the session's pod; or the turn of a conversation placed on
    its owner's runner, read by that runner with the turn's token (ADR 0262 §11), which also carries `number`,
    the instructions and their digest, the history, `answered_turns` and `limits`. No key, no token."""

    turn_id: str
    input: str
    #: How the pod sends it to the container: `POST /responses` or `POST /invocations`.
    protocol: Literal["responses", "invocations"]
    number: int | None = Field(default=None, ge=1, exclude_if=absent)
    instructions: str | None = Field(default=None, max_length=200_000, exclude_if=absent)
    instructions_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$", exclude_if=absent)
    history: list[AgentSessionHistoryMessage] | None = Field(default=None, max_length=200, exclude_if=absent)
    answered_turns: int | None = Field(default=None, ge=0, exclude_if=absent)
    limits: AgentSessionTurnLimits | None = Field(default=None, exclude_if=absent)
    #: The vendor's own id of the model that answers, and how hard it thinks, for a turn on its person's lent
    #: account (ADR 0307); absent, the vendor's CLI takes its own.
    model: str | None = Field(default=None, max_length=200, exclude_if=absent)
    effort: str | None = Field(default=None, max_length=32, exclude_if=absent)
    #: Whether the CLI is told the names of the platform's tools and loads the ones it uses.
    tools_on_demand: bool | None = Field(default=None, exclude_if=absent)


class AgentSessionTurnUsed(Dto):
    """The tokens the vendor's CLI counted for a turn (ADR 0304): `tokens_in` holds the cache's."""

    tokens_in: int = Field(default=0, ge=0, le=MAX_COUNT)
    tokens_out: int = Field(default=0, ge=0, le=MAX_COUNT)
    tokens_cached: int = Field(default=0, ge=0, le=MAX_COUNT)
    tokens_cache_write: int = Field(default=0, ge=0, le=MAX_COUNT)


class AgentSessionPodEvent(Dto):
    """What the pod's runner saw during a turn: the container's model calls refused, its tool calls."""

    type: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class AgentSessionTurnResult(Dto):
    """How the container answered a turn, or how a personal runner did (ADR 0262 §11); posted once per turn.
    A runner's turn may also end `cancelled`, `subscription_limited` or `subscription_unauthorized`: the last
    two go to the person and are never retried, nor sent to the organisation's gateway (ADR 0264 §8)."""

    #: `answered`, or why it did not: `failed`, `not_ready`, `timeout`, `max_turns`, `budget_exceeded`, and
    #: for a runner `cancelled`, `subscription_limited`, `subscription_unauthorized`.
    status: Literal[
        "answered",
        "failed",
        "not_ready",
        "timeout",
        "max_turns",
        "budget_exceeded",
        "cancelled",
        "subscription_limited",
        "subscription_unauthorized",
    ]
    text: str = Field(default="", max_length=200_000)
    error: str | None = Field(default=None, max_length=4000)
    response_id: str | None = Field(default=None, max_length=200)
    turns: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    events: list[AgentSessionPodEvent] = Field(default_factory=list, max_length=200)
    #: How a personal runner joined the conversation for this turn; absent for a hosted session's turn.
    continuity: Literal["warm", "loaded", "recap", "new"] | None = None
    #: The version of the ACP adapter that ran the vendor CLI for a personal runner's turn.
    adapter_version: str | None = Field(default=None, max_length=64)
    #: What a turn on its person's lent account used, and how full the plan is when the vendor said it (ADR
    #: 0307 §5). Read for such a turn only: a person's own machine is not asked.
    used: AgentSessionTurnUsed = Field(default_factory=AgentSessionTurnUsed)
    windows: dict[str, AccountCheckWindow] = Field(default_factory=dict, max_length=8)


class AgentSessionTurnDelta(Dto):
    """A piece of a runner-placed turn's answer, numbered from 1 for the turn (ADR 0262 §11)."""

    n: int = Field(ge=1)
    text: str = Field(max_length=8192)


class AgentSessionTurnDeltas(Dto):
    """A batch of a runner-placed turn's deltas, in order."""

    chunks: list[AgentSessionTurnDelta] = Field(min_length=1, max_length=64)


class AgentSessionTurnDeltasRecorded(Dto):
    #: The last delta number the journal holds for the turn: the runner numbers the next one after it.
    last_n: int = Field(ge=0)


#: The largest text frame a hosted session's socket relays, either way (as a voice session's).
SOCKET_FRAME_BYTES = 1024 * 1024


class AgentSessionSocketFrame(Dto):
    """What the caller did on a hosted session's socket (S41-21), in the order the journal has it:
    `open` (connect the container's `/invocations_ws`), `in` (a text frame for it), `close`."""

    seq: int = Field(ge=1)
    kind: Literal["open", "in", "close"]
    text: str = Field(default="", max_length=SOCKET_FRAME_BYTES)
    code: int | None = None


class AgentSessionSocketNext(Dto):
    """The caller's frames after the pod's cursor, and how many of the container's it has recorded."""

    frames: list[AgentSessionSocketFrame] = Field(default_factory=list)
    #: The journal's `seq` the pod reads after next time.
    cursor: int = Field(ge=0)
    #: The last `n` of the container's frames the journal holds: the pod numbers the next one after it.
    out_n: int = Field(ge=0)


class AgentSessionSocketOutFrame(Dto):
    #: The frame's number in the session, from 1: a frame posted twice is recorded once.
    n: int = Field(ge=1)
    text: str = Field(max_length=SOCKET_FRAME_BYTES)


class AgentSessionSocketClosed(Dto):
    code: int = Field(ge=1000, le=4999)
    reason: str = Field(default="", max_length=123)


class AgentSessionSocketOut(Dto):
    """What the container sent on its socket, and whether it closed it."""

    frames: list[AgentSessionSocketOutFrame] = Field(default_factory=list, max_length=100)
    closed: AgentSessionSocketClosed | None = None
    events: list[AgentSessionPodEvent] = Field(default_factory=list, max_length=200)


class AgentSessionSocketRecorded(Dto):
    out_n: int = Field(ge=0)


class AgentSessionToolCall(Dto):
    arguments: dict[str, Any] = Field(default_factory=dict)


class AgentSessionToolAnswer(Dto):
    #: What the model reads back: the courtier's text, or why the call was refused.
    text: str
    #: How the call ended, as a run's call says it (`callRunTool`, #1349): the server's status, `400`
    #: for arguments its schema refuses, `429` past the cap, `451` for a result withheld.
    status_code: int = 200
    #: The calls the policy's cap (`budgets.tool_calls_per_run`) leaves the session; `None` without one.
    remaining: int | None = None
    #: The injection guard's flags on the result (`sandbox.prompt_injection` `warn` or `block`).
    suspicions: list[dict[str, Any]] = Field(default_factory=list)


class AgentSessionTools(Dto):
    #: Each as MCP's `tools/list` announces it: `name`, `description`, `inputSchema`.
    tools: list[dict[str, Any]] = Field(default_factory=list)
