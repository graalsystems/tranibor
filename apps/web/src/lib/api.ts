// SPDX-License-Identifier: Apache-2.0
/**
 * The Tranibor API client, typed by the generated contracts.
 *
 * Two modes: `live` (the real API, relayed by Next) and `mock` (local fixtures, so that the front
 * end moves on without the API: `NEXT_PUBLIC_API_MODE=mock`).
 */
import type { ExportFormat } from "./artifacts";
import { type CliManifest, MANIFEST_PATH } from "./cli-download";
import { clearEmbedToken, embedHeaders, isFrameSession } from "./embed-token";
import { asksForOwnerTicket } from "./owner-sign-in";
import { asksForPasskey } from "./passkeys";
import type {
  Action,
  ActivityList,
  Agent,
  AgentStopResult,
  StopRequest,
  ConnectorDiscovery,
  ConnectorOperation,
  OperationPatch,
  McpCatalogue,
  ConnectorCatalogue,
  McpCatalogueInstall,
  McpCatalogueUserConsent,
  McpOAuthClientRequest,
  McpRequest,
  McpRequestCreate,
  McpRequestDecision,
  McpRequestPage,
  McpServerProbe,
  McpServerProbeRequest,
  ProjectOrgConnector,
  SkillCatalogue,
  OrgConnector,
  OrgConnectorCreate,
  OrgConnectorUpdate,
  InstalledPlugin,
  PluginApproval,
  PluginApprovalList,
  PluginInstall,
  PluginInstallPending,
  PluginRequirement,
  PluginList,
  PluginProfileList,
  PluginServerInstance,
  PluginServerInstanceCreate,
  PluginServerInstanceList,
  PluginSources,
  PluginUninstallResult,
  PluginUpgrade,
  PluginUpgradeResult,
  ProjectOperation,
  ProjectRequirement,
  AgentCatalogueConnection,
  AgentCatalogueEntry,
  AgentCreate,
  AgentImportApply,
  AgentImportItems,
  AgentImportPreview,
  AgentImportResult,
  AgentImportSource,
  AgentDraft,
  AgentDraftRequest,
  AgentFork,
  AgentForkList,
  AgentSocial,
  AgentWatchPut,
  AgentNotificationList,
  AgentNotificationsRead,
  AgentPromotionAsk,
  AgentPromotionRefusal,
  AgentPromotionRequest,
  AgentPromotionRequestList,
  AgentReadList,
  AgentScopeChange,
  RemoteAgentDiscovery,
  RemoteCredential,
  RemoteCredentialAuthorization,
  RemoteCredentialCreate,
  AgentCredential,
  AgentAccess,
  AgentLifecycleChange,
  AgentLifecycleResult,
  AgentMetrics,
  CodeSessionDto,
  CodeSessionPage,
  CodeSessionStatus,
  AgentEvaluation,
  AgentExposure,
  AgentRelease,
  AgentReleaseCreate,
  AgentReleaseDecision,
  AgentReleasePolicy,
  AgentReleaseReadiness,
  ProjectAgentChannel,
  AgentTrial,
  AgentTrialConversation,
  AgentTrialCreate,
  AgentResolution,
  BuiltinAgent,
  GroupMembers,
  WorkflowActivity,
  StepCalibration,
  RoutingCalibration,
  HostedSource,
  AgentSourceFile,
  ImplicitAgent,
  WorkflowAgent,
  AgentPatch,
  AgentSpec,
  AgentVersion,
  AgentVersionPublish,
  AgentVersionRestore,
  ProjectAgent,
  ProjectAgentPut,
  Skill,
  SkillPage,
  KnowledgeBasePage,
  MemoryPage,
  MemoryStorePage,
  SkillGitImport,
  SkillGitPreview,
  SkillGitPreviewRequest,
  SkillSources,
  SkillFinding,
  SkillUpdate,
  SkillVersion,
  AskConnector,
  AskConnectorList,
  AskConnectorOffer,
  AskKnowledge,
  AutomationGrant,
  AutomationGrantCreate,
  AutomationGrantList,
  OrgAutomation,
  OrgAutomationPage,
  ToolOffer,
  ToolOfferDecision,
  ToolOfferList,
  KnowledgeBase,
  KnowledgeDistillEstimate,
  KnowledgeDistillRequest,
  KnowledgeBaseCreate,
  ProjectKnowledgeBaseCreate,
  KnowledgeBasePatch,
  KnowledgeDocumentConvert,
  KnowledgeOcrEstimate,
  KnowledgeDocument,
  KnowledgeDocumentPage,
  KnowledgeEvalCase,
  KnowledgeGrant,
  KnowledgeGrants,
  KnowledgeSearchResult,
  KnowledgeHealth,
  KnowledgeConflict,
  KnowledgeAuditEstimate,
  KnowledgeConflictPage,
  KnowledgeConflictDecision,
  KnowledgeSource,
  KnowledgeSourceCreate,
  KnowledgeSourcePatch,
  AgentBackendInfo,
  AgentBackendUpdate,
  AgentImageInfo,
  ApiTokenCreate,
  ApiTokenCreated,
  AuthMethods,
  DevicePairing,
  Passkey,
  PasskeyAssertionOptions,
  PasskeyList,
  PasskeyRegistrationOptions,
  DeviceRequest,
  EndedSessions,
  PushSubscriptionCreate,
  PushSubscriptionDevice,
  PushSubscriptionList,
  VapidPublicKey,
  Artifact,
  ArtifactRef,
  MyArtifactShare,
  WorkItemArtifactPage,
  AdminSection,
  AuditEntryDetail,
  AuditPage,
  ConnectorType,
  ExecutorInfo,
  PlatformCapacity,
  PlatformIdentity,
  DataRetention,
  PlatformUser,
  PlatformUserSearch,
  UserMergeReport,
  GatewayModel,
  ModelCatalogue,
  ModelRequest,
  ModelRequestCreate,
  ModelRequestPage,
  ModelCatalogueEntry,
  ModelCatalogueEntryCreate,
  ModelCataloguePatch,
  ModelCatalogueSettings,
  ModelCuratePreview,
  ModelSyncRequest,
  ModelSyncResult,
  UsableModel,
  GitHubAppManifestRequest,
  GitHubAppManifestStart,
  GitHubAppRegistrationStatus,
  GitHubAppStatus,
  GitHubInstallLink,
  GitHubInstallLinkRequest,
  GitHubRepositoryPage,
  HandOff,
  HumanRequest,
  AssigneeChange,
  Membership,
  MembershipUpsert,
  LinkedAccount,
  LinkedAccountDeclare,
  LinkedAccountStart,
  MyLinkedAccounts,
  ConnectorMemberSecrets,
  MyConnectorSecretField,
  MyConnectorSecretList,
  LentSubscriptionChoice,
  MyLentSubscription,
  MyLentSubscriptionList,
  StandingAcceptance,
  StandingAcceptanceList,
  StandingAcceptanceRequest,
  EventProposal,
  EventRule,
  EventRuleCreate,
  EventRuleList,
  NoticeChannels,
  NoticeChannelsPut,
  NoticeConnectors,
  NoticeDestinationTest,
  NoticeOptions,
  NoticeRecordList,
  NoticeSigningKey,
  OrgNoticeRules,
  OrgNoticeRulesPut,
  NoticeConnectorsPut,
  NoticeConnectorTest,
  Avatar,
  MemberProfile,
  SessionsRevoked,
  Org,
  OrgCreate,
  OrgUpdate,
  ProjectModels,
  TemplateSummary,
  WorkItemCreate,
  DiffSummary,
  RunEventDto,
  RunChain,
  RunLogs,
  ConnectorDto,
  ConnectorTestResult,
  BudgetAlert,
  BudgetAlertPage,
  EgressCheck,
  EgressCheckResult,
  EgressDecision,
  EgressOverview,
  EgressRequestCreate,
  EgressRule,
  EgressRuleCreate,
  EgressRuleUpdate,
  EgressVerdict,
  CostReport,
  CrossBackendReport,
  DoraReport,
  ProjectHealth,
  PlatformUsage,
  UsageReport,
  Edition,
  Integrations,
  Procedure,
  ProcedureSummary,
  FindingPage,
  MeDto,
  PendingList,
  Memory,
  MemoryAbReport,
  MemoryOverview,
  ProjectMemorySummary,
  GatewayKeyPage,
  ActionPage,
  OrgConnectorPage,
  ProjectOperationPage,
  ProjectOrgConnectorPage,
  LinkedAccountPage,
  MembershipPage,
  RemoteCredentialPage,
  OrgPage,
  ApiTokenPage,
  BrowserSessionPage,
  ImplicitAgentPage,
  AgentCatalogueEntryPage,
  GatewayModelPage,
  TriggerPage,
  UsableModelPage,
  WorkflowCatalogueEntryPage,
  MachineAccountPage,
  ProjectAgentPage,
  WorkflowAgentPage,
  WorkflowDefPage,
  WorkflowSummaryPage,
  ArtifactPageAddress,
  HandOffPage,
  RunEventPage,
  RunPage,
  ProjectRunPage,
  TimelinePage,
  MemoryStore,
  MemoryStoreCreate,
  MemoryStorePatch,
  ProjectMemoryCreate,
  ModelMatrix,
  PolicyDef,
  PolicyCeilingState,
  TryAnswer,
  CapabilitiesAsked,
  CapabilityProposal,
  TryRequest,
  McpGatewayAssertion,
  McpGatewayPut,
  McpGatewayState,
  McpGatewayTest,
  McpGatewayTestRequest,
  OutboundProxyPut,
  OutboundProxyState,
  DataPolicy,
  DataPolicyReport,
  ModelProvider,
  ModelProviderCreate,
  ModelProviderPage,
  ModelProviderTest,
  ModelProviderUpdate,
  OutboundProxyTest,
  OrgGroup,
  OrgGroupCreate,
  OrgGroupList,
  OrgGroupMember,
  OrgGroupMemberAdd,
  OrgGroupMemberList,
  OrgGroupUpdate,
  Outpost,
  OutpostCallPage,
  OutpostCallState,
  OutpostCreate,
  OutpostEnrolmentCreate,
  OutpostEnrolmentCreated,
  OutpostEnrolmentList,
  OutpostInstance,
  OutpostInstanceApprove,
  OutpostInstanceList,
  OutpostList,
  PersonalRunnerList,
  OutpostRefusalCode,
  NetworkActivity,
  ProjectNetwork,
  ProjectDto,
  ProjectErasure,
  ProjectPage,
  ProjectReadiness,
  ProjectUpdate,
  ProvisionStatus,
  Run,
  WorkflowDef,
  WorkflowEditResult,
  WorkflowOperation,
  WorkflowRouting,
  RoutingPreview,
  RoutingPreviewRequest,
  WorkflowSummary,
  WorkflowTemplate,
  WorkflowValidation,
  WorkflowAdopt,
  WorkflowCatalogueEntry,
  WorkflowShare,
  WorkItemComment,
  WorkItemDto,
  WorkItemJourney,
  WorkItemPage,
  WorkItemOffer,
  WorkItemResponsibilityPage,
  ReceivedEventPage,
  Trigger,
  TriggerAck,
  TriggerToken,
  MachineAccount,
  MachineAccountCreate,
  MachineTokenCreate,
  AssistantEmbed,
  EmbedToken,
  Conversation,
  ConversationAction,
  ConversationActionList,
  RunContext,
  AgentPage,
  AgentMetricsSummaryPage,
  AgentRunPage,
  AgentCredentialPage,
  AgentReleasePage,
  AgentEvaluationPage,
  MySpace,
  OrgSpacePage,
  SpaceAutomation,
  SpaceAutomationKind,
  SpaceAutomationPage,
  SpaceAutomationState,
  SpacePolicy,
  SpaceState,
} from "./types";
import type { ModelRequestStatus } from "@tranibor/contracts/api";

export const API_BASE = "/api/v1";
/** Where the bytes of one revision (`name@version`) are downloaded: the content route, digest checked by the API. */
export function artifactDownloadUrl(id: string, ref: string): string {
  return `${API_BASE}/work-items/${encodeURIComponent(id)}/artifacts/${encodeURIComponent(ref)}/content?download=true`;
}
/**
 * Where a Markdown revision (`name@version`) of a work item is exported to a file (S95-13, ADR 0295 §4): a docx,
 * a pptx or an xlsx the API lays out on demand, under the rights of the revision's content. A plain link: the
 * browser downloads the API's answer as served.
 */
export function artifactExportUrl(
  id: string,
  ref: string,
  format: ExportFormat,
): string {
  return `${API_BASE}/work-items/${encodeURIComponent(id)}/artifacts/${encodeURIComponent(ref)}/export?format=${format}`;
}
/**
 * Where an agent's definition is exported (ADR 0249, S90-22): the document (`json`, `yaml`) or the sheet
 * (`markdown`), resolved in `project`. A plain link: the browser downloads the API's answer as served.
 */
export function agentExportUrl(
  org: string,
  slug: string,
  format: "json" | "yaml" | "markdown",
  project?: string | null,
  version?: number,
): string {
  const query = new URLSearchParams({ format });
  if (project) query.set("project", project);
  if (version != null) query.set("version", String(version));
  return `${API_BASE}/orgs/${encodeURIComponent(org)}/agents/${encodeURIComponent(slug)}/export?${query}`;
}
export const IS_MOCK = process.env.NEXT_PUBLIC_API_MODE === "mock";
/**
 * The starting organisation, before the session says more (demo mode, first render). It is
 * no longer a third party's (ADR 0048): the demo's sample organisation is `acme`, and a
 * live console without `NEXT_PUBLIC_DEFAULT_ORG` starts on `default` until `/me` names the person's.
 */
export const DEFAULT_ORG = defaultOrg(
  process.env.NEXT_PUBLIC_DEFAULT_ORG,
  IS_MOCK,
);

export function defaultOrg(
  configured: string | undefined,
  mock: boolean,
): string {
  return configured?.trim() || (mock ? "acme" : "default");
}

// ─── the current organisation ───
// The front had one organisation, hard-coded. Projects are addressed to the API as `org:slug` —
// a slug alone is ambiguous as soon as two organisations share a project name, and the API
// refuses it. The session sets the organisation here; pages pass slugs, `qualify` does the rest.
let currentOrg = DEFAULT_ORG;
export function setCurrentOrg(org: string): void {
  currentOrg = org || DEFAULT_ORG;
  releaseOrganisation();
  for (const wake of onOrganisationChange.splice(0)) wake();
}
export function orgSlug(): string {
  return currentOrg;
}

// Until the session has named the organisation (`/me`, then the person's organisations), the console
// only has its starting one, `DEFAULT_ORG`, which may be nobody's: a page's first queries addressed
// their project as `default:<slug>` (#2395), and the shell's and the pages' first queries read
// `/orgs/default/…`, a 403 or a 404 on any deployment whose organisation is named otherwise. So while
// the session reads it, `request` sends nothing that names an organisation it guessed, and the page
// still renders, on the server too: only its requests wait.
//
// Two ways a path names it. A project path `qualify` writes carries a placeholder, filled once the
// organisation is known. An organisation's own route (`/orgs/<org>/…`, `?org=<org>`) is written by the
// page from the session's `org`, still the starting one. Its query key carries the organisation, so when
// the person's is another one the page has moved to that key, and sending the old path as well would
// read everything twice: a read is kept until the person's current organisation is the one it names.
const PENDING_ORG = "~organisation~";
const ORGANISATION_WAIT_MS = 15_000;
const STARTING = encodeURIComponent(DEFAULT_ORG).replace(
  /[.*+?^${}()|[\]\\]/g,
  "\\$&",
);
const STARTING_ROUTE = new RegExp(
  `^/orgs/${STARTING}(?=[/?]|$)|[?&]org=${STARTING}(?=&|$)`,
);
let organisationHeld = false;
let organisationDecided = false;
type Session = { signedOut: boolean };
let organisationKnown: Promise<Session> = Promise.resolve({
  signedOut: false,
});
let releaseHeld: (session: Session) => void = () => {};
/** What waits for the current organisation to change. */
const onOrganisationChange: (() => void)[] = [];

/** The session reads the organisation: paths written from now on wait for it. Once per page load. */
export function holdOrganisation(): void {
  if (organisationHeld || organisationDecided) return;
  organisationHeld = true;
  organisationKnown = new Promise((resolve) => (releaseHeld = resolve));
}

/**
 * The session named the organisation, or found it cannot: what waits goes, with `currentOrg`. With
 * nobody signed in there is no organisation at all, and its routes are answered without being sent.
 */
export function releaseOrganisation({ signedOut = false } = {}): void {
  organisationDecided = true;
  if (!organisationHeld) return;
  organisationHeld = false;
  releaseHeld({ signedOut });
}

/** The session's answer, or none after a while: what waits then goes with the starting organisation. */
function organisationNamed(): Promise<Session> {
  return Promise.race([
    organisationKnown,
    new Promise<Session>((resolve) =>
      setTimeout(() => resolve({ signedOut: false }), ORGANISATION_WAIT_MS),
    ),
  ]);
}

function isStartingRoute(path: string): boolean {
  return organisationHeld && STARTING_ROUTE.test(path);
}

/** Whether `path` names an organisation the session has not named yet, and must wait for it. */
export function waitsForOrganisation(path: string): boolean {
  return path.includes(PENDING_ORG) || isStartingRoute(path);
}

/**
 * An organisation's route written with the starting organisation, once the session has answered. Signed
 * out, it gets the 401 the server would have given: what asked ends, and asks again after a sign-in.
 * When the person's organisation is another one, a read is kept until they switch to the starting one
 * (the query of that key is still the one waiting, and then gets its answer); a write is refused at
 * once, since sending it later would surprise whoever made it.
 */
async function startingRoute(write: boolean): Promise<void> {
  if ((await organisationNamed()).signedOut)
    throw new ApiError(401, { title: "Not authenticated" });
  if (write && currentOrg !== DEFAULT_ORG)
    throw new ApiError(409, {
      title: "Not sent: your organisation was still being read. Try again.",
    });
  while (currentOrg !== DEFAULT_ORG)
    await new Promise<void>((wake) => onOrganisationChange.push(wake));
}

/** A path as `request` sends it: a placeholder written while the organisation was held is replaced. */
export async function withOrganisation(
  path: string,
  { write = false } = {},
): Promise<string> {
  if (!waitsForOrganisation(path)) return path;
  if (isStartingRoute(path)) {
    await startingRoute(write);
  } else {
    await organisationNamed();
  }
  return path.replaceAll(`${PENDING_ORG}:`, `${currentOrg}:`);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** A project identifier as the API expects it: a UUID as it is, otherwise `org:slug`. For a path sent
 * through `request` only: while the session holds the organisation it is a placeholder `request`
 * fills. What is shown or put in a body takes `qualifyNow`. */
export function qualify(id: string): string {
  if (UUID.test(id) || id.includes(":") || id.includes("/")) return id;
  return `${organisationHeld ? PENDING_ORG : currentOrg}:${id}`;
}

/** `org:slug` with the organisation as it is now, never a placeholder: for what a person reads. */
export function qualifyNow(id: string): string {
  if (UUID.test(id) || id.includes(":") || id.includes("/")) return id;
  return `${currentOrg}:${id}`;
}

/** An RFC 9457 problem as the API answers it; `correlation_id` ties a 500 to the API's logs (S26-02). */
export type Problem = {
  title?: string;
  detail?: string;
  errors?: unknown[];
  /** What the gate found in a skill it refused (422, ADR 0362 §3). */
  findings?: SkillFinding[];
  correlation_id?: string;
  /** A machine code on some 409s: `stale_base`, `no_change`, `eval_failed` (S40-12), `egress_required` on the
   * 409 of a governed "add" whose host the organisation has not opened (S39-22). */
  code?: string;
  latest_version?: number;
  latest_author?: string | null;
  verdicts?: EgressVerdict[];
  /** `gateway_in_use` (ADR 0105): the connectors that still go through the MCP gateway; `outpost_in_use`
   * (ADR 0149): the connectors that still route to the outpost. */
  connectors?: string[];
  /** The outpost a 409 of `OutpostConflict` concerns (ADR 0147), when it names one. */
  outpost?: string;
  /** The alias a refusal of a connector at an outpost was for (ADR 0149 §7). */
  endpoint?: string;
  /** `outpost_refused`: the outpost's own code for why it did not make the call (ADR 0147 §10). */
  refusal?: OutpostRefusalCode;
  /** Seconds before asking again, on a 429 (an outpost's quota at discovery, ADR 0148 §10). */
  retry_after?: number;
  /** The forge instance a declaration's lookup refusal concerns (`forge_private`, `forge_behind_proxy`). */
  base_url?: string;
  /** The connector whose lookup token was sent or could not be read (`forge_private`,
   * `forge_lookup_token_unusable`). */
  connector?: string;
  /** Why the API refused: `identity_not_enforced` (S63-131, ADR 0286) says which probe the server failed
   * (`unauthenticated_listing`, `forged_token_accepted`, `foreign_audience_accepted`). */
  reason?: string;
  /** The `required_plugin*` 422s of install and upgrade (S102-20): the required plugins not installed. */
  required_plugins?: PluginRequirement[];
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly problem: Problem,
  ) {
    super(problem.detail ?? problem.title ?? `request failed (HTTP ${status})`);
    this.name = "ApiError";
  }

  /** The id to quote to the operators: the problem's, else the `X-Request-Id` the API answered. */
  get correlationId(): string | undefined {
    return this.problem.correlation_id;
  }
}

/**
 * How the console retries a read: once, except a 401, which a second asking a moment later cannot
 * change (and would send a route answered without being sent while nobody is signed in).
 */
export function retryRead(failures: number, error: unknown): boolean {
  return !(error instanceof ApiError && error.status === 401) && failures < 1;
}

/**
 * The problem an error response carries. A problem+json body is read as is; any other body (a proxy's
 * HTML page, a plain-text 500) becomes a problem titled with the HTTP status text. On a 5xx the
 * correlation id is appended to the detail, so the console never shows a bare "Internal Server Error"
 * without the id to look for in the logs.
 */
export async function problemOf(response: Response): Promise<Problem> {
  const requestId = response.headers.get("x-request-id") ?? undefined;
  let problem: Problem;
  try {
    const body: unknown = await response.json();
    problem =
      typeof body === "object" && body !== null
        ? (body as Problem)
        : { title: response.statusText };
  } catch {
    problem = { title: response.statusText || `HTTP ${response.status}` };
  }
  if (!problem.correlation_id && requestId)
    problem = { ...problem, correlation_id: requestId };
  const id = problem.correlation_id;
  if (response.status >= 500 && id && !problem.detail?.includes(id)) {
    const base =
      problem.detail ??
      problem.title ??
      `request failed (HTTP ${response.status})`;
    problem = { ...problem, detail: `${base} (correlation id ${id})` };
  }
  return problem;
}

/**
 * The pages a person reaches signed out: the sign-in page, the page the owner key signs in on (`/auth/owner`,
 * ADR 0242 §4), and the page a phone's pairing link opens (`/pair`), neither of which may be sent to `/login`
 * before it has posted what its fragment carries.
 */
export function isSignInPage(pathname: string): boolean {
  return (
    pathname.startsWith("/login") ||
    ["/auth/owner", "/pair"].some(
      (page) => pathname === page || pathname.startsWith(`${page}/`),
    )
  );
}

/** On a 401 outside the sign-in pages: go there, keeping where one comes from. A framed page (`/embed/`) never
 * navigates: the console's login refuses to be framed, and the embedded component asks the person itself. Nor
 * does a page of an app (`/a/`, ADR 0392): its people have a sign-in of their own. */
function versLaConnexion(): void {
  if (typeof window === "undefined" || isSignInPage(window.location.pathname))
    return;
  if (/^\/(embed|a)\//.test(window.location.pathname)) return;
  const next = encodeURIComponent(
    window.location.pathname + window.location.search,
  );
  // A full navigation, on purpose: the session is dead, and so is the React state.
  window.location.assign(
    new URL(`/login?next=${next}`, window.location.origin).toString(),
  );
}

/**
 * A 401 `step_up_required` is not a dead session: the gesture asks for a RECENT authentication (an
 * action decision, ADR 0030). We go back through the IdP with `reauth=1`, and come back here;
 * sending to `/login` looped, since the session is alive.
 */
function asksForReauthentication(problem: { errors?: unknown[] }): boolean {
  const first = (problem.errors ?? [])[0] as { error?: string } | undefined;
  return first?.error === "step_up_required";
}

function versLaReauthentification(problem: { errors?: unknown[] }): void {
  if (typeof window === "undefined") return;
  // On a personal installation's loopback door the way is a new owner ticket (ADR 0242 §4), a command run on the
  // computer (`tranibor local open`): there is no page to go to, and the identity provider's route answers 404
  // there. The caller shows the refusal, as My account › Devices and › Passkeys do.
  if (asksForOwnerTicket(problem)) return;
  const ici = window.location.pathname + window.location.search;
  // On its relay door the way to authenticate again is a passkey: the sign-in page asks for it, then comes back
  // here. Elsewhere, the identity provider's re-authentication.
  const target = asksForPasskey(problem)
    ? `/login?reauth=passkey&next=${encodeURIComponent(ici)}`
    : api.loginUrl(ici, undefined, true);
  window.location.assign(new URL(target, window.location.origin).toString());
}

/**
 * What a 401 does beside failing. `console`, the default: this console's sign-in, or its re-authentication.
 * `caller`: nothing, the refusal is the caller's to show; the pages under `/a/` have a sign-in of their own,
 * and a `code_required` answer (S112-12).
 */
export type Access = { signedOut?: "console" | "caller" };

export async function request<T>(
  written: string,
  init: RequestInit = {},
  { signedOut = "console" }: Access = {},
): Promise<T> {
  const path = await withOrganisation(written, {
    write: (init.method ?? "GET") !== "GET",
  });
  if (IS_MOCK) {
    // The fixtures go into the bundle only if demo mode is requested: imported statically, 460
    // lines of fake data went to every user.
    const { mockApi } = await import("@/mocks/data");
    try {
      return await mockApi<T>(path, init);
    } catch (error) {
      // The demo's relay door asks for a passkey as the API does, and the console follows it the same way.
      if (
        signedOut === "console" &&
        error instanceof ApiError &&
        error.status === 401 &&
        asksForReauthentication(error.problem)
      ) {
        versLaReauthentification(error.problem);
      }
      throw error;
    }
  }
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: "include",
    // A file upload (`FormData`) sets its own type, with its multipart boundary.
    // A raw file (`Blob`) carries the content type its caller gives it (`sectionUpload`).
    headers: {
      ...(init.body instanceof FormData || init.body instanceof Blob
        ? { ...(init.headers ?? {}) }
        : { "Content-Type": "application/json", ...(init.headers ?? {}) }),
      // The embedded component's session in a cross-site frame (S63-12): nothing unless the frame holds one.
      ...embedHeaders(),
    },
    cache: "no-store",
  });
  if (!response.ok) {
    const problem = await problemOf(response);
    if (response.status === 401 && isFrameSession()) {
      // A frame under a frame token: its token expired. The frame asks the person again; it never navigates.
      clearEmbedToken();
    } else if (response.status === 401 && signedOut === "console") {
      if (asksForReauthentication(problem)) versLaReauthentification(problem);
      else versLaConnexion();
    }
    throw new ApiError(response.status, problem);
  }
  if (response.status === 204) return undefined as T;
  // "Accepted" may come with no body at all (a sign-in code of an app, S112-30).
  if (response.status === 202) return (await response.json().catch(() => undefined)) as T;
  return (await response.json()) as T;
}

/** A knowledge base as an Open Knowledge Format bundle (ADR 0174 point 6): a zip the browser saves. */
/** An Open Knowledge Format bundle (ADR 0174): a knowledge base's or a memory's, as a zip. */
async function okfBundle(path: string, name: string): Promise<Blob> {
  if (IS_MOCK) {
    const { mockKnowledgeExport } = await import("@/mocks/data");
    return mockKnowledgeExport(name);
  }
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    cache: "no-store",
  });
  if (!response.ok) {
    let problem: { title?: string; detail?: string } = {};
    try {
      problem = await response.json();
    } catch {
      problem = { title: response.statusText };
    }
    if (response.status === 401) versLaConnexion();
    throw new ApiError(response.status, problem);
  }
  return response.blob();
}

async function artifactContent(id: string, ref: string): Promise<Blob> {
  if (IS_MOCK) {
    const { mockArtifactContent } = await import("@/mocks/data");
    return mockArtifactContent(id, ref);
  }
  return fileAt(
    `/work-items/${id}/artifacts/${encodeURIComponent(ref)}/content`,
  );
}

/**
 * What a section's `x-details` path answers about the file an asset field holds (S95-21, ADR 0032): the
 * extension's route declares it in the field's schema, the core serves none of its own.
 */
export type SectionAssetDetails = {
  name: string | null;
  bytes: number;
  media_type: string;
  uploaded_at: string;
  uploaded_by: string | null;
};

/** The bytes the API serves at `path`, for a viewer and a download; a refusal is an `ApiError`. */
export async function fileAt(
  path: string,
  { signedOut = "console" }: Access = {},
): Promise<Blob> {
  if (IS_MOCK && /^\/me\/apps\//.test(path)) {
    const { mockAppFile } = await import("@/mocks/apps");
    return mockAppFile(path);
  }
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    cache: "no-store",
  });
  if (!response.ok) {
    let problem: { title?: string; detail?: string } = {};
    try {
      problem = await response.json();
    } catch {
      problem = { title: response.statusText };
    }
    if (response.status === 401 && signedOut === "console") versLaConnexion();
    throw new ApiError(response.status, problem);
  }
  return response.blob();
}

/**
 * The CLI this instance bundles (S62-08), read at the root (`/downloads/cli/manifest.json`), outside
 * `/api/v1`: the install scripts and `tranibor self update` read the same file. `null` when the build
 * bundles none (the API's 404), and in the demo, which has no binaries to offer.
 */
async function cliManifest(): Promise<CliManifest | null> {
  if (IS_MOCK) return null;
  const response = await fetch(MANIFEST_PATH, { cache: "no-store" });
  if (response.status === 404) return null;
  if (!response.ok)
    throw new ApiError(response.status, await problemOf(response));
  return (await response.json()) as CliManifest;
}

/** What a paged list takes (ADR 0206): the server filters on `q`, `cursor` is the one the last page gave. */
export type PageParams = { q?: string; cursor?: string; limit?: number };

/** The query string of a paged list: its paging, its `q`, and the route's own filters in `extra`. */
/** The instances of a plugin's server (ADR 0224 §3). */
function instancesPath(org: string, plugin: string, server: string): string {
  return `/orgs/${org}/plugins/${encodeURIComponent(plugin)}/servers/${encodeURIComponent(server)}/instances`;
}

function pageQuery(
  page: PageParams,
  extra: Record<string, string | undefined> = {},
): string {
  return query(
    compact({
      ...extra,
      q: page.q,
      cursor: page.cursor,
      limit: page.limit?.toString(),
    }),
  );
}

/**
 * Every row of a paged list, by following `next_cursor` to the end. For the screens that need the whole
 * list (an agent's composition resolves its skills by name): tables ask for one page and offer More.
 */
async function everyRow<T>(
  page: (cursor: string | undefined) => Promise<{
    items: T[];
    meta: { has_more: boolean; next_cursor?: string | null };
  }>,
): Promise<T[]> {
  const rows: T[] = [];
  let cursor: string | undefined;
  for (;;) {
    const got = await page(cursor);
    rows.push(...got.items);
    if (!got.meta.has_more || !got.meta.next_cursor) return rows;
    cursor = got.meta.next_cursor;
  }
}

export type AuditQuery = {
  actor?: string;
  /** A person's id: the entries where they are the actor or the target. */
  person?: string;
  target_type?: string;
  /** An action or a family: `org.connector` is `org.connector` and `org.connector.*`. */
  action?: string;
  since?: string;
  until?: string;
  /** Words searched by the server, 2 to 200 characters; without `since`, the last 90 days. */
  q?: string;
};

function auditQuery(params: object = {}): string {
  const filled = Object.entries(params).filter(([, value]) => value !== undefined && value !== "");
  return filled.length ? `?${new URLSearchParams(filled.map(([k, v]) => [k, String(v)]))}` : "";
}

export const api = {
  me: () => request<MeDto>("/me"),
  /**
   * What waits for the caller (`GET /me/pending`, ADR 0154 §4): the human steps listed there are the ones the
   * decision route lets them answer themselves — rank, group, person, SLA — so the inbox splits its tickets on it.
   */
  myPending: (limit: number = MY_PENDING_LIMIT) =>
    request<PendingList>(`/me/pending?limit=${limit}`),
  cliManifest,
  /** The embedded component (S63-12, ADR 0139 point 6): who may frame it (public), and its conversation. */
  assistantEmbed: (org: string, slug: string) =>
    request<AssistantEmbed>(`/public/assistants/${org}/${slug}/embed`),
  openAssistantConversation: (
    org: string,
    slug: string,
    context: Record<string, unknown> | null,
  ) =>
    request<Conversation>(`/me/assistants/${org}/${slug}/conversations`, {
      method: "POST",
      body: JSON.stringify({ context }),
    }),
  myConversation: (id: string) =>
    request<Conversation>(`/me/conversations/${id}`),
  /** One streamed turn: the raw response, read as server-sent events by `lib/embed.ts`. */
  conversationTurn: (id: string, input: string, signal?: AbortSignal) =>
    fetch(`${API_BASE}/me/conversations/${id}/messages`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...embedHeaders(),
      },
      body: JSON.stringify({ input, stream: true }),
      signal,
    }),
  /** The frame token the sign-in popup hands to the frame (S63-12, API `embed_frame`). */
  mintEmbedToken: (org: string, slug: string) =>
    request<EmbedToken>(`/me/assistants/${org}/${slug}/embed-token`, {
      method: "POST",
    }),
  conversationActions: (id: string) =>
    request<ConversationActionList>(`/me/conversations/${id}/actions`),
  confirmConversationAction: (id: string, action: string) =>
    request<ConversationAction>(
      `/me/conversations/${id}/actions/${action}/confirm`,
      { method: "POST" },
    ),
  /** A refusal says why (ADR 0154 §7): the reason is kept on the action and in the audit log. */
  refuseConversationAction: (id: string, action: string, reason: string) =>
    request<ConversationAction>(
      `/me/conversations/${id}/actions/${action}/refuse`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
      },
    ),
  /** The running edition (ADR 0024): the console shows what it allows itself. */
  edition: () => request<Edition>("/edition"),
  /** Where to plug an MCP client (ADR 0030): the gate's URL, for the Integrations page. */
  integrations: () => request<Integrations>("/integrations"),
  /** The setup procedures (ADR 0067); `for` answers the one best for a target, a preset before the generic one. */
  listProcedures: (
    query: { for?: string; card_host?: string; preset?: string } = {},
  ) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query))
      if (value) params.set(key, value);
    const q = params.toString();
    return request<ProcedureSummary[]>(`/procedures${q ? `?${q}` : ""}`);
  },
  /** `project`, the id of the project being set up, completes the URLs that name one (ADR 0378). */
  getProcedure: (id: string, project?: string) =>
    request<Procedure>(
      `/procedures/${encodeURIComponent(id)}${project ? `?project=${encodeURIComponent(project)}` : ""}`,
    ),
  /** The URL that opens the session: the API redirects to the IdP (or, in dev, opens directly). */
  /** `tenant` picks the organisation's own identity provider, by sign-in link or by address (ADR 0108). */
  loginUrl: (
    next?: string,
    as?: string,
    reauth = false,
    tenant: { org?: string; loginHint?: string } = {},
    silent = false,
  ) => {
    const params = new URLSearchParams();
    if (next) params.set("redirect_to", next);
    if (as) params.set("as", as);
    if (reauth) params.set("reauth", "1");
    if (silent) params.set("silent", "1");
    if (tenant.org) params.set("org", tenant.org);
    if (tenant.loginHint) params.set("login_hint", tenant.loginHint);
    const q = params.toString();
    return `${API_BASE}/auth/login${q ? `?${q}` : ""}`;
  },
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  /**
   * How a person signs in on the door this page came through (ADR 0242 §4): an organisation's identity
   * provider, or, on a personal installation, the methods of its loopback or relay door.
   */
  authMethods: () => request<AuthMethods>("/auth/methods"),
  /**
   * Exchanges the owner ticket `tranibor local open` put in the fragment of `/auth/owner` for a session, on
   * the loopback door (ADR 0242 §4). A refusal is the caller's to show: a 401 here is a stale or used link,
   * not a dead session, so it does not send the page to `/login`.
   */
  signInAsOwner: async (ticket: string): Promise<void> => {
    if (IS_MOCK) return;
    const response = await fetch(`${API_BASE}/auth/owner`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticket }),
      cache: "no-store",
    });
    if (!response.ok)
      throw new ApiError(response.status, await problemOf(response));
  },
  /**
   * A one-time link that pairs a phone, created by the owner on the computer's loopback door (ADR 0242 §4): its
   * `url` carries the code in its fragment, to show as a QR code. A refusal is the caller's to show: a 401
   * `step_up_required` here asks for a new owner ticket (`tranibor local open`), not the identity provider's
   * re-authentication, which a personal installation does not have.
   */
  createMyDevicePairing: async (): Promise<DevicePairing> => {
    if (IS_MOCK) {
      return {
        url: "https://demo.relay.example/pair#demo",
        expires_at: new Date(Date.now() + 300_000).toISOString(),
      };
    }
    const response = await fetch(`${API_BASE}/me/device-pairings`, {
      method: "POST",
      credentials: "include",
      cache: "no-store",
    });
    if (!response.ok)
      throw new ApiError(response.status, await problemOf(response));
    return (await response.json()) as DevicePairing;
  },
  /**
   * Exchanges the code a pairing link carried in its fragment for a session of this phone, on the relay door
   * (ADR 0242 §4). A 401 is a stale or used link, the caller's to show: it does not send the page to `/login`.
   */
  exchangeDevicePairing: async (code: string): Promise<void> => {
    if (IS_MOCK) {
      // The demo keeps the code the phone posted, as its other writes (`window.__mockWrites`).
      await request<void>("/auth/device/session", {
        method: "POST",
        body: JSON.stringify({ code }),
      });
      return;
    }
    const response = await fetch(`${API_BASE}/auth/device/session`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
      cache: "no-store",
    });
    if (!response.ok)
      throw new ApiError(response.status, await problemOf(response));
  },
  /** The caller's passkeys, newest first: names and dates, never a key (ADR 0242 §4). */
  listMyPasskeys: () => request<PasskeyList>("/me/passkeys"),
  /**
   * The options of a passkey's registration, issued to this session, on the relay door (ADR 0242 §4): `public_key`
   * goes to `navigator.credentials.create`.
   */
  startMyPasskeyRegistration: () =>
    request<PasskeyRegistrationOptions>("/me/passkeys/options", {
      method: "POST",
    }),
  /** Registers the browser's answer to those options under `name`. A 422 is an answer that did not verify. */
  registerMyPasskey: (name: string, credential: Record<string, unknown>) =>
    request<Passkey>("/me/passkeys", {
      method: "POST",
      body: JSON.stringify({ name, credential }),
    }),
  /**
   * Deletes one of the caller's passkeys: every session it opened or last re-authenticated ends with it, this one
   * included. Like a registration, it takes a sign-in less than 10 minutes old, else a 401 `step_up_required`:
   * through the relay it sends the browser to confirm with a passkey and come back; on the computer it names a new
   * owner ticket (`tranibor local open`), which the page says, since there is no page to go to.
   */
  deleteMyPasskey: (id: string) =>
    request<void>(`/me/passkeys/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  /**
   * The options of a passkey sign-in or re-authentication, on the relay door (ADR 0242 §4): `public_key` goes to
   * `navigator.credentials.get`. Read without a session, so a refusal never sends the page to `/login`.
   */
  startPasskeySignIn: async (): Promise<PasskeyAssertionOptions> => {
    if (IS_MOCK) {
      return {
        public_key: {
          challenge: "ZGVtbw",
          rpId: window.location.hostname,
          userVerification: "required",
        },
      };
    }
    const response = await fetch(`${API_BASE}/auth/passkey/options`, {
      method: "POST",
      credentials: "include",
      cache: "no-store",
    });
    if (!response.ok)
      throw new ApiError(response.status, await problemOf(response));
    return (await response.json()) as PasskeyAssertionOptions;
  },
  /**
   * Posts a passkey's assertion: it opens a session on the relay door, or re-authenticates the current one
   * (ADR 0242 §4). A 401 is an assertion that did not verify, the caller's to show: it does not go to `/login`.
   */
  signInWithPasskey: async (
    credential: Record<string, unknown>,
  ): Promise<void> => {
    if (IS_MOCK) {
      await request<void>("/auth/passkey", {
        method: "POST",
        body: JSON.stringify({ credential }),
      });
      return;
    }
    const response = await fetch(`${API_BASE}/auth/passkey`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ credential }),
      cache: "no-store",
    });
    if (!response.ok)
      throw new ApiError(response.status, await problemOf(response));
  },
  /**
   * The organisations the caller can see, by slug, one page at a time (ADR 0206). `q` is the server's
   * filter (slug, name or a former slug, substring); `slug` is the exact address, a former one included.
   */
  orgs: (
    params: { q?: string; slug?: string; cursor?: string; limit?: number } = {},
  ) =>
    request<OrgPage>(
      `/orgs${query(compact({ q: params.q, slug: params.slug, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  createOrg: (body: OrgCreate) =>
    request<Org>("/orgs", { method: "POST", body: JSON.stringify(body) }),
  /** `PATCH /orgs/{org}`: the name and currency (its administrator), the slug (a platform administrator only). */
  updateOrg: (org: string, body: OrgUpdate) =>
    request<Org>(`/orgs/${encodeURIComponent(org)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /**
   * The organisation's code sessions, newest first, one page at a time (ADR 0344, ADR 0206): an organisation
   * administrator reads all of them, a project maintainer those of their projects. Never a key or a token.
   */
  listOrgCodeSessions: (
    org: string,
    params: {
      project?: string;
      person?: string;
      status?: CodeSessionStatus;
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<CodeSessionPage>(
      `/orgs/${encodeURIComponent(org)}/code-sessions${query(compact({ project: params.project, person: params.person, status: params.status, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** The caller's own code sessions in an organisation, newest first, one page at a time (ADR 0344, ADR 0206). Never a key or a token. */
  listMyCodeSessions: (
    org: string,
    params: { status?: CodeSessionStatus; cursor?: string; limit?: number } = {},
  ) =>
    request<CodeSessionPage>(
      `/me/code-sessions${query(compact({ org, status: params.status, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** Ends someone's code session at once (an organisation administrator or a maintainer of its project); a reason is required. */
  revokeCodeSession: (org: string, sessionId: string, reason: string) =>
    request<CodeSessionDto>(
      `/orgs/${encodeURIComponent(org)}/code-sessions/${encodeURIComponent(sessionId)}/revoke`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),
  /** One page of the organisation's memberships, by e-mail (ADR 0206); with `project`, that project's only (S30-06); `q` filters on the e-mail. */
  members: (
    org: string,
    params: {
      project?: string;
      q?: string;
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<MembershipPage>(
      `/orgs/${org}/members${query(compact({ project: params.project, q: params.q, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** Removes a membership, of the organisation or of the one project named. */
  removeMember: (org: string, userId: string, project?: string | null) =>
    request<void>(
      `/orgs/${org}/members/${encodeURIComponent(userId)}${project ? `?project=${encodeURIComponent(project)}` : ""}`,
      {
        method: "DELETE",
      },
    ),
  /** A person leaves: every role in the organisation and its projects, and their open sessions, at once. */
  removeMemberEverywhere: (org: string, userId: string) =>
    request<void>(
      `/orgs/${org}/members/${encodeURIComponent(userId)}?everywhere=true`,
      { method: "DELETE" },
    ),
  /** Ends every browser session of a member, who may sign in again (ADR 0170). */
  revokeMemberSessions: (org: string, email: string, reason: string) =>
    request<SessionsRevoked>(
      `/orgs/${org}/members/${encodeURIComponent(email)}/sessions/revocation`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),
  /** A member's accounts on code forges (ADR 0161): verified by the member, or declared by an administrator. */
  memberLinkedAccounts: (
    org: string,
    userId: string,
    params: { cursor?: string; limit?: number } = {},
  ) =>
    request<LinkedAccountPage>(
      `/orgs/${org}/members/${encodeURIComponent(userId)}/linked-accounts${query(compact({ cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** An administrator declares a member's account: stored NOT verified. */
  declareMemberLinkedAccount: (
    org: string,
    userId: string,
    body: LinkedAccountDeclare,
  ) =>
    request<LinkedAccount>(
      `/orgs/${org}/members/${encodeURIComponent(userId)}/linked-accounts`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  deleteMemberLinkedAccount: (org: string, userId: string, accountId: string) =>
    request<void>(
      `/orgs/${org}/members/${encodeURIComponent(userId)}/linked-accounts/${encodeURIComponent(accountId)}`,
      {
        method: "DELETE",
      },
    ),
  /** One member's profile page in one read (ADR 0162): the basic card for a member, everything for an administrator. */
  memberProfile: (org: string, userId: string) =>
    request<MemberProfile>(
      `/orgs/${org}/members/${encodeURIComponent(userId)}/profile`,
    ),
  /** The administration sections that extensions declare, filtered by the API (ADR 0032). */
  adminSections: (org: string) =>
    request<AdminSection[]>(
      `/ui/admin-sections?org=${encodeURIComponent(org)}`,
    ),
  /**
   * A path that a section declares (relative to `/api/v1`, `{org}` and `{id}` already filled in).
   * The console only calls the paths the API gave it, and the API checked at startup that a route
   * serves them.
   */
  sectionCall: <T>(method: string, path: string, body?: unknown) =>
    request<T>(path, {
      method,
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  /**
   * Upload a file to a path a section declares in a form field of `format: "asset"` (`x-upload`, S42-13):
   * the RAW body with the file's own content type, answered by `{ ref }`, the value the field then holds.
   * The file's name goes along in `X-File-Name`, UTF-8 percent-encoded (S95-21): a route may keep it, or ignore it.
   */
  sectionUpload: (path: string, file: File) =>
    request<{ ref: string }>(path, {
      method: "POST",
      body: file,
      headers: {
        "Content-Type": file.type || "application/octet-stream",
        ...(file.name ? { "X-File-Name": encodeURIComponent(file.name) } : {}),
      },
    }),
  /** What a section's `x-details` says of an asset field's current file (S95-21). */
  sectionAssetDetails: (path: string) => request<SectionAssetDetails>(path),
  /** The bytes a section's `x-download` serves for an asset field's current file (S95-21). */
  sectionFile: async (path: string): Promise<Blob> => {
    if (IS_MOCK) {
      const { mockSectionFile } = await import("@/mocks/data");
      return mockSectionFile(path);
    }
    return fileAt(path);
  },
  addMember: (org: string, body: MembershipUpsert) =>
    request<Membership>(`/orgs/${org}/members`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** The organisation's agent registry (ADR 0033): a version is never modified. */
  agentsPage: (org: string, params: AgentsParams = {}) =>
    request<AgentPage>(`/orgs/${org}/agents${agentsQuery(params)}`),
  /** The first page of the registry, by name: for a picker or a lookup, narrowed by `q` on the server (ADR 0206). */
  agents: async (org: string, q?: string) =>
    (await api.agentsPage(org, { q, limit: 200 })).items,
  agent: (org: string, slug: string) =>
    request<Agent>(`/orgs/${org}/agents/${slug}`),
  createAgent: (org: string, body: AgentCreate, allowEgress = false) =>
    request<Agent>(
      `/orgs/${org}/agents${allowEgress ? "?allow_egress=true" : ""}`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /** A model drafts an agent from its description: a proposal, never saved (S39-05). */
  draftAgent: (org: string, body: AgentDraftRequest) =>
    request<AgentDraft>(`/orgs/${org}/agent-drafts`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** A fork: a new agent in the scope asked, whose v1 copies a version of the source (ADR 0061). */
  forkAgent: (org: string, slug: string, body: AgentFork) =>
    request<Agent>(`/orgs/${org}/agents/${slug}/fork`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** The forks of an agent the caller may see (ADR 0152). */
  agentForks: (org: string, slug: string) =>
    request<AgentForkList>(`/orgs/${org}/agents/${slug}/forks`),
  /** Watch an agent: `all` its activity, or its `releases` only (ADR 0152). */
  watchAgent: (
    org: string,
    slug: string,
    level: AgentWatchPut["level"] = "all",
  ) =>
    request<AgentSocial>(`/orgs/${org}/agents/${slug}/watch`, {
      method: "PUT",
      body: JSON.stringify({ level }),
    }),
  unwatchAgent: (org: string, slug: string) =>
    request<AgentSocial>(`/orgs/${org}/agents/${slug}/watch`, {
      method: "DELETE",
    }),
  starAgent: (org: string, slug: string) =>
    request<AgentSocial>(`/orgs/${org}/agents/${slug}/star`, { method: "PUT" }),
  unstarAgent: (org: string, slug: string) =>
    request<AgentSocial>(`/orgs/${org}/agents/${slug}/star`, {
      method: "DELETE",
    }),
  /** What happened to the agents the caller watches, the ones they may still read (ADR 0152). */
  agentNotifications: (org: string, unread = false) =>
    request<AgentNotificationList>(
      `/orgs/${org}/agent-notifications${unread ? "?unread=true" : ""}`,
    ),
  readAgentNotification: (org: string, id: string) =>
    request<AgentNotificationsRead>(
      `/orgs/${org}/agent-notifications/${id}/read`,
      { method: "POST" },
    ),
  readAllAgentNotifications: (org: string) =>
    request<AgentNotificationsRead>(`/orgs/${org}/agent-notifications/read`, {
      method: "POST",
    }),
  /** Move an agent to another scope (promote a personal or project agent); the server decides who may. */
  changeAgentScope: (org: string, slug: string, body: AgentScopeChange) =>
    request<Agent>(`/orgs/${org}/agents/${slug}/scope`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** The owner of a personal agent asks for it to be promoted (ADR 0348 §13). */
  askAgentPromotion: (org: string, slug: string, body: AgentPromotionAsk) =>
    request<AgentPromotionRequest>(`/orgs/${org}/agents/${slug}/promotion-requests`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** The promotions the caller asked for, decided, or decides now. */
  agentPromotionRequests: (org: string, status?: AgentPromotionRequest["status"]) =>
    request<AgentPromotionRequestList>(
      `/orgs/${org}/agent-promotion-requests${status ? `?status=${status}` : ""}`,
    ),
  agentReads: (org: string, slug: string) =>
    request<AgentReadList>(`/orgs/${org}/agents/${slug}/reads`),
  acceptAgentPromotion: (org: string, id: string) =>
    request<Agent>(`/orgs/${org}/agent-promotion-requests/${id}/accept`, { method: "POST" }),
  refuseAgentPromotion: (org: string, id: string, body: AgentPromotionRefusal) =>
    request<AgentPromotionRequest>(`/orgs/${org}/agent-promotion-requests/${id}/refuse`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  withdrawAgentPromotion: (org: string, id: string) =>
    request<AgentPromotionRequest>(`/orgs/${org}/agent-promotion-requests/${id}/withdraw`, {
      method: "POST",
    }),
  updateAgent: (org: string, slug: string, body: AgentPatch) =>
    request<Agent>(`/orgs/${org}/agents/${slug}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /**
   * Suspends the agent, then cancels its runs in flight in every project, closes its open sessions and
   * cancels its conversation turns (ADR 0142 §4); the answer counts what was stopped and what could not be.
   */
  stopAgent: (org: string, slug: string, reason: string) =>
    request<AgentStopResult>(`/orgs/${org}/agents/${slug}/stop`, {
      method: "POST",
      body: JSON.stringify({ reason } satisfies StopRequest),
    }),
  /** Deletes an agent that never served; 409 with the reasons otherwise (retire it instead). */
  deleteAgent: (org: string, slug: string) =>
    request<void>(`/orgs/${org}/agents/${slug}`, { method: "DELETE" }),
  /** Its life (S32-04): activate a draft, deprecate, retire — retiring runs its checklist. */
  changeAgentLifecycle: (
    org: string,
    slug: string,
    body: AgentLifecycleChange,
  ) =>
    request<AgentLifecycleResult>(`/orgs/${org}/agents/${slug}/lifecycle`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  transferAgentOwnership: (org: string, slug: string, email: string) =>
    request<Agent>(`/orgs/${org}/agents/${slug}/owner`, {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  /** The next version with its message, from the version the author read; 409 `stale_base` or `no_change` otherwise (S40-12). */
  publishAgentVersionWithMessage: (
    org: string,
    slug: string,
    body: AgentVersionPublish,
    allowEgress = false,
  ) =>
    request<AgentVersion>(
      `/orgs/${org}/agents/${slug}/versions/publish${allowEgress ? "?allow_egress=true" : ""}`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /** What the runs of the agent asked for, once per capability (S91-24, ADR 0256 §7). */
  agentCapabilityRequests: (org: string, slug: string) =>
    request<CapabilitiesAsked>(
      `/orgs/${org}/agents/${slug}/capability-requests`,
    ),
  /** Add it to the agent: the latest version plus a granted capability, saved and not released (ADR 0256 §5). */
  proposeAgentCapability: (
    org: string,
    slug: string,
    body: CapabilityProposal,
  ) =>
    request<AgentVersion>(
      `/orgs/${org}/agents/${slug}/capability-requests/propose`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  /** Copy version N as the next version; nothing is rewritten (S40-12). */
  restoreAgentVersion: (
    org: string,
    slug: string,
    version: number,
    body: AgentVersionRestore,
  ) =>
    request<AgentVersion>(
      `/orgs/${org}/agents/${slug}/versions/${version}/restore`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  publishAgentVersion: (
    org: string,
    slug: string,
    spec: AgentSpec,
    allowEgress = false,
  ) =>
    request<AgentVersion>(
      `/orgs/${org}/agents/${slug}/versions${allowEgress ? "?allow_egress=true" : ""}`,
      {
        method: "POST",
        body: JSON.stringify(spec),
      },
    ),
  /** Channels (S40-02, ADR 0071): point production or testing at a revision; the history, the checklist. */
  releaseAgentVersion: (org: string, slug: string, body: AgentReleaseCreate) =>
    request<AgentRelease>(`/orgs/${org}/agents/${slug}/releases`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  agentReleases: (org: string, slug: string, page: PageParams = {}) =>
    request<AgentReleasePage>(
      `/orgs/${org}/agents/${slug}/releases${pageQuery(page)}`,
    ),
  agentReleaseReadiness: (
    org: string,
    slug: string,
    version: number,
    channel: "stable" | "candidate",
  ) =>
    request<AgentReleaseReadiness>(
      `/orgs/${org}/agents/${slug}/versions/${version}/readiness?channel=${channel}`,
    ),
  setAgentReleasePolicy: (
    org: string,
    slug: string,
    body: AgentReleasePolicy,
  ) =>
    request<Agent>(`/orgs/${org}/agents/${slug}/release-policy`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** A live evaluation: the revision's `live` cases run as capped trials in a project (S40-02d). */
  startAgentEvaluation: (
    org: string,
    slug: string,
    version: number,
    project: string,
  ) =>
    request<AgentEvaluation>(
      `/orgs/${org}/agents/${slug}/versions/${version}/evaluations`,
      {
        method: "POST",
        body: JSON.stringify({ project }),
      },
    ),
  agentEvaluations: (
    org: string,
    slug: string,
    version: number,
    page: PageParams = {},
  ) =>
    request<AgentEvaluationPage>(
      `/orgs/${org}/agents/${slug}/versions/${version}/evaluations${pageQuery(page)}`,
    ),
  agentExposure: (org: string, slug: string) =>
    request<AgentExposure>(`/orgs/${org}/agents/${slug}/exposure`),
  decideAgentRelease: (
    org: string,
    slug: string,
    id: string,
    body: AgentReleaseDecision,
  ) =>
    request<AgentRelease>(
      `/orgs/${org}/agents/${slug}/releases/${id}/decision`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  /** The approvers' inbox: releases of the agents one may see, by status. */
  orgAgentReleases: (
    org: string,
    status?: AgentRelease["status"],
    page: PageParams = {},
  ) =>
    request<AgentReleasePage>(
      `/orgs/${org}/agent-releases${pageQuery(page, { status })}`,
    ),
  projectAgentChannel: (id: string) =>
    request<ProjectAgentChannel>(`/projects/${qualify(id)}/agent-channel`),
  setProjectAgentChannel: (
    id: string,
    channel: ProjectAgentChannel["channel"],
  ) =>
    request<ProjectAgentChannel>(`/projects/${qualify(id)}/agent-channel`, {
      method: "PUT",
      body: JSON.stringify({ channel }),
    }),
  agentMetrics: (org: string, slug: string, days = 30) =>
    request<AgentMetrics>(`/orgs/${org}/agents/${slug}/metrics?days=${days}`),
  /** Remote agents over A2A (ADR 0062): the organisation's credentials, and the reading of a card. */
  remoteCredentials: (
    org: string,
    params: { cursor?: string; limit?: number } = {},
  ) =>
    request<RemoteCredentialPage>(
      `/orgs/${org}/remote-credentials${query(compact({ cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  createRemoteCredential: (org: string, body: RemoteCredentialCreate) =>
    request<RemoteCredential>(`/orgs/${org}/remote-credentials`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  authorizeRemoteCredential: (org: string, name: string) =>
    request<RemoteCredentialAuthorization>(
      `/orgs/${org}/remote-credentials/${name}/authorize`,
      { method: "POST" },
    ),
  revokeRemoteCredential: (org: string, name: string) =>
    request<void>(`/orgs/${org}/remote-credentials/${name}`, {
      method: "DELETE",
    }),
  discoverRemoteAgent: (org: string, cardUrl: string, allowEgress = false) =>
    request<RemoteAgentDiscovery>(
      `/orgs/${org}/agents/discover${allowEgress ? "?allow_egress=true" : ""}`,
      {
        method: "POST",
        body: JSON.stringify({ card_url: cardUrl }),
      },
    ),
  /** The platform's catalogue (ADR 0040): what it offers, what is installed from it. */
  /** One page of the platform's agent catalogue (ADR 0206): `kind` and `q` are the server's filters. */
  agentCataloguePage: (
    org: string,
    params: PageParams & { kind?: AgentCatalogueEntry["kind"] } = {},
  ) =>
    request<AgentCatalogueEntryPage>(
      `/orgs/${org}/agent-catalogue${pageQuery(params, { kind: params.kind })}`,
    ),
  /** All of one kind, page after page (the picker and the connect list need the whole set). */
  agentCatalogue: (
    org: string,
    kind?: AgentCatalogueEntry["kind"],
  ): Promise<AgentCatalogueEntry[]> =>
    everyRow((cursor) =>
      api.agentCataloguePage(org, { kind, cursor, limit: 200 }),
    ),
  installCatalogueAgent: (org: string, slug: string, upgrade = false) =>
    request<Agent>(`/orgs/${org}/agent-catalogue/${slug}/install`, {
      method: "POST",
      body: JSON.stringify({ upgrade }),
    }),
  /** A client in one click: its external agent, an `mcp:*` token returned once, or its OAuth client. */
  connectCatalogueClient: (org: string, slug: string, readOnly = false) =>
    request<AgentCatalogueConnection>(
      `/orgs/${org}/agent-catalogue/${slug}/connect`,
      {
        method: "POST",
        body: JSON.stringify({ read_only: readOnly }),
      },
    ),
  /** Every client attached to an agent of the organisation, with its agent: one request (S30-04). */
  orgAgentCredentials: (org: string, page: PageParams = {}) =>
    request<AgentCredentialPage>(
      `/orgs/${org}/agent-credentials${pageQuery(page)}`,
    ),
  /** The registry's columns — runs, success rate, cost — for every agent at once (S30-04). */
  agentMetricsList: (org: string, days = 30, page: PageParams = {}) =>
    request<AgentMetricsSummaryPage>(
      `/orgs/${org}/agent-metrics${pageQuery(page, { days: String(days) })}`,
    ),
  /** A project's implicit agents, computed by the API (S30-04). */
  implicitAgentsPage: (id: string, params: PageParams = {}) =>
    request<ImplicitAgentPage>(
      `/projects/${qualify(id)}/implicit-agents${pageQuery(params)}`,
    ),
  /** All of them, page after page (the page needs the count and the whole list to register from). */
  implicitAgents: (id: string): Promise<ImplicitAgent[]> =>
    everyRow((cursor) => api.implicitAgentsPage(id, { cursor, limit: 200 })),
  /** Every agent the project's active workflows run, named or built in (S47-39). */
  workflowAgentsPage: (id: string, params: PageParams = {}) =>
    request<WorkflowAgentPage>(
      `/projects/${qualify(id)}/workflow-agents${pageQuery(params)}`,
    ),
  workflowAgents: (id: string): Promise<WorkflowAgent[]> =>
    everyRow((cursor) => api.workflowAgentsPage(id, { cursor, limit: 200 })),
  /** Who a person step addressed to a group waits for, and who of them may answer in the project. */
  groupMembers: (id: string, group: string) =>
    request<GroupMembers>(
      `/projects/${qualify(id)}/groups/${encodeURIComponent(group)}/members`,
    ),
  /** Where a workflow's open work items wait, and what each step's runs did over `days` days. */
  workflowActivity: (id: string, name: string, days = 30) =>
    request<WorkflowActivity>(
      `/projects/${qualify(id)}/workflows/${encodeURIComponent(name)}/activity?days=${days}`,
    ),
  /** A step's decisions measured from the ledger, per question and model version (ADR 0121, S52-05). */
  stepCalibration: (id: string, name: string, step: string, target = 0.9) =>
    request<StepCalibration>(
      `/projects/${qualify(id)}/workflows/${encodeURIComponent(name)}/steps/${encodeURIComponent(step)}/calibration?target=${target}`,
    ),
  /** How well the decision model that routes the project's work items chose their workflow (ADR 0123 §4, S52-11). */
  routingCalibration: (id: string, target = 0.9) =>
    request<RoutingCalibration>(
      `/projects/${qualify(id)}/workflow-routing/calibration?target=${target}`,
    ),
  /** What an `agent` actor that names no registry agent runs: its prompt, model, backend, limits and tools. */
  describeBuiltinAgent: (id: string, actor: BuiltinAgentQuery) =>
    request<BuiltinAgent>(
      `/projects/${qualify(id)}/builtin-agent?${new URLSearchParams(
        Object.entries(actor).flatMap(([key, value]) =>
          value == null || value === "" ? [] : [[key, String(value)]],
        ),
      )}`,
    ),
  /** Which agent version a run would load for each reference, through the runtime's resolver (S39-13). */
  resolveProjectAgents: (id: string, refs: string[]) =>
    request<AgentResolution[]>(
      `/projects/${qualify(id)}/agent-resolution?${refs.map((ref) => `ref=${encodeURIComponent(ref)}`).join("&")}`,
    ),
  /** Try a draft version once, under a capped budget (S32-03). */
  startAgentTrial: (org: string, body: AgentTrialCreate) =>
    request<AgentTrial>(`/orgs/${org}/agent-trials`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** A trial conversation's turns and what is left of its cap (S91-28). */
  agentTrialConversation: (org: string, conversation: string) =>
    request<AgentTrialConversation>(
      `/orgs/${org}/agent-trials/${encodeURIComponent(conversation)}`,
    ),
  /** An agent's latest runs (S30-05). */
  agentRuns: (org: string, slug: string, page: PageParams = {}) =>
    request<AgentRunPage>(`/orgs/${org}/agents/${slug}/runs${pageQuery(page)}`),
  /** What a version of the agent reaches in one project, the five components of its definition (ADR 0127). */
  agentAccess: (
    org: string,
    slug: string,
    project: string,
    version?: number,
  ) => {
    const query = new URLSearchParams({ project });
    if (version != null) query.set("version", String(version));
    return request<AgentAccess>(`/orgs/${org}/agents/${slug}/access?${query}`);
  },
  agentCredentials: (org: string, slug: string, page: PageParams = {}) =>
    request<AgentCredentialPage>(
      `/orgs/${org}/agents/${slug}/credentials${pageQuery(page)}`,
    ),
  attachAgentToken: (org: string, slug: string, tokenId: string) =>
    request<AgentCredential>(`/orgs/${org}/agents/${slug}/credentials`, {
      method: "POST",
      body: JSON.stringify({ kind: "token", token_id: tokenId }),
    }),
  detachAgentCredential: (org: string, slug: string, id: string) =>
    request<void>(`/orgs/${org}/agents/${slug}/credentials/${id}`, {
      method: "DELETE",
    }),
  /** The project's pins by agent slug, one page at a time (ADR 0206). */
  projectAgents: (id: string, params: PageParams = {}) =>
    request<ProjectAgentPage>(
      `/projects/${qualify(id)}/agents${pageQuery(params)}`,
    ),
  pinProjectAgent: (id: string, slug: string, body: ProjectAgentPut) =>
    request<ProjectAgent>(`/projects/${qualify(id)}/agents/${slug}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  unpinProjectAgent: (id: string, slug: string) =>
    request<void>(`/projects/${qualify(id)}/agents/${slug}`, {
      method: "DELETE",
    }),
  /** The skill library: a folder, imported as a zip, versioned, never rewritten. */
  /** One page of the skill library by slug (ADR 0206); `q` matches the slug or the description. */
  skillsPage: (org: string, params: PageParams = {}) =>
    request<SkillPage>(`/orgs/${org}/skills${pageQuery(params)}`),
  /** Archived, a skill is kept and offered to nobody (S109-13). */
  updateSkill: (org: string, slug: string, status: "active" | "archived") =>
    request<Skill>(`/orgs/${org}/skills/${slug}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  /** The whole library, every page: for the screens that resolve skills by name. */
  skills: (org: string) =>
    everyRow((cursor) =>
      request<SkillPage>(
        `/orgs/${org}/skills${pageQuery({ cursor, limit: 200 })}`,
      ),
    ),
  /** The catalogue of default skills and what each means in this organisation (ADR 0065). */
  skillCatalogue: (org: string) =>
    request<SkillCatalogue>(`/orgs/${org}/skill-catalogue`),
  installSkillCatalogueEntry: (org: string, id: string, allowEgress = false) =>
    request<Skill>(
      `/orgs/${org}/skill-catalogue/${encodeURIComponent(id)}/install`,
      {
        method: "POST",
        ...(allowEgress && { body: JSON.stringify({ allow_egress: true }) }),
      },
    ),
  /** A hosted agent's source zip (ADR 0080, S41-07), checked and stored under its sha256; a zip version names it. */
  uploadHostedSource: (org: string, archive: Blob) =>
    request<HostedSource>(`/orgs/${org}/hosted-sources`, {
      method: "POST",
      body: archive,
      headers: { "Content-Type": "application/zip" },
    }),
  /** The files of a stored source zip, their list only (ADR 0080 §9): the Contents tab's `source/` folder. */
  hostedSource: (org: string, sha256: string) =>
    request<HostedSource>(`/orgs/${org}/hosted-sources/${sha256}`),
  /** One file of a hosted zip version's source, as text, or why not (S90-24); the path is a query parameter. */
  agentSourceFile: (org: string, slug: string, version: number, path: string) =>
    request<AgentSourceFile>(
      `/orgs/${org}/agents/${slug}/versions/${version}/source?path=${encodeURIComponent(path)}`,
    ),
  skill: (org: string, slug: string) =>
    request<Skill>(`/orgs/${org}/skills/${slug}`),
  skillVersion: (org: string, slug: string, version: number) =>
    request<SkillVersion>(`/orgs/${org}/skills/${slug}/versions/${version}`),
  importSkill: (org: string, archive: Blob) =>
    request<Skill>(`/orgs/${org}/skills/import`, {
      method: "POST",
      body: archive,
      headers: { "Content-Type": "application/zip" },
    }),
  /** Knowledge bases (ADR 0051): a curated corpus, converted to markdown outside the request. */
  /** One page of the bases the caller may read, by slug (ADR 0206); `q` matches the slug or the name. */
  knowledgeBasesPage: (
    org: string,
    params: PageParams & { scope?: "org" | "projects" | "groups" } = {},
  ) =>
    request<KnowledgeBasePage>(
      `/orgs/${org}/knowledge${query(compact({ q: params.q, scope: params.scope, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** Every readable base, every page: for the pickers and the bindings. */
  knowledgeBases: (org: string) =>
    everyRow((cursor) =>
      request<KnowledgeBasePage>(
        `/orgs/${org}/knowledge${pageQuery({ cursor, limit: 200 })}`,
      ),
    ),
  knowledgeBase: (org: string, slug: string) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}`),
  createKnowledgeBase: (org: string, body: KnowledgeBaseCreate) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** A base owned by the project (S39-14): scoped to it, curated by its owners. */
  createProjectKnowledgeBase: (
    project: string,
    body: ProjectKnowledgeBaseCreate,
  ) =>
    request<KnowledgeBase>(
      `/projects/${encodeURIComponent(project)}/knowledge`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  /** What Ask can read (S63-71): administrators only. */
  askKnowledge: (org: string) =>
    request<AskKnowledge>(`/orgs/${org}/ask/knowledge`),
  /** The MCP servers Ask can use (S63-118, ADR 0277): administrators only; every connector, why one cannot be opened. */
  askConnectors: (org: string) =>
    request<AskConnectorList>(`/orgs/${org}/ask/connectors`),
  /** Opens a connector to Ask (idempotent): every member's discussion is offered its operations, each as the
   * person. Its server is asked first whether it enforces identity (422 `identity_not_enforced`, 502
   * `probe_failed`); the body is the audited override for a server that lists publicly (ADR 0286). */
  offerAskConnector: (org: string, name: string, body?: AskConnectorOffer) =>
    request<AskConnector>(
      `/orgs/${org}/ask/connectors/${encodeURIComponent(name)}`,
      {
        method: "PUT",
        ...(body ? { body: JSON.stringify(body) } : {}),
      },
    ),
  /** Closes it to Ask again (idempotent, 204). */
  withdrawAskConnector: (org: string, name: string) =>
    request<void>(`/orgs/${org}/ask/connectors/${encodeURIComponent(name)}`, {
      method: "DELETE",
    }),
  /** Whether members' scheduled automations may read a connector in their name (ADR 0356 §2); idempotent. */
  setAskConnectorScheduledReads: (org: string, name: string, allowed: boolean) =>
    request<AskConnector>(`/orgs/${org}/ask/connectors/${encodeURIComponent(name)}/scheduled-reads`, {
      method: "PUT",
      body: JSON.stringify({ allowed }),
    }),
  /** The organisation's scheduled automations, one page at a time (ADR 0356 §4): administrators only. */
  orgAutomations: (org: string, cursor?: string) =>
    request<OrgAutomationPage>(
      `/orgs/${org}/automations${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
    ),
  /** Suspends a member's scheduled automation; the reason is told to its owner. */
  suspendOrgAutomation: (org: string, artifactId: string, reason: string) =>
    request<OrgAutomation>(`/orgs/${org}/automations/${encodeURIComponent(artifactId)}/suspend`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  /** Lifts a suspension (idempotent); the owner is told. */
  resumeOrgAutomation: (org: string, artifactId: string) =>
    request<OrgAutomation>(`/orgs/${org}/automations/${encodeURIComponent(artifactId)}/resume`, {
      method: "POST",
    }),
  /** The grants of a connector's reads to members' automations (ADR 0334 §10): administrators only. */
  automationGrants: (org: string) =>
    request<AutomationGrantList>(`/orgs/${org}/automation-grants`),
  /** Grants read operations of a connector in its own identity to members' and groups' recipes. */
  createAutomationGrant: (org: string, body: AutomationGrantCreate) =>
    request<AutomationGrant>(`/orgs/${org}/automation-grants`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Revokes a grant (idempotent, 204): the next call it allowed is refused. */
  revokeAutomationGrant: (org: string, grantId: string) =>
    request<void>(
      `/orgs/${org}/automation-grants/${encodeURIComponent(grantId)}`,
      { method: "DELETE" },
    ),
  /** Every tool offered in the organisation, pending first (ADR 0338 §1): administrators only. */
  toolOffers: (org: string) => request<ToolOfferList>(`/orgs/${org}/tool-offers`),
  /** Approves a pending offer for the digest of the script the administrator read. */
  approveToolOffer: (org: string, offerId: string, body: ToolOfferDecision) =>
    request<ToolOffer>(`/orgs/${org}/tool-offers/${encodeURIComponent(offerId)}/approve`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Refuses a pending offer, saying why. */
  refuseToolOffer: (org: string, offerId: string, body: ToolOfferDecision) =>
    request<ToolOffer>(`/orgs/${org}/tool-offers/${encodeURIComponent(offerId)}/refuse`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Takes an approval back: every copy's schedule stops, its member told why. */
  revokeToolOffer: (org: string, offerId: string, body: ToolOfferDecision) =>
    request<ToolOffer>(`/orgs/${org}/tool-offers/${encodeURIComponent(offerId)}/revoke`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateKnowledgeBase: (org: string, slug: string, body: KnowledgeBasePatch) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /** What reading a base's backlog by OCR would take (ADR 0354 §5): asked before turning it on. */
  estimateKnowledgeOcr: (org: string, slug: string, model?: string) =>
    request<KnowledgeOcrEstimate>(
      `/orgs/${org}/knowledge/${slug}/ocr/estimate${model ? `?model=${encodeURIComponent(model)}` : ""}`,
    ),
  /** Who holds a role on a base (S42-11): readable and replaceable by callers who can share it. */
  knowledgeGrants: (org: string, slug: string) =>
    request<KnowledgeGrants>(`/orgs/${org}/knowledge/${slug}/grants`),
  putKnowledgeGrants: (org: string, slug: string, grants: KnowledgeGrant[]) =>
    request<KnowledgeGrants>(`/orgs/${org}/knowledge/${slug}/grants`, {
      method: "PUT",
      body: JSON.stringify({ grants }),
    }),
  uploadKnowledgeDocument: (org: string, slug: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<KnowledgeDocument>(
      `/orgs/${org}/knowledge/${slug}/documents`,
      { method: "POST", body: form },
    );
  },
  /** A base's documents, newest first, one page at a time; `q` searches titles and file names (ADR 0206). */
  knowledgeDocuments: (
    org: string,
    slug: string,
    params: {
      q?: string;
      status?: string[];
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<KnowledgeDocumentPage>(
      `/orgs/${org}/knowledge/${slug}/documents${query(
        compact({
          q: params.q,
          status: params.status?.join(","),
          cursor: params.cursor,
          limit: params.limit?.toString(),
        }),
      )}`,
    ),
  exportKnowledgeBase: (org: string, slug: string) =>
    okfBundle(`/orgs/${org}/knowledge/${slug}/export`, slug),
  knowledgeDocument: (org: string, slug: string, id: string) =>
    request<KnowledgeDocument>(
      `/orgs/${org}/knowledge/${slug}/documents/${id}`,
    ),
  deleteKnowledgeDocument: (org: string, slug: string, id: string) =>
    request<void>(`/orgs/${org}/knowledge/${slug}/documents/${id}`, {
      method: "DELETE",
    }),
  /** Converts again; `ocr_model` reads its pages without text with another model, `null` goes back to the base's (ADR 0354). */
  convertKnowledgeDocument: (
    org: string,
    slug: string,
    id: string,
    body?: KnowledgeDocumentConvert,
  ) =>
    request<KnowledgeDocument>(
      `/orgs/${org}/knowledge/${slug}/documents/${id}/convert`,
      body === undefined
        ? { method: "POST" }
        : { method: "POST", body: JSON.stringify(body) },
    ),
  /** From a repository at a pinned commit (ADR 0050): the preview resolves the branch, the import pins the SHA. */
  /** An agent from a repository or a file (ADR 0260): the preview pins a commit and writes nothing; the apply names it and the digest. */
  previewAgentImport: (org: string, body: AgentImportSource) =>
    request<AgentImportPreview>(`/orgs/${org}/agent-imports/preview`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  applyAgentImport: (org: string, body: AgentImportApply) =>
    request<Agent>(`/orgs/${org}/agent-imports/apply`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Several items of one preview, each through its own gate: what was created, what waits for whom, what was refused. */
  applyAgentImportItems: (org: string, body: AgentImportItems) =>
    request<AgentImportResult>(`/orgs/${org}/agent-imports/apply-items`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  previewSkillsFromGit: (org: string, body: SkillGitPreviewRequest) =>
    request<SkillGitPreview>(`/orgs/${org}/skills/import-git/preview`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  importSkillsFromGit: (org: string, body: SkillGitImport) =>
    request<Skill[]>(`/orgs/${org}/skills/import-git`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  skillSources: (org: string) =>
    request<SkillSources>(`/orgs/${org}/skill-sources`),
  checkSkillUpdate: (org: string, slug: string) =>
    request<SkillUpdate>(`/orgs/${org}/skills/${slug}/update`),
  approveSkillVersion: (
    org: string,
    slug: string,
    version: number,
    force?: { reason: string },
  ) =>
    request<SkillVersion>(
      `/orgs/${org}/skills/${slug}/versions/${version}/approve`,
      {
        method: "POST",
        ...(force
          ? { body: JSON.stringify({ force: true, reason: force.reason }) }
          : {}),
      },
    ),

  searchKnowledgeBase: (org: string, slug: string, query: string, k = 5) =>
    request<KnowledgeSearchResult>(`/orgs/${org}/knowledge/${slug}/search`, {
      method: "POST",
      body: JSON.stringify({ query, k }),
    }),
  reindexKnowledgeBase: (org: string, slug: string) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}/reindex`, {
      method: "POST",
    }),
  putKnowledgeEvalSet: (
    org: string,
    slug: string,
    cases: KnowledgeEvalCase[],
  ) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}/eval`, {
      method: "PUT",
      body: JSON.stringify({ cases }),
    }),
  distillKnowledgeBase: (
    org: string,
    slug: string,
    body?: KnowledgeDistillRequest,
  ) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}/distill`, {
      method: "POST",
      ...(body ? { body: JSON.stringify(body) } : {}),
    }),
  stopKnowledgeDistillation: (org: string, slug: string) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}/distill/stop`, {
      method: "POST",
    }),
  relaunchKnowledgeDistillation: (
    org: string,
    slug: string,
    body?: KnowledgeDistillRequest,
  ) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}/distill/relaunch`, {
      method: "POST",
      ...(body ? { body: JSON.stringify(body) } : {}),
    }),
  estimateKnowledgeDistillation: (
    org: string,
    slug: string,
    exclude: string[] = [],
  ) =>
    request<KnowledgeDistillEstimate>(
      `/orgs/${org}/knowledge/${slug}/distill/estimate${exclude.length ? `?${exclude.map((e) => `exclude=${encodeURIComponent(e)}`).join("&")}` : ""}`,
    ),
  estimateKnowledgeAudit: (org: string, slug: string) =>
    request<KnowledgeAuditEstimate>(`/orgs/${org}/knowledge/${slug}/audit/estimate`),
  startKnowledgeAudit: (org: string, slug: string, maxUsd?: number) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}/audit`, {
      method: "POST",
      body: JSON.stringify(maxUsd ? { max_usd: maxUsd } : {}),
    }),
  listKnowledgeConflicts: (org: string, slug: string, state?: KnowledgeConflict["state"]) =>
    request<KnowledgeConflictPage>(`/orgs/${org}/knowledge/${slug}/conflicts${state ? `?state=${state}` : ""}`),
  decideKnowledgeConflict: (org: string, slug: string, id: string, body: KnowledgeConflictDecision) =>
    request<KnowledgeConflict>(`/orgs/${org}/knowledge/${slug}/conflicts/${id}/decision`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getKnowledgeHealth: (org: string, slug: string) =>
    request<KnowledgeHealth>(`/orgs/${org}/knowledge/${slug}/health`),
  runKnowledgeEval: (org: string, slug: string) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}/eval/run`, {
      method: "POST",
    }),
  createKnowledgeSource: (
    org: string,
    slug: string,
    body: KnowledgeSourceCreate,
  ) =>
    request<KnowledgeSource>(`/orgs/${org}/knowledge/${slug}/sources`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateKnowledgeSource: (
    org: string,
    slug: string,
    id: string,
    body: KnowledgeSourcePatch,
  ) =>
    request<KnowledgeSource>(`/orgs/${org}/knowledge/${slug}/sources/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  syncKnowledgeBase: (org: string, slug: string) =>
    request<KnowledgeBase>(`/orgs/${org}/knowledge/${slug}/sync`, {
      method: "POST",
    }),
  syncKnowledgeSource: (org: string, slug: string, id: string) =>
    request<KnowledgeSource>(
      `/orgs/${org}/knowledge/${slug}/sources/${id}/sync`,
      { method: "POST" },
    ),
  deleteKnowledgeSource: (org: string, slug: string, id: string) =>
    request<void>(`/orgs/${org}/knowledge/${slug}/sources/${id}`, {
      method: "DELETE",
    }),
  /** My tokens, newest first, one page at a time (ADR 0206); `kind`, `q` (name) and `id` filter in SQL. */
  myTokens: (
    params: {
      q?: string;
      kind?: "mcp" | "api";
      id?: string;
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<ApiTokenPage>(
      `/me/tokens${query(compact({ q: params.q, kind: params.kind, id: params.id, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  createToken: (body: ApiTokenCreate) =>
    request<ApiTokenCreated>("/me/tokens", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeToken: (id: string) =>
    request<void>(`/me/tokens/${id}`, { method: "DELETE" }),
  /** My sessions, most recently active first, one page at a time; `current` keeps this one or all the others. */
  mySessions: (
    params: { current?: boolean; cursor?: string; limit?: number } = {},
  ) =>
    request<BrowserSessionPage>(
      `/me/sessions${query(compact({ current: params.current?.toString(), cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** My accounts on code forges, and the instances I can link one on (ADR 0161). */
  myLinkedAccounts: () => request<MyLinkedAccounts>("/me/linked-accounts"),
  /** Starts linking my account on an instance: the forge's authorization URL, to open in this browser. */
  startMyLinkedAccount: (
    provider: LinkedAccount["provider"],
    org: string,
    instance: string,
  ) =>
    request<LinkedAccountStart>(
      `/me/linked-accounts/${provider}/start?org=${encodeURIComponent(org)}&instance=${encodeURIComponent(instance)}`,
      { method: "POST" },
    ),
  /**
   * The secrets my connectors' plugin servers ask of each member, and whether I set them (ADR 0278): never a
   * value. Typing one is my own gesture, in a session younger than 15 minutes: a 401 `step_up_required` goes
   * through the sign-in again, as every such gesture does.
   */
  myConnectorSecrets: () =>
    request<MyConnectorSecretList>("/me/connector-secrets"),
  setMyConnectorSecret: (
    connector: string,
    field: string,
    org: string,
    value: string,
  ) =>
    request<MyConnectorSecretField>(
      `/me/connector-secrets/${encodeURIComponent(connector)}/${encodeURIComponent(field)}?org=${encodeURIComponent(org)}`,
      { method: "PUT", body: JSON.stringify({ value }) },
    ),
  deleteMyConnectorSecret: (connector: string, field: string, org: string) =>
    request<void>(
      `/me/connector-secrets/${encodeURIComponent(connector)}/${encodeURIComponent(field)}?org=${encodeURIComponent(org)}`,
      { method: "DELETE" },
    ),
  /**
   * Whether I lent my own model subscription to the platform's executors in this organisation, per provider
   * (ADR 0297): never a value. 404 where the deployment does not serve it, which is all the console knows of
   * the setting. Lending is my own gesture, in a session younger than 15 minutes (401 `step_up_required`).
   */
  myLentSubscriptions: (org: string) =>
    request<MyLentSubscriptionList>(
      `/me/lent-subscriptions?org=${encodeURIComponent(org)}`,
    ),
  lendMySubscription: (
    provider: string,
    org: string,
    value: string,
    choice?: LentSubscriptionChoice,
  ) =>
    request<MyLentSubscription>(
      `/me/lent-subscriptions/${encodeURIComponent(provider)}?org=${encodeURIComponent(org)}`,
      { method: "PUT", body: JSON.stringify({ value, choice }) },
    ),
  /** Where it serves and what follows a stop (ADR 0303), without giving the token again. */
  chooseMyLentSubscription: (
    provider: string,
    org: string,
    choice: LentSubscriptionChoice,
  ) =>
    request<MyLentSubscription>(
      `/me/lent-subscriptions/${encodeURIComponent(provider)}?org=${encodeURIComponent(org)}`,
      { method: "PATCH", body: JSON.stringify(choice) },
    ),
  /** Asks whether it still answers (ADR 0306). It spends a little of my plan: only a gesture of mine asks. */
  checkMyLentSubscription: (provider: string, org: string) =>
    request<MyLentSubscription>(
      `/me/lent-subscriptions/${encodeURIComponent(provider)}/check?org=${encodeURIComponent(org)}`,
      { method: "POST" },
    ),
  /** What I agreed to accept in advance in this organisation, and where I may (ADR 0404). Theirs alone. */
  myStandingAcceptances: (org: string) =>
    request<StandingAcceptanceList>(`/me/standing-acceptances?org=${encodeURIComponent(org)}`),
  /** My own gesture: a session signed in less than ten minutes ago, else the provider is asked again. */
  giveMyStandingAcceptance: (org: string, body: StandingAcceptanceRequest) =>
    request<StandingAcceptance>(`/me/standing-acceptances?org=${encodeURIComponent(org)}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeMyStandingAcceptance: (org: string, id: string) =>
    request<void>(
      `/me/standing-acceptances/${encodeURIComponent(id)}?org=${encodeURIComponent(org)}`,
      { method: "DELETE" },
    ),
  withdrawMySubscription: (provider: string, org: string) =>
    request<void>(
      `/me/lent-subscriptions/${encodeURIComponent(provider)}?org=${encodeURIComponent(org)}`,
      { method: "DELETE" },
    ),
  /** Who has set which member secret of a connector, for its administrator: never a value. */
  connectorMemberSecrets: (org: string, name: string) =>
    request<ConnectorMemberSecrets>(
      `/orgs/${encodeURIComponent(org)}/connectors/${encodeURIComponent(name)}/member-secrets`,
    ),
  deleteMemberConnectorSecret: (
    org: string,
    name: string,
    userId: string,
    field: string,
  ) =>
    request<void>(
      `/orgs/${encodeURIComponent(org)}/connectors/${encodeURIComponent(name)}/member-secrets/${encodeURIComponent(userId)}/${encodeURIComponent(field)}`,
      { method: "DELETE" },
    ),
  deleteMyLinkedAccount: (accountId: string) =>
    request<void>(`/me/linked-accounts/${encodeURIComponent(accountId)}`, {
      method: "DELETE",
    }),
  /** My photo (ADR 0162): one PNG, JPEG or WebP file; the API re-encodes it and answers where it is served. */
  putMyAvatar: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Avatar>("/me/avatar", { method: "PUT", body: form });
  },
  deleteMyAvatar: () => request<void>("/me/avatar", { method: "DELETE" }),
  /** What a developer surface's sign-in code asks for (ADR 0154 §6); needs the person's own console session. */
  deviceRequest: (userCode: string) =>
    request<DeviceRequest>(
      `/auth/device/requests/${encodeURIComponent(userCode)}`,
    ),
  /** Approve or refuse that sign-in; the surface, which polls, receives its session on approval. */
  decideDeviceRequest: (userCode: string, decision: "approve" | "deny") =>
    request<void>(
      `/auth/device/requests/${encodeURIComponent(userCode)}/decision`,
      {
        method: "POST",
        body: JSON.stringify({ decision }),
      },
    ),
  endSession: (id: string) =>
    request<void>(`/me/sessions/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  endOtherSessions: () =>
    request<EndedSessions>("/me/sessions/end-others", { method: "POST" }),
  /** The installation's VAPID public key: a browser's `applicationServerKey` (ADR 0194 §1). 404 `web_push_off` without one. */
  vapidPublicKey: () => request<VapidPublicKey>("/push/vapid-public-key"),
  /** My devices for Web Push: never an endpoint's path or a key. */
  myPushSubscriptions: () =>
    request<PushSubscriptionList>("/me/push-subscriptions"),
  /** Registers this browser's subscription, or confirms it (posted again at every load). */
  registerPushSubscription: (body: PushSubscriptionCreate) =>
    request<PushSubscriptionDevice>("/me/push-subscriptions", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deletePushSubscription: (id: string) =>
    request<void>(`/me/push-subscriptions/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  /** Asks for one message of kind `test`, once a minute at most. */
  testPushSubscription: (id: string) =>
    request<void>(`/me/push-subscriptions/${encodeURIComponent(id)}/test`, {
      method: "POST",
    }),
  templates: () => request<TemplateSummary[]>("/templates"),
  connectorTypes: () => request<ConnectorType[]>("/connectors/types"),
  platformModelsPage: (params: PageParams = {}) =>
    request<GatewayModelPage>(`/platform/models${pageQuery(params)}`),
  platformModels: (): Promise<GatewayModel[]> =>
    everyRow((cursor) => api.platformModelsPage({ cursor, limit: 200 })),
  // S106-43: the requests for a model an administrator answers (ADR 0384).
  modelRequests: (org: string, page: PageParams & { status?: ModelRequestStatus } = {}) =>
    request<ModelRequestPage>(
      `/orgs/${org}/models/requests${pageQuery(page, { status: page.status })}`,
    ),
  approveModelRequest: (org: string, id: string, scope: "project" | "organisation") =>
    request<ModelRequest>(`/orgs/${org}/models/requests/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ scope }),
    }),
  refuseModelRequest: (org: string, id: string, reason: string) =>
    request<ModelRequest>(`/orgs/${org}/models/requests/${id}/refuse`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  /** The organisation's model catalogue and what an agent may use of it (ADR 0060). */
  modelCatalogue: (org: string) =>
    request<ModelCatalogue>(`/orgs/${org}/models`),
  usableModelsPage: (
    org: string,
    params: PageParams & {
      role?: string;
      usage?: string;
      project?: string;
      agent?: string;
      include?: "usable" | "all";
    } = {},
  ) =>
    request<UsableModelPage>(
      `/orgs/${org}/models/usable${pageQuery(params, { role: params.role, usage: params.usage, project: params.project, agent: params.agent, include: params.include })}`,
    ),
  /** Every model the agent may be given for a role and usage: a picker needs the whole set. */
  usableModels: (
    org: string,
    query: {
      role?: string;
      usage?: string;
      project?: string;
      agent?: string;
      include?: "usable" | "all";
    } = {},
  ): Promise<UsableModel[]> =>
    everyRow((cursor) =>
      api.usableModelsPage(org, { ...query, cursor, limit: 200 }),
    ),
  // S106-44: a member's own requests for a model (ADR 0384).
  createModelRequest: (org: string, body: ModelRequestCreate) =>
    request<ModelRequest>(`/orgs/${org}/models/requests`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  myModelRequests: (org: string): Promise<ModelRequest[]> =>
    everyRow((cursor) =>
      request<ModelRequestPage>(
        `/orgs/${org}/models/requests${pageQuery({ cursor, limit: 200 }, { mine: "true" })}`,
      ),
    ),
  withdrawModelRequest: (org: string, id: string) =>
    request<ModelRequest>(
      `/orgs/${org}/models/requests/${encodeURIComponent(id)}/withdraw`,
      { method: "POST" },
    ),
  putModelCatalogueSettings: (org: string, body: ModelCatalogueSettings) =>
    request<ModelCatalogueSettings>(`/orgs/${org}/models/settings`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Which models may see which class of data (ADR 0351): every member reads it, the catalogue's managers write it. */
  dataPolicy: (org: string) => request<DataPolicy>(`/orgs/${org}/data-policy`),
  /** The whole policy is sent: a 422 names each fault by `errors[].loc` (`<class>[<index>].<key>`). */
  saveDataPolicy: (org: string, body: DataPolicy) =>
    request<DataPolicy>(`/orgs/${org}/data-policy`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** What the policy would do, or does, for each project and platform use (ADR 0351 §8, §10). */
  dataPolicyReport: (org: string) =>
    request<DataPolicyReport>(`/orgs/${org}/data-policy/report`),
  /** The deployment's gateway when no provider is named (no body, as before); else that declared provider (ADR 0350 §7). */
  syncModelCatalogue: (org: string, provider?: string) =>
    request<ModelSyncResult>(`/orgs/${org}/models/sync`, {
      method: "POST",
      ...(provider ? { body: JSON.stringify({ provider } satisfies ModelSyncRequest) } : {}),
    }),
  addModelCatalogueEntry: (org: string, body: ModelCatalogueEntryCreate) =>
    request<ModelCatalogueEntry>(`/orgs/${org}/models`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateModelCatalogueEntry: (
    org: string,
    id: string,
    body: ModelCataloguePatch,
  ) =>
    request<ModelCatalogueEntry>(`/orgs/${org}/models/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteModelCatalogueEntry: (org: string, id: string) =>
    request<void>(`/orgs/${org}/models/${id}`, { method: "DELETE" }),
  previewModelCuration: (org: string) =>
    request<ModelCuratePreview>(`/orgs/${org}/models/curate-preview`),
  backends: () => request<AgentBackendInfo[]>("/platform/backends"),
  /** Enable or disable a coding-agent backend in the platform catalogue (platform administrators only). */
  putPlatformBackend: (body: AgentBackendUpdate) =>
    request<AgentBackendInfo>("/platform/backends", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** The images an operator named for agents written in code: names only (ADR 0063). */
  agentImages: () => request<AgentImageInfo[]>("/platform/agent-images"),
  executors: () => request<ExecutorInfo[]>("/platform/executors"),
  // The runs' capacity and its occupation (ADR 0340): the whole instance for its administrator, an
  // organisation's projects for theirs.
  platformCapacity: () => request<PlatformCapacity>("/platform/capacity"),
  /** How people sign in to this instance: the deployment's sign-in configuration, secret-free (S42-03). */
  platformIdentity: () => request<PlatformIdentity>("/platform/identity"),
  /** What grows in the database and the rule that keeps it, for a platform administrator (ADR 0358). */
  dataRetention: () => request<DataRetention>("/platform/data-retention"),
  searchPlatformUsers: (q: string) =>
    request<PlatformUserSearch>(`/platform/users?q=${encodeURIComponent(q)}`),
  changePlatformUserEmail: (id: string, email: string) =>
    request<PlatformUser>(`/platform/users/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify({ email }),
    }),
  mergePlatformUser: (id: string, target: string, dryRun: boolean) =>
    request<UserMergeReport>(
      `/platform/users/${encodeURIComponent(id)}/merge-into/${encodeURIComponent(target)}${dryRun ? "?dry_run=true" : ""}`,
      { method: "POST" },
    ),
  models: (id: string) =>
    request<ProjectModels>(`/projects/${qualify(id)}/models`),
  putModels: (id: string, body: ProjectModels) =>
    request<ProjectModels>(`/projects/${qualify(id)}/models`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** What the permission rules say of one call (ADR 0257 §9): the API's decision function, nothing executed. */
  tryPermissionCall: (org: string, body: TryRequest) =>
    request<TryAnswer>(`/orgs/${org}/permissions/try`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  putPolicy: (id: string, yaml: string) =>
    request<PolicyDef>(`/projects/${qualify(id)}/policy`, {
      method: "PUT",
      body: JSON.stringify({ yaml }),
    }),
  createWorkItem: (id: string, body: WorkItemCreate) =>
    request<WorkItemDto>(`/projects/${qualify(id)}/work-items`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Hands files to a work item, multipart (ADR 0201): each becomes an input artifact; 201 with the stored artifacts. */
  attachWorkItemFiles: (id: string, files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file, file.name);
    return request<Artifact[]>(`/work-items/${encodeURIComponent(id)}/files`, {
      method: "POST",
      body: form,
    });
  },
  suspendProject: (id: string) =>
    request<ProjectDto>(`/projects/${qualify(id)}/suspend`, { method: "POST" }),
  /** Archives the project (`DELETE`): it stops and keeps everything. */
  deleteProject: (id: string) =>
    request<void>(`/projects/${qualify(id)}`, { method: "DELETE" }),
  /** Erases an archived project for good (ADR 0313): `confirm` repeats its slug. */
  eraseProject: (id: string, confirm: string) =>
    request<ProjectErasure>(`/projects/${qualify(id)}/erase`, {
      method: "POST",
      body: JSON.stringify({ confirm }),
    }),
  transcript: (runId: string) =>
    request<ArtifactRef>(`/runs/${runId}/transcript`),
  /** The runner pod's log tail and termination, redacted: live while it runs, archived after (S36-03). */
  runLogs: (runId: string) => request<RunLogs>(`/runs/${runId}/logs`),

  projects: (org: string = DEFAULT_ORG) =>
    request<ProjectPage>(`/orgs/${org}/projects`),
  /** Every project the caller may read, every page (ADR 0206): what the projects table searches and sorts (ADR 0265 §6). */
  allProjects: (org: string) =>
    everyRow((cursor) =>
      request<ProjectPage>(
        `/orgs/${org}/projects${pageQuery({ cursor, limit: 200 })}`,
      ),
    ),
  project: (id: string) => request<ProjectDto>(`/projects/${qualify(id)}`),
  /** What the project still lacks to run, computed by the API from stored state (S40-06). */
  projectReadiness: (id: string) =>
    request<ProjectReadiness>(`/projects/${qualify(id)}/readiness`),
  /** `PATCH /projects/{id}`: the name and/or the WHOLE configuration (the API validates it as a `ProjectConfig`). */
  updateProject: (id: string, body: ProjectUpdate) =>
    request<ProjectDto>(`/projects/${qualify(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  createProject: (org: string, body: unknown) =>
    request<ProjectDto>(`/orgs/${org}/projects`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  provision: (id: string) =>
    request<ProvisionStatus>(`/projects/${qualify(id)}/provision`, {
      method: "POST",
      body: "{}",
    }),
  provisionStatus: (id: string) =>
    request<ProvisionStatus>(`/projects/${qualify(id)}/provision`),

  connectors: (id: string) =>
    request<ConnectorDto[]>(`/projects/${qualify(id)}/connectors`),
  runAccess: (id: string) =>
    request<{
      events: number;
      inferred?: number;
      refusals: number;
      tool_cost_eur?: number;
      access: {
        nature: string;
        target: string;
        requests: number;
        refusals: number;
        reasons?: string[];
      }[];
      chain?: RunChain;
    }>(`/runs/${id}/access`),
  projectTools: (id: string) =>
    request<{
      allows_all: boolean;
      tools: {
        name: string;
        description: string;
        provider: string;
        categories?: string[];
        price_eur?: number;
        needs_credential?: boolean;
        source?: string;
        groups?: string[];
        allowed: boolean;
      }[];
    }>(`/projects/${qualify(id)}/tools`),
  /** The governed actions (ADR 0035): the decision inbox, and each action with its journal. */
  orgActions: (
    org: string,
    params: {
      status?: string;
      project?: string;
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<ActionPage>(
      `/orgs/${org}/actions${query(compact({ status: params.status, project: params.project, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /**
   * Every action waiting for a decision, read page by page up to `ACTIONS_CAP` (the inbox counts them): past
   * the cap the page says `has_more`, and the inbox says it is a lower bound rather than a total.
   */
  async pendingOrgActions(org: string, project?: string): Promise<ActionPage> {
    const items: ActionPage["items"] = [];
    let cursor: string | undefined;
    let hasMore = false;
    do {
      const page = await this.orgActions(org, {
        status: "pending_approval",
        project,
        cursor,
        limit: 200,
      });
      items.push(...page.items);
      hasMore = page.meta.has_more;
      cursor = page.meta.next_cursor ?? undefined;
    } while (hasMore && cursor && items.length < ACTIONS_CAP);
    return {
      items,
      meta: {
        has_more: hasMore,
        next_cursor: hasMore ? (cursor ?? null) : null,
      },
    };
  },
  projectActions: (
    id: string,
    params: { status?: string; cursor?: string; limit?: number } = {},
  ) =>
    request<ActionPage>(
      `/projects/${qualify(id)}/actions${query(compact({ status: params.status, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  projectAction: (id: string, actionId: string) =>
    request<Action>(`/projects/${qualify(id)}/actions/${actionId}`),
  /** An approval requires a recent session: a 401 `step_up_required` goes back through the IdP. */
  decideAction: (
    id: string,
    actionId: string,
    // `arguments`: approve with changes (ADR 0251 §5), only with `approve`; the API checks them as a new call.
    body: {
      decision: "approve" | "reject";
      reason?: string;
      arguments?: Record<string, unknown>;
      // Approve now what leaves at this date (ADR 0398), with `approve` only.
      send_at?: string;
    },
  ) =>
    request<Action>(`/projects/${qualify(id)}/actions/${actionId}/decision`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /**
   * The organisation's own groups (ADR 0160). Every member reads them; the administrator writes the
   * `internal` ones (`group:manage`). A `scim` group is the identity provider's: a write answers 409
   * `group_read_only`.
   */
  orgGroups: (org: string) => request<OrgGroupList>(`/orgs/${org}/groups`),
  createOrgGroup: (org: string, body: OrgGroupCreate) =>
    request<OrgGroup>(`/orgs/${org}/groups`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  orgGroup: (org: string, slug: string) =>
    request<OrgGroup>(`/orgs/${org}/groups/${encodeURIComponent(slug)}`),
  updateOrgGroup: (org: string, slug: string, body: OrgGroupUpdate) =>
    request<OrgGroup>(`/orgs/${org}/groups/${encodeURIComponent(slug)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteOrgGroup: (org: string, slug: string) =>
    request<void>(`/orgs/${org}/groups/${encodeURIComponent(slug)}`, {
      method: "DELETE",
    }),
  orgGroupMembers: (org: string, slug: string) =>
    request<OrgGroupMemberList>(
      `/orgs/${org}/groups/${encodeURIComponent(slug)}/members`,
    ),
  /** A member of the organisation only: anyone else is a 422. */
  addOrgGroupMember: (org: string, slug: string, body: OrgGroupMemberAdd) =>
    request<OrgGroupMember>(
      `/orgs/${org}/groups/${encodeURIComponent(slug)}/members`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  removeOrgGroupMember: (org: string, slug: string, userId: string) =>
    request<void>(
      `/orgs/${org}/groups/${encodeURIComponent(slug)}/members/${encodeURIComponent(userId)}`,
      { method: "DELETE" },
    ),
  /**
   * A person records what they found of an action in doubt (S65-26, ADR 0149 §5): `made` resumes it,
   * `not_made` fails it and compensates what came before. Guarded as an approval: a 401
   * `step_up_required` goes back through the IdP and returns to the action's page.
   */
  settleAction: (
    id: string,
    actionId: string,
    body: {
      outcome: "made" | "not_made";
      note: string;
      result?: Record<string, unknown> | null;
    },
  ) =>
    request<Action>(`/projects/${qualify(id)}/actions/${actionId}/settlement`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /**
   * The organisation's outposts (ADR 0147): places a person enrols, which only dial out. Every route is
   * `outpost:manage`, the organisation administrator's. The platform stores no address and no
   * credential of an outpost's side, so none is ever here.
   */
  outposts: (org: string) => request<OutpostList>(`/orgs/${org}/outposts`),
  /** The caller's order of notice channels in an organisation (S89-71, ADR 0246 §4): the platform's default until they write one. */
  myNoticeChannels: (org: string) =>
    request<NoticeChannels>(
      `/me/notice-channels?org=${encodeURIComponent(org)}`,
    ),
  /** Writes the whole order: distinct channels, first to try first, possibly none. */
  putMyNoticeChannels: (body: NoticeChannelsPut) =>
    request<NoticeChannels>("/me/notice-channels", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** The connectors through which the organisation tells its members (ADR 0294 §2): its administrator's. */
  noticeConnectorPackage: async (
    org: string,
    connector: string,
  ): Promise<Blob> =>
    IS_MOCK
      ? new Blob([], { type: "application/zip" })
      : fileAt(
          `/orgs/${encodeURIComponent(org)}/notice-connectors/${encodeURIComponent(connector)}/package`,
        ),
  noticeConnectors: (org: string) =>
    request<NoticeConnectors>(
      `/orgs/${encodeURIComponent(org)}/notice-connectors`,
    ),
  /** Names them, whole: a channel left out is no longer offered to the members. */
  putNoticeConnectors: (org: string, body: NoticeConnectorsPut) =>
    request<NoticeConnectors>(
      `/orgs/${encodeURIComponent(org)}/notice-connectors`,
      {
        method: "PUT",
        body: JSON.stringify(body),
      },
    ),
  /** Sends one test notice to the caller, and to nobody else. */
  testNoticeConnector: (org: string, connector: string) =>
    request<NoticeConnectorTest>(
      `/orgs/${encodeURIComponent(org)}/notice-connectors/${encodeURIComponent(connector)}/test`,
      {
        method: "POST",
      },
    ),
  /** What a project's destinations and rules may name: events, and connectors with the schema of their target. */
  noticeOptions: (project: string) =>
    request<NoticeOptions>(`/projects/${qualify(project)}/notice-options`),
  /** A project's last notices, newest first, and what became of each (ADR 0294 §8). */
  projectNotices: (project: string) =>
    request<NoticeRecordList>(`/projects/${qualify(project)}/notices`),
  /** Sends one test notice to a destination as it is saved. */
  testNoticeDestination: (project: string, destination: string) =>
    request<NoticeDestinationTest>(
      `/projects/${qualify(project)}/notice-destinations/${encodeURIComponent(destination)}/test`,
      { method: "POST" },
    ),
  /** A new key for a project's own webhook, shown by this answer alone. */
  mintNoticeSigningKey: (project: string, destination: string) =>
    request<NoticeSigningKey>(
      `/projects/${qualify(project)}/notice-destinations/${encodeURIComponent(destination)}/signing-key`,
      { method: "POST" },
    ),
  /** Where the organisation's own events go: its administrator's. */
  orgNoticeRules: (org: string) =>
    request<OrgNoticeRules>(`/orgs/${encodeURIComponent(org)}/notice-rules`),
  putOrgNoticeRules: (org: string, body: OrgNoticeRulesPut) =>
    request<OrgNoticeRules>(`/orgs/${encodeURIComponent(org)}/notice-rules`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  orgNotices: (org: string) =>
    request<NoticeRecordList>(`/orgs/${encodeURIComponent(org)}/notices`),
  testOrgNoticeDestination: (org: string, destination: string) =>
    request<NoticeDestinationTest>(
      `/orgs/${encodeURIComponent(org)}/notice-destinations/${encodeURIComponent(destination)}/test`,
      { method: "POST" },
    ),
  /** The caller's own runners, one per organisation at most (ADR 0262 §1, S89-54): names and counts, never a credential. */
  myRunners: () => request<PersonalRunnerList>("/me/runners"),
  /** The caller's event rules in an organisation, in the order they are tried (S89-66, ADR 0273 §9). */
  myEventRules: (org: string) =>
    request<EventRuleList>(`/me/event-rules?org=${encodeURIComponent(org)}`),
  /** Writes a rule. `task` and `start` take `from: "me"` only: the API answers 422 otherwise. */
  createMyEventRule: (body: EventRuleCreate) =>
    request<EventRule>("/me/event-rules", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteMyEventRule: (id: string) =>
    request<void>(`/me/event-rules/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  /** What a `propose` rule filed (S89-67, ADR 0273 §11): the fields its pointers took, never the event's text. */
  myEventProposal: (id: string) =>
    request<EventProposal>(`/me/event-proposals/${encodeURIComponent(id)}`),
  /** Only this session confirms, authenticated within ten minutes: a 401 `step_up_required` goes back through the IdP. */
  confirmMyEventProposal: (id: string) =>
    request<EventProposal>(
      `/me/event-proposals/${encodeURIComponent(id)}/confirm`,
      { method: "POST" },
    ),
  refuseMyEventProposal: (id: string, reason: string) =>
    request<EventProposal>(
      `/me/event-proposals/${encodeURIComponent(id)}/refuse`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
      },
    ),
  createOutpost: (org: string, body: OutpostCreate) =>
    request<Outpost>(`/orgs/${org}/outposts`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  outpost: (org: string, slug: string) =>
    request<Outpost>(`/orgs/${org}/outposts/${slug}`),
  /** Refused (409) while connectors still route to it (`outpost_in_use`), then while it is not revoked. */
  deleteOutpost: (org: string, slug: string) =>
    request<void>(`/orgs/${org}/outposts/${slug}`, { method: "DELETE" }),
  pauseOutpost: (org: string, slug: string) =>
    request<Outpost>(`/orgs/${org}/outposts/${slug}/pause`, { method: "POST" }),
  resumeOutpost: (org: string, slug: string) =>
    request<Outpost>(`/orgs/${org}/outposts/${slug}/resume`, {
      method: "POST",
    }),
  /** Final: every instance is revoked and the epoch moves. */
  revokeOutpost: (org: string, slug: string) =>
    request<Outpost>(`/orgs/${org}/outposts/${slug}/revoke`, {
      method: "POST",
    }),
  /** An enrolment token for one instance, shown once, with the door's origin and the keys to pin (ADR 0148). */
  createOutpostEnrolment: (
    org: string,
    slug: string,
    body: OutpostEnrolmentCreate = {},
  ) =>
    request<OutpostEnrolmentCreated>(
      `/orgs/${org}/outposts/${slug}/enrolments`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  /** The tokens that can still enrol an instance, newest first: never a token, whose digest is all that is kept. */
  outpostEnrolments: (org: string, slug: string) =>
    request<OutpostEnrolmentList>(`/orgs/${org}/outposts/${slug}/enrolments`),
  /** A token that enrolled nothing enrols nothing from then on; one that did is a 409 `enrolment_used`. */
  cancelOutpostEnrolment: (org: string, slug: string, enrolmentId: string) =>
    request<void>(`/orgs/${org}/outposts/${slug}/enrolments/${enrolmentId}`, {
      method: "DELETE",
    }),
  outpostInstances: (org: string, slug: string) =>
    request<OutpostInstanceList>(`/orgs/${org}/outposts/${slug}/instances`),
  /**
   * A person approves a pending instance by sending the fingerprint they compared. It needs a recent
   * session, as a decision on an action does: a 401 `step_up_required` goes back through the IdP.
   */
  approveOutpostInstance: (
    org: string,
    slug: string,
    instanceId: string,
    body: OutpostInstanceApprove,
  ) =>
    request<OutpostInstance>(
      `/orgs/${org}/outposts/${slug}/instances/${instanceId}/approve`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /** Final: the instance's key does not come back, and the outpost's epoch moves. */
  revokeOutpostInstance: (org: string, slug: string, instanceId: string) =>
    request<OutpostInstance>(
      `/orgs/${org}/outposts/${slug}/instances/${instanceId}/revoke`,
      { method: "POST" },
    ),
  /** The recent calls routed to an outpost, newest first: digests only, never arguments or a result. */
  outpostCalls: (
    org: string,
    slug: string,
    params: { state?: OutpostCallState; cursor?: string; limit?: number } = {},
  ) =>
    request<OutpostCallPage>(
      `/orgs/${org}/outposts/${slug}/calls${query(compact({ state: params.state, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** The organisation's connectors and the policy of each operation (ADR 0034). */
  /** One page, by name (ADR 0206): `q` is a part of the name, `kind` and `type` keep one capability or type. */
  /** `summary` leaves each connector's operations out; `operation_count` still counts them (OR-1204-22). */
  orgConnectors: (
    org: string,
    params: {
      q?: string;
      kind?: string;
      type?: string;
      cursor?: string;
      limit?: number;
      summary?: boolean;
    } = {},
  ) =>
    request<OrgConnectorPage>(
      `/orgs/${org}/connectors${query(compact({ q: params.q, kind: params.kind, type: params.type, cursor: params.cursor, limit: params.limit?.toString(), summary: params.summary ? "true" : undefined }))}`,
    ),
  /** One connector with its operations: its own page (OR-1204-22). */
  orgConnector: (org: string, name: string) =>
    request<OrgConnector>(
      `/orgs/${org}/connectors/${encodeURIComponent(name)}`,
    ),
  createOrgConnector: (org: string, body: OrgConnectorCreate) =>
    request<OrgConnector>(`/orgs/${org}/connectors`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteOrgConnector: (org: string, name: string) =>
    request<void>(`/orgs/${org}/connectors/${name}`, { method: "DELETE" }),
  /** Edit a declared connector: its configuration, and its secrets by reference (ADR 0058). */
  updateOrgConnector: (org: string, name: string, body: OrgConnectorUpdate) =>
    request<OrgConnector>(`/orgs/${org}/connectors/${name}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /** A secret is typed once and never read back: the answer says it is set, not what it is. */
  setOrgConnectorSecret: (
    org: string,
    name: string,
    field: string,
    value: string,
  ) =>
    request<OrgConnector>(`/orgs/${org}/connectors/${name}/secrets/${field}`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
  clearOrgConnectorSecret: (org: string, name: string, field: string) =>
    request<OrgConnector>(`/orgs/${org}/connectors/${name}/secrets/${field}`, {
      method: "DELETE",
    }),
  updateConnectorOperation: (
    org: string,
    name: string,
    operation: string,
    body: OperationPatch,
  ) =>
    request<ConnectorOperation>(
      `/orgs/${org}/connectors/${name}/operations/${encodeURIComponent(operation)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    ),
  /** The catalogue of well-known MCP servers and what each means in this organisation (ADR 0065). */
  mcpCatalogue: (org: string) =>
    request<McpCatalogue>(`/orgs/${org}/mcp-catalogue`),
  installMcpCatalogueEntry: (
    org: string,
    id: string,
    body: McpCatalogueInstall,
  ) =>
    request<OrgConnector>(
      `/orgs/${org}/mcp-catalogue/${encodeURIComponent(id)}/install`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /** A member asks an administrator for a server of the library, or for an address it does not list (ADR 0267). */
  requestMcpServer: (org: string, body: McpRequestCreate) =>
    request<McpRequest>(`/orgs/${org}/mcp-requests`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** The requests for a server: every one for an administrator, one's own for a member; `can_decide` says which. */
  mcpRequests: (
    org: string,
    status: "requested" | "approved" | "refused" | "all" = "requested",
  ) =>
    request<McpRequestPage>(
      `/orgs/${org}/mcp-requests${query({ status, limit: "100" })}`,
    ),
  approveMcpRequest: (org: string, id: string, body: McpRequestDecision = {}) =>
    request<McpRequest>(
      `/orgs/${org}/mcp-requests/${encodeURIComponent(id)}/approve`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  refuseMcpRequest: (org: string, id: string, body: McpRequestDecision = {}) =>
    request<McpRequest>(
      `/orgs/${org}/mcp-requests/${encodeURIComponent(id)}/refuse`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /** What a remote MCP server is and how a person signs in to it, asked before anything is declared (ADR 0261). */
  probeMcpServer: (org: string, body: McpServerProbeRequest) =>
    request<McpServerProbe>(`/orgs/${org}/mcp-servers/probe`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Registers the platform at the server's authorization server: the `user_consent` an install takes (ADR 0261). */
  registerMcpOAuthClient: (org: string, body: McpOAuthClientRequest) =>
    request<McpCatalogueUserConsent>(`/orgs/${org}/mcp-servers/oauth-client`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** The plugins installed in the organisation (ADR 0093): any member reads them. */
  plugins: (org: string) => request<PluginList>(`/orgs/${org}/plugins`),
  /** The same list after reading its sources' indexes now: a version published a minute ago shows (administrator). */
  checkPluginUpdates: (org: string) =>
    request<PluginList>(`/orgs/${org}/plugins/check-updates`, {
      method: "POST",
    }),
  /** The deployment's plugin sources, each with its trust policy and what its index offers. */
  pluginSources: (org: string) =>
    request<PluginSources>(`/orgs/${org}/plugin-sources`),
  /**
   * Installs a plugin: 201 with the installed plugin, or 202 `pending_approval` when it brings a server or
   * a high-risk skill (ADR 0050) — the two bodies are told apart by `status` (see `isPending`).
   */
  installPlugin: (org: string, body: PluginInstall) =>
    request<InstalledPlugin | PluginInstallPending>(
      `/orgs/${org}/plugins/install`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /** Moves an installed plugin to another version: 200 with what changed, or 202 as for an install. */
  upgradePlugin: (org: string, name: string, body: PluginUpgrade = {}) =>
    request<PluginUpgradeResult | PluginInstallPending>(
      `/orgs/${org}/plugins/${encodeURIComponent(name)}/upgrade`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /** Uninstalls a plugin; the answer says what was removed and what stayed as the organisation's own. */
  uninstallPlugin: (org: string, name: string) =>
    request<PluginUninstallResult>(
      `/orgs/${org}/plugins/${encodeURIComponent(name)}`,
      { method: "DELETE" },
    ),
  /** The profiles the installed plugins declare, each with its implementations and their instances (ADR 0224). */
  pluginProfiles: (org: string) =>
    request<PluginProfileList>(`/orgs/${org}/plugin-profiles`),
  /** The instances of one server of an installed plugin: the default one, then the named ones (ADR 0224 §3). */
  pluginServerInstances: (org: string, plugin: string, server: string) =>
    request<PluginServerInstanceList>(instancesPath(org, plugin, server)),
  /** Adds a named instance (an organisation administrator): 201 with it, 409 when a connector has that name. */
  createPluginServerInstance: (
    org: string,
    plugin: string,
    server: string,
    body: PluginServerInstanceCreate,
  ) =>
    request<PluginServerInstance>(instancesPath(org, plugin, server), {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Removes a named instance; the default one goes only with its plugin (409). */
  deletePluginServerInstance: (
    org: string,
    plugin: string,
    server: string,
    instance: string,
  ) =>
    request<void>(
      `/orgs/${org}/plugins/${encodeURIComponent(plugin)}/servers/${encodeURIComponent(server)}/instances/${encodeURIComponent(instance)}`,
      { method: "DELETE" },
    ),
  /** The installs and upgrades that wait, or waited, for a second administrator. */
  pluginApprovals: (org: string) =>
    request<PluginApprovalList>(`/orgs/${org}/plugin-approvals`),
  /** Another administrator than the one who asked approves: 403 for the same one. */
  approvePlugin: (org: string, id: string) =>
    request<PluginApproval>(
      `/orgs/${org}/plugin-approvals/${encodeURIComponent(id)}/approve`,
      { method: "POST" },
    ),
  /** The connector types of the registry, by family, with the caller's rights (ADR 0074). */
  connectorCatalogue: (org: string) =>
    request<ConnectorCatalogue>(`/orgs/${org}/connector-catalogue`),
  /** The organisation's connectors as one project sees them: on or off, and may the caller switch. */
  projectOrgConnectors: (
    id: string,
    params: { q?: string; kind?: string; cursor?: string; limit?: number } = {},
  ) =>
    request<ProjectOrgConnectorPage>(
      `/projects/${qualify(id)}/org-connectors${query(compact({ q: params.q, kind: params.kind, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  enableOrgConnector: (id: string, name: string) =>
    request<ProjectOrgConnector>(
      `/projects/${qualify(id)}/org-connectors/${name}/enablement`,
      { method: "PUT" },
    ),
  disableOrgConnector: (id: string, name: string) =>
    request<void>(
      `/projects/${qualify(id)}/org-connectors/${name}/enablement`,
      { method: "DELETE" },
    ),
  /** An MCP server lists its tools; a new one is born closed, a schema that drifts closes it again. */
  discoverConnectorOperations: (org: string, name: string) =>
    request<ConnectorDiscovery>(`/orgs/${org}/connectors/${name}/discover`, {
      method: "POST",
    }),
  projectOperations: (
    id: string,
    params: {
      q?: string;
      connector?: string;
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<ProjectOperationPage>(
      `/projects/${qualify(id)}/operations${query(compact({ q: params.q, connector: params.connector, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /**
   * The project's rule for an operation, which replaces the one before: `arguments` and `approval_when` absent
   * clear them (ADR 0128, ADR 0250), so a caller that keeps them sends them again.
   */
  tightenProjectOperation: (
    id: string,
    connector: string,
    operation: string,
    policy: string,
    rule: {
      arguments?: Record<string, unknown> | null;
      approval_when?: Record<string, unknown> | null;
    } = {},
  ) =>
    request<ProjectOperation>(
      `/projects/${qualify(id)}/operations/${connector}/${encodeURIComponent(operation)}`,
      { method: "PUT", body: JSON.stringify({ policy, ...rule }) },
    ),
  relaxProjectOperation: (id: string, connector: string, operation: string) =>
    request<void>(
      `/projects/${qualify(id)}/operations/${connector}/${encodeURIComponent(operation)}`,
      {
        method: "DELETE",
      },
    ),
  /** What the project's workflows require of its connectors, and why (ADR 0034). */
  projectRequirements: (id: string) =>
    request<ProjectRequirement[]>(`/projects/${qualify(id)}/requirements`),
  putConnector: (id: string, kind: string, body: unknown) =>
    request<ConnectorDto>(`/projects/${qualify(id)}/connectors/${kind}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  setConnectorSecret: (
    id: string,
    kind: string,
    field: string,
    value: string,
  ) =>
    request<ConnectorDto>(
      `/projects/${qualify(id)}/connectors/${kind}/secrets/${field}`,
      {
        method: "PUT",
        body: JSON.stringify({ value }),
      },
    ),
  clearConnectorSecret: (id: string, kind: string, field: string) =>
    request<ConnectorDto>(
      `/projects/${qualify(id)}/connectors/${kind}/secrets/${field}`,
      { method: "DELETE" },
    ),
  testConnector: (id: string, kind: string) =>
    request<ConnectorTestResult>(
      `/projects/${qualify(id)}/connectors/${kind}/test`,
      { method: "POST" },
    ),

  /** The Tranibor GitHub App as the organisation sees it: its installations, never an installation id to type (ADR 0073). */
  githubStatus: (org: string) =>
    request<GitHubAppStatus>(`/orgs/${org}/github`),
  githubRefresh: (org: string) =>
    request<GitHubAppStatus>(`/orgs/${org}/github/refresh`, { method: "POST" }),
  /** The repositories of the installations the organisation claimed, filtered by `q`. */
  githubRepositories: (org: string, q = "") =>
    request<GitHubRepositoryPage>(
      `/orgs/${org}/github/repositories${q ? `?q=${encodeURIComponent(q)}` : ""}`,
    ),
  githubInstallLink: (org: string, body: GitHubInstallLinkRequest) =>
    request<GitHubInstallLink>(`/orgs/${org}/github/install-link`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** The instance's GitHub App and where it comes from: the deployment's settings or the console (S70-21, ADR 0167). */
  platformGitHubApp: () =>
    request<GitHubAppRegistrationStatus>("/platform/github-app"),
  /** Step 1 of GitHub's App Manifest flow: the form the console posts to github.com. */
  startGitHubAppManifest: (body: GitHubAppManifestRequest) =>
    request<GitHubAppManifestStart>("/platform/github-app/manifest", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Forget the App created from the console (it stays on GitHub). */
  forgetPlatformGitHubApp: () =>
    request<void>("/platform/github-app", { method: "DELETE" }),

  workflow: (id: string) =>
    request<WorkflowDef>(`/projects/${qualify(id)}/workflow`),
  putWorkflow: (id: string, yaml: string) =>
    request<WorkflowDef>(`/projects/${qualify(id)}/workflow`, {
      method: "PUT",
      body: JSON.stringify({ yaml }),
    }),
  // Several workflows per project, each by its name (ADR 0031).
  workflowsPage: (id: string, params: PageParams = {}) =>
    request<WorkflowSummaryPage>(
      `/projects/${qualify(id)}/workflows${pageQuery(params)}`,
    ),
  /** Every active workflow, page after page: the pickers, the board and the flow need the whole set. */
  workflows: (id: string): Promise<WorkflowSummary[]> =>
    everyRow((cursor) => api.workflowsPage(id, { cursor, limit: 200 })),
  workflowNamed: (id: string, name: string) =>
    request<WorkflowDef>(
      `/projects/${qualify(id)}/workflows/${encodeURIComponent(name)}`,
    ),
  /** Publishes the next version; `baseVersion` is the one that was read, and if stale the API answers 409. */
  putWorkflowNamed: (
    id: string,
    name: string,
    yaml: string,
    baseVersion?: number,
  ) =>
    request<WorkflowDef>(
      `/projects/${qualify(id)}/workflows/${encodeURIComponent(name)}`,
      {
        method: "PUT",
        body: JSON.stringify({ yaml, base_version: baseVersion ?? null }),
      },
    ),
  /** Creates a workflow: a name already taken, active or not, answers 409 and nothing is published (#336). */
  createWorkflow: (id: string, name: string, yaml: string) =>
    request<WorkflowDef>(
      `/projects/${qualify(id)}/workflows/${encodeURIComponent(name)}`,
      {
        method: "PUT",
        body: JSON.stringify({ yaml, create_only: true }),
      },
    ),
  workflowVersionsPage: (id: string, name: string, params: PageParams = {}) =>
    request<WorkflowDefPage>(
      `/projects/${qualify(id)}/workflows/${encodeURIComponent(name)}/versions${pageQuery(params)}`,
    ),
  /** Every version, newest first, page after page: the history diffs any two of them. */
  workflowVersions: (id: string, name: string): Promise<WorkflowDef[]> =>
    everyRow((cursor) =>
      api.workflowVersionsPage(id, name, { cursor, limit: 200 }),
    ),
  /** Republishes a past version as the next one: nothing is rewritten, the history grows. */
  restoreWorkflowVersion: (id: string, name: string, version: number) =>
    request<WorkflowDef>(
      `/projects/${qualify(id)}/workflows/${encodeURIComponent(name)}/versions/${version}/restore`,
      { method: "POST" },
    ),
  workflowRouting: (id: string) =>
    request<WorkflowRouting>(`/projects/${qualify(id)}/workflow-routing`),
  /** The default and the rules, as one block: the API refuses an unknown or inactive workflow (422). */
  putWorkflowRouting: (id: string, routing: WorkflowRouting) =>
    request<WorkflowRouting>(`/projects/${qualify(id)}/workflow-routing`, {
      method: "PUT",
      body: JSON.stringify(routing),
    }),
  /** Where a work item would be born, and why (ADR 0116); nothing is created, a model call is booked. */
  previewWorkflowRouting: (id: string, body: RoutingPreviewRequest) =>
    request<RoutingPreview>(
      `/projects/${qualify(id)}/workflow-routing/preview`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /** No new ticket; the API refuses the default and the target of a rule (409). */
  deactivateWorkflow: (id: string, name: string) =>
    request<void>(
      `/projects/${qualify(id)}/workflows/${encodeURIComponent(name)}/deactivate`,
      { method: "POST" },
    ),
  workflowTemplates: () => request<WorkflowTemplate[]>("/workflows/templates"),
  /** What the organisation can adopt, with what each needs and where its agents resolve (ADR 0111). */
  /** One page of the workflow library (ADR 0206): the server searches (`q`) and keeps the ones that need a workspace. */
  workflowCataloguePage: (
    org: string,
    params: PageParams & { needsWorkspace?: boolean } = {},
  ) =>
    request<WorkflowCatalogueEntryPage>(
      `/orgs/${org}/workflow-catalogue${pageQuery(params, { needs_workspace: params.needsWorkspace?.toString() })}`,
    ),
  workflowCatalogue: (org: string): Promise<WorkflowCatalogueEntry[]> =>
    everyRow((cursor) =>
      api.workflowCataloguePage(org, { cursor, limit: 200 }),
    ),
  /** Copies a catalogue entry into the project; an unresolved agent is a 422, a taken name a 409. */
  adoptWorkflow: (id: string, body: WorkflowAdopt) =>
    request<WorkflowDef>(`/projects/${qualify(id)}/workflow-adoptions`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** An organisation administrator shares a project's workflow version to the catalogue. */
  shareWorkflow: (org: string, body: WorkflowShare) =>
    request<WorkflowCatalogueEntry>(`/orgs/${org}/workflow-catalogue`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Typed operations, grafted into the text; nothing is saved (S16-11). */
  editWorkflow: (yaml: string, operations: WorkflowOperation[]) =>
    request<WorkflowEditResult>("/workflows/edit", {
      method: "POST",
      body: JSON.stringify({ yaml, operations }),
    }),
  /** `signal`: a validation that typing has overtaken is cancelled rather than writing a stale verdict. */
  validateWorkflow: (yaml: string, signal?: AbortSignal) =>
    request<WorkflowValidation>("/workflows/validate", {
      method: "POST",
      body: JSON.stringify({ yaml }),
      signal,
    }),
  policy: (id: string) => request<PolicyDef>(`/projects/${qualify(id)}/policy`),
  /** The organisation's policy ceiling (S27-05): a project policy may only tighten it. */
  policyCeiling: (org: string) =>
    request<PolicyCeilingState>(`/orgs/${org}/policy-ceiling`),
  putPolicyCeiling: (org: string, ceiling: Record<string, unknown> | null) =>
    request<PolicyCeilingState>(`/orgs/${org}/policy-ceiling`, {
      method: "PUT",
      body: JSON.stringify({ ceiling }),
    }),

  /** The organisation's one outbound proxy (ADR 0087): the password is write-only, only `password_set` comes back. */
  outboundProxy: (org: string) =>
    request<OutboundProxyState>(`/orgs/${org}/outbound-proxy`),
  putOutboundProxy: (org: string, body: OutboundProxyPut) =>
    request<OutboundProxyState>(`/orgs/${org}/outbound-proxy`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deleteOutboundProxy: (org: string) =>
    request<void>(`/orgs/${org}/outbound-proxy`, { method: "DELETE" }),
  /** Fetches the fixed echo endpoint through the stored proxy; a failing proxy is a 200 with `ok: false`. */
  testOutboundProxy: (org: string) =>
    request<OutboundProxyTest>(`/orgs/${org}/outbound-proxy/test`, {
      method: "POST",
    }),

  /** The model providers an organisation sees: its own and the platform's (ADR 0258). */
  orgProviders: (org: string) =>
    request<ModelProviderPage>(`/orgs/${org}/providers`),
  /** A 409 `egress_required` says the provider's host is not open yet: it is opened in Network first. */
  createOrgProvider: (org: string, body: ModelProviderCreate) =>
    request<ModelProvider>(`/orgs/${org}/providers`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateOrgProvider: (org: string, name: string, body: ModelProviderUpdate) =>
    request<ModelProvider>(`/orgs/${org}/providers/${name}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /** A 409 `provider_in_use` names the catalogue entries that still use it. */
  deleteOrgProvider: (org: string, name: string) =>
    request<void>(`/orgs/${org}/providers/${name}`, { method: "DELETE" }),
  /** The key is write-only (ADR 0058): typed once, never returned. */
  setOrgProviderKey: (org: string, name: string, value: string) =>
    request<ModelProvider>(`/orgs/${org}/providers/${name}/key`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
  clearOrgProviderKey: (org: string, name: string) =>
    request<ModelProvider>(`/orgs/${org}/providers/${name}/key`, {
      method: "DELETE",
    }),
  testOrgProvider: (org: string, name: string) =>
    request<ModelProviderTest>(`/orgs/${org}/providers/${name}/test`, {
      method: "POST",
    }),
  /** The platform's providers, for a platform administrator (403 for the others). */
  platformProviders: () => request<ModelProviderPage>("/platform/providers"),
  createPlatformProvider: (body: ModelProviderCreate) =>
    request<ModelProvider>("/platform/providers", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updatePlatformProvider: (name: string, body: ModelProviderUpdate) =>
    request<ModelProvider>(`/platform/providers/${name}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deletePlatformProvider: (name: string) =>
    request<void>(`/platform/providers/${name}`, { method: "DELETE" }),
  setPlatformProviderKey: (name: string, value: string) =>
    request<ModelProvider>(`/platform/providers/${name}/key`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
  clearPlatformProviderKey: (name: string) =>
    request<ModelProvider>(`/platform/providers/${name}/key`, {
      method: "DELETE",
    }),
  testPlatformProvider: (name: string) =>
    request<ModelProviderTest>(`/platform/providers/${name}/test`, {
      method: "POST",
    }),

  /** The organisation's MCP gateway (ADR 0105): the secret is write-only, only `secret_set` comes back; a PUT can answer 409 `egress_required`. */
  mcpGateway: (org: string) =>
    request<McpGatewayState>(`/orgs/${org}/mcp-gateway`),
  putMcpGateway: (org: string, body: McpGatewayPut) =>
    request<McpGatewayState>(`/orgs/${org}/mcp-gateway`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** A 409 `gateway_in_use` names the connectors that still go through it. */
  deleteMcpGateway: (org: string) =>
    request<void>(`/orgs/${org}/mcp-gateway`, { method: "DELETE" }),
  /** Lists the tools of one server through the stored gateway; a failing gateway is a 200 with `ok: false`. */
  testMcpGateway: (org: string, body: McpGatewayTestRequest) =>
    request<McpGatewayTest>(`/orgs/${org}/mcp-gateway/test`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Creates the assertion key the first time, then rotates it; the old key stays published until retired. */
  rotateMcpGatewayAssertionKey: (org: string) =>
    request<McpGatewayAssertion>(`/orgs/${org}/mcp-gateway/assertion-key`, {
      method: "POST",
    }),

  /** What a project's runs really get (ADR 0070): its policy under the organisation's ceiling, and what was clamped. */
  projectNetwork: (id: string) =>
    request<ProjectNetwork>(`/projects/${qualify(id)}/network`),
  /** Refusals and traffic per host, for the organisation's administrators. */
  networkActivity: (org: string, params?: Record<string, string>) =>
    request<NetworkActivity>(`/orgs/${org}/network-activity${query(params)}`),

  workItems: (id: string, params?: Record<string, string>) =>
    request<WorkItemPage>(
      `/projects/${qualify(id)}/work-items${query(params)}`,
    ),
  /**
   * Every work item of a project, page after page, up to `cap` (S55-03). The board, the overview and
   * the inbox's count read the first page only — 50 tickets — and the rest vanished without a word.
   * `meta.has_more` stays true when the cap stopped the reading: the page must say so.
   */
  // A method, not an arrow: it reads the pages through `this.workItems`, the one a test stubs.
  allWorkItems(
    id: string,
    cap: number = WORK_ITEMS_CAP,
    filter?: Record<string, string>,
  ): Promise<WorkItemPage> {
    return allWorkItems(
      (params) => this.workItems(id, { ...filter, ...params }),
      cap,
    );
  },
  workItem: (id: string) => request<WorkItemDto>(`/work-items/${id}`),
  /** What the caller holds and what is offered to them, across their projects (ADR 0247 §11), newest change first. */
  myWorkItems: (params?: Record<string, string>) =>
    request<WorkItemPage>(`/me/work-items${query(params)}`),
  /** The gestures on a work item's responsible person (ADR 0247 §4): the API judges each, `accept` needs the person's own fresh session. */
  claimWorkItem: (id: string) =>
    request<WorkItemDto>(
      `/work-items/${encodeURIComponent(id)}/responsible/claim`,
      { method: "POST" },
    ),
  offerWorkItem: (id: string, body: WorkItemOffer) =>
    request<WorkItemDto>(
      `/work-items/${encodeURIComponent(id)}/responsible/offer`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  acceptWorkItem: (id: string) =>
    request<WorkItemDto>(
      `/work-items/${encodeURIComponent(id)}/responsible/accept`,
      { method: "POST" },
    ),
  refuseWorkItem: (id: string, reason?: string) =>
    request<WorkItemDto>(
      `/work-items/${encodeURIComponent(id)}/responsible/refuse`,
      {
        method: "POST",
        body: JSON.stringify(reason ? { reason } : {}),
      },
    ),
  releaseWorkItem: (id: string, reason?: string) =>
    request<WorkItemDto>(
      `/work-items/${encodeURIComponent(id)}/responsible/release`,
      {
        method: "POST",
        body: JSON.stringify(reason ? { reason } : {}),
      },
    ),
  /** One entry per change of holder, oldest first (ADR 0247 §5). */
  workItemResponsibility: (id: string, params?: Record<string, string>) =>
    request<WorkItemResponsibilityPage>(
      `/work-items/${encodeURIComponent(id)}/responsibility${query(params)}`,
    ),
  /** `PATCH /work-items/{id}`: the fields that change, `null` removing one (its repository: ADR 0124). */
  updateWorkItem: (id: string, fields: Record<string, unknown>) =>
    request<WorkItemDto>(`/work-items/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ fields }),
    }),
  /** The webhook events a project received and what the platform did with each (S42-06f), newest first. */
  receivedEvents: (id: string, params?: Record<string, string>) =>
    request<ReceivedEventPage>(
      `/projects/${qualify(id)}/received-events${query(params)}`,
    ),
  /** The applications that call the A2A door under their own name (ADR 0131), and their tokens. */
  machineAccounts: (id: string, params: PageParams = {}) =>
    request<MachineAccountPage>(
      `/projects/${qualify(id)}/machine-accounts${pageQuery(params)}`,
    ),
  createMachineAccount: (id: string, body: MachineAccountCreate) =>
    request<MachineAccount>(`/projects/${qualify(id)}/machine-accounts`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  removeMachineAccount: (id: string, slug: string) =>
    request<void>(
      `/projects/${qualify(id)}/machine-accounts/${encodeURIComponent(slug)}`,
      { method: "DELETE" },
    ),
  /** Issues a token, shown once. */
  createMachineToken: (id: string, slug: string, body: MachineTokenCreate) =>
    request<ApiTokenCreated>(
      `/projects/${qualify(id)}/machine-accounts/${encodeURIComponent(slug)}/tokens`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  revokeMachineToken: (id: string, slug: string, tokenId: string) =>
    request<void>(
      `/projects/${qualify(id)}/machine-accounts/${encodeURIComponent(slug)}/tokens/${tokenId}`,
      {
        method: "DELETE",
      },
    ),
  /** The project's HTTP triggers (S56-01, ADR 0113): URL, workflow, whether a token exists. */
  triggersPage: (id: string, params: PageParams = {}) =>
    request<TriggerPage>(
      `/projects/${qualify(id)}/triggers${pageQuery(params)}`,
    ),
  triggers: (id: string): Promise<Trigger[]> =>
    everyRow((cursor) => api.triggersPage(id, { cursor, limit: 200 })),
  /** Mints a trigger's token and signing secret, shown once; the previous ones stop working. */
  rotateTriggerToken: (id: string, name: string) =>
    request<TriggerToken>(
      `/projects/${qualify(id)}/triggers/${encodeURIComponent(name)}/token`,
      { method: "POST" },
    ),
  /** Fires a trigger by hand with a payload, as the person (S56-02). */
  fireTrigger: (id: string, name: string, payload: Record<string, unknown>) =>
    request<TriggerAck>(
      `/projects/${qualify(id)}/triggers/${encodeURIComponent(name)}/fire`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    ),
  /**
   * A person's comment, posted through the work item's tracker, open or ended (S63-83, `item:control`).
   * The same `key` with the same text posts once (S63-83c).
   */
  createWorkItemComment: (id: string, markdown: string, key: string) =>
    request<WorkItemComment>(`/work-items/${id}/comments`, {
      method: "POST",
      headers: { "Idempotency-Key": key },
      body: JSON.stringify({ markdown }),
    }),
  /** One page of a ticket's timeline, oldest first (ADR 0206): a list that scrolls, "More" passes `cursor`. */
  timeline: (id: string, params: { cursor?: string; limit?: number } = {}) =>
    request<TimelinePage>(`/work-items/${id}/timeline${pageQuery(params)}`),
  /**
   * A ticket's handover receipts (S25-04): who produced, who read, under which fingerprint. Every
   * page, the cursor followed to the end: the artifacts' readers are looked up in the whole set.
   */
  handOffs: (id: string): Promise<HandOff[]> =>
    everyRow((cursor) =>
      request<HandOffPage>(
        `/work-items/${id}/hand-offs${pageQuery({ cursor, limit: 200 })}`,
      ),
    ),
  /** Every revision of every artifact of a work item (ADR 0049), every page: they are grouped by name. */
  artifacts: (id: string): Promise<Artifact[]> =>
    everyRow((cursor) =>
      request<WorkItemArtifactPage>(
        `/work-items/${id}/artifacts${pageQuery({ cursor, limit: 200 })}`,
      ),
    ),
  /**
   * The outputs of a work item the caller shares (S95-11), one each, never that someone else shares one; with the
   * organisation of the work item, which may not be the one in view. Read from the same pages as the revisions, and
   * an output whose revisions span two pages is on both.
   */
  artifactShares: async (
    id: string,
  ): Promise<{ org: string | undefined; shares: MyArtifactShare[] }> => {
    let org: string | undefined;
    const shares = await everyRow((cursor) =>
      request<WorkItemArtifactPage>(
        `/work-items/${id}/artifacts${pageQuery({ cursor, limit: 200 })}`,
      ).then((page) => {
        org = page.org;
        return { items: page.my_shares ?? [], meta: page.meta };
      }),
    );
    return {
      org,
      shares: [
        ...new Map(shares.map((share) => [share.artifact_id, share])).values(),
      ],
    };
  },
  /** The bytes of one revision (`name@version`), digest checked by the API; a refusal is an `ApiError`. */
  artifactContent: (id: string, ref: string) => artifactContent(id, ref),
  /** Where the console frames an output that is a page or a diagram, for five minutes (S95-15, ADR 0301 point 6). */
  openArtifactPage: (id: string, ref: string) =>
    request<ArtifactPageAddress>(
      `/work-items/${id}/artifacts/${encodeURIComponent(ref)}/page`,
      { method: "POST" },
    ),
  /** The ticket's journey in ITS workflow, in one read: what the animated map draws (S22-01). */
  journey: (id: string) =>
    request<WorkItemJourney>(`/work-items/${id}/journey`),
  decide: (id: string, body: unknown) =>
    request<unknown>(`/work-items/${id}/decisions`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** `topUpUsd` goes with `rerun_stage` alone: the money a person adds to a spent budget, audited (ADR 0047). */
  action: (id: string, action: string, topUpUsd?: number) =>
    request<unknown>(`/work-items/${id}/actions`, {
      method: "POST",
      body: JSON.stringify(
        topUpUsd === undefined ? { action } : { action, top_up_usd: topUpUsd },
      ),
    }),
  /**
   * Readdresses a waiting request to a person, a group, or both (ADR 0153): an organisation
   * administrator's gesture, audited with the reason. 422 for a person outside the organisation.
   */
  /**
   * Discards the draft a person's client deposited through the MCP door (ADR 0163 §7): for whoever may answer
   * the request, audited. Taking a draft has no route: the form is filled, and the person decides.
   */
  discardDraft: (id: string, requestId: string) =>
    request<void>(
      `/work-items/${id}/human-requests/${encodeURIComponent(requestId)}/draft`,
      { method: "DELETE" },
    ),
  reassign: (id: string, requestId: string, body: AssigneeChange) =>
    request<HumanRequest>(
      `/work-items/${id}/human-requests/${encodeURIComponent(requestId)}/assignee`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  /**
   * Moves a work item to another active workflow of its project, at that workflow's initial state
   * (ADR 0123, S52-11). Refused (409) while a run is in progress, once the item ended and to its own
   * workflow; 422 for a workflow unknown or inactive.
   */
  reroute: (id: string, workflow: string, reason?: string) =>
    request<unknown>(`/work-items/${id}/actions`, {
      method: "POST",
      body: JSON.stringify({
        action: "reroute",
        workflow,
        ...(reason ? { reason } : {}),
      }),
    }),
  /** Stops a work item with a reason (ADR 0142 §3): its run in flight is cancelled with the same reason. */
  stopWorkItem: (id: string, reason: string) =>
    request<unknown>(`/work-items/${id}/actions`, {
      method: "POST",
      body: JSON.stringify({ action: "stop", reason }),
    }),

  /** A ticket's runs, oldest first, every page: the table, the proposal and the journey fold the whole set. */
  runs: (itemId: string): Promise<Run[]> =>
    everyRow((cursor) =>
      request<RunPage>(
        `/work-items/${itemId}/runs${pageQuery({ cursor, limit: 200 })}`,
      ),
    ),
  /**
   * One page of a project's runs, newest first, each with its work item (OR-1204A-project-runs, ADR 0206):
   * the list follows the cursor a page at a time, it does not read the whole history.
   */
  projectRuns: (id: string, page: PageParams & { status?: string } = {}) =>
    request<ProjectRunPage>(
      `/projects/${qualify(id)}/runs${pageQuery(page, { status: page.status })}`,
    ),
  run: (runId: string) => request<Run>(`/runs/${runId}`),
  /**
   * Stops one run now, with a reason (ADR 0142 §2): its work item then waits for a person. 409 when the
   * run has already ended (how it ended is in the problem); 403 without `item:control` on its project.
   */
  cancelRun: (runId: string, reason: string) =>
    request<Run>(`/runs/${encodeURIComponent(runId)}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason } satisfies StopRequest),
    }),
  /** What is in flight in the organisation, newest first, then what ended in the last hour (ADR 0142 §1). */
  activity: (org: string, filter: ActivityFilter = {}) =>
    request<ActivityList>(
      `/orgs/${encodeURIComponent(org)}/activity${query(compact(filter))}`,
    ),
  /** The same entries as they change (SSE), with the same filter: the path `useLiveRefresh` listens to. */
  activityStreamPath: (org: string, filter: ActivityFilter = {}) =>
    `/orgs/${encodeURIComponent(org)}/activity/stream${query(compact(filter))}`,
  /** A run's log, oldest first, every page: the views fold it whole (plan, activity, verdicts). */
  runEvents: (runId: string, afterSeq?: number): Promise<RunEventDto[]> =>
    everyRow((cursor) =>
      request<RunEventPage>(
        `/runs/${runId}/events${query(compact({ after_seq: afterSeq ? String(afterSeq) : undefined, cursor, limit: "200" }))}`,
      ),
    ),
  runDiff: (runId: string) => request<DiffSummary>(`/runs/${runId}/diff`),
  /** What fills the run's model context: the last call's sections and the series of totals (ADR 0141 §6). */
  runContext: (runId: string) =>
    request<RunContext>(`/runs/${runId}/context-breakdown`),

  findings: (id: string, params?: Record<string, string>) =>
    request<FindingPage>(`/projects/${qualify(id)}/findings${query(params)}`),
  findingAction: (findingId: string, action: string) =>
    request<unknown>(`/findings/${findingId}/actions`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),

  /** `which` picks the project's memory to read (S40-11): `shared` (the default), `own` with an agent, or a named one. */
  memorySearch: (id: string, q: string, which?: MemoryChoice) =>
    request<Memory[]>(
      `/projects/${qualify(id)}/memory/search${query({ q, ...memoryParams(which) })}`,
    ),
  /** One page of the project memory's review queue, oldest first (ADR 0206): "More" passes `cursor`. */
  memoryPending: (id: string, which?: MemoryChoice, page: PageParams = {}) =>
    request<MemoryPage>(
      `/projects/${qualify(id)}/memory/pending${pageQuery(page, memoryParams(which))}`,
    ),
  /** One memory of the project as an OKF bundle (S72-04): its active facts, `verified` where a person accepted one. */
  exportMemory: (id: string, which?: MemoryChoice) =>
    okfBundle(
      `/projects/${qualify(id)}/memory/export${query(memoryParams(which))}`,
      `${id}-${which?.memory ?? "shared"}`,
    ),
  /** A global memory as an OKF bundle (S72-04), for whoever may search it. */
  exportGlobalMemory: (org: string, slug: string) =>
    okfBundle(`/orgs/${org}/memories/${slug}/export`, slug),
  memoryDecide: (
    id: string,
    memoryId: string,
    action: "accept" | "reject",
    which?: MemoryChoice,
  ) =>
    request<unknown>(
      `/projects/${qualify(id)}/memory/pending${query(memoryParams(which))}`,
      {
        method: "POST",
        body: JSON.stringify({ id: memoryId, action }),
      },
    ),
  /**
   * Asks the project's memory ingestion to read its sources again (`memory:write`). The API answers
   * 202 with no documented body: the import is scheduled, its facts arrive as the ingestion runs.
   * Without `sources`, the API's defaults (README, docs, ADRs, closed issues).
   */
  reimportMemory: (id: string, sources?: string[]) =>
    request<void>(`/projects/${qualify(id)}/memory/reimport`, {
      method: "POST",
      body: JSON.stringify(sources ? { sources } : {}),
    }),
  /** Named memories (S40-11, ADR 0075): the organisation's, global and project, with who uses each. */
  memoriesPage: (
    org: string,
    filter: {
      scope?: "global" | "project";
      project?: string;
    } & PageParams = {},
  ) =>
    request<MemoryStorePage>(
      `/orgs/${org}/memories${query(compact({ scope: filter.scope, project: filter.project, q: filter.q, cursor: filter.cursor, limit: filter.limit?.toString() }))}`,
    ),
  /** Every memory of the filter, every page: for the pickers and the bindings. */
  memories: (
    org: string,
    filter: { scope?: "global" | "project"; project?: string } = {},
  ) =>
    everyRow((cursor) =>
      api.memoriesPage(org, { ...filter, cursor, limit: 200 }),
    ),
  /** Tickets with and without a memory over the last `weeks` (1-52): the report's verdict says whether memory helps. */
  memoryAbReport: (org: string = DEFAULT_ORG, weeks = 4) =>
    request<MemoryAbReport>(
      `/orgs/${org}/memory/ab-report${query({ weeks: String(weeks) })}`,
    ),
  /** The project memories the caller reads: on or off, answering or not, the queue and the runs given a memory (#2776). */
  projectMemoryOverview: (org: string = DEFAULT_ORG, weeks = 4) =>
    request<MemoryOverview>(
      `/orgs/${org}/memory/projects${query({ weeks: String(weeks) })}`,
    ),
  /** The same summary for one project, for its memory page (#2776). */
  projectMemoryHealth: (id: string, weeks = 4) =>
    request<ProjectMemorySummary>(
      `/projects/${qualify(id)}/memory/health${query({ weeks: String(weeks) })}`,
    ),
  /** The readable projects whose memory loop's last cycle failed, for the inbox (#2776). */
  memoryIngestionFailures: (org: string = DEFAULT_ORG) =>
    request<MemoryOverview>(`/orgs/${org}/memory/failures`),
  /** Platform administrators only: the keys the model gateway minted for runs, never the secret. */
  gatewayKeys: (
    params: {
      q?: string;
      state?: "active" | "revoked";
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<GatewayKeyPage>(
      `/platform/gateway/keys${query(compact({ q: params.q, state: params.state, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  memory: (org: string, slug: string) =>
    request<MemoryStore>(`/orgs/${org}/memories/${slug}`),
  createGlobalMemory: (org: string, body: MemoryStoreCreate) =>
    request<MemoryStore>(`/orgs/${org}/memories`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateMemory: (org: string, slug: string, body: MemoryStorePatch) =>
    request<MemoryStore>(`/orgs/${org}/memories/${slug}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  searchGlobalMemory: (org: string, slug: string, q: string) =>
    request<Memory[]>(`/orgs/${org}/memories/${slug}/search${query({ q })}`),
  /** One page of a global memory's review queue, oldest first (ADR 0206). */
  globalMemoryPending: (org: string, slug: string, page: PageParams = {}) =>
    request<MemoryPage>(
      `/orgs/${org}/memories/${slug}/pending${pageQuery(page)}`,
    ),
  decideGlobalMemory: (
    org: string,
    slug: string,
    memoryId: string,
    action: "accept" | "reject",
  ) =>
    request<unknown>(`/orgs/${org}/memories/${slug}/pending`, {
      method: "POST",
      body: JSON.stringify({ id: memoryId, action }),
    }),
  /** What a run of the project may bind: `shared`, `own`, its named memories, the global ones that reach it. */
  projectMemoriesPage: (id: string, params: PageParams = {}) =>
    request<MemoryStorePage>(
      `/projects/${qualify(id)}/memories${pageQuery(params)}`,
    ),
  /** Every memory a run of the project may bind, every page. */
  projectMemories: (id: string) =>
    everyRow((cursor) => api.projectMemoriesPage(id, { cursor, limit: 200 })),
  createProjectMemory: (id: string, body: ProjectMemoryCreate) =>
    request<MemoryStore>(`/projects/${qualify(id)}/memories`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateProjectMemory: (id: string, slug: string, body: MemoryStorePatch) =>
    request<MemoryStore>(`/projects/${qualify(id)}/memories/${slug}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  costs: (id: string, groupBy = "day", filtre: CostFilter = {}) =>
    request<CostReport>(
      `/projects/${qualify(id)}/costs${query({ group_by: groupBy, ...compact(filtre) })}`,
    ),
  /** The caller's own space in the organisation (ADR 0348 §1): its state, the month against its cap, its counts. */
  mySpace: (org: string) =>
    request<MySpace>(`/orgs/${encodeURIComponent(org)}/me/space`),
  /** Everything that runs in the caller's name, as one list (ADR 0348 §8): recipes, task subscriptions, event rules. */
  mySpaceAutomations: (
    org: string,
    params: {
      kind?: SpaceAutomationKind;
      state?: SpaceAutomationState;
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<SpaceAutomationPage>(
      `/orgs/${encodeURIComponent(org)}/me/space/automations${query(compact({ kind: params.kind, state: params.state, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** Nothing of it fires until it is resumed; a run already started goes on. */
  pauseMySpaceAutomation: (org: string, id: string) =>
    request<SpaceAutomation>(
      `/orgs/${encodeURIComponent(org)}/me/space/automations/${encodeURIComponent(id)}/pause`,
      { method: "POST" },
    ),
  resumeMySpaceAutomation: (org: string, id: string) =>
    request<SpaceAutomation>(
      `/orgs/${encodeURIComponent(org)}/me/space/automations/${encodeURIComponent(id)}/resume`,
      { method: "POST" },
    ),
  /** Stops it for good, the way its kind is removed; its past runs and their spend stay. */
  deleteMySpaceAutomation: (org: string, id: string) =>
    request<void>(
      `/orgs/${encodeURIComponent(org)}/me/space/automations/${encodeURIComponent(id)}`,
      { method: "DELETE" },
    ),
  /** The work items of the caller's space, newest first; `open` keeps the open or the ended ones, `automation` one row's. */
  mySpaceRuns: (
    org: string,
    params: {
      open?: boolean;
      automation?: string;
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<WorkItemPage>(
      `/orgs/${encodeURIComponent(org)}/me/space/runs${query(compact({ open: params.open === undefined ? undefined : String(params.open), automation: params.automation, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** What the caller's space spent, by `day`, `automation` or `assistant`; `total.budget_usd` is the month's cap. */
  mySpaceCosts: (
    org: string,
    groupBy: "day" | "automation" | "assistant" = "day",
    filtre: { since?: string; until?: string } = {},
  ) =>
    request<CostReport>(
      `/orgs/${encodeURIComponent(org)}/me/space/costs${query(compact({ group_by: groupBy, since: filtre.since, until: filtre.until }))}`,
    ),
  /** The organisation's policy of its members' spaces (ADR 0348 §6): its administrator's only. */
  spacePolicy: (org: string) =>
    request<SpacePolicy>(`/orgs/${encodeURIComponent(org)}/space-policy`),
  /** Replaces the policy whole: an absent field takes its default. */
  putSpacePolicy: (org: string, body: SpacePolicy) =>
    request<SpacePolicy>(`/orgs/${encodeURIComponent(org)}/space-policy`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Every member's space as amounts and counts (ADR 0348 §7), ordered by e-mail; `q` matches the e-mail or the name. */
  orgSpaces: (
    org: string,
    params: { state?: SpaceState; q?: string; cursor?: string; limit?: number } = {},
  ) =>
    request<OrgSpacePage>(
      `/orgs/${encodeURIComponent(org)}/spaces${query(compact({ state: params.state, q: params.q?.trim() || undefined, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** The organisation's spend, in any grouping (S29-02): `since`, `until` (YYYY-MM-DD), `kind`, `agent`, `workflow`, `work_item` and `assistant` filter it. */
  orgCosts: (org: string, groupBy = "day", filtre: CostFilter = {}) =>
    request<CostReport>(
      `/orgs/${org}/costs${query({ group_by: groupBy, ...compact(filtre) })}`,
    ),
  /** The budgets that crossed 80 or 100 % (S29-04), one page at a time (ADR 0206): the inbox lists the open ones. */
  budgetAlerts: (
    org: string,
    params: {
      status?: "open" | "acknowledged" | "all";
      project?: string;
      cursor?: string;
      limit?: number;
    } = {},
  ) =>
    request<BudgetAlertPage>(
      `/orgs/${org}/budget-alerts${query(compact({ status: params.status ?? "open", project: params.project, cursor: params.cursor, limit: params.limit?.toString() }))}`,
    ),
  /** The organisation's egress allowlist: rules, requests, the deployment's ceiling (S39-22, ADR 0066). */
  orgEgress: (org: string) => request<EgressOverview>(`/orgs/${org}/egress`),
  checkOrgEgress: (org: string, body: EgressCheck) =>
    request<EgressCheckResult>(`/orgs/${org}/egress/check`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createOrgEgressRule: (org: string, body: EgressRuleCreate) =>
    request<EgressRule>(`/orgs/${org}/egress/rules`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeOrgEgressRule: (org: string, id: string) =>
    request<EgressRule>(`/orgs/${org}/egress/rules/${id}`, {
      method: "DELETE",
    }),
  /** An allowed host's ports, families or reason, changed in place (OR-1204-16); the host stays. */
  updateOrgEgressRule: (org: string, id: string, body: EgressRuleUpdate) =>
    request<EgressRule>(`/orgs/${org}/egress/rules/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  requestOrgEgress: (org: string, body: EgressRequestCreate) =>
    request<EgressRule>(`/orgs/${org}/egress/requests`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  approveOrgEgressRequest: (
    org: string,
    id: string,
    body: EgressDecision = {},
  ) =>
    request<EgressRule>(`/orgs/${org}/egress/requests/${id}/approve`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  refuseOrgEgressRequest: (
    org: string,
    id: string,
    body: EgressDecision = {},
  ) =>
    request<EgressRule>(`/orgs/${org}/egress/requests/${id}/refuse`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  acknowledgeBudgetAlert: (org: string, id: string) =>
    request<BudgetAlert>(`/orgs/${org}/budget-alerts/${id}/acknowledge`, {
      method: "POST",
    }),
  orgCostsCsvUrl: (org: string, groupBy = "day", filtre: CostFilter = {}) =>
    `${API_BASE}/orgs/${org}/costs.csv${query({ group_by: groupBy, ...compact(filtre) })}`,
  /** People active and agents at work, by UTC month (ADR 0383): the organisation's administrators only. */
  orgUsage: (org: string, months: number) =>
    request<UsageReport>(`/orgs/${org}/usage${query({ months: String(months) })}`),
  orgUsageCsvUrl: (org: string, months: number) =>
    `${API_BASE}/orgs/${org}/usage.csv${query({ months: String(months) })}`,
  /** The same report for every organisation: platform administrators only. */
  platformUsage: (months: number) =>
    request<PlatformUsage>(`/platform/usage${query({ months: String(months) })}`),
  platformUsageCsvUrl: (months: number) =>
    `${API_BASE}/platform/usage.csv${query({ months: String(months) })}`,
  dora: (id: string, env = "prod") =>
    request<DoraReport>(
      `/projects/${qualify(id)}/metrics/dora${query({ env })}`,
    ),
  /** Reviews by another backend than the implementer's versus by the same one; `since` is YYYY-MM-DD. */
  crossBackend: (id: string, since?: string) =>
    request<CrossBackendReport>(
      `/projects/${qualify(id)}/metrics/cross-backend${query(since ? { since } : undefined)}`,
    ),
  /** A project's health per ISO week over the last `weeks` (ADR 0347): origins, outcomes, cost, decisions. */
  projectHealth: (id: string, weeks?: number) =>
    request<ProjectHealth>(
      `/projects/${qualify(id)}/metrics/health${query(weeks ? { weeks: String(weeks) } : undefined)}`,
    ),
  /** Direct download link: the browser opens it, the CSV arrives with its session. */
  /** Qualified like every project route: two organisations can have a project of the same name. */
  costsCsvUrl: (id: string, groupBy = "day", filtre: CostFilter = {}) =>
    `${API_BASE}/projects/${qualify(id)}/costs.csv${query({ group_by: groupBy, ...compact(filtre) })}`,
  modelMatrix: (id: string) =>
    request<ModelMatrix>(`/projects/${qualify(id)}/models/matrix`),
  audit: (params?: AuditQuery & { cursor?: string; limit?: number }) =>
    request<AuditPage>(`/audit${auditQuery(params)}`),
  /** Where the file of what the list shows is downloaded (ADR 0357): a link, so no byte goes through the page. */
  auditExportUrl: (params: AuditQuery) => `${API_BASE}/audit/export${auditQuery({ ...params, format: "csv" })}`,
  /** One audit entry with its local integrity check (ADR 0276); 404 when it is not one this person may read. */
  auditEntry: (id: string) =>
    request<AuditEntryDetail>(`/audit/${encodeURIComponent(id)}`),
};

/** The fields of an `agent` actor that decide what its built-in agent runs (`GET /projects/{id}/builtin-agent`). */
export type BuiltinAgentQuery = {
  role: string;
  playbook?: string | null;
  model?: string | null;
  backend?: string | null;
  max_turns?: number | null;
  max_minutes?: number | null;
};

/** What the Activity list is narrowed to (ADR 0142 §1): a project's slug, a workflow, an agent, an assistant installation, a kind. */
export type ActivityFilter = {
  project?: string;
  workflow?: string;
  agent?: string;
  assistant?: string;
  kind?: "run" | "session" | "turn" | "code_session";
};

/**
 * What a spend report is narrowed to (ADR 0141 §1): a period, a kind of line, and one agent (its slug),
 * one workflow (its name), one work item (its id) or one assistant installation (its id), combinable.
 * The same filter goes to the JSON report and to its CSV.
 */
export type CostFilter = {
  since?: string;
  until?: string;
  kind?: "model" | "tool" | "distill";
  agent?: string;
  workflow?: string;
  work_item?: string;
  assistant?: string;
};

function compact(
  filtre: Record<string, string | undefined>,
): Record<string, string> {
  return Object.fromEntries(
    Object.entries(filtre).filter(([, v]) => v),
  ) as Record<string, string>;
}

/** Which of a project's memories a review reads (S40-11): absent, the shared one. */
export type MemoryChoice = { memory?: string; agent?: string };

function memoryParams(which?: MemoryChoice): Record<string, string> {
  const out: Record<string, string> = {};
  if (which?.memory && which.memory !== "shared") out.memory = which.memory;
  if (which?.memory === "own" && which.agent) out.agent = which.agent;
  return out;
}

/** The most `GET /me/pending` lists at once: a longer list is cut, newest first, and the inbox says so. */
export const MY_PENDING_LIMIT = 200;

/** How many pending actions the inbox reads at most: five pages of 200. */
export const ACTIONS_CAP = 1000;
/** How many tickets a project page reads at most: five pages of 200. */
export const WORK_ITEMS_CAP = 1000;

async function allWorkItems(
  readPage: (params: Record<string, string>) => Promise<WorkItemPage>,
  cap: number,
): Promise<WorkItemPage> {
  const items: WorkItemPage["items"] = [];
  let cursor: string | null | undefined;
  let hasMore = false;
  do {
    const params: Record<string, string> = { limit: "200" };
    if (cursor) params.cursor = cursor;
    const page = await readPage(params);
    items.push(...page.items);
    cursor = page.meta.next_cursor;
    hasMore = page.meta.has_more;
  } while (hasMore && cursor && items.length < cap);
  return {
    items,
    meta: { has_more: hasMore, next_cursor: hasMore ? (cursor ?? null) : null },
  };
}

export type AgentsParams = PageParams & {
  q?: string;
  scope?: "platform" | "org" | "project" | "personal";
  project?: string;
  tag?: readonly string[];
  starred?: boolean;
  sort?: "name" | "stars";
  retired?: boolean;
  awaiting_approval?: boolean;
};

function agentsQuery(params: AgentsParams): string {
  const search = new URLSearchParams(
    compact({
      q: params.q,
      scope: params.scope,
      project: params.project,
      sort: params.sort,
      cursor: params.cursor,
      limit: params.limit?.toString(),
    }),
  );
  for (const tag of params.tag ?? []) search.append("tag", tag);
  if (params.starred) search.set("starred", "true");
  if (params.retired === false) search.set("retired", "false");
  if (params.awaiting_approval) search.set("awaiting_approval", "true");
  const text = search.toString();
  return text ? `?${text}` : "";
}

function query(params?: Record<string, string>): string {
  if (!params) return "";
  const search = new URLSearchParams(params).toString();
  return search ? `?${search}` : "";
}

export type { DiffSummary, RunEventDto, TimelineEntry } from "./types";
