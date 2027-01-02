// SPDX-License-Identifier: Apache-2.0
/**
 * The client of the assistants (stream S63, ADR 0133-0140): what a person reads and does with the
 * assistants of their audience, and what the owners do to an installation. Typed by the generated
 * contracts; the streamed turn is read here too, since `EventSource` cannot POST.
 */
import type {
  AgentProposal,
  AgentReach,
  AgentSource,
  AgentStep,
  Assistant,
  AssistantBind,
  AssistantDefaults,
  AssistantKnowledgeBind,
  AssistantInstall,
  AssistantLaunchBind,
  AssistantList,
  AssistantMadeOf,
  AssistantNeedOperations,
  AssistantReadPage,
  AssistantReadiness,
  AssistantStopResult,
  AssistantUpdate,
  ArtifactGrantCreate,
  ArtifactGrants,
  ArtifactHead,
  ArtifactPageAddress,
  ArtifactHeadDetail,
  ArtifactHeadPage,
  ArtifactMadeAgain,
  ArtifactAgain,
  ArtifactPublish,
  ArtifactOffers,
  ArtifactRecipe,
  AutomationRunDetail,
  AutomationRunList,
  AutomationRunTraceCallPage,
  ArtifactRecipeOptions,
  ArtifactRecipeParams,
  ArtifactRecipeParamsSet,
  ArtifactReplay,
  ArtifactSchedule,
  ArtifactScheduleSet,
  AutomationDelegation,
  AutomationDelegationCreate,
  ConnectedAccountConnect,
  ConnectedAccountList,
  Conversation,
  ConversationAction,
  ConversationActionList,
  ConversationFile,
  ConversationFileList,
  ConversationActionConfirmation,
  ConversationJob,
  ConversationInterfaceAnswer,
  ConversationInterfaceCall,
  ConversationInterfaceOpened,
  ConversationJobCreate,
  ConversationJobList,
  ConversationActionRefusal,
  ConversationCandidate,
  ConversationCandidatePage,
  ConversationCandidateAccept,
  ConversationFeedback,
  ConversationFeedbackCreate,
  ConversationModelList,
  ConversationPage,
  ConversationSourceList,
  ConversationSummary,
  ConversationUpdate,
  Delegation,
  DelegationCreate,
  DelegationList,
  InboxList,
  KnowledgeUpdate,
  KnowledgeUpdateDecision,
  KnowledgeUpdateList,
  MemoryAction,
  MemoryExport,
  MemorySpace,
  MyAssistantList,
  MyConversationOpen,
  SuggestionList,
  WaitingList,
  PluginAssistantList,
  SharedArtifactDetail,
  SharedArtifactPage,
  SharedOutput,
  SubjectErasure,
  StopRequest,
  SubjectErasureRequest,
  TaskEventKey,
  TaskEventList,
  TaskRun,
  TaskSubscription,
  TaskSubscriptionPut,
  TeamsDelivery,
  ToolFollowed,
  ToolDiscussion,
  ToolOffer,
  ToolOfferCreate,
  ToolOfferList,
  ToolTaken,
  UserErasure,
  WebhookSecret,
  WriteBatch,
  WriteBatchList,
} from "@tranibor/contracts/api";
import type { Artifact } from "@tranibor/contracts/schemas";
import { API_BASE, ApiError, fileAt, IS_MOCK, problemOf, request } from "./api";
import type { ExportFormat } from "./artifacts";
import { embedHeaders } from "./embed-token";

export type { ExportFormat };

export type {
  ArtifactGrant,
  ArtifactGrantCreate,
  ArtifactGrants,
  ArtifactHead,
  ArtifactHeadDetail,
  ArtifactHeadPage,
  ArtifactSharingRefused,
  ArtifactTicketSource,
  MessageArtifact,
  SharedArtifact,
  SharedArtifactDetail,
  SharedArtifactPage,
} from "@tranibor/contracts/api";

/** What `GET /artifacts/{id}` answers (S95-06): its owner's view, or the view of a reader of its published version. */
export type ArtifactRead = ArtifactHeadDetail | SharedArtifactDetail;
/** Whether the caller is a reader of the artifact, who is shown its published version and decides nothing. */
export const isShared = (read: ArtifactRead): read is SharedArtifactDetail => read.access === "reader";
/** The name of who shared an artifact, when the server gives one: it gives no address in its place, so a reader may be told none. */
export const ownerName = (owner: { display_name?: string | null }): string | null => owner.display_name?.trim() || null;

export type {
  AgentReach,
  AgentSource,
  AgentStep,
  Assistant,
  AssistantBinding,
  AssistantLaunch,
  AssistantMadeOf,
  AssistantNeed,
  AssistantKnowledgeBinding,
  AssistantKnowledgeNeed,
  AssistantReadLine,
  AssistantReadinessItem,
  AssistantStop,
  AssistantStopResult,
  ConnectedAccount,
  Conversation,
  ConversationAction,
  ConversationCandidate,
  ConversationFile,
  ConversationJob,
  ConversationMessage,
  ConversationModel,
  ConversationModelList,
  ConversationReport,
  ConversationSource,
  ConversationSourceList,
  ConversationSummary,
  Delegation,
  InboxItem,
  KnowledgeUpdate,
  MemoryFactView,
  MemoryProfileVersion,
  MemorySpace,
  MyAssistant,
  AssistantDefaults,
  PluginAssistant,
  SubjectErasure,
  Suggestion,
  SuggestionList,
  TaskEventLine,
  TaskSubscription,
  AssistantReadiness,
  AssistantReadPage,
  WaitingItem,
  WaitingList,
} from "@tranibor/contracts/api";

const enc = encodeURIComponent;

function query(params: Record<string, string | undefined>): string {
  const entries = Object.entries(params).filter((e): e is [string, string] => !!e[1]);
  return entries.length ? `?${new URLSearchParams(entries)}` : "";
}

const post = (body?: unknown): RequestInit => ({
  method: "POST",
  body: body === undefined ? undefined : JSON.stringify(body),
});

/** What the streamed turn tells its reader. */
/** The usage rule that stopped a message before the model: its words, and what goes on past it, if the rule lets
 * the person (ADR 0406). */
export interface UsageRefusal {
  says: string;
  ack?: string;
}

/** The `usage` of a problem or of the stream's `error` event. */
export function usageRefusalOf(value: unknown): UsageRefusal | undefined {
  const usage = value as { says?: unknown; ack?: unknown } | null | undefined;
  if (typeof usage?.says !== "string") return undefined;
  return { says: usage.says, ...(typeof usage.ack === "string" ? { ack: usage.ack } : {}) };
}

/** Why the person goes on past a usage rule, if they say it. */
export const USAGE_REASONS = ["for_work", "agreed", "one_time"] as const;
export type UsageReason = (typeof USAGE_REASONS)[number];

export interface TurnHandlers {
  onDelta: (text: string) => void;
  onDone: (answer: {
    status: string;
    output_text?: string;
    missing_accounts?: MissingAccount[];
    reach?: AgentReach;
    /** Why a failed answer failed: a stable `code` (`budget_exceeded`, `model_error`, `max_turns`...). */
    error?: { code?: string; message?: string };
    /** S63-161: what a turn that ended without a result cost, when its spend was booked before the answer. */
    turn_usage?: { without_result?: boolean; cost_usd?: number | null; credential?: string | null } | null;
    /** What a usage rule of the organisation says beside the answer (ADR 0406). */
    usage_notice?: { says: string } | null;
  }) => void;
  /** `code` is the stable reason the server gave, when it gave one (see `lib/ask-errors.ts`); `cap`, the cap a
   * budget refusal names (S102-28: `conversation`, `person_month`, `installation_month`); `usage`, the usage rule that
   * stopped the message (ADR 0406). */
  onError: (message: string, code?: string, cap?: string, usage?: UsageRefusal) => void;
  /** Asking for these is the opt-in: the server sends `step`, `source` and `proposal` events only then. */
  onStep?: (step: AgentStep) => void;
  onSource?: (source: AgentSource) => void;
  onProposal?: (proposal: AgentProposal) => void;
}

/** The events a reader asks the server for: one per handler it gave. */
export function eventsAsked(handlers: TurnHandlers): string[] {
  const asked: string[] = [];
  if (handlers.onStep) asked.push("steps");
  if (handlers.onSource) asked.push("sources");
  if (handlers.onProposal) asked.push("proposals");
  return asked;
}

/**
 * What one event of the stream does. Only an explicit end ends the turn (`response.completed`,
 * `response.failed`, `error`): a name this client does not know is ignored, never read as the end.
 */
export function dispatchEvent(event: string, payload: Record<string, unknown>, handlers: TurnHandlers): void {
  switch (event) {
    case "response.output_text.delta":
      handlers.onDelta(String(payload.delta ?? ""));
      break;
    case "error": {
      const usage = usageRefusalOf(payload.usage);
      handlers.onError(
        String(payload.detail ?? "the turn failed"),
        typeof payload.code === "string" ? payload.code : undefined,
        typeof payload.cap === "string" ? payload.cap : undefined,
        ...(usage ? [usage] : []),
      );
      break;
    }
    case "response.completed":
    case "response.failed":
      handlers.onDone(payload as Parameters<TurnHandlers["onDone"]>[0]);
      break;
    case "step":
      handlers.onStep?.(payload as unknown as AgentStep);
      break;
    case "source":
      handlers.onSource?.(payload as unknown as AgentSource);
      break;
    case "proposal":
      handlers.onProposal?.(payload as unknown as AgentProposal);
      break;
    default:
      break;
  }
}

export interface MissingAccount {
  need?: string;
  connect_url?: string;
}

/** One server-sent event of the turn, as `event:` and `data:` lines. */
export function parseEvents(buffer: string): { events: { event: string; data: string }[]; rest: string } {
  const events: { event: string; data: string }[] = [];
  const blocks = buffer.split(/\r?\n\r?\n/);
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (data.length) events.push({ event, data: data.join("\n") });
  }
  return { events, rest };
}

/** Sends one turn and reads the answer as it streams: `response.output_text.delta` chunks, then the end. */
export async function streamTurn(
  conversationId: string,
  input: string,
  handlers: TurnHandlers,
  signal?: AbortSignal,
  options: { replaceLast?: boolean; detach?: boolean; files?: string[]; mentions?: { kind: string; ref: string }[]; usageAck?: { ack: string; reason?: UsageReason } } = {},
): Promise<void> {
  const response = await fetch(`${API_BASE}/me/conversations/${enc(conversationId)}/messages`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({
      input,
      stream: true,
      ...(eventsAsked(handlers).length ? { events: eventsAsked(handlers) } : {}),
      // Retry and Edit last (S63-54): the last exchange is replaced, not added to.
      ...(options.replaceLast ? { replace_last: true } : {}),
      // The panel's turn outlives the panel (ADR 0154 §4): closing it, or leaving the page, does not stop it.
      ...(options.detach ? { detach: true } : {}),
      // The files of the discussion this message is about (S63-70): the turn is told their titles and outlines.
      ...(options.files?.length ? { files: options.files } : {}),
      // What the message names with `@` (ADR 0361 §4). `[]` counts on a replacement: left out keeps the former ones.
      ...(options.mentions ? { mentions: options.mentions.map(({ kind, ref }) => ({ kind, ref })) } : {}),
      // The person goes on past a usage rule that asked them (ADR 0406).
      ...(options.usageAck ? { usage_ack: options.usageAck } : {}),
    }),
    signal,
  });
  await readEvents(response, handlers);
}

/**
 * Follows the turn of a conversation that this page did not start (`GET .../events`). A 409 means the turn
 * runs on another replica and cannot be followed: the caller reads the conversation again instead.
 */
export async function followTurn(conversationId: string, handlers: TurnHandlers, signal?: AbortSignal): Promise<void> {
  const response = await fetch(`${API_BASE}/me/conversations/${enc(conversationId)}/events`, {
    credentials: "include",
    headers: { Accept: "text/event-stream" },
    signal,
  });
  await readEvents(response, handlers);
}

async function readEvents(response: Response, handlers: TurnHandlers): Promise<void> {
  if (!response.ok) {
    throw new ApiError(response.status, await problemOf(response));
  }
  const reader = response.body?.getReader();
  if (!reader) {
    handlers.onError("the answer could not be read", "network_lost");
    return;
  }
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parsed = parseEvents(buffer);
    buffer = parsed.rest;
    for (const { event, data } of parsed.events) {
      try {
        const payload = JSON.parse(data) as Record<string, unknown>;
        dispatchEvent(event, payload, handlers);
      } catch {
        // an unreadable event must not break the stream
      }
    }
  }
}

/** What narrows the list of discussions (S63-55). */
export interface DiscussionFilter {
  q?: string;
  scope_kind?: "project" | "work_item";
  pinned?: boolean;
  needs_ok?: boolean;
  cursor?: string | null;
  limit?: number;
}

export const assistantsApi = {
  // A person's assistants.
  myAssistants: () => request<MyAssistantList>("/me/assistants"),
  openConversation: (org: string, slug: string, context?: Record<string, unknown>) =>
    request<Conversation>(`/me/assistants/${enc(org)}/${enc(slug)}/conversations`, post({ context: context ?? null })),
  eraseMyData: (org: string, slug: string) =>
    request<UserErasure>(`/me/assistants/${enc(org)}/${enc(slug)}`, { method: "DELETE" }),
  // What Ask proposes and what waits for the person (S63-57): both computed from state, no model call.
  suggestions: (params: { about?: string; org?: string } = {}) =>
    request<SuggestionList>(`/me/suggestions${query(params)}`),
  waiting: (org?: string, limit = 20) =>
    request<WaitingList>(`/me/waiting${query({ org, limit: String(limit) })}`),
  // A discussion about something; the platform picks the assistant (ADR 0236).
  openDiscussion: (body: MyConversationOpen) => request<Conversation>("/me/conversations", post(body)),
  // Conversations.
  /** The person's discussions: `q` searches their words, the filters narrow, `cursor` pages (S63-55). */
  myConversations: (filter: DiscussionFilter = {}) => {
    const query = new URLSearchParams();
    if (filter.q?.trim()) query.set("q", filter.q.trim());
    if (filter.scope_kind) query.set("scope_kind", filter.scope_kind);
    if (filter.pinned) query.set("pinned", "true");
    if (filter.needs_ok) query.set("needs_ok", "true");
    if (filter.cursor) query.set("cursor", filter.cursor);
    if (filter.limit) query.set("limit", String(filter.limit));
    const text = query.toString();
    return request<ConversationPage>(`/me/conversations${text ? `?${text}` : ""}`);
  },
  /** Renames, pins and/or sets the reasoning effort of one's own discussion (S63-55, ADR 0255; effort null: the agent version's). */
  updateConversation: (id: string, change: ConversationUpdate) =>
    request<Conversation>(`/me/conversations/${enc(id)}`, { method: "PATCH", body: JSON.stringify(change) }),
  conversation: (id: string) => request<Conversation>(`/me/conversations/${enc(id)}`),
  /** Adds one more of the assistant's cap to a discussion (S102-29); `seenCap` is the cap shown, so a double click adds once. */
  extendConversation: (id: string, seenCap: number) =>
    request<Conversation>(`/me/conversations/${enc(id)}/extend`, { method: "POST", body: JSON.stringify({ seen_cap_usd: seenCap }) }),
  /**
   * The models a discussion may be given (S63-92, ADR 0327): what the organisation allows, with a label, a line
   * and what each can do; with `conversation`, its rules apply and `default` names its assistant version's.
   */
  conversationModels: (where: { conversation?: string | null; org?: string | null }) => {
    const query = new URLSearchParams();
    if (where.conversation) query.set("conversation", where.conversation);
    else if (where.org) query.set("org", where.org);
    const text = query.toString();
    return request<ConversationModelList>(`/me/conversations/models${text ? `?${text}` : ""}`);
  },
  /**
   * The MCP servers Ask may use for the caller and where each stands (S63-118, ADR 0277): `ready`, or `connect` /
   * `reconnect` with the URL to go to. With `conversation`, empty unless it is a house-assistant discussion.
   */
  conversationSources: (where: { conversation?: string | null; org?: string | null }) =>
    request<ConversationSourceList>(
      `/me/conversations/sources${query({ conversation: where.conversation ?? undefined, org: where.conversation ? undefined : (where.org ?? undefined) })}`,
    ),
  deleteConversation: (id: string) => request<void>(`/me/conversations/${enc(id)}`, { method: "DELETE" }),
  cancelTurn: (id: string) => request<ConversationSummary>(`/me/conversations/${enc(id)}/cancel`, post()),
  conversationActions: (id: string) => request<ConversationActionList>(`/me/conversations/${enc(id)}/actions`),
  /** The files of a discussion (S63-69, ADR 0237): the owner's alone, kept in their private base. */
  conversationFiles: (id: string) => request<ConversationFileList>(`/me/conversations/${enc(id)}/files`),
  /** Gives files to a discussion, multipart: each is checked, converted and indexed before the answer. */
  uploadConversationFiles: (id: string, files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("file", file, file.name);
    return request<ConversationFileList>(`/me/conversations/${enc(id)}/files`, { method: "POST", body: form });
  },
  /**
   * Gives ONE file to a discussion and says when its bytes have been sent (`onSent`), so the chip can tell
   * "uploading" from "reading" (the server converts and indexes before it answers). XMLHttpRequest, because
   * `fetch` does not report the end of an upload. In demo mode the call is the plain upload.
   */
  uploadConversationFile: (id: string, file: File, onSent?: () => void): Promise<ConversationFile> =>
    IS_MOCK
      ? assistantsApi.uploadConversationFiles(id, [file]).then((list) => list.items[0]!)
      : sendFile(`/me/conversations/${enc(id)}/files`, file, onSent),
  /**
   * Where an image of the discussion is served (S63-93), for an `<img src>`: same-origin, the owner's alone, as the
   * API re-encoded it (no metadata). A document has no such address (404).
   */
  conversationImageUrl: (id: string, file: string) => `${API_BASE}/me/conversations/${enc(id)}/files/${enc(file)}/content`,
  /**
   * An artifact (ADR 0295), as the server shows it to the caller (`access`): to its owner, the head and its
   * versions, the newest first, as the server numbered them; to a reader, its published version and who holds it.
   */
  artifact: (id: string) => request<ArtifactRead>(`/artifacts/${enc(id)}`),
  /** One version: what it is, what it was made from (`provenance`) and whether it is restricted; never its content. */
  artifactVersion: (id: string, version: number) => request<Artifact>(`/artifacts/${enc(id)}/versions/${version}`),
  /**
   * Where a version is served as a file (S95-03), for a download link: a pptx, docx or xlsx laid out from its
   * Markdown, or `md`, the source; without `format`, the layout's own.
   */
  artifactExportUrl: (id: string, version: number, format?: ExportFormat) =>
    `${API_BASE}/artifacts/${enc(id)}/versions/${version}/export${format ? `?format=${format}` : ""}`,
  /** The bytes of that export, for the viewers of the preview panel. */
  artifactExport: async (id: string, version: number, format?: ExportFormat): Promise<Blob> => {
    if (IS_MOCK) return (await import("@/mocks/data")).mockArtifactExport(id, version, format);
    return fileAt(`/artifacts/${enc(id)}/versions/${version}/export${format ? `?format=${format}` : ""}`);
  },
  /**
   * The bytes of a version as it was written (S95-04), for a revision that is a file and not Markdown: an export
   * lays Markdown out, a file is served as it is, once its digest is checked again.
   */
  artifactContentUrl: (id: string, version: number) => `${API_BASE}/artifacts/${enc(id)}/versions/${version}/content?download=true`,
  artifactContent: async (id: string, version: number): Promise<Blob> => {
    if (IS_MOCK) return (await import("@/mocks/data")).mockArtifactExport(id, version, "md");
    return fileAt(`/artifacts/${enc(id)}/versions/${version}/content`);
  },
  /**
   * Where the console frames this version, a page or a diagram, for five minutes (S95-15, ADR 0301 point 6): asked for
   * each time it is opened. What does not run is an `ApiError` whose problem carries the `code`.
   */
  openArtifactPage: (id: string, version: number) =>
    request<ArtifactPageAddress>(`/artifacts/${enc(id)}/versions/${version}/page`, { method: "POST" }),
  /**
   * The person's own artifacts, the last written first (S95-04, ADR 0295 §6): `kept` narrows to those they kept
   * (or did not), `scheduled` to those with a schedule (S108-04), `cursor` asks for the next page.
   */
  myArtifacts: (filter: { kept?: boolean; scheduled?: boolean; cursor?: string; limit?: number } = {}) =>
    request<ArtifactHeadPage>(
      `/me/artifacts${query({ kept: filter.kept === undefined ? undefined : String(filter.kept), scheduled: filter.scheduled === undefined ? undefined : String(filter.scheduled), cursor: filter.cursor, limit: filter.limit?.toString() })}`,
    ),
  /** Keeps the artifact: it stays after its discussion is erased. Asked again, nothing changes. */
  keepArtifact: (id: string) => request<ArtifactHead>(`/artifacts/${enc(id)}/keep`, { method: "PUT" }),
  /** Stops keeping it: it goes with its discussion again. 409 once that discussion no longer exists. */
  unkeepArtifact: (id: string) => request<ArtifactHead>(`/artifacts/${enc(id)}/keep`, { method: "DELETE" }),
  /** Erases the artifact, every version of it. */
  deleteArtifact: (id: string) => request<void>(`/artifacts/${enc(id)}`, { method: "DELETE" }),
  /** What others shared with the person (S95-06, ADR 0295 §9), the last published first: never their own. */
  sharedArtifacts: (page: { cursor?: string; limit?: number } = {}) =>
    request<SharedArtifactPage>(`/me/artifacts/shared${query({ cursor: page.cursor, limit: page.limit?.toString() })}`),
  /** Who the artifact is shared with, the version they read and what the organisation lets be shared: its owner's. */
  artifactGrants: (id: string) => request<ArtifactGrants>(`/artifacts/${enc(id)}/grants`),
  /**
   * Shares it with one subject. The first share publishes a version and keeps the artifact; a restricted version is
   * refused (409 `restricted_confirmation_required`) until `confirm_restricted` is given.
   */
  shareArtifact: (id: string, body: ArtifactGrantCreate) => request<ArtifactGrants>(`/artifacts/${enc(id)}/grants`, post(body)),
  /**
   * Shares one output of a ticket the caller reads (S95-11, ADR 0295 §14): the version named, the TICKET's, is copied to
   * an artifact of the caller's, which everything after goes through. Asked again, it adds a reader of the same one.
   */
  shareOutput: (item: string, output: string, body: ArtifactGrantCreate) =>
    request<SharedOutput>(`/work-items/${enc(item)}/artifacts/${enc(output)}/share`, post(body)),
  /** Removes one grant: its subject is answered 404 at the next request. */
  unshareArtifact: (id: string, grant: string) => request<void>(`/artifacts/${enc(id)}/grants/${enc(grant)}`, { method: "DELETE" }),
  /** The version its readers read from now on; the same confirmation as a share for a restricted one. */
  publishArtifact: (id: string, body: ArtifactPublish) => request<ArtifactHead>(`/artifacts/${enc(id)}/publish`, post(body)),
  /**
   * Makes the artifact again from its recipe (S97-11, ADR 0309 §5): the same script on its discussion's files as they
   * are now; its delivery writes the next version. The owner's own session only.
   */
  makeArtifactAgain: (id: string, body?: ArtifactAgain) =>
    request<ArtifactMadeAgain>(`/artifacts/${enc(id)}/again`, body ? post(body) : { method: "POST" }),
  /**
   * The artifact's recipe as its owner manages it (S102-06, ADR 0334): its revisions, which one runs by hand and on
   * the schedule, what a scheduled run does with each operation, and its last batch. 409 `no_recipe` without one.
   */
  artifactRecipe: (id: string) => request<ArtifactRecipe>(`/artifacts/${enc(id)}/recipe`),
  /** The runs of the artifact's recipe, newest first (S102-08, ADR 0334 §9); its owner only, 404 to anyone else. */
  artifactRuns: (id: string) => request<AutomationRunList>(`/artifacts/${enc(id)}/runs`),
  /** One run: its calls by operation and identity (never what they carried), and a failed script's last lines, masked. */
  artifactRun: (id: string, run: string) => request<AutomationRunDetail>(`/artifacts/${enc(id)}/runs/${enc(run)}`),
  /**
   * Replays the tool on a previous run's recorded answers (S102-18, ADR 0341 §3): its current revision, or the
   * revision a card proposed (`action`); nothing is read from a source, written or proposed, and no version made.
   */
  replayArtifact: (id: string, body: ArtifactReplay = {}) =>
    request<ArtifactMadeAgain>(`/artifacts/${enc(id)}/replay`, post(body)),
  /** What each call of one run answered, from its trace (S102-16, ADR 0341 §1), masked and bounded; one page at a time. */
  artifactRunCalls: (id: string, run: string, cursor?: string) =>
    request<AutomationRunTraceCallPage>(`/artifacts/${enc(id)}/runs/${enc(run)}/calls${cursor ? `?cursor=${enc(cursor)}` : ""}`),
  /** When the artifact is made again on its own; 404 when it has no schedule. */
  artifactSchedule: (id: string) => request<ArtifactSchedule>(`/artifacts/${enc(id)}/schedule`),
  /** Sets when the artifact is made again: a cron in a time zone, at most once an hour. */
  setArtifactSchedule: (id: string, body: ArtifactScheduleSet) =>
    request<ArtifactSchedule>(`/artifacts/${enc(id)}/schedule`, { method: "PUT", body: JSON.stringify(body) }),
  /**
   * Tests the schedule now (S102-27, ADR 0338 §2): the revision the schedule runs starts as its next window would,
   * under the owner's agreement to its reads, and the schedule is left as it was. 409 `not_scheduled` without one,
   * `delegation_required` when no agreement holds for that revision.
   */
  rehearseArtifactSchedule: (id: string) => request<ArtifactMadeAgain>(`/artifacts/${enc(id)}/schedule/rehearse`, { method: "POST" }),
  /** Removes the schedule: the artifact is no longer made again on its own. */
  deleteArtifactSchedule: (id: string) => request<void>(`/artifacts/${enc(id)}/schedule`, { method: "DELETE" }),
  /**
   * What a scheduled run of the automation reads and as whom, and the state of its owner's agreement to its reads in
   * their name (S102-12, ADR 0338 §2, §4), for the revision the schedule runs, or `version`. The owner only (404
   * otherwise).
   */
  artifactDelegation: (id: string, version?: number) =>
    request<AutomationDelegation>(`/artifacts/${enc(id)}/delegation${version ? `?version=${version}` : ""}`),
  /** Agrees to the reads of one revision in the owner's name; 409 `offline_consent_required` sends them to the provider. */
  agreeArtifactDelegation: (id: string, body: AutomationDelegationCreate) =>
    request<AutomationDelegation>(`/artifacts/${enc(id)}/delegation`, post(body)),
  /** Revokes the agreement: the automation's scheduled runs no longer read in the owner's name. */
  revokeArtifactDelegation: (id: string) => request<void>(`/artifacts/${enc(id)}/delegation`, { method: "DELETE" }),
  /**
   * The form of the artifact's recipe (S102-05, ADR 0334 §5): its parameters (null without a form) and the values
   * its next run takes. The owner only (404 otherwise); 409 `no_recipe` when no make wrote it.
   */
  artifactRecipeParams: (id: string) => request<ArtifactRecipeParams>(`/artifacts/${enc(id)}/recipe/params`),
  /** Sets the values of the recipe's parameters: neither the script nor its digest changes. The owner's session only. */
  setArtifactRecipeParams: (id: string, body: ArtifactRecipeParamsSet) =>
    request<ArtifactRecipeParams>(`/artifacts/${enc(id)}/recipe/params`, { method: "PUT", body: JSON.stringify(body) }),
  /** The values offered to a table column whose `options_from` names a read, called as the owner. */
  artifactRecipeOptions: (id: string, parameter: string, column: string) =>
    request<ArtifactRecipeOptions>(`/artifacts/${enc(id)}/recipe/options?parameter=${enc(parameter)}&column=${enc(column)}`),
  /**
   * The offers of an automation (S102-11, ADR 0338 §1): those its owner made, with who took each and on which
   * revision; for a copy a member took, the offer it follows and a newer approved one. 409 `no_recipe` without one.
   */
  artifactOffers: (id: string) => request<ArtifactOffers>(`/artifacts/${enc(id)}/offers`),
  /** The owner offers one revision of their automation to groups; pending until an administrator approves it. */
  offerArtifactTool: (id: string, body: ToolOfferCreate) => request<ToolOffer>(`/artifacts/${enc(id)}/offers`, post(body)),
  /** The owner withdraws an offer: nobody takes it any more, and the copies already taken keep running. */
  withdrawToolOffer: (id: string, offer: string) =>
    request<ToolOffer>(`/artifacts/${enc(id)}/offers/${enc(offer)}/withdraw`, post()),
  /** The member moves their copy to a newer approved revision of the tool it was taken from. */
  followToolOffer: (id: string, offer: string) =>
    request<ToolFollowed>(`/artifacts/${enc(id)}/follow`, post({ offer_id: offer })),
  /**
   * A new discussion for the person's tool whose own was erased or is no longer theirs (S102-19, ADR 0341 §4): the
   * tool moves to it, seeded with its recipe, and a make there writes its next version. 409 `discussion_open` (with
   * `discussion_id`) while its discussion is still theirs.
   */
  startToolDiscussion: (id: string) => request<ToolDiscussion>(`/artifacts/${enc(id)}/discussion`, post()),
  /** The tools offered to the person: approved offers that name one of their groups. */
  toolsOfferedToMe: () => request<ToolOfferList>(`/me/tool-offers`),
  /** Takes an offered tool: an automation of the person's own, with the offer's values and no schedule. */
  takeToolOffer: (offer: string) => request<ToolTaken>(`/me/tool-offers/${enc(offer)}/take`, post()),
  /** The person's batches of writes a recipe's runs proposed (ADR 0334 §4), the newest first. */
  writeBatches: () => request<WriteBatchList>(`/me/write-batches`),
  /** One batch of writes and each line's outcome; 404 for anyone but its owner. */
  writeBatch: (id: string) => request<WriteBatch>(`/me/write-batches/${enc(id)}`),
  /**
   * Confirms the batch once: each write is played once, as the person. Needs an authentication less than 15 minutes
   * old (401 `step_up_required` otherwise).
   */
  confirmWriteBatch: (id: string) => request<WriteBatch>(`/me/write-batches/${enc(id)}/confirm`, { method: "POST" }),
  /** Refuses the batch: nothing of it is written. */
  refuseWriteBatch: (id: string) => request<WriteBatch>(`/me/write-batches/${enc(id)}/refuse`, { method: "POST" }),
  deleteConversationFile: (id: string, file: string) =>
    request<void>(`/me/conversations/${enc(id)}/files/${enc(file)}`, { method: "DELETE" }),
  /** The Research switch (S63-77, ADR 0239): starts the research run, the person's own session only. */
  startConversationJob: (id: string, body: ConversationJobCreate) =>
    request<ConversationJob>(`/me/conversations/${enc(id)}/jobs`, post(body)),
  /** The discussion's jobs: state, step label, counts from the run's events, elapsed time (no model call). */
  conversationJobs: (id: string) => request<ConversationJobList>(`/me/conversations/${enc(id)}/jobs`),
  /** `edits` is what the person changed on the proposal's form; the server validates it again (S63-61/63). */
  confirmAction: (id: string, action: string, edits?: ConversationActionConfirmation) =>
    request<ConversationAction>(`/me/conversations/${enc(id)}/actions/${enc(action)}/confirm`, post(edits)),
  /** An expired proposal, proposed again as it was: a new card, no model call (S102-30). */
  proposeActionAgain: (id: string, action: string) =>
    request<ConversationAction>(`/me/conversations/${enc(id)}/actions/${enc(action)}/propose-again`, post()),
  /** The address of an MCP server's own interface for a call of an answer, and what it is fed (ADR 0353). */
  openInterface: (id: string, shown: string) =>
    request<ConversationInterfaceOpened>(`/me/conversations/${enc(id)}/interfaces/${enc(shown)}/open`, post()),
  /** A call that interface makes on its own server: its result, or the proposal the person decides. */
  callFromInterface: (id: string, shown: string, body: ConversationInterfaceCall) =>
    request<ConversationInterfaceAnswer>(`/me/conversations/${enc(id)}/interfaces/${enc(shown)}/calls`, post(body)),
  /** A refusal says why (ADR 0154 §7): the reason is kept on the action and in the audit log. */
  refuseAction: (id: string, action: string, reason: string) =>
    request<ConversationAction>(
      `/me/conversations/${enc(id)}/actions/${enc(action)}/refuse`,
      post({ reason } satisfies ConversationActionRefusal),
    ),
  feedback: (org: string, session: string, body: ConversationFeedbackCreate) =>
    request<ConversationFeedback>(`/orgs/${enc(org)}/agent-sessions/${enc(session)}/feedback`, post(body)),
  /** A thumb on one answer of a conversation (S63-54); `response` is `messages[].response`. */
  conversationFeedback: (id: string, body: ConversationFeedbackCreate) =>
    request<ConversationFeedback>(`/me/conversations/${enc(id)}/feedback`, post(body)),
  // Memory.
  memory: (org: string, slug: string, space: string, subject?: string) =>
    subject
      ? request<MemorySpace>(`/me/assistants/${enc(org)}/${enc(slug)}/memory/${enc(space)}/${enc(subject)}`)
      : request<MemorySpace>(`/me/assistants/${enc(org)}/${enc(slug)}/memory/${enc(space)}`),
  memoryAction: (org: string, slug: string, space: string, body: MemoryAction, subject?: string) =>
    subject
      ? request<MemorySpace>(`/me/assistants/${enc(org)}/${enc(slug)}/memory/${enc(space)}/${enc(subject)}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        })
      : request<MemorySpace>(`/me/assistants/${enc(org)}/${enc(slug)}/memory/${enc(space)}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        }),
  deleteMemory: (org: string, slug: string, space: string, factId?: string, subject?: string) =>
    subject
      ? request<void>(
          `/me/assistants/${enc(org)}/${enc(slug)}/memory/${enc(space)}/${enc(subject)}${query({ fact_id: factId })}`,
          { method: "DELETE" },
        )
      : request<void>(`/me/assistants/${enc(org)}/${enc(slug)}/memory/${enc(space)}${query({ fact_id: factId })}`, {
          method: "DELETE",
        }),
  exportMemory: (org: string, slug: string) =>
    request<MemoryExport>(`/me/assistants/${enc(org)}/${enc(slug)}/memory-export`),
  // The installation's own memory, for its owners.
  installationMemory: (org: string, slug: string, space: string) =>
    request<MemorySpace>(`/orgs/${enc(org)}/assistants/${enc(slug)}/memory/${enc(space)}`),
  installationMemoryAction: (org: string, slug: string, space: string, body: MemoryAction) =>
    request<MemorySpace>(`/orgs/${enc(org)}/assistants/${enc(slug)}/memory/${enc(space)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  // Connected accounts.
  connectedAccounts: () => request<ConnectedAccountList>("/me/connected-accounts"),
  connectAccount: (connector: string, org: string) =>
    request<ConnectedAccountConnect>(`/me/connected-accounts/${enc(connector)}/connect${query({ org })}`, post()),
  disconnectAccount: (connector: string, org: string) =>
    request<void>(`/me/connected-accounts/${enc(connector)}${query({ org })}`, { method: "DELETE" }),
  // Tasks and inbox.
  task: (org: string, slug: string, task: string) =>
    request<TaskSubscription>(`/me/assistants/${enc(org)}/${enc(slug)}/tasks/${enc(task)}`),
  putTask: (org: string, slug: string, task: string, body: TaskSubscriptionPut) =>
    request<TaskSubscription>(`/me/assistants/${enc(org)}/${enc(slug)}/tasks/${enc(task)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deleteTask: (org: string, slug: string, task: string) =>
    request<void>(`/me/assistants/${enc(org)}/${enc(slug)}/tasks/${enc(task)}`, { method: "DELETE" }),
  runTask: (org: string, slug: string, task: string) =>
    request<TaskRun>(`/me/assistants/${enc(org)}/${enc(slug)}/tasks/${enc(task)}/run`, post()),
  inbox: () => request<InboxList>("/me/inbox"),
  // Standing delegations of a task (S63-14): agree to the exact needs, list, revoke.
  delegations: () => request<DelegationList>("/me/delegations"),
  agreeDelegation: (body: DelegationCreate) => request<Delegation>("/me/delegations", post(body)),
  revokeDelegation: (id: string) => request<void>(`/me/delegations/${enc(id)}`, { method: "DELETE" }),

  // The owners.
  pluginAssistants: (org: string, plugin: string) =>
    request<PluginAssistantList>(`/orgs/${enc(org)}/plugins/${enc(plugin)}/assistants`),
  // Which assistant answers a discussion about everything, a project or a work item (ADR 0230).
  defaults: (org: string) => request<AssistantDefaults>(`/orgs/${enc(org)}/assistant-defaults`),
  setDefaults: (org: string, body: AssistantDefaults) =>
    request<AssistantDefaults>(`/orgs/${enc(org)}/assistant-defaults`, { method: "PUT", body: JSON.stringify(body) }),
  installations: (org: string) => request<AssistantList>(`/orgs/${enc(org)}/assistants`),
  installation: (org: string, slug: string) => request<Assistant>(`/orgs/${enc(org)}/assistants/${enc(slug)}`),
  install: (org: string, body: AssistantInstall) =>
    request<Assistant>(`/orgs/${enc(org)}/assistants`, post(body)),
  update: (org: string, slug: string, body: AssistantUpdate) =>
    request<Assistant>(`/orgs/${enc(org)}/assistants/${enc(slug)}`, { method: "PATCH", body: JSON.stringify(body) }),
  uninstall: (org: string, slug: string) =>
    request<void>(`/orgs/${enc(org)}/assistants/${enc(slug)}`, { method: "DELETE" }),
  /** What the installation is made of, and where each part is changed (S63-88). */
  madeOf: (org: string, slug: string) =>
    request<AssistantMadeOf>(`/orgs/${enc(org)}/assistants/${enc(slug)}/made-of`),
  readiness: (org: string, slug: string) =>
    request<AssistantReadiness>(`/orgs/${enc(org)}/assistants/${enc(slug)}/readiness`),
  /** Stops the assistant and the turns its conversations are taking, with a reason (ADR 0142 §4 bis). */
  stop: (org: string, slug: string, reason: string) =>
    request<AssistantStopResult>(`/orgs/${enc(org)}/assistants/${enc(slug)}/stop`, post({ reason } satisfies StopRequest)),
  /** Clears the stop: the status is derived again, and nothing stopped restarts on its own. */
  resume: (org: string, slug: string) => request<Assistant>(`/orgs/${enc(org)}/assistants/${enc(slug)}/resume`, post()),
  bind: (org: string, slug: string, need: string, body: AssistantBind) =>
    request<Assistant>(`/orgs/${enc(org)}/assistants/${enc(slug)}/bindings/${enc(need)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** The operations of a bound need switched off for this installation only (OR-1210, ADR 0281): the whole
   * list, empty to switch them all back on. A restriction of the connector's rule, never a widening. */
  setNeedOperations: (org: string, slug: string, need: string, body: AssistantNeedOperations) =>
    request<Assistant>(`/orgs/${enc(org)}/assistants/${enc(slug)}/bindings/${enc(need)}/operations`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Binds a launch to a project's workflow (ADR 0158): the owners', who must also create work items there. */
  bindLaunch: (org: string, slug: string, launch: string, body: AssistantLaunchBind) =>
    request<Assistant>(`/orgs/${enc(org)}/assistants/${enc(slug)}/launches/${enc(launch)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Binds a knowledge need to the organisation's bases, by reference (ADR 0159): the whole list. */
  bindKnowledge: (org: string, slug: string, name: string, body: AssistantKnowledgeBind) =>
    request<Assistant>(`/orgs/${enc(org)}/assistants/${enc(slug)}/knowledge-bindings/${enc(name)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  knowledgeUpdates: (org: string, slug: string, status?: string) =>
    request<KnowledgeUpdateList>(`/orgs/${enc(org)}/assistants/${enc(slug)}/knowledge/updates${query({ status })}`),
  decideKnowledgeUpdate: (org: string, slug: string, id: string, body: KnowledgeUpdateDecision) =>
    request<KnowledgeUpdate>(`/orgs/${enc(org)}/assistants/${enc(slug)}/knowledge/updates/${enc(id)}`, post(body)),
  reads: (org: string, slug: string, filter: { subject_type?: string; subject_key?: string; user_id?: string }) =>
    request<AssistantReadPage>(`/orgs/${enc(org)}/assistants/${enc(slug)}/reads${query(filter)}`),
  eraseSubject: (org: string, slug: string, body: SubjectErasureRequest) =>
    request<SubjectErasure>(`/orgs/${enc(org)}/assistants/${enc(slug)}/erasure`, post(body)),
  webhookSecret: (org: string, slug: string, rotate = false) =>
    request<WebhookSecret>(`/orgs/${enc(org)}/assistants/${enc(slug)}/webhook-secret`, post({ rotate })),
  // The door of a `trigger` task and its journal (S63-21), the Teams channel of the deliveries (S63-25).
  taskEventKey: (org: string, slug: string, task: string) =>
    request<TaskEventKey>(`/orgs/${enc(org)}/assistants/${enc(slug)}/tasks/${enc(task)}/event-key`, post()),
  taskEvents: (org: string, slug: string) =>
    request<TaskEventList>(`/orgs/${enc(org)}/assistants/${enc(slug)}/task-events`),
  teamsDelivery: (org: string, slug: string) =>
    request<TeamsDelivery>(`/orgs/${enc(org)}/assistants/${enc(slug)}/delivery/teams`),
  putTeamsDelivery: (org: string, slug: string, webhook_url: string) =>
    request<TeamsDelivery>(`/orgs/${enc(org)}/assistants/${enc(slug)}/delivery/teams`, {
      method: "PUT",
      body: JSON.stringify({ webhook_url }),
    }),
  deleteTeamsDelivery: (org: string, slug: string) =>
    request<void>(`/orgs/${enc(org)}/assistants/${enc(slug)}/delivery/teams`, { method: "DELETE" }),
  feedbackCandidates: (org: string, agent: string, page: { cursor?: string; limit?: number } = {}) => {
    const search = new URLSearchParams();
    if (page.cursor) search.set("cursor", page.cursor);
    if (page.limit) search.set("limit", String(page.limit));
    const text = search.toString();
    return request<ConversationCandidatePage>(
      `/orgs/${enc(org)}/agents/${enc(agent)}/feedback-candidates${text ? `?${text}` : ""}`,
    );
  },
  acceptCandidate: (org: string, agent: string, id: string, body: ConversationCandidateAccept) =>
    request<ConversationCandidate>(
      `/orgs/${enc(org)}/agents/${enc(agent)}/feedback-candidates/${enc(id)}/accept`,
      post(body),
    ),
  dismissCandidate: (org: string, agent: string, id: string) =>
    request<ConversationCandidate>(
      `/orgs/${enc(org)}/agents/${enc(agent)}/feedback-candidates/${enc(id)}/dismiss`,
      post(),
    ),
};

/**
 * The refusal of `POST /me/delegations` when the identity provider will not issue the offline token by exchange
 * (Keycloak never does, ADR 0137 amended 2026-12-19): the person agrees at the provider, at `consent_url`.
 */
export const OFFLINE_CONSENT_REQUIRED = "offline_consent_required";

/** Where to agree at the identity provider, when `cause` is that refusal; `null` otherwise. */
export function offlineConsentUrl(cause: unknown): string | null {
  if (!(cause instanceof ApiError) || cause.status !== 409) return null;
  const problem = cause.problem as { code?: unknown; consent_url?: unknown };
  if (problem.code !== OFFLINE_CONSENT_REQUIRED || typeof problem.consent_url !== "string") return null;
  // A path of this console's own sign-in, never another site.
  return problem.consent_url.startsWith("/") && !problem.consent_url.startsWith("//") ? problem.consent_url : null;
}

/**
 * The refusal of moving an automation's schedule to a revision whose reads in its owner's name their agreement does
 * not cover (ADR 0338 §2 as amended, S102-25): the moved-to revision reads more than was agreed to, so it needs its own first.
 */
export const AGREEMENT_REQUIRED = "agreement_required";

/** What to agree to before the schedule moves, when `cause` is that refusal; `null` otherwise. */
export function agreementAsked(cause: unknown): { version: number; agree_to: string[] } | null {
  if (!(cause instanceof ApiError) || cause.status !== 409) return null;
  const problem = cause.problem as { code?: unknown; version?: unknown; agree_to?: unknown };
  if (problem.code !== AGREEMENT_REQUIRED || typeof problem.version !== "number" || !Array.isArray(problem.agree_to)) return null;
  return { version: problem.version, agree_to: problem.agree_to.filter((one): one is string => typeof one === "string") };
}

/** What the consent round trip says on its way back to the tasks of `task`: agreed, or refused and why. */
export type DelegationConsentOutcome = { agreed: boolean; reason: string | null };

export function delegationConsentOutcome(search: string, task: string): DelegationConsentOutcome | null {
  const params = new URLSearchParams(search);
  const said = params.get("delegation");
  if (params.get("task") !== task || (said !== "agreed" && said !== "refused")) return null;
  return { agreed: said === "agreed", reason: said === "refused" ? params.get("reason") ?? "" : null };
}

/** What the consent round trip says on its way back to the page of the automation `artifact` (S102-12). */
export function automationConsentOutcome(search: string, artifact: string): DelegationConsentOutcome | null {
  const params = new URLSearchParams(search);
  const said = params.get("delegation");
  if (params.get("artifact") !== artifact || (said !== "agreed" && said !== "refused")) return null;
  return { agreed: said === "agreed", reason: said === "refused" ? params.get("reason") ?? "" : null };
}

/** The address without what the consent round trip said, so that a reload does not say it again. */
export function withoutDelegationConsentOutcome(href: string): string {
  const url = new URL(href);
  for (const name of ["delegation", "task", "artifact", "reason"]) url.searchParams.delete(name);
  return `${url.pathname}${url.search}${url.hash}`;
}

function sendFile(path: string, file: File, onSent?: () => void): Promise<ConversationFile> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}${path}`);
    xhr.withCredentials = true;
    for (const [name, value] of Object.entries(embedHeaders())) xhr.setRequestHeader(name, String(value));
    xhr.upload.onload = () => onSent?.();
    xhr.onerror = () => reject(new Error("network error"));
    xhr.onload = () => {
      const answer = new Response(xhr.responseText, { status: xhr.status, statusText: xhr.statusText });
      if (xhr.status >= 200 && xhr.status < 300) {
        void answer
          .json()
          .then((list: ConversationFileList) => resolve(list.items[0]!))
          .catch(reject);
      } else {
        void problemOf(answer).then((problem) => reject(new ApiError(xhr.status, problem)));
      }
    };
    const form = new FormData();
    form.append("file", file, file.name);
    xhr.send(form);
  });
}
