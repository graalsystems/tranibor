// SPDX-License-Identifier: Apache-2.0
/**
 * Fixtures of the demo mode (`NEXT_PUBLIC_API_MODE=mock`).
 *
 * They tell the story of a living project: a ticket being implemented, another one waiting for
 * validation, a finding to triage. The front end moves on without the
 * API, which is what section 3.4 of the plan asks for.
 */
import devComplex from "./dev-complex.json";
import { agentSocialApi } from "./agent-social";
import { pageOf } from "./paging";
import { dataRefusal, entryAsModel, libraryModels, modelRequestsApi, priced } from "./model-requests";
import { agentReleasesApi, applyPolicy, decorateAgent, savedRevision, touchAgent } from "./agent-releases";
import { mockMentionables, mockUsableSkills } from "./mentionables";
import type {
  Action,
  Agent,
  AgentBackendInfo,
  GitHubAppRegistrationStatus,
  AgentImageInfo,
  RemoteAgentDiscovery,
  RemoteCredential,
  GatewayKeyInfo,
  GatewayModel,
  ModelCatalogue,
  UsableModel,
  AgentCatalogueEntry,
  AgentCreate,
  AgentFork,
  AgentScopeChange,
  AgentEvalCase,
  AgentEvalResult,
  AgentAccess,
  CapabilityAsked,
  AgentSpec,
  AgentTrialCreate,
  AgentTrialTurn,
  ConnectorType,
  ConnectorCatalogue,
  McpCatalogue,
  McpCatalogueEntry,
  McpCatalogueInstall,
  McpServerProbe,
  OperationPatch,
  NoticeChannels,
  NoticeChannelsPut,
  NoticeConnectors,
  NoticeConnectorsPut,
  NoticeConnectorTest,
  NoticeOptions,
  NoticeRecordList,
  OrgNoticeRules,
  OrgNoticeRulesPut,
  OrgConnector,
  SkillCatalogue,
  SkillCatalogueEntry,
  ProjectOperation,
  ProjectDto,
  ProjectReadiness,
  ReadinessItem,
  ConnectorDto,
  ProjectRequirement,
  AgentCredential,
  AgentMetrics,
  AgentMetricsSummary,
  BuiltinAgent,
  ImplicitAgent,
  ApiToken,
  BrowserSession,
  Passkey,
  ProjectAgent,
  ProjectAgentPut,
  BudgetAlert,
  KnowledgeAuditEstimate,
  KnowledgeBase,
  KnowledgeConflictPage,
  KnowledgeHealth,
  MemoryStore,
  Skill,
  SkillGitPreview,
  SkillVersion,
  CostReport,
  CrossBackendReport,
  ProjectHealth,
  ProjectHealthWeek,
  DoraReport,
  FindingPage,
  MeDto,
  NetworkActivity,
  ProjectNetwork,
  Membership,
  LinkedAccount,
  MemberProfile,
  Memory,
  ProjectPage,
  Run,
  ProjectRun,
  RunEventDto,
  Artifact,
  RunLogs,
  RunContext,
  HandOff,
  TimelineEntry,
  WorkflowDef,
  WorkflowEditResult,
  WorkflowOperation,
  WorkflowRouting,
  RoutingPreviewRequest,
  WorkflowSummary,
  WorkflowValidation,
  WorkItemCreate,
  WorkItemDto,
  WorkItemPage,
  Trigger,
} from "@/lib/types";
import type { TriggerConfig } from "@/lib/triggers";
import type { AskKnowledge, SearchGroup, SearchHit, SearchResults } from "@tranibor/contracts/api";
import { normalizeSpec } from "@/lib/agent-diff";
import { ApiError } from "@/lib/api";
import type {
  MachineAccount,
  McpGatewayPut,
  McpGatewayState,
  OutboundProxyPut,
  OutboundProxyState,
  QuestionCalibration,
  RoutingCalibration,
  StepCalibration,
  WorkflowAdopt,
  WorkflowCatalogueEntry,
} from "@/lib/types";
import { parseRule, type PermissionsIn, ruleText } from "@/lib/permission-rules";
import { readSandboxNetwork } from "@/lib/policy-network";
import { journeyInProgress, journeyFinished, journeyOf } from "./journey";
import { egressApi } from "./egress";
import { mcpRequestsApi } from "./mcp-requests";
import { lentSubscriptionsApi } from "./lent-subscriptions";
import { standingAcceptancesApi } from "./standing-acceptances";
import { codeSessionsApi, mockCodeSessionCosts } from "./code-sessions";
import { usageApi } from "./usage";
import { dataPolicyApi, demoDataPolicyMode } from "./data-policy";
import { mySpaceApi } from "./my-space";
import { providersApi } from "./providers";
import { scopedSkillsApi } from "./scoped-skills";
import { MOCK_INSTALLATIONS, activityApi } from "./activity";
import { peopleOps, peopleOpsApi, peopleOpsFixtures } from "./joiners-leavers";
import { sectionAppearance, themeSwitchApi } from "./theme-switch";
import mcpCatalogueFile from "./mcp-catalogue.json";
import { changeOperationAtOutpost, checkOutpostConnector, discoverAtOutpost, myRunners, outpostsApi, toolSchema, whereItLivesNow } from "./outposts";
import { pluginsApi, serverConnectorOf } from "./plugins";
import skillCatalogueFile from "./skill-catalogue.json";
import { proceduresApi } from "./procedures";
import { mockPage } from "./paging";
import { DECK, MEMO, WORKBOOK } from "./office-samples";
import { artifactSharingApi, mySharesOf, SHARED_GUIDE, SHARED_SOURCE, type HeldArtifact } from "./artifact-sharing";

export { peopleOpsFixtures };

const now = new Date();
const iso = (minutesAgo: number) => new Date(now.getTime() - minutesAgo * 60_000).toISOString();

const projectConfig = (slug: string) => ({
  slug,
  org: "acme",
  delivery: { repo: { url: `https://github.com/acme/${slug}.git`, default_branch: "main", language: "python" as const } },
});

export const me: MeDto = {
  id: "u1",
  email: "augustin@acme.dev",
  display_name: "Augustin",
  memberships: [
    { org: "acme", role: "org_admin", user_id: "u1", email: "augustin@acme.dev" },
  ],
};

/** The organisation's memberships: a person may have one for the organisation and one per project. */
export const memberships: Membership[] = [
  { org: "acme", role: "org_admin", user_id: "u1", email: "augustin@acme.dev" },
  { org: "acme", role: "contributor", user_id: "u2", email: "lea@acme.dev" },
  { org: "acme", role: "project_owner", user_id: "u2", email: "lea@acme.dev", project_slug: "billing-api" },
  { org: "acme", role: "viewer", user_id: "u3", email: "marc@acme.dev" },
  { org: "acme", role: "contributor", user_id: "u3", email: "marc@acme.dev", project_slug: "billing-api" },
  { org: "acme", role: "approver", user_id: "u3", email: "marc@acme.dev", project_slug: "checkout-web" },
];

export const projects: ProjectPage = {
  items: [
    {
      id: "p1",
      slug: "billing-api",
      org: "acme",
      name: "Billing API",
      status: "active",
      template_ref: "github-tekton-argo-k8s@1.0.0",
      config: {
        // One HTTP trigger (S56-02), in the contract's words; `ProjectDto["config"]` does not name it yet.
        ...{
          triggers: [
            {
              name: "incident",
              title: "{/number} — {/short_description}",
              key: "/sys_id",
              labels: ["{/category}"],
              fields: { number: "/number" },
            },
          ],
        },
        ...projectConfig("billing-api"),
        notify: {
          destinations: [
            { name: "team", connector: "slack-acme", target: { channel: "#billing" } },
            { name: "on-call", connector: "teams-release", target: {} },
          ],
          rules: [
            { events: ["work_item.decision_needed", "work_item.decision_reminder"], to: ["team"] },
            { events: ["finding.recorded"], min_severity: "critical", to: ["team", "on-call"] },
          ],
        },
      },
      workflow_name: "default-simple",
      policy_name: "solo",
      stats: {
        active_work_items: 3,
        cost_month_eur: 42.18,
        budget_month_eur: 150,
        first_pass_acceptance_rate: 0.72,
        cycle_time_p50_hours: 19.5,
      },
      created_at: iso(60 * 24 * 40),
      updated_at: iso(35),
    },
    {
      id: "p2",
      slug: "checkout-web",
      org: "acme",
      name: "Checkout Web",
      status: "provisioning",
      config: projectConfig("checkout-web"),
      workflow_name: "advanced",
      policy_name: "team",
      stats: { active_work_items: 0, cost_month_eur: 0 },
      created_at: iso(120),
      updated_at: iso(12),
    },
    peopleOps,
  ],
  meta: { has_more: false },
};

export const workItems: WorkItemPage = {
  items: [
    item("w1", "acme/billing-api#123", "Credit notes are not deducted from the total", "in_progress", "In progress", {
      size: "M" as const,
      cost: 6.77,
      run: { id: "r3", status: "running", stage_role: "implement", attempt: 1, cost_usd: 2.74, backend: "claude-code" },
    }),
    item("w2", "acme/billing-api#124", "Export invoices as PDF", "awaiting_spec_approval", "Spec to approve", {
      size: "L",
      cost: 1.12,
      pending: true,
    }),
    item("w3", "acme/billing-api#125", "Fix the rounding of discounts", "pr_open", "PR open", {
      size: "S",
      cost: 3.4,
      changeSet: [
        { workspace: "billing-api", url: "https://github.com/acme/billing-api/pull/456", ref: "fix/rounding-of-discounts", state: "open" },
        { workspace: "billing-web", url: "https://github.com/acme/billing-web/pull/89", ref: "fix/rounding-of-discounts", state: "open" },
      ],
    }),
    item("w4", "acme/billing-api#120", "Migrate to pydantic v2", "deployed_prod", "In production", {
      size: "L",
      cost: 24.9,
      closed: true,
    }),
  ],
  meta: { has_more: false },
};

function item(
  id: string,
  key: string,
  title: string,
  state: string,
  display: string,
  extra: {
    size?: "S" | "M" | "L" | "XL";
    cost?: number;
    run?: Partial<Run> & { id: string; status: string; stage_role: string };
    pending?: boolean;
    pr?: string;
    /** A change set of several repositories (ADR 0275): its members, the lead's first. */
    changeSet?: Array<{ workspace: string; url: string; ref: string; state: "open" | "merged" | "closed" }>;
    closed?: boolean;
  },
): WorkItemDto {
  return {
    id,
    project_slug: "billing-api",
    tracker_key: key,
    title,
    state,
    state_display: display,
    size: extra.size,
    risk: "low",
    workflow_name: "default-simple",
    workflow_version: 1,
    paused: false,
    links: extra.changeSet
      ? extra.changeSet.map((member) => ({ rel: "change_request", url: member.url }))
      : extra.pr
        ? [{ rel: "change_request", url: extra.pr }]
        : [],
    ...(extra.changeSet
      ? {
          workspaces: extra.changeSet.map((member) => member.workspace),
          change_set: extra.changeSet,
          change_set_state: "open" as const,
        }
      : {}),
    totals: {
      tokens_in: 645_000,
      tokens_out: 35_000,
      tokens_cached: 301_000,
      tokens_cache_write: 52_000,
      cost_usd: (extra.cost ?? 0) / 0.92,
      cost_eur: extra.cost ?? 0,
      duration_s: 4800,
      runs: 3,
    },
    estimate: { median_usd: 8.2, p80_usd: 14.1, sample_size: 12, over_p80: false },
    current_run: extra.run
      ? {
          id: extra.run.id,
          status: extra.run.status,
          stage_role: extra.run.stage_role,
          attempt: extra.run.attempt ?? 1,
          backend: extra.run.backend ?? "claude-code",
          model: "anthropic/claude-sonnet-5",
          cost_usd: extra.run.cost_usd ?? 0,
          started_at: iso(6),
        }
      : undefined,
    pending_request: extra.pending
      ? {
          id: "hr1",
          kind: "approval",
          payload: { summary: "Approval of the specification requested" },
          requested_at: iso(180),
          due_at: iso(-60 * 21),
        }
      : undefined,
    created_at: iso(60 * 20),
    closed_at: extra.closed ? iso(60 * 2) : undefined,
  };
}

// ─── artifacts (ADR 0049): two revisions of the spec, a SARIF report, an image ───
const SPEC_V1 = "# Credit notes\n\nDeduct credit notes from the order total.\n";
const SPEC_V2 =
  "# Credit notes\n\nDeduct **credit notes** from the order total, then round half to even.\n\n## Acceptance\n\n- a credit note lowers the total\n- `total()` never goes negative\n";
const SARIF = JSON.stringify({
  version: "2.1.0",
  runs: [
    {
      tool: { driver: { name: "semgrep" } },
      results: [
        {
          ruleId: "python.lang.security.sql-injection",
          level: "error",
          message: { text: "SQL built from user input" },
          locations: [{ physicalLocation: { artifactLocation: { uri: "src/orders/repository.py" }, region: { startLine: 88 } } }],
        },
        {
          ruleId: "python.lang.best-practice.open-never-closed",
          level: "warning",
          message: { text: "file opened without a context manager" },
          locations: [{ physicalLocation: { artifactLocation: { uri: "src/orders/export.py" }, region: { startLine: 12 } } }],
        },
      ],
    },
  ],
});
/** A valid 1×1 PNG: what an image model behind the gateway would have produced. */
const PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";

const PPTX_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation";
const DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
/** A minimal one-page PDF. */
const PDF = [
  "%PDF-1.4",
  "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
  "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj",
  "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] >> endobj",
  "trailer << /Root 1 0 R >>",
  "%%EOF",
].join("\n");

const SPEC_V1_DIGEST = "sha256:9f2c4e1a7b3d5c8e0f6a2b4c6d8e0f1a3b5c7d9e1f3a5b7c9d1e3f5a7b9c1d3e";

function digestOf(seed: string): string {
  return `sha256:${seed.repeat(64).slice(0, 64)}`;
}

function artifactOf(
  name: string,
  version: number,
  type: Artifact["type"],
  kind: Artifact["kind"],
  media_type: string,
  size: number,
  run_id: string,
  stage: string,
  minutesAgo: number,
  agent?: [string, number],
): Artifact {
  return {
    name,
    type,
    kind,
    media_type,
    version,
    // The spec v1 carries the digest of its hand-off receipt: the receipt links to its readers.
    digest: name === "spec_markdown" && version === 1 ? SPEC_V1_DIGEST : digestOf(`${name.length}${version}`),
    size,
    produced_by: { run_id, stage, attempt: 1, agent: agent?.[0] ?? null, agent_version: agent?.[1] ?? null },
    storage_url: kind === "markdown" || kind === "json" ? null : `s3://tranibor/orgs/northwind/work-items/w1/artifacts/${name}`,
    created_at: iso(minutesAgo),
  };
}

export const artifacts: Artifact[] = [
  artifactOf("spec_markdown", 1, "markdown", "markdown", "text/markdown", SPEC_V1.length, "r1", "refine", 235, ["analyst", 3]),
  artifactOf("spec_markdown", 2, "markdown", "markdown", "text/markdown", SPEC_V2.length, "r2", "refine", 130, ["analyst", 3]),
  {
    ...artifactOf("diff", 1, "diff", "diff", "text/x-diff", 512, "r3", "implement", 50),
    storage_url: null,
    display: { type: "diff", show: "facts", title: "Changes", diff: { files: 2, additions: 5, deletions: 1, truncated: false, withheld: [] } },
  },
  {
    ...artifactOf("verdict", 1, "level", "value", "text/plain", 7, "r3", "review", 30, ["reviewer", 2]),
    storage_url: null,
    value: "approve",
    display: {
      type: "level",
      show: "facts",
      title: "Verdict",
      levels: [
        { value: "approve", tone: "ok", title: "Approved" },
        { value: "comment", tone: "info", title: "Comment" },
        { value: "request_changes", tone: "warn", title: "Changes requested" },
      ],
    },
  },
  {
    ...artifactOf("coverage", 1, "metric", "value", "application/json", 2, "r3", "verify", 35, ["tester", 1]),
    storage_url: null,
    value: 87,
    display: { type: "metric", show: "facts", title: "Coverage", unit: "percent", min: 0, max: 100, better: "higher" },
  },
  {
    ...artifactOf("confidence", 1, "metric", "value", "application/json", 3, "r3", "review", 30, ["reviewer", 2]),
    storage_url: null,
    value: 0.82,
    display: { type: "metric", show: "tab", title: "Confidence", min: 0, max: 1, better: "higher" },
  },
  {
    ...artifactOf("deployment", 1, "keyvalue", "json", "application/json", 60, "r3", "verify", 35),
    storage_url: null,
    display: { type: "keyvalue", show: "tab" },
  },
  artifactOf("invoices", 1, "csv", "file", "text/csv", 90, "r3", "verify", 35),
  artifactOf("board_memo", 1, "docx", "file", DOCX_TYPE, 37321, "r3", "implement", 40),
  artifactOf("forecast", 1, "xlsx", "file", XLSX_TYPE, 5369, "r3", "implement", 40),
  artifactOf("security_report", 1, "sarif", "report", "application/sarif+json", SARIF.length, "r3", "implement", 50),
  artifactOf("architecture.png", 1, "png", "file", "image/png", 68, "r3", "implement", 50),
  // Binary deliverables (S31-06): a deck from a skill, a report, a demo video from a gateway model.
  artifactOf("board_deck", 1, "pptx", "file", PPTX_TYPE, 4096, "r3", "implement", 40, ["presenter", 1]),
  artifactOf("quarterly_report", 1, "pdf", "file", "application/pdf", PDF.length, "r3", "implement", 40),
  artifactOf("demo", 1, "mp4", "file", "video/mp4", 2048, "r3", "implement", 40),
  // A revision whose stored bytes no longer match its digest: the API refuses it (409).
  artifactOf("budget_summary", 1, "markdown", "markdown", "text/markdown", 120, "r3", "implement", 45),
];

const DIFF_TEXT = `diff --git a/src/orders/total.py b/src/orders/total.py
--- a/src/orders/total.py
+++ b/src/orders/total.py
@@ -12,5 +12,7 @@ def total(order):
     amount = sum(line.price for line in order.lines)
-    return amount
+    credit = sum(note.amount for note in order.credit_notes)
+    return amount - credit
 
 
diff --git a/tests/orders/test_total.py b/tests/orders/test_total.py
--- /dev/null
+++ b/tests/orders/test_total.py
@@ -0,0 +1,3 @@
+def test_a_credit_note_is_deducted(order):
+    order.credit_notes.append(note(10))
+    assert total(order) == 90
`;

const fromBase64 = (text: string) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

const ARTIFACT_CONTENT: Record<string, [string, () => BlobPart]> = {
  "diff@1": ["text/x-diff", () => DIFF_TEXT],
  "deployment@1": ["application/json", () => '{"region":"eu-west-1","replicas":3,"canary":true}'],
  "invoices@1": ["text/csv", () => 'invoice,customer,amount\nF-1042,"Acme, Inc",1200.50\nF-1043,Globex,88.00\n'],
  "spec_markdown@1": ["text/markdown", () => SPEC_V1],
  "spec_markdown@2": ["text/markdown", () => SPEC_V2],
  "security_report@1": ["application/sarif+json", () => SARIF],
  "architecture.png@1": ["image/png", () => Uint8Array.from(atob(PNG_B64), (c) => c.charCodeAt(0))],
  "board_deck@1": [PPTX_TYPE, () => fromBase64(DECK)],
  "board_memo@1": [DOCX_TYPE, () => fromBase64(MEMO)],
  "forecast@1": [XLSX_TYPE, () => fromBase64(WORKBOOK)],
  "quarterly_report@1": ["application/pdf", () => PDF],
  "demo@1": ["video/mp4", () => new Uint8Array(2048)],
};

/** A knowledge base's OKF bundle in demo mode: a placeholder zip (the browser saves it, nothing reads it). */
export async function mockKnowledgeExport(slug: string): Promise<Blob> {
  await new Promise((resolve) => setTimeout(resolve, 40));
  return new Blob([`demo bundle of ${slug}`], { type: "application/zip" });
}

/** The bytes a section's `x-download` serves in demo mode (S95-21): the demo logo, whatever the reference. */
export async function mockSectionFile(path: string): Promise<Blob> {
  await new Promise((resolve) => setTimeout(resolve, 40));
  if (!/^\/orgs\/[^/]+\/acme\/branding\/files\/[^/]+$/.test(path)) {
    const { ApiError } = await import("@/lib/api");
    throw new ApiError(404, { title: "Not Found", detail: "no such file" });
  }
  return new Blob([DEMO_LOGO_SVG], { type: "image/svg+xml" });
}

const DEMO_LOGO_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" rx="3" fill="#4f46e5"/></svg>';

/** The bytes of a revision in demo mode; `budget_summary` plays a revision altered behind the platform. */
export async function mockArtifactContent(_id: string, ref: string): Promise<Blob> {
  await new Promise((resolve) => setTimeout(resolve, 40));
  const [name, version] = ref.split("@");
  const latest = artifacts.filter((a) => a.name === name).at(-1);
  const key = version ? ref : `${name}@${latest?.version ?? 1}`;
  const entry = ARTIFACT_CONTENT[key];
  if (!entry) {
    const { ApiError } = await import("@/lib/api");
    throw new ApiError(409, {
      title: "Conflict",
      detail: `artifact \`${name}\` v${version ?? 1}: its content no longer matches its digest — it is not served`,
    });
  }
  return new Blob([entry[1]()], { type: entry[0] });
}

export const handOffs: HandOff[] = [
  {
    output: "spec_markdown",
    current_digest: "sha256:9f2c4e1a7b3d5c8e0f6a2b4c6d8e0f1a3b5c7d9e1f3a5b7c9d1e3f5a7b9c1d3e",
    events: [
      {
        kind: "produced",
        digest: "sha256:9f2c4e1a7b3d5c8e0f6a2b4c6d8e0f1a3b5c7d9e1f3a5b7c9d1e3f5a7b9c1d3e",
        run_id: "r1",
        stage: "refine",
        attempt: 1,
        at: iso(240),
      },
      {
        kind: "read",
        digest: "sha256:9f2c4e1a7b3d5c8e0f6a2b4c6d8e0f1a3b5c7d9e1f3a5b7c9d1e3f5a7b9c1d3e",
        run_id: "r3",
        stage: "implement",
        attempt: 1,
        at: iso(60),
      },
    ],
  },
  {
    output: "plan_markdown",
    current_digest: "sha256:4b8d2f6a0c4e8a2c6e0a4c8e2a6c0e4a8c2e6a0c4e8a2c6e0a4c8e2a6c0e4a8c",
    events: [
      {
        kind: "produced",
        digest: "sha256:4b8d2f6a0c4e8a2c6e0a4c8e2a6c0e4a8c2e6a0c4e8a2c6e0a4c8e2a6c0e4a8c",
        run_id: "r2",
        stage: "plan",
        attempt: 1,
        at: iso(120),
      },
      {
        kind: "read",
        digest: "sha256:4b8d2f6a0c4e8a2c6e0a4c8e2a6c0e4a8c2e6a0c4e8a2c6e0a4c8e2a6c0e4a8c",
        run_id: "r3",
        stage: "implement",
        attempt: 1,
        at: iso(60),
      },
    ],
  },
];

export const timeline: TimelineEntry[] = [
  { ts: iso(240), kind: "state_change", title: "inbox → refining", actor: "orchestrator", actor_kind: "system" },
  {
    ts: iso(235),
    kind: "run",
    title: "refine — attempt 1",
    detail: "spec written, 6 allowed paths",
    actor: "claude-code",
    actor_kind: "agent",
    cost_usd: 0.34,
    ref_id: "r1",
  },
  { ts: iso(200), kind: "decision", title: "approval: approved", actor: "augustin", actor_kind: "user" },
  {
    ts: iso(90),
    kind: "run",
    title: "implement — attempt 1",
    detail: "7 commits, 412 tests passing",
    actor: "claude-code",
    actor_kind: "agent",
    cost_usd: 2.74,
    ref_id: "r3",
  },
  {
    ts: iso(80),
    kind: "finding",
    title: "finding medium: N+1 query on order lines",
    detail: "src/orders/repository.py:88",
    actor_kind: "agent",
  },
];

export const runs: Run[] = [
  run("r1", "refine", "succeeded", 0.34, "spec written"),
  run("r2", "verify", "succeeded", 0.62, "412 tests passing, coverage +1.2"),
  run("r3", "implement", "running", 2.74, "running"),
];

function run(id: string, role: string, status: string, cost: number, summary: string): Run {
  return {
    id,
    status,
    stage_role: role,
    attempt: 1,
    backend: "claude-code",
    model: "anthropic/claude-sonnet-5",
    cost_usd: cost,
    started_at: iso(60),
    work_item_id: "w1",
    project_slug: "billing-api",
    transition_id: `t-${role}`,
    executor_kind: "tekton",
    tokens: {
      tokens_in: 388_000,
      tokens_out: 22_000,
      tokens_cached: 301_000,
      tokens_cache_write: 52_000,
      cost_usd: cost,
      cost_eur: cost * 0.92,
      duration_s: 1260,
      runs: 1,
    },
    allowed_paths: ["src/orders/**", "tests/orders/**"],
    // Who it runs as and what it may call (ADR 0107): resolved by the API, never a secret.
    agent_slug: "developer",
    configured_effort: "high",
    effort: "high",
    agent_version: 3,
    initiated_by: "person:augustin@northwind.dev",
    tool_connectors: [{ name: "atlassian", type: "mcp", auth_scheme: "basic", account: "svc-tranibor@northwind.dev" }],
    result: {
      schema: "tranibor/StageResult/v1",
      status: status === "running" ? "done" : "done",
      summary,
      // The coverage comes from the agent's own account; the rest, the runner measured (ADR 0045).
      evidence: {
        facts: { tests_passed: true, tests_run: 412, tests_failed: 0, coverage_delta: 1.2, lint: "ok" },
        measured: ["facts.lint", "facts.tests_failed", "facts.tests_passed", "facts.tests_run"],
      },
    },
  } as Run;
}

/** The demo project's runs as its list serves them: newest first, with the work item each ran for. */
function projectRuns(): ProjectRun[] {
  const item = workItems.items.find((i) => i.id === "w1") ?? workItems.items[0]!;
  return [...runs].reverse().map((r) => ({ ...r, work_item_key: item.tracker_key, work_item_title: item.title }));
}

/**
 * A ticket's detail, matched to its journey (S22-02): `#123` runs in `dev-complex`, its security review
 * is running. The board's list keeps its fixtures: its columns are those of the default workflow.
 */
export function ticketDetaille(id: string): WorkItemDto {
  const base = workItems.items.find((i) => i.id === id) ?? workItems.items[0]!;
  if (base.id !== "w1") return base;
  return {
    ...base,
    // The open code session of the Activity's demo (src/mocks/code-sessions.ts) holds this item (S104-13).
    held_by: { code_session_id: "cs-3e8a1f20", user_display: "Léa Martin", since: iso(34) },
    state: "reviewed",
    state_display: "Reviewed by an agent",
    workflow_name: "dev-complex",
    workflow_version: 1,
    current_run: {
      id: "r-security-review-1",
      status: "running",
      stage_role: "review",
      attempt: 1,
      backend: "claude-code",
      model: "profile:standard",
      cost_usd: 0.21,
      started_at: iso(6),
    },
  };
}

/** The two journeys of the demo mode, exposed for the fixtures' language check. */
export const demoJourneys = [journeyInProgress(), journeyFinished()];

/** The pod log tail of the running run (`/runs/{id}/logs`, S36-03): a live snapshot, redacted. */
export const runLogsLive: RunLogs = {
  source: "live",
  state: "running",
  exit_code: null,
  reason: null,
  message: "",
  lines: [
    "runner: fetching the stage input",
    "runner: cloning https://github.com/northwind/billing-api.git",
    "env: GITHUB_TOKEN=[REDACTED]",
    "acp: session started (claude-code)",
  ],
  truncated: false,
  error: null,
  captured_at: iso(1),
};

/** A run whose pod was OOM-killed before the agent spoke: only the archived log tail says why. */
export const runLogsOom: RunLogs = {
  source: "archive",
  state: "failed",
  exit_code: 137,
  reason: "OOMKilled",
  message: "runner exited with 137 (OOMKilled)",
  lines: ["runner: fetching the stage input", "agent: loading the embeddings index", "Killed"],
  truncated: true,
  error: null,
  captured_at: iso(5),
};

/** What the agent touched, folded from its journal (`/runs/{id}/access`). */
export const runAccess = {
  events: 64,
  refusals: 1,
  access: [
    { nature: "read", target: "src/billing/totals.py", requests: 6, refusals: 0 },
    { nature: "write", target: "src/billing/totals.py", requests: 3, refusals: 0 },
    { nature: "write", target: "tests/billing/test_totals.py", requests: 2, refusals: 0 },
    { nature: "execute", target: "make test", requests: 4, refusals: 0 },
    {
      nature: "write",
      target: "src/billing/rates.py",
      requests: 1,
      refusals: 1,
      reasons: ["outside the allowed paths: use report_finding or request_scope_change"],
    },
  ],
};

/** What fills the run's context (`/runs/{id}/context-breakdown`, ADR 0141 §6): numbers only. */
export const runContext: RunContext = {
  run_id: "r-billing-api-123-implement-1",
  measurable: true,
  backend: "prompt",
  latest: {
    call: 14,
    at: iso(1),
    model: "platform/standard",
    prompt_tokens: 61_480,
    max_input_tokens: 200_000,
    source: "loop",
    sections: {
      system: 2_140,
      "tools.platform": 1_310,
      "tools.mcp": 18_920,
      skills: 860,
      knowledge: 12_400,
      memory: 0,
      messages: 25_850,
      backend: 0,
    },
  },
  series: [
    { call: 1, at: iso(9), prompt_tokens: 22_310 },
    { call: 6, at: iso(6), prompt_tokens: 38_900 },
    { call: 11, at: iso(3), prompt_tokens: 52_770 },
    { call: 14, at: iso(1), prompt_tokens: 61_480 },
  ],
};

/** What the run changed (`/runs/{id}/diff`). */
export const runDiff = {
  base: "main",
  head: "tranibor/billing-api-123",
  additions: 58,
  deletions: 11,
  files: [
    { path: "src/billing/totals.py", status: "modified", additions: 31, deletions: 9, in_scope: true },
    { path: "tests/billing/test_totals.py", status: "modified", additions: 27, deletions: 2, in_scope: true },
  ],
};

/** An ACP update as the runner journals it: the raw `params` of `session/update`. */
const maj = (update: Record<string, unknown>) => ({ sessionId: "sess-r3", update });
const task = (content: string, status: string, priority = "medium") => ({ content, priority, status });

/** A run whose step a remote agent carried (S39-08): its task and its states, from the runner's journal. */
export const remoteRun: Run = { ...run("r-remote", "ask-rovo", "succeeded", 0.05, "Three open issues"), backend: "a2a", model: "a2a:rovo" };
/** The latest run of the remote agent: its card moved, nothing was sent. */
export const remoteRunDrifted: Run = {
  ...run("r-remote-drift", "ask-rovo", "failed", 0, "card changed"),
  backend: "a2a",
  model: "a2a:rovo",
  result: { schema: "tranibor/StageResult/v1", status: "failed", reason: "remote_card_changed", summary: "card changed" } as Run["result"],
};
const remoteEvents = (drift: boolean): RunEventDto[] =>
  drift
    ? [
        { seq: 1, type: "run.started", ts: iso(40), payload: { role: "ask-rovo" } },
        {
          seq: 2,
          type: "remote.card_changed",
          ts: iso(40),
          payload: { pinned: rovoDiscovery.card.digest, now: `sha256:${"0a1b2c3d4e5f".repeat(5)}0a1b`.slice(0, 71), endpoint: "https://a2a.atlassian.com/v1/rovo" },
        },
      ]
    : [
        { seq: 1, type: "run.started", ts: iso(40), payload: { role: "ask-rovo" } },
        {
          seq: 2,
          type: "remote.started",
          ts: iso(40),
          payload: { endpoint: "https://a2a.atlassian.com/v1/rovo", skill: "work-in-jira", card_digest: rovoDiscovery.card.digest, protocol_version: "0.3.0" },
        },
        { seq: 3, type: "remote.update", ts: iso(39), payload: { state: "submitted", task_id: "task-7f3a" } },
        { seq: 4, type: "remote.update", ts: iso(39), payload: { state: "working", task_id: "task-7f3a" } },
        { seq: 5, type: "remote.update", ts: iso(38), payload: { state: "completed", task_id: "task-7f3a" } },
        { seq: 6, type: "remote.finished", ts: iso(38), payload: { state: "completed", task_id: "task-7f3a", duration_s: 74, reason: null } },
      ];

export const runEvents: RunEventDto[] = [
  { seq: 1, type: "run.started", ts: iso(60), payload: { role: "implement" } },
  {
    seq: 0,
    type: "gate.outcome",
    ts: iso(30),
    payload: { name: "scope_respected", passed: true, pending: false, detail: "2 files, all within the allowed paths" },
  },
  {
    seq: 0,
    type: "gate.outcome",
    ts: iso(30),
    payload: { name: "evidence_present", passed: false, pending: false, detail: "no test was run (tests_run missing)" },
  },
  // The agent's plan, in three revisions (S25-01): the second ticks one, the third rewords a
  // task ("Add a regression test") and removes another ("Update the changelog").
  {
    seq: 2,
    type: "session/update",
    ts: iso(59.9),
    payload: maj({
      sessionUpdate: "plan",
      entries: [
        task("Read the totals code", "in_progress", "high"),
        task("Deduct credit notes from the total", "pending", "high"),
        task("Add a regression test", "pending"),
        task("Update the changelog", "pending", "low"),
      ],
    }),
  },
  // The tool calls (S25-02): a read, a sub-agent, two edits, one of them refused, then the tests.
  {
    seq: 3,
    type: "session/update",
    ts: iso(59.8),
    payload: maj({
      sessionUpdate: "tool_call",
      toolCallId: "tc-1",
      title: "Read src/orders/total.py",
      kind: "read",
      status: "in_progress",
      locations: [{ path: "src/orders/total.py" }],
    }),
  },
  { seq: 4, type: "session/update", ts: iso(59.79), payload: maj({ sessionUpdate: "tool_call_update", toolCallId: "tc-1", status: "completed" }) },
  {
    seq: 5,
    type: "session/update",
    ts: iso(59.7),
    payload: maj({ sessionUpdate: "agent_message_chunk", content: { type: "text", text: "Reading src/orders/total.py" } }),
  },
  {
    seq: 6,
    type: "session/update",
    ts: iso(59.6),
    payload: maj({ sessionUpdate: "tool_call", toolCallId: "tc-2", title: "Explore how credit notes are stored", kind: "think", name: "Task", status: "in_progress" }),
  },
  { seq: 7, type: "session/update", ts: iso(58.9), payload: maj({ sessionUpdate: "tool_call_update", toolCallId: "tc-2", status: "completed" }) },
  {
    seq: 8,
    type: "session/update",
    ts: iso(58.8),
    payload: maj({
      sessionUpdate: "tool_call",
      toolCallId: "tc-3",
      title: "Edit src/orders/total.py",
      kind: "edit",
      status: "pending",
      locations: [{ path: "src/orders/total.py" }],
    }),
  },
  {
    seq: 9,
    type: "session/request_permission",
    ts: iso(58.79),
    payload: {
      allowed: true,
      kind: "edit",
      target: "src/orders/total.py",
      reason: "within the allowed paths",
      params: { sessionId: "sess-r3", toolCall: { toolCallId: "tc-3" } },
    },
  },
  { seq: 10, type: "session/update", ts: iso(58.7), payload: maj({ sessionUpdate: "tool_call_update", toolCallId: "tc-3", status: "completed" }) },
  {
    seq: 11,
    type: "session/update",
    ts: iso(58.6),
    payload: maj({
      sessionUpdate: "plan",
      entries: [
        task("Read the totals code", "completed", "high"),
        task("Deduct credit notes from the total", "in_progress", "high"),
        task("Add a regression test", "pending"),
        task("Update the changelog", "pending", "low"),
      ],
    }),
  },
  {
    seq: 12,
    type: "session/update",
    ts: iso(57.5),
    payload: maj({
      sessionUpdate: "tool_call",
      toolCallId: "tc-4",
      title: "Edit src/billing/rates.py",
      kind: "edit",
      status: "pending",
      locations: [{ path: "src/billing/rates.py" }],
    }),
  },
  {
    seq: 13,
    type: "session/request_permission",
    ts: iso(57.49),
    payload: {
      allowed: false,
      kind: "edit",
      target: "src/billing/rates.py",
      reason: "outside the allowed paths — use report_finding or request_scope_change",
      params: { sessionId: "sess-r3", toolCall: { toolCallId: "tc-4" } },
    },
  },
  { seq: 14, type: "session/update", ts: iso(57.48), payload: maj({ sessionUpdate: "tool_call_update", toolCallId: "tc-4", status: "failed" }) },
  { seq: 15, type: "dod.retry", ts: iso(40), payload: { iteration: 1, failures: ["tests"] } },
  {
    seq: 16,
    type: "session/update",
    ts: iso(35),
    payload: maj({
      sessionUpdate: "agent_message_chunk",
      content: { type: "text", text: "Fixing the rounding and running the tests again" },
    }),
  },
  { seq: 17, type: "session/update", ts: iso(34.9), payload: maj({ sessionUpdate: "tool_call", toolCallId: "tc-5", title: "make test", kind: "execute", status: "in_progress" }) },
  { seq: 18, type: "session/update", ts: iso(34.3), payload: maj({ sessionUpdate: "tool_call_update", toolCallId: "tc-5", status: "completed" }) },
  {
    seq: 19,
    type: "session/update",
    ts: iso(34),
    payload: maj({
      sessionUpdate: "plan",
      entries: [
        task("Read the totals code", "completed", "high"),
        task("Deduct credit notes from the total", "completed", "high"),
        task("Add regression tests for credit notes", "in_progress"),
      ],
    }),
  },
  { seq: 20, type: "run.result", ts: iso(30), payload: { status: "done", summary: "credit notes deducted from the total" } },
];

export const findings: FindingPage = {
  items: [
    {
      id: "f1",
      project_slug: "billing-api",
      title: "N+1 query when loading order lines",
      type: "perf",
      severity: "medium",
      evidence: "src/orders/repository.py:88 — 1 + N queries for 200 lines",
      suggested_fix: "selectinload(Order.lines)",
      estimate: "S",
      status: "pending",
      origin_work_item_key: "acme/billing-api#123",
      occurrences: 2,
      created_at: iso(80),
    },
    {
      id: "f2",
      project_slug: "billing-api",
      title: "Flaky test: test_invoice_totals",
      type: "flaky-test",
      severity: "low",
      evidence: "fails once in 12 CI runs",
      status: "created",
      created_work_item_key: "acme/billing-api#127",
      occurrences: 1,
      created_at: iso(300),
    },
  ],
  meta: { has_more: false },
};

export const memories: Memory[] = [
  {
    id: "m1",
    kind: "decision",
    subject: "decision:billing:totals-rounding",
    content: "Totals are rounded to the cent when an invoice is issued, never when it is displayed (decision record on invoice rounding).",
    status: "active",
    valid_from: iso(60 * 24 * 180),
    provenance: { source: "scm", ref: "docs/adr/0007-rounding.md" },
  },
  {
    id: "m2",
    kind: "incident",
    subject: "incident:billing-api:2026-06-11",
    content: "Rolled back after a regression on credit notes: the calculation had moved to the client.",
    status: "active",
    valid_from: iso(60 * 24 * 100),
    provenance: { source: "cd", ref: "R-2026.06.11-1" },
  },
];

export const pendingMemories: Memory[] = [
  {
    id: "m3",
    kind: "convention",
    subject: "convention:tests:given-when-then",
    content: "Acceptance tests follow the Given/When/Then structure.",
    status: "pending",
    proposed_by: "r3",
    provenance: { source: "agent", run_id: "r3" },
  },
];

/**
 * Named memories (S40-11, ADR 0075): two global ones — `security-lessons` for every project,
 * `architecture-decisions` for billing-api alone — and `decisions`, a memory of billing-api (and, by the same
 * name, of checkout-web). `used_by` is what the API computes from the agents' latest versions.
 */
export const memoryStores: MemoryStore[] = [
  {
    slug: "security-lessons",
    display_name: "Security lessons",
    description: "What the security reviews taught, for every project.",
    scope: "global",
    project: null,
    reach: "org",
    projects: [],
    status: "active",
    implicit: false,
    created_by: "lea@acme.dev",
    created_at: iso(60 * 24 * 12),
    used_by: [{ agent: "onboarding-coordinator", version: 2 }],
  },
  {
    slug: "architecture-decisions",
    display_name: "Architecture decisions",
    description: "The decision records the organisation keeps.",
    scope: "global",
    project: null,
    reach: "projects",
    projects: ["billing-api"],
    status: "active",
    implicit: false,
    created_by: "lea@acme.dev",
    created_at: iso(60 * 24 * 8),
    used_by: [],
  },
  {
    slug: "decisions",
    display_name: "Decisions",
    description: "Billing's own decisions.",
    scope: "project",
    project: "billing-api",
    reach: null,
    projects: ["billing-api"],
    status: "active",
    implicit: false,
    created_by: "lea@acme.dev",
    created_at: iso(60 * 24 * 5),
    used_by: [],
  },
  {
    slug: "decisions",
    display_name: "Decisions",
    description: null,
    scope: "project",
    project: "checkout-web",
    reach: null,
    projects: ["checkout-web"],
    status: "active",
    implicit: false,
    created_by: "lea@acme.dev",
    created_at: iso(60 * 24 * 4),
    used_by: [],
  },
];

/** `acme:billing-api` (how the client qualifies a project) or `billing-api`: the slug. */
const bareSlug = (id: string): string => decodeURIComponent(id).split(/[:/]/).pop() ?? id;

/**
 * One page of a paged list, as the server cuts it (ADR 0206): by slug, the cursor is the last slug read,
 * `limit` rows, `has_more` when others follow. `text` is what `q` is matched against.
 */
export function pageBySlug<T extends { slug: string }>(
  rows: T[],
  search: URLSearchParams,
  text: (row: T) => string = (row) => row.slug,
): { items: T[]; meta: { has_more: boolean; next_cursor: string | null } } {
  const needle = (search.get("q") ?? "").trim().toLowerCase();
  const limit = Number(search.get("limit") ?? "50");
  const after = search.get("cursor");
  const sorted = rows.filter((row) => !needle || text(row).toLowerCase().includes(needle)).sort((a, b) => a.slug.localeCompare(b.slug));
  const rest = after === null ? sorted : sorted.filter((row) => row.slug > after);
  const items = rest.slice(0, limit);
  const more = rest.length > limit;
  return { items: structuredClone(items), meta: { has_more: more, next_cursor: more ? (items.at(-1)?.slug ?? null) : null } };
}

/** What `GET /projects/{id}/memories` returns for a project: the implicit memories, its own, the global ones that reach it. */
export function projectMemoryList(project: string): MemoryStore[] {
  const implicit: MemoryStore[] = (["shared", "own"] as const).map((slug) => ({
    slug,
    display_name: slug === "shared" ? "Shared memory" : "Own memory",
    scope: "project",
    project,
    implicit: true,
    status: "active",
    used_by: [],
  }));
  const named = memoryStores.filter((m) => (m.scope === "project" && m.project === project) || (m.scope === "global" && (m.reach === "org" || (m.projects ?? []).includes(project))));
  return [...implicit, ...named];
}

/** What agents proposed to the global `security-lessons` memory, waiting for an administrator. */
const proposedToGlobal: Memory[] = [
  {
    id: "g1",
    kind: "run_lesson",
    subject: "lesson:tls:pin-the-minimum-version",
    content: "Pin the minimum TLS version in every service configuration.",
    status: "pending",
    proposed_by: "r7",
    provenance: { source: "agent", run_id: "r7" },
  },
];

export const costs: CostReport = {
  group_by: "day",
  currency: "EUR",
  rows: Array.from({ length: 14 }, (_, index) => ({
    key: new Date(now.getTime() - (13 - index) * 86_400_000).toISOString().slice(0, 10),
    cost_usd: 1.2 + Math.sin(index) * 0.8 + index * 0.15,
    cost_eur: (1.2 + Math.sin(index) * 0.8 + index * 0.15) * 0.92,
    tokens_in: 120_000 + index * 8_000,
    tokens_out: 9_000,
    tokens_cached: 60_000,
    tokens_cache_write: 12_000,
    runs: 2 + (index % 3),
  })),
  total: { cost_usd: 42.6, cost_eur: 39.2, budget_usd: 150 },
};

/**
 * The mock ledger (S29-03): the lines every grouping is computed from, so each grouping adds up to
 * the same total — as the API's do. Days are counted back from today, in UTC.
 */
type MockLine = {
  daysAgo: number;
  usd: number;
  kind: "model" | "tool";
  model: string;
  agent: string | null;
  workflow: string;
  item: string;
  project: string;
  /** The stage the line was spent in; a run is named by its work item key and stage (ADR 0141 §1). */
  stage: string;
  /** The door a tool call came through (S57-06): a model line has none, nor a tool line booked before. */
  origin?: "model" | "script" | "job";
  /** The assistant installation (its id) whose conversation turn spent it (ADR 0141 §1, S64-09). */
  assistant?: string;
};
const FX_EUR = 0.92;
const mockLedgerDay = (daysAgo: number): MockLine[] => [
  { daysAgo, usd: 1.5 + (daysAgo % 5) * 0.4, kind: "model" as const, model: "claude-sonnet", agent: "coordinator", workflow: "delivery", item: "BILL-12", project: "billing-api", stage: "implement" },
  { daysAgo, usd: 0.8 + (daysAgo % 3) * 0.3, kind: "model" as const, model: "claude-haiku", agent: "reviewer", workflow: "delivery", item: "BILL-14", project: "billing-api", stage: "review" },
  ...(daysAgo % 4 === 0
    ? [
        {
          daysAgo,
          usd: 0.25,
          kind: "tool" as const,
          model: "crm_export",
          agent: "coordinator",
          workflow: "onboarding",
          item: "HR-3",
          project: "checkout-web",
          stage: "implement",
          // The last weeks' calls say their door, half of them from a script; the older ones predate it.
          ...(daysAgo < 32 ? { origin: daysAgo % 8 === 0 ? ("script" as const) : ("model" as const) } : {}),
        },
      ]
    : []),
  ...(daysAgo % 6 === 0
    ? [{ daysAgo, usd: 0.6, kind: "model" as const, model: "claude-sonnet", agent: null, workflow: "delivery", item: "BILL-12", project: "checkout-web", stage: "triage" }]
    : []),
  // The assistants' conversation turns (S64-09): in their people's personal spaces, no workflow, no work item.
  ...(daysAgo % 2 === 0
    ? [{ daysAgo, usd: 0.3, kind: "model" as const, model: "claude-haiku", agent: "concierge-agent", workflow: "—", item: "—", project: "—", stage: "—", assistant: "inst-concierge" }]
    : []),
  ...(daysAgo % 5 === 0
    ? [{ daysAgo, usd: 0.7, kind: "model" as const, model: "claude-sonnet", agent: "analyst-agent", workflow: "—", item: "—", project: "—", stage: "—", assistant: "inst-analyst" }]
    : []),
];
export const mockLedger: MockLine[] = Array.from({ length: 45 }, (_, i) => i).flatMap(mockLedgerDay);

/** What the demo's models cost from `start` to `end`, days counted in UTC as the spend page does (ADR 0383). */
export function mockModelSpend(start: Date, end: Date): number {
  const day = 86_400_000;
  const last = Math.floor(now.getTime() / day);
  let total = 0;
  for (let at = Math.floor(start.getTime() / day); at * day < end.getTime() && at <= last; at += 1)
    for (const line of mockLedgerDay(last - at)) if (line.kind === "model") total += line.usd;
  return Math.round(total * 100) / 100;
}

export function mockCostReport(path: string): CostReport {
  const query = new URLSearchParams(path.split("?")[1] ?? "");
  const group = query.get("group_by") ?? "day";
  const project = /^\/projects\/([^/]+)\/costs/.exec(path.split("?")[0] ?? "")?.[1]?.split(":").at(-1);
  const since = query.get("since");
  const kind = query.get("kind");
  // The narrowing filters (ADR 0141 §1): one agent, one workflow, one work item, one assistant, combinable.
  const agent = query.get("agent");
  const workflowName = query.get("workflow");
  const workItem = query.get("work_item");
  const assistant = query.get("assistant");
  // The demo's code sessions (ADR 0344) spent through the organisation's key: a few lines of their own, so that the
  // ledger's other groupings keep their totals. `—` is what the ledger holds for a line a person or session lacks.
  if (group === "person" || group === "code_session") return mockCodeSessionCosts(group, project);
  const day = (daysAgo: number) => new Date(now.getTime() - daysAgo * 86_400_000).toISOString().slice(0, 10);
  const key = (line: MockLine): string => {
    switch (group) {
      case "agent": return line.agent ?? "—";
      case "workflow": return line.workflow;
      case "work_item": return line.item;
      case "project": return line.project;
      case "model": return line.model;
      case "kind": return line.kind;
      case "origin": return line.origin ?? "—";
      case "stage": return line.stage;
      case "run": return line.item === "—" ? "—" : `${line.item} · ${line.stage}`;
      case "assistant": return line.assistant ? (MOCK_INSTALLATIONS[line.assistant] ?? line.assistant) : "—";
      default: return day(line.daysAgo);
    }
  };
  const rows = new Map<string, CostReport["rows"][number]>();
  for (const line of mockLedger) {
    if ((since && day(line.daysAgo) < since) || (kind && line.kind !== kind) || (project && line.project !== project)) continue;
    if ((agent && line.agent !== agent) || (workflowName && line.workflow !== workflowName) || (workItem && line.item !== workItem)) continue;
    if (assistant && line.assistant !== assistant) continue;
    const k = key(line);
    const row = rows.get(k) ?? { key: k, cost_usd: 0, cost_eur: 0, tokens_in: 0, tokens_out: 0, tokens_cached: 0, tokens_cache_write: 0, runs: 0 };
    row.cost_usd = Math.round((row.cost_usd + line.usd) * 1e6) / 1e6;
    row.cost_eur = Math.round(row.cost_usd * FX_EUR * 1e6) / 1e6;
    row.runs = (row.runs ?? 0) + 1;
    // A model line reads and writes tokens in proportion to its cost; a tool call spends none.
    const read = line.kind === "model" ? Math.round(line.usd * 40_000) : 0;
    row.tokens_in = (row.tokens_in ?? 0) + read;
    row.tokens_out = (row.tokens_out ?? 0) + Math.round(read / 10);
    row.tokens_cached = (row.tokens_cached ?? 0) + Math.round(read * 0.4);
    row.tokens_cache_write = (row.tokens_cache_write ?? 0) + Math.round(read * 0.1);
    rows.set(k, row);
  }
  const list = [...rows.values()].sort((a, b) => a.key.localeCompare(b.key));
  return {
    group_by: group,
    currency: "EUR",
    rows: list,
    total: {
      cost_usd: Math.round(list.reduce((s, r) => s + r.cost_usd, 0) * 1e6) / 1e6,
      cost_eur: Math.round(list.reduce((s, r) => s + r.cost_eur, 0) * 1e6) / 1e6,
      budget_usd: 150,
      tokens_in: list.reduce((s, r) => s + (r.tokens_in ?? 0), 0),
      tokens_out: list.reduce((s, r) => s + (r.tokens_out ?? 0), 0),
      tokens_cached: list.reduce((s, r) => s + (r.tokens_cached ?? 0), 0),
      tokens_cache_write: list.reduce((s, r) => s + (r.tokens_cache_write ?? 0), 0),
    },
  };
}

export const budgetAlerts: BudgetAlert[] = [
  { id: "ba1", scope: "project", subject: "billing-api", period: "day", period_key: now.toISOString().slice(0, 10), threshold: 80, spent_usd: 121.4, budget_usd: 150, status: "open", created_at: iso(35), can_acknowledge: true },
  { id: "ba2", scope: "agent", subject: "onboarding-coordinator", period: "day", period_key: now.toISOString().slice(0, 10), threshold: 100, spent_usd: 20.3, budget_usd: 20, status: "open", created_at: iso(12), can_acknowledge: true },
];

export const dora: DoraReport = {
  env: "prod",
  since: new Date(now.getTime() - 30 * 86_400_000).toISOString(),
  until: now.toISOString(),
  deployments: 23,
  deployment_frequency: { value: 0.77, unit: "per day", level: "high", sample: 23 },
  lead_time: { value: 9.4, unit: "hours (median)", level: "elite", sample: 23 },
  change_failure_rate: { value: 0.087, unit: "share of production releases", level: "high", sample: 23 },
  time_to_restore: { value: 1.6, unit: "hours (median)", level: "high", sample: 2 },
};

/** The cross-backend review of billing-api (S47-17): enough reviews on each side for a verdict. */
export const crossBackend: CrossBackendReport = {
  since: new Date(now.getTime() - 30 * 86_400_000).toISOString(),
  cross_backend_required: true,
  same_backend: { reviews: 8, caught: 2, catch_rate: 0.25, backends: ["claude-code"] },
  other_backend: { reviews: 12, caught: 6, catch_rate: 0.5, backends: ["codex"] },
  verdict: "cross review catches more",
  detail: "another backend finds something in 50% of the reviews, the same one in 25% (+25.0%).",
};

/** billing-api's health over eight weeks (ADR 0347): findings born and cancelled, then a digest lowers them. */
function mockHealthWeek(back: number): ProjectHealthWeek {
  const monday = new Date(now.getTime());
  monday.setUTCHours(0, 0, 0, 0);
  monday.setUTCDate(monday.getUTCDate() - ((monday.getUTCDay() + 6) % 7) - 7 * back);
  const end = new Date(monday.getTime() + 7 * 86_400_000);
  const thursday = new Date(monday.getTime() + 3 * 86_400_000);
  // The ISO week of a Monday is its Thursday's: 1 + the whole weeks since the 1st of January of that year.
  const january = Date.UTC(thursday.getUTCFullYear(), 0, 1);
  const number = 1 + Math.floor((thursday.getTime() - january) / (7 * 86_400_000));
  const findings = Math.max(1, 9 - back);
  const delivered = 3 + (back % 3);
  return {
    week: `${thursday.getUTCFullYear()}-W${String(number).padStart(2, "0")}`,
    start: monday.toISOString().slice(0, 10),
    end: end.toISOString().slice(0, 10),
    complete: back > 0,
    born: { finding: findings, digest: back < 3 ? 1 : 0, person: 3, automation: 1 },
    born_total: findings + 4 + (back < 3 ? 1 : 0),
    ended: { delivered, declined: 1, cancelled: Math.max(0, findings - 3) },
    open_at_end: 12 - back,
    spend_usd: 18 + 2 * findings,
    cost_per_delivered_usd: (18 + 2 * findings) / delivered,
    runs: 20 + 3 * findings,
    human_decisions: { total: 6 + findings, by_kind: { approval: 5 + findings, task: 1 }, per_delivered: (6 + findings) / delivered, people: back < 4 ? 2 : 1, top_person_share: back < 4 ? 0.7 : 1 },
    platform_decisions: back < 4 ? 2 : 0,
    lead_time: { median_hours: 20 + back * 3, p90_hours: 60 + back * 5, sample: delivered },
  };
}

export const projectHealth: ProjectHealth = {
  project: "northwind/billing-api",
  read_at: now.toISOString(),
  weeks: [7, 6, 5, 4, 3, 2, 1, 0].map(mockHealthWeek),
  overall: { ...mockHealthWeek(0), week: "all", born_total: 60, born: { finding: 36, digest: 3, person: 16, automation: 5 }, ended: { delivered: 30, declined: 6, cancelled: 18 }, cost_per_delivered_usd: 8.2, platform_decisions: 8, human_decisions: { total: 96, per_delivered: 3.2, people: 2, top_person_share: 0.82 } },
  withheld: 0,
  drift_threshold: 0.25,
  drift: [],
};

export const workflow: WorkflowDef = {
  name: "default-simple",
  version: 1,
  source: "template",
  checksum: "sha256:demo",
  is_active: true,
  yaml: `apiVersion: tranibor/v1
kind: Workflow
metadata: { name: default-simple, version: 1 }
actors:
  refiner: { type: agent, role: refine, model: "profile:standard" }
  owner: { type: human, group: product-owners, sla_hours: 24 }
  dev: { type: agent, role: implement, model: "profile:by_size" }
states:
  inbox: { display: To triage, kind: wait }
  ready: { display: Ready }
  done: { display: Done, terminal: true }
transitions:
  - { id: t-refine, from: inbox, to: ready, by: refiner }
  - { id: t-implement, from: ready, to: done, by: dev, gates: [scope_respected] }
`,
  json: {
    metadata: { name: "default-simple", version: 1 },
    actors: {
      refiner: { type: "agent", role: "refine", model: "profile:standard" },
      owner: { type: "human", group: "product-owners", sla_hours: 24 },
      dev: { type: "agent", role: "implement", model: "profile:by_size" },
    },
  } as unknown as WorkflowDef["json"],
};

/** What the API answers to the validation of the workflow above: the map of `default-simple`, and its
 * process view. The `default` edges leave every agent state: the map says them once. */
export const workflowValidation: WorkflowValidation = {
  valid: true,
  errors: [],
  warnings: [],
  graph: {
    nodes: [
      { id: "inbox", display: "To triage", kind: "wait", lane: "agent" },
      { id: "ready", display: "Ready", kind: "normal", lane: "agent" },
      { id: "needs_human", display: "Needs a human", kind: "wait", lane: "human" },
      { id: "done", display: "Done", kind: "normal", terminal: true, lane: "terminal" },
    ],
    edges: [
      { id: "t-refine", from: "inbox", to: "ready", kind: "nominal", label: "t-refine", actor: "refiner", gates: [] },
      { id: "t-implement", from: "ready", to: "done", kind: "nominal", label: "t-implement", actor: "dev", gates: ["scope_respected"] },
      // An escalation: the map only shows it around its state, or on request.
      { id: "ready->needs_human:escalate:when retries run out", from: "ready", to: "needs_human", kind: "escalate", label: "when retries run out" },
      { id: "inbox->needs_human:default:question", from: "inbox", to: "needs_human", kind: "default", label: "question" },
      { id: "ready->needs_human:default:question", from: "ready", to: "needs_human", kind: "default", label: "question" },
      { id: "ready->needs_human:default:budget", from: "ready", to: "needs_human", kind: "default", label: "budget exceeded" },
    ],
  },
  process: [
    {
      id: "t-refine",
      from: "inbox",
      from_display: "To triage",
      to: "ready",
      to_display: "Ready",
      actor: "refiner",
      actor_type: "agent",
      who: "the agent `refiner` (role refine, model profile:standard)",
      outputs: ["spec_markdown"],
      gates: [],
      on_fail: null,
      on_reject: null,
      timeout_hours: null,
      sentence: "From “To triage”, the agent `refiner` (role refine, model profile:standard) moves the item to “Ready” once it produced `spec_markdown`.",
    },
    {
      id: "t-implement",
      from: "ready",
      from_display: "Ready",
      to: "done",
      to_display: "Done",
      actor: "dev",
      actor_type: "agent",
      who: "the agent `dev` (role implement, model profile:by_size)",
      outputs: [],
      gates: [{ name: "scope_respected", summary: "the agent stayed within its allowed paths" }],
      on_fail: "On failure it retries up to 2 time(s) from “Ready”, then goes to “Needs a human”.",
      on_reject: null,
      timeout_hours: 72,
      sentence: "From “Ready”, the agent `dev` (role implement, model profile:by_size) moves the item to “Done” once the agent stayed within its allowed paths. It times out after 72 h.",
    },
  ],
};

/** The demo project's workflows: the default, and an incident flow routed by label. */
export const workflowSummaries: WorkflowSummary[] = [
  { name: "default-simple", version: 1, is_default: true, open_items: 2, created_by: "lea@acme.dev", updated_at: iso(60 * 24 * 3) },
  { name: "hotfix", version: 2, is_default: false, open_items: 0, created_by: "marc@acme.dev", updated_at: iso(60 * 5) },
];

/** The demo project's applications (ADR 0131): none until one is created on the page. */
const mockMachineAccounts: MachineAccount[] = [];

export const workflowRouting: WorkflowRouting = {
  default: "default-simple",
  rules: [{ when: { labels_any: ["incident"], labels_all: [], item_type: null }, workflow: "hotfix" }],
  strategy: "labels",
  hints: {},
  min_confidence: null,
};

const requirement = (capability: string, reason: string) => ({ capability, reasons: [reason] });

/** The workflow catalogue (ADR 0111): core, a template's, a plugin's with an agent nobody provides, a shared one. */
export const workflowCatalogue: WorkflowCatalogueEntry[] = [
  {
    source: "core",
    name: "default-request",
    version: 1,
    title: "default-request",
    summary: "Brief → human approval → deliverable → human acceptance. Needs no repository.",
    tags: [],
    requires: [
      requirement("tracker", "work items live in a tracker: the internal one unless you connect another"),
      requirement("runtime", "default-request: the agent assistant runs somewhere"),
      requirement("gateway", "default-request: the agent assistant calls models"),
    ],
    needs_workspace: false,
    groups: ["product-owners"],
    agents: [],
    yaml: workflow.yaml,
  },
  {
    source: "core",
    name: "default-simple",
    version: 1,
    title: "default-simple",
    summary: "Refinement → human approval → implementation → verification → PR → merge.",
    tags: [],
    requires: [
      requirement("tracker", "work items live in a tracker: the internal one unless you connect another"),
      requirement("scm", "default-simple: the agent dev (implement) works in a repository"),
      requirement("cd", "default-simple: the state deployed_prod is production"),
    ],
    needs_workspace: true,
    groups: ["product-owners", "release-captains"],
    agents: [],
    yaml: workflow.yaml,
  },
  {
    source: "template:joiners-leavers",
    name: "onboarding",
    version: 1,
    title: "Onboarding",
    summary: "A joiner's accounts, equipment and access, planned by an agent and approved by HR.",
    tags: ["hr"],
    requires: [requirement("tracker", "work items live in a tracker: the internal one unless you connect another")],
    needs_workspace: false,
    groups: ["hr"],
    agents: [{ actor: "coordinator", slug: "onboarding-coordinator", version: null, resolution: "org", plugin: null, display_name: "Onboarding coordinator" }],
    yaml: workflow.yaml,
  },
  {
    source: "plugin:servicenow",
    name: "incident-intake",
    version: 1,
    title: "Incident intake",
    summary: "An incident from ServiceNow, triaged by an agent, routed to its team.",
    tags: ["itsm"],
    requires: [requirement("tracker", "work items live in a tracker: the internal one unless you connect another")],
    needs_workspace: false,
    groups: ["service-desk"],
    agents: [{ actor: "triager", slug: "snow-triager", version: null, resolution: "unresolved", plugin: null, display_name: null }],
    yaml: workflow.yaml,
  },
];

/** The incident flow: its requests carry fields, which the form deduces from `inputs`. */
export const hotfix: WorkflowDef = {
  ...workflow,
  name: "hotfix",
  version: 2,
  is_default: false,
  json: {
    metadata: {
      name: "hotfix",
      version: 2,
      inputs: {
        type: "object",
        required: ["incident_id", "severity"],
        properties: {
          incident_id: { type: "string", title: "incident id" },
          severity: { type: "string", enum: ["sev1", "sev2", "sev3"] },
          detected_on: { type: "string", format: "date", title: "detected on" },
        },
      },
    },
    // Served over the A2A door (ADR 0078): the Integrations page's A2A steps show it as a skill (S62-11).
    a2a: {
      skill: "open-incident",
      description: "Open an incident and ship its fix.",
      input_modes: ["text/plain", "application/json"],
    },
  } as unknown as WorkflowDef["json"],
};

/**
 * A workflow of eighteen states (S21-07): thirteen on the nominal path, five beside it (scoping redone,
 * answers to the review, CI fix, human intervention, abandonment). It is the size at which the old
 * map no longer fitted: it must read without zooming. Its deployments are the release train's, as in a version
 * published before the train was removed (ADR 0302): a stored map still draws them.
 */
const LONG_STATES: [string, string, string][] = [
  ["inbox", "To triage", "agent"],
  ["triaged", "Triaged", "agent"],
  ["awaiting_spec_approval", "Spec to approve", "human"],
  ["planning", "Planning", "agent"],
  ["ready", "Ready", "agent"],
  ["in_progress", "In progress", "agent"],
  ["verifying", "Verifying", "agent"],
  ["agent_review", "Agent review", "system"],
  ["pr_open", "PR open", "system"],
  ["merged", "Merged", "train"],
  ["deployed_staging", "In staging", "train"],
  ["deployed_prod", "In production", "agent"],
  ["verified_prod", "Verified in production", "terminal"],
  ["refining", "Refining", "agent"],
  ["addressing_review", "Addressing the review", "agent"],
  ["fixing_ci", "Fixing CI", "system"],
  ["needs_human", "Needs a human", "human"],
  ["abandoned", "Abandoned", "terminal"],
];
const nominale = (id: string, from: string, to: string, actor: string | null, gates: string[] = [], via: string | null = null) => ({
  id, from, to, kind: "nominal", label: actor ?? via ?? "", wildcard: false, actor, gates, via, timeout_hours: null,
});
const issue = (from: string, to: string, kind: string, label: string) => ({ id: `${from}->${to}:${kind}:${label}`, from, to, kind, label, wildcard: false, gates: [] });
export const releaseFullValidation: WorkflowValidation = {
  valid: true,
  errors: [],
  warnings: [],
  graph: {
    nodes: LONG_STATES.map(([id, display, lane]) => ({ id, display, lane, kind: lane === "terminal" ? "terminal" : "work", terminal: lane === "terminal" })),
    edges: [
      nominale("t-triage", "inbox", "triaged", "sorter"),
      nominale("t-refine", "triaged", "awaiting_spec_approval", "refiner"),
      nominale("t-approve-spec", "awaiting_spec_approval", "planning", "owner"),
      issue("awaiting_spec_approval", "refining", "reject", "if rejected"),
      nominale("t-refine-again", "refining", "awaiting_spec_approval", "refiner"),
      nominale("t-plan", "planning", "ready", "planner"),
      nominale("t-implement", "ready", "in_progress", "dev", ["scope_respected", "no_secrets", "diff_size_max"]),
      issue("ready", "ready", "retry", "on failure (≤3)"),
      issue("ready", "needs_human", "escalate", "when retries run out"),
      nominale("t-verify", "in_progress", "verifying", "checker", ["evidence_present", "coverage_delta_min"]),
      nominale("t-agent-review", "verifying", "agent_review", "reviewer"),
      issue("verifying", "addressing_review", "retry", "on changes requested"),
      nominale("t-address-review", "addressing_review", "verifying", "responder"),
      nominale("t-open-pr", "agent_review", "pr_open", "ci", ["evidence_present", "scope_respected"]),
      nominale("t-fix-ci", "pr_open", "fixing_ci", "fixer"),
      nominale("t-back-to-pr", "fixing_ci", "pr_open", "ci"),
      nominale("t-merge", "pr_open", "merged", "ci", ["ci_green", "review_approved", "scans_ok", "provenance_signed"]),
      nominale("t-deploy-staging", "merged", "deployed_staging", null, [], "release_train"),
      nominale("t-deploy-prod", "deployed_staging", "deployed_prod", null, [], "release_train"),
      nominale("t-verify-prod", "deployed_prod", "verified_prod", "sentinel"),
      nominale("t-human-review", "needs_human", "in_progress", "maintainer"),
      issue("needs_human", "abandoned", "reject", "if rejected"),
      issue("inbox", "needs_human", "default", "question"),
      issue("ready", "needs_human", "default", "question"),
    ],
  },
  process: [],
};
/**
 * The `dev-complex` template as a project's workflow (S39-13): the map and the process view are the
 * ones the API renders (`dev-complex.json`, written by `to_graph` and `to_process`). It is not in
 * `workflowSummaries`: other pages count the project's workflows.
 */
export const devComplexValidation = {
  valid: true,
  errors: [],
  warnings: [],
  graph: devComplex.graph,
  process: devComplex.process,
} as unknown as WorkflowValidation;
const devComplexDef: WorkflowDef = {
  ...workflow,
  name: "dev-complex",
  version: 1,
  is_default: false,
  yaml: "apiVersion: tranibor/v1\nkind: Workflow\nmetadata: { name: dev-complex, version: 1 }\nstates: {}\n",
  json: { metadata: { name: "dev-complex", version: 1 }, initial: devComplex.initial, actors: {} } as unknown as WorkflowDef["json"],
};

/** The registry agents the demo organisation has installed: everything `dev-complex` names. */
const AGENTS_INSTALLES = new Set(
  (devComplex.process as { agent?: string | null }[]).map((s) => (s.agent ?? "").split("@")[0]).filter(Boolean),
);

/** `GET /projects/{id}/agent-resolution`: the installed ones resolve to v1, the others are in the catalogue. */
function resolutionDemo(path: string): unknown[] {
  const refs = new URLSearchParams(path.split("?")[1] ?? "").getAll("ref");
  return refs.map((ref) => {
    const slug = ref.split("@")[0]!;
    const title = slug.replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase());
    return AGENTS_INSTALLES.has(slug)
      ? { ref, slug, status: "resolved", version: Number(ref.split("@")[1] ?? 1), pinned: false, display_name: title, lifecycle: "active", in_catalogue: true, reason: null }
      : { ref, slug, status: "not_installed", version: null, pinned: false, display_name: null, lifecycle: null, in_catalogue: true, reason: `agent \`${slug}\` does not exist in the project's organisation` };
  });
}

/** `GET /projects/{id}/builtin-agent`: what the role's built-in agent runs, as the API would say it. */
export function builtinAgentDemo(path: string): BuiltinAgent {
  const query = new URLSearchParams(path.split("?")[1] ?? "");
  const role = query.get("role") ?? "implement";
  const model = query.get("model") ?? "profile:by_size";
  const playbook = query.get("playbook") ?? role;
  const choice = (size: string | null, profile: string, factor = 1) => ({
    size,
    profile,
    litellm_model: `platform/${profile}`,
    provider_model: profile === "strong" ? "anthropic/claude-opus-5-5" : "anthropic/claude-sonnet-5-5",
    turns_factor: factor,
    error: null,
    warnings: [],
  });
  return {
    role,
    playbook,
    playbook_origin: "package",
    instructions: `You carry the ${role} role.\n\n## Work item\n**<work item key>** — <work item title>\n\n## Invariants\n- Write \`.tranibor/result.json\`.`,
    instructions_error: null,
    instructions_template: `You carry the ${role} role.\n\n## Work item\n**{{ ticket.get('key', '') }}** — {{ ticket.get('title', '') }}\n`,
    model,
    models:
      model === "profile:by_size"
        ? [choice("S", "standard"), choice("M", "standard"), choice("L", "strong"), choice("XL", "strong", 1.5)]
        : [choice(null, model.replace(/^profile:/, ""))],
    backend: query.get("backend") ?? "claude-code",
    backend_source: query.get("backend") ? "actor" : "project",
    max_turns: Number(query.get("max_turns") ?? 80),
    max_minutes: Number(query.get("max_minutes") ?? 60),
    limits_source: query.get("max_turns") || query.get("max_minutes") ? "actor" : "policy",
    memory: ["project:shared (write)"],
    mcp_servers: [
      {
        name: "tranibor",
        description: "The platform's tools; every write goes through the internal API",
        tools: ["validate_result", "report_finding", "request_scope_change", "ask_human", "get_ticket", "search_memory"],
      },
      { name: "memory", description: "The project's shared memory (Ecphoria)", tools: [] },
    ],
  };
}

const releaseFull: WorkflowDef = {
  ...workflow,
  name: "release-full",
  version: 1,
  is_default: false,
  yaml: "apiVersion: tranibor/v1\nkind: Workflow\nmetadata: { name: release-full, version: 1 }\nstates: {}\n",
  json: { metadata: { name: "release-full", version: 1 }, initial: "inbox", actors: { owner: { type: "human", group: "product-owners", sla_hours: 24 } } } as unknown as WorkflowDef["json"],
};

/** Two versions: v2, active, adds a guarantee to the move into review. */
export const workflowVersions: WorkflowDef[] = [
  {
    ...workflow,
    version: 2,
    is_active: true,
    checksum: "sha256:v2demo",
    created_by: "marc@acme.dev",
    created_at: iso(60 * 5),
    yaml: workflow.yaml.replace("gates: [scope_respected]", "gates: [scope_respected, ci_green]"),
  },
  { ...workflow, version: 1, is_active: false, created_by: "lea@acme.dev", created_at: iso(60 * 24 * 3) },
];

/** A section that an extension would declare (ADR 0032): the SCIM example of the contract. */
export const sectionScim = {
  id: "scim",
  title: "SCIM provisioning",
  description: "Your identity provider creates and removes members through SCIM.",
  scope: "organisation",
  permission: "member:manage",
  blocks: [
    {
      kind: "form",
      title: "settings",
      schema: {
        type: "object",
        properties: {
          enabled: { type: "boolean", title: "accept SCIM requests" },
          default_role: { type: "string", enum: ["viewer", "contributor"], title: "role of a provisioned member" },
        },
      },
      read: "/orgs/{org}/scim/settings",
      write: "/orgs/{org}/scim/settings",
    },
    {
      kind: "table",
      title: "tokens",
      list: "/orgs/{org}/scim/tokens",
      columns: [
        { key: "name", label: "name" },
        { key: "created_at", label: "created", format: "date" },
      ],
      row_actions: [
        {
          kind: "action",
          label: "revoke",
          path: "/orgs/{org}/scim/tokens/{id}",
          method: "DELETE",
          confirm: "The identity provider stops provisioning with this token.",
          danger: true,
        },
      ],
    },
    {
      kind: "secret_once",
      label: "create a token",
      path: "/orgs/{org}/scim/tokens",
      secret_field: "token",
      params: { type: "object", required: ["name"], properties: { name: { type: "string" } } },
    },
  ],
};
/** An identity section an edition declares (icon `fingerprint`): single sign-on forms and SCIM tokens (OR-1209-identity). */
export const sectionIdentity = {
  id: "ee-identity",
  title: "Single sign-on and provisioning",
  icon: "fingerprint",
  description:
    "SAML metadata is served at /api/v1/saml/<slug>/metadata and the sign-in link at /login?org=<slug>. SAML and OIDC exclude each other.",
  scope: "organisation",
  permission: "member:manage",
  blocks: [
    {
      kind: "form",
      title: "SAML",
      description: "Your identity provider signs your people in with SAML 2.0.",
      schema: {
        type: "object",
        required: ["idp_entity_id", "idp_sso_url", "idp_certificate"],
        properties: {
          idp_entity_id: { type: "string", title: "IdP entity id" },
          idp_sso_url: { type: "string", format: "uri", title: "IdP sign-on URL" },
          idp_certificate: { type: "string", format: "multiline", title: "IdP certificate" },
          group_map: { type: "object", additionalProperties: { type: "string" }, title: "IdP group to role group" },
        },
      },
      read: "/orgs/{org}/saml",
      write: "/orgs/{org}/saml",
      facts: [
        { key: "sp_entity_id", label: "SP entity ID (audience)", format: "url" },
        { key: "acs_url", label: "ACS URL", description: "Register it at the identity provider.", format: "url" },
      ],
      excludes: ["OIDC"],
    },
    {
      kind: "form",
      title: "OIDC",
      description: "Your identity provider signs your people in with OpenID Connect.",
      schema: {
        type: "object",
        required: ["issuer", "client_id"],
        properties: {
          issuer: { type: "string", format: "uri", title: "Issuer" },
          client_id: { type: "string", title: "Client ID" },
          client_secret: { type: "string", format: "password", title: "Client secret" },
          email_domains: { type: "array", items: { type: "string" }, title: "E-mail domains" },
        },
      },
      read: "/orgs/{org}/oidc",
      write: "/orgs/{org}/oidc",
      facts: [
        { key: "redirect_uri", label: "Redirect URI", description: "Register it at the provider.", format: "url" },
        { key: "sign_in_link", label: "Sign-in link", description: "Give it to the members.", format: "url" },
        { key: "client_secret_state", label: "Client secret", format: "state" },
      ],
      excludes: ["SAML"],
    },
    {
      kind: "table",
      title: "SCIM tokens",
      list: "/orgs/{org}/scim/tokens",
      columns: [
        { key: "name", label: "name" },
        { key: "created_at", label: "created", format: "date" },
      ],
    },
    {
      kind: "secret_once",
      label: "create a SCIM token",
      path: "/orgs/{org}/scim/tokens",
      secret_field: "token",
      params: { type: "object", required: ["name"], properties: { name: { type: "string" } } },
    },
  ],
};
/** One screen, two levels (S42-02): an organisation form, and a block only a platform administrator sees. */
export const sectionAcmeLayered = {
  id: "acme-layered",
  title: "Acme layered",
  description: "One screen for what this organisation sets and what the whole instance sets.",
  scope: "organisation",
  permission: "member:manage",
  blocks: [
    {
      kind: "form",
      title: "This organisation",
      description: "Applies to Acme only.",
      schema: {
        type: "object",
        properties: {
          accent: { type: "string", title: "accent colour" },
          logo: {
            type: "string",
            format: "asset",
            title: "logo",
            description: "PNG or SVG, 256 KiB at most.",
            "x-upload": "/orgs/{org}/acme/branding/files",
            "x-accept": ["image/png", "image/svg+xml"],
            "x-max-bytes": 262144,
            // What describes and serves the file in place (S95-21): the demo answers both.
            "x-details": "/orgs/{org}/acme/branding/files/{ref}/details",
            "x-download": "/orgs/{org}/acme/branding/files/{ref}",
          },
        },
      },
      read: "/orgs/{org}/scim/settings",
      write: "/orgs/{org}/scim/settings",
    },
    {
      kind: "form",
      title: "The whole instance",
      description: "Applies to every organisation of this instance; needs platform administration.",
      permission: "platform:admin",
      schema: { type: "object", properties: { product_name: { type: "string", title: "product name" } } },
      read: "/orgs/{org}/scim/settings",
      write: "/orgs/{org}/scim/settings",
    },
  ],
};
const INLINE_STATE = /^( {2}([\w-]+): \{ display: )([^,}]+?)(\s*[,}])/gm;

/**
 * A simulated graft (S16-11): the mock can change a state's label, and leaves the rest of the
 * text as it is. Like the API, it returns the text, the diff, the re-read map and the gesture's inverse.
 */
function editionSimulee(yaml: string, operations: WorkflowOperation[]): WorkflowEditResult {
  let yamlText = yaml;
  const inverse: WorkflowOperation[] = [];
  for (const op of operations) {
    if (op.op !== "set_state" || op.field !== "display") continue;
    yamlText = yamlText.replace(INLINE_STATE, (match, start: string, wfName: string, previous: string, end: string) => {
      if (wfName !== op.name) return match;
      inverse.unshift({ op: "set_state", name: wfName, field: "display", value: previous });
      return `${start}${String(op.value)}${end}`;
    });
  }
  const libelles = new Map([...yamlText.matchAll(INLINE_STATE)].map((m) => [m[2], m[3]]));
  const avant = yaml.split("\n");
  const afterLines = yamlText.split("\n");
  const changees = avant.flatMap((match, index) => (match === afterLines[index] ? [] : [`-${match}`, `+${afterLines[index]}`]));
  const workflowMap = workflowValidation.graph ?? { nodes: [], edges: [] };
  return {
    ...workflowValidation,
    graph: { ...workflowMap, nodes: workflowMap.nodes.map((n) => ({ ...n, display: libelles.get(n.id) ?? n.display })) },
    process: workflowValidation.process?.map((step) => ({
      ...step,
      from_display: libelles.get(step.from) ?? step.from_display,
      to_display: libelles.get(step.to) ?? step.to_display,
    })),
    yaml: yamlText,
    diff: changees.length ? `--- workflow.yaml\n+++ workflow.yaml\n${changees.join("\n")}\n` : "",
    inverse,
    notices: [],
  };
}

/** The demo registry (ADR 0033): an internal agent that carries a skill, and a Claude Code. */
/** Atlassian's real card, summarised (S39-08): one agent, two skills, OAuth with Dynamic Client Registration. */
export const rovoDiscovery: RemoteAgentDiscovery = {
  card: {
    name: "Atlassian Rovo",
    description: "Chat with Rovo, Atlassian's AI teammate that helps you get things done across all your work tools.",
    endpoint: "https://a2a.atlassian.com/v1/rovo",
    host: "a2a.atlassian.com",
    protocol_version: "0.3.0",
    digest: `sha256:${"4f9c1e7a2b6d".repeat(5)}d8c3`.slice(0, 71),
    skills: [
      { id: "work-in-jira", name: "Work in Jira", description: "Get Jira context and update work items." },
      { id: "work-in-confluence", name: "Work in Confluence", description: "Find answers and create pages." },
    ],
    auth_types: ["oauth2_authorization_code"],
    scopes: ["read:me", "offline_access", "full_access:chat:rovo"],
    streaming: true,
    dcr_available: true,
  },
  proposed: {
    slug: "atlassian-rovo",
    kind: "remote",
    display_name: "Atlassian Rovo",
    description: "Chat with Rovo, Atlassian's AI teammate.",
    lifecycle: "draft",
    spec: { runtime: { kind: "a2a", card_url: "https://a2a.atlassian.com/.well-known/agent.json", credential: "atlassian-rovo" } },
  },
  credentials: ["atlassian-rovo"],
  domains: ["a2a.atlassian.com"],
};

export const remoteCredentials: RemoteCredential[] = [
  {
    name: "atlassian-rovo",
    type: "oauth2_authorization_code",
    status: "connected",
    authorised_as: "tranibor-bot@acme.dev",
    scopes: ["read:me", "offline_access", "full_access:chat:rovo"],
    card_url: "https://a2a.atlassian.com/.well-known/agent.json",
    host: "a2a.atlassian.com",
    created_by: "lea@acme.dev",
    last_refresh_at: iso(25),
  },
  {
    name: "partner-agent",
    type: "oauth2_authorization_code",
    status: "pending",
    scopes: ["chat"],
    card_url: "https://agent.partner.example/.well-known/agent.json",
    host: "agent.partner.example",
    created_by: "lea@acme.dev",
  },
];

export const agents: Agent[] = [
  {
    slug: "rovo",
    kind: "remote",
    display_name: "Atlassian Rovo",
    description: "Answers from the team's Jira and Confluence, as the dedicated Atlassian account.",
    status: "active",
    owner: "lea@acme.dev",
    latest_version: 1,
    created_at: iso(60 * 24 * 3),
    versions: [
      {
        version: 1,
        spec: {
          instructions: "Answer about the work item, in two paragraphs at most.",
          runtime: {
            kind: "a2a",
            card_url: "https://a2a.atlassian.com/.well-known/agent.json",
            skill: "work-in-jira",
            credential: "atlassian-rovo",
            timeout_minutes: 10,
            declared_cost: { per_task_usd: 0.05, per_minute_usd: 0 },
            input: "text",
            pinned_card: {
              url: "https://a2a.atlassian.com/v1/rovo",
              protocol_version: "0.3.0",
              digest: rovoDiscovery.card.digest,
              skills: ["work-in-jira", "work-in-confluence"],
            },
          },
        },
        checksum: "sha256:77aa00bb11cc22dd33ee44ff55aa66bb",
        created_by: "lea@acme.dev",
        created_at: iso(60 * 24 * 3),
      },
    ],
  },
  {
    slug: "onboarding-coordinator",
    kind: "internal",
    display_name: "Onboarding coordinator",
    description: "Prepares a joiner's access plan and follows each step up to the badge.",
    tags: ["onboarding", "hr"],
    status: "active",
    owner: "lea@acme.dev",
    latest_version: 2,
    scope: "org",
    can: { publish: true, manage: true, pin: true, fork_scopes: ["org", "project", "personal"] },
    created_at: iso(60 * 24 * 9),
    versions: [
      {
        version: 2,
        spec: {
          instructions: "You prepare a joiner's access plan: accounts, groups, laptop, badge.\nCite the access profile you chose.",
          model: "profile:standard",
          limits: { max_turns: 40, max_minutes: 20 },
          budget: { run_usd: 1.5, daily_usd: 5 },
          skills: [{ slug: "onboarding-procedure", version: 1 }],
          mcp_servers: [],
          memories: [
            { scope: "global", slug: "security-lessons", mode: "read" },
            { scope: "project", slug: "shared", mode: "write" },
          ],
          network: { domains: ["pypi.org", "api.github.com"], per_host_per_minute: 10 },
          // The version's own guardrails (they hold in every project; the project's access adds to them).
          permissions: { deny: ["shell(rm -rf*)"], ask: ["mcp:*/create_account"], default: "ask" },
          content: { injection: "block", pii: { mode: "mask", types: ["email"] } },
        },
        checksum: "sha256:9c1d0f4e2b7a6c3d5e8f1a2b3c4d5e6f",
        created_by: "lea@acme.dev",
        created_at: iso(60 * 24 * 2),
        message: "Cite the access profile and add the laptop step",
      },
      {
        version: 1,
        spec: { instructions: "You prepare a joiner's access plan.", model: "profile:standard" },
        checksum: "sha256:1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d",
        created_by: "lea@acme.dev",
        created_at: iso(60 * 24 * 9),
      },
    ],
  },
  {
    slug: "leas-claude-code",
    kind: "external",
    display_name: "Léa's Claude Code",
    status: "active",
    owner: "lea@acme.dev",
    latest_version: 1,
    created_at: iso(60 * 24),
    versions: [
      {
        version: 1,
        spec: { mcp_servers: [{ connector: "tranibor", tools: ["list_*", "search_*", "get_*", "create_work_item"] }] },
        checksum: "sha256:5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b",
        created_by: "lea@acme.dev",
        created_at: iso(60 * 24),
      },
    ],
  },
  // One agent per scope (S39-09, ADR 0061). The `can` and the reason are the server's: the console shows them as they are.
  {
    slug: "developer",
    kind: "internal",
    display_name: "Developer",
    description: "Implements the specification inside the allowed paths, test first.",
    tags: ["implementation", "coding", "software"],
    status: "active",
    owner: null,
    latest_version: 2,
    scope: "platform",
    project: null,
    can: { publish: false, manage: false, pin: true, fork_scopes: ["project", "personal"] },
    cannot_reason: "This is a common agent of the platform's catalogue: only an organisation admin changes it. Fork it into your project to change a copy.",
    versions: [
      {
        version: 2,
        spec: {
          instructions: "Implement the specification, test first.\nSmall conventional commits.",
          model: "profile:by_size",
          // Closed on every source: it works with its coding agent's own tools (files, shell, git).
          tools: { web: [], scripts: "off", catalogue: [], extensions: [] },
          skills: [],
          mcp_servers: [],
          knowledge: [{ slug: "architecture-framework" }],
          memories: [{ scope: "project", slug: "shared", mode: "write" }],
          limits: { max_turns: 120, max_minutes: 90 },
          budget: { run_usd: 12 },
        },
        checksum: "sha256:2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a",
        created_by: "catalogue:developer@2",
        created_at: iso(60 * 24 * 3),
      },
      {
        version: 1,
        spec: { instructions: "Implement the specification.", model: "profile:standard" },
        checksum: "sha256:1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b",
        created_by: "catalogue:developer@1",
        created_at: iso(60 * 24 * 20),
      },
    ],
  },
  {
    slug: "architect",
    kind: "internal",
    display_name: "Architect",
    description: "Writes one architecture decision record in MADR 4 format from the study's research, and marks it accepted once people approve it.",
    tags: ["madr", "architecture", "design"],
    status: "active",
    owner: null,
    latest_version: 3,
    scope: "platform",
    project: null,
    can: { publish: true, manage: true, pin: true, fork_scopes: ["org", "project", "personal"] },
    cannot_reason: null,
    created_at: iso(60 * 24 * 30),
    versions: [
      {
        version: 3,
        spec: {
          instructions: "You write ONE architecture decision record that answers the study's question.\nFollow MADR 4; cite the enterprise framework when a knowledge base holds it.\nOnce people approve it, mark it accepted.",
          model: "profile:standard",
          limits: { max_turns: 30, max_minutes: 20 },
          budget: { run_usd: 2, daily_usd: 8 },
          skills: [{ slug: "madr-4", version: 1 }],
          mcp_servers: [],
        },
        checksum: "sha256:3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d",
        created_by: "augustin@acme.dev",
        created_at: iso(60 * 24),
        message: "Tighten the run budget and ask for the acceptance step",
      },
      {
        version: 2,
        spec: {
          instructions: "You write ONE architecture decision record that answers the study's question.\nFollow MADR 4; cite the enterprise framework when a knowledge base holds it.",
          model: "profile:standard",
          limits: { max_turns: 30, max_minutes: 20 },
          skills: [{ slug: "madr-4", version: 1 }],
        },
        checksum: "sha256:2d2d2d2d2d2d2d2d2d2d2d2d2d2d2d2d",
        created_by: "catalogue:architect@2",
        created_at: iso(60 * 24 * 12),
        message: "Catalogue update to architect@2",
      },
      {
        version: 1,
        spec: { instructions: "You write ONE architecture decision record in MADR 4 format.", model: "profile:standard" },
        checksum: "sha256:1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d1d",
        created_by: "catalogue:architect@1",
        created_at: iso(60 * 24 * 30),
        message: "Installed from the catalogue (architect@1)",
        pinned_by: ["billing-api"],
      },
    ],
  },
  {
    slug: "developer-billing-api",
    kind: "internal",
    display_name: "Developer (billing-api)",
    description: "The common developer, forked into billing-api.",
    status: "active",
    owner: "lea@acme.dev",
    latest_version: 1,
    scope: "project",
    project: "billing-api",
    forked_from: { slug: "developer", version: 1, scope: "platform", latest_version: 2, behind: true, available: true },
    can: { publish: true, manage: true, pin: true, fork_scopes: ["project", "personal"] },
    cannot_reason: null,
    versions: [
      {
        version: 1,
        // The everyday model by its own name: the demo's data policy no longer admits it for this agent (S106-20).
        spec: { instructions: "Implement the specification.", model: "platform/standard" },
        checksum: "sha256:1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b1b",
        created_by: "lea@acme.dev",
        created_at: iso(60 * 24 * 5),
      },
    ],
  },
  {
    slug: "leas-scratchpad",
    kind: "internal",
    display_name: "Lea's scratchpad",
    description: "An experiment of Lea's: it never runs in a workflow.",
    status: "active",
    owner: "lea@acme.dev",
    latest_version: 1,
    scope: "personal",
    project: null,
    can: { publish: true, manage: true, pin: false, fork_scopes: ["project", "personal"] },
    cannot_reason: null,
    versions: [
      {
        version: 1,
        spec: { instructions: "Try ideas.", model: "profile:cheap" },
        checksum: "sha256:3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c",
        created_by: "lea@acme.dev",
        created_at: iso(60 * 24),
      },
    ],
  },
];

/** The platform's catalogue (ADR 0040): a few entries, one installed, the external clients. */
const catalogueEntryOf = (slug: string, display_name: string, role: string, summary: string, extra: Partial<AgentCatalogueEntry> = {}): AgentCatalogueEntry => ({
  slug, kind: "internal", display_name, role, summary, version: 1, skills: [], installed: false, installed_version: null,
  own_agent: false, update_available: false, offered: true, unavailable_reason: null, client: null, reach: null, ...extra,
});
export const agentCatalogue: AgentCatalogueEntry[] = [
  catalogueEntryOf("developer", "Developer", "implement", "Implements the specification inside the allowed paths, test first, small conventional commits.", { tags: ["implementation", "coding", "software"] }),
  catalogueEntryOf("tester", "Tester", "verify", "Runs the full checks, writes the missing tests for each acceptance criterion, never fixes application code.", { installed: true, installed_version: 1, tags: ["testing", "ci", "software"] }),
  catalogueEntryOf("reviewer", "Reviewer", "review", "Reviews the branch with fresh eyes and gives a verdict.", { installed: true, installed_version: 1, update_available: true, skills: ["madr-4"] }),
  catalogueEntryOf("architect", "Architect", "architect", "Writes one architecture decision record in MADR 4 format; once approved, marks it accepted.", { skills: ["madr-4"], tags: ["madr", "architecture", "design"] }),
  catalogueEntryOf("claude-code", "Claude Code", "external", "Claude Code acting through the MCP door, with its person's rights.", { kind: "external", client: "claude-code", reach: "always", tags: ["mcp-client", "ide"] }),
  catalogueEntryOf("chatgpt", "ChatGPT", "external", "ChatGPT acting through the MCP door, with its person's rights.", {
    kind: "external", client: "chatgpt", reach: "cloud", offered: false, unavailable_reason: "the MCP door does not accept OAuth (`global.mcp.oauth`); the console's public address is not https",
  }),
];

export const agentMetrics: AgentMetrics = {
  agent: "onboarding-coordinator",
  days: 30,
  runs: 14,
  succeeded: 12,
  failed: 2,
  success_rate: 12 / 14,
  cost_usd: 6.42,
  cost_by_kind: { model: 5.9, tool: 0.52 },
  by_project: [{ project: "billing-api", runs: 14, cost_usd: 6.42 }],
  spent_today_usd: 0.8,
  daily_budget_usd: 5,
};

/** The eval suite as the API plays it (S32-03), on a naive rendering: enough for the demo. */
function evalsOf(spec: AgentSpec, cases: AgentEvalCase[]): AgentEvalResult[] {
  return cases.map((c) => {
    const text = (spec.instructions ?? "")
      .replace(/\{\{\s*ticket\.title\s*\}\}/g, c.input?.title ?? "")
      .replace(/\{\{\s*ticket\.body\s*\}\}/g, c.input?.body ?? "");
    const missing = (c.must_contain ?? []).filter((m) => !text.includes(m));
    const forbidden = (c.must_not_contain ?? []).filter((f) => text.includes(f));
    return { name: c.name, passed: !missing.length && !forbidden.length, missing, forbidden, error: null };
  });
}

/** Refuse (409) a version that fails its suite: the published version's cases and its own. */
function evalGate(spec: AgentSpec, published?: AgentSpec): void {
  const failing = evalsOf(spec, [...(published?.evals ?? []), ...(spec.evals ?? [])]).filter((r) => !r.passed);
  if (failing.length) {
    throw new ApiError(409, {
      title: "Eval suite failed",
      detail: `${failing.length} case(s) of the agent's eval suite fail: the version is not published`,
      errors: failing.map((r) => ({ loc: ["evals", r.name], msg: (r.missing ?? []).map((m) => `missing “${m}”`).join("; ") })),
    });
  }
}

/** The trial run of the demo: it succeeds, for a few cents (S32-03). */
export const trialRun: Run = {
  ...runs[0]!,
  id: "trial-run-1",
  status: "succeeded",
  stage_role: "implement",
  transition_id: "trial",
  cost_usd: 0.04,
  result: { status: "done", summary: "Sorted: urgent — the checkout is down for every customer." } as Run["result"],
};

/** The turns of the trial conversations of the demo, by conversation (S91-28). */
const mockTrialTurns = new Map<string, AgentTrialTurn[]>();

/** The gateway's models and the agent backends, for the builder's pickers (S32-01). */
export const platformModels: GatewayModel[] = [
  { model_name: "platform/strong", litellm_model: "anthropic/claude-opus-5", provider: "anthropic", input_cost_per_1k: 0.015, output_cost_per_1k: 0.075 },
  { model_name: "platform/standard", litellm_model: "anthropic/claude-sonnet-5", provider: "anthropic", input_cost_per_1k: 0.003, output_cost_per_1k: 0.015 },
  { model_name: "platform/cheap", litellm_model: "anthropic/claude-haiku-4-5", provider: "anthropic", input_cost_per_1k: 0.0008, output_cost_per_1k: 0.004 },
];

/**
 * What an administrator sees of two catalogue entries beyond the gateway's prices (S106-18, ADR 0350): a platform
 * model whose facts an administrator attested (all three classes), and one that only the provider declares.
 */
const CATALOGUE_FACTS: Record<string, Partial<ModelCatalogue["entries"][number]>> = {
  "platform/strong": {
    tags: ["approved"],
    data_handling_override: { retention_days: 0, training_use: false, assurance: "contract", region: "EU" },
    data_handling: { retention_days: 0, training_use: false, hosting: "vendor", region: "EU", assurance: "contract" },
    data_handling_set_by: "administrator",
    allowed_classes: ["public", "internal", "secret"],
  },
};

/** Entries an aggregator's sync brought, all disabled (ADR 0350 §7): declared facts and free; no facts; withdrawn on a date. */
const CATALOGUE_EXTRA: ModelCatalogue["entries"] = [
  {
    id: "mc-agg-1",
    model_name: "openrouter/meta/llama-free",
    display_name: "Llama (free tier)",
    source: "gateway",
    enabled: false,
    provider_name: "openrouter",
    allowed_roles: [],
    usages: ["agent"],
    price_override: null,
    gateway: {
      provider: "meta",
      upstream_model: "openrouter/meta/llama-free",
      vendor: "meta",
      description: "A small open model on a shared free tier.",
      input_modalities: ["text"],
      output_modalities: ["text"],
      max_input_tokens: 128000,
      max_output_tokens: 8000,
      free: true,
      data_handling: { retention_days: 30, training_use: true, hosting: "aggregator", assurance: "declared" },
    },
    tags: [],
    data_handling: { retention_days: 30, training_use: true, hosting: "aggregator", assurance: "declared" },
    data_handling_set_by: "provider",
    allowed_classes: ["public"],
    last_seen_at: iso(30),
    missing_since: null,
    notes: "",
    updated_by: null,
  },
  {
    id: "mc-agg-2",
    // S106-43: not enabled, granted to one project.
    granted_projects: ["billing-api"],
    model_name: "openrouter/acme/bare-model",
    display_name: "Bare model",
    source: "gateway",
    enabled: false,
    provider_name: "openrouter",
    allowed_roles: [],
    usages: ["agent"],
    price_override: null,
    gateway: { provider: "acme", upstream_model: "openrouter/acme/bare-model" },
    tags: [],
    data_handling: null,
    data_handling_set_by: null,
    allowed_classes: [],
    last_seen_at: iso(30),
    missing_since: null,
    notes: "",
    updated_by: null,
  },
  {
    id: "mc-agg-3",
    model_name: "openrouter/openai/sunset-model",
    display_name: "Sunset model",
    source: "gateway",
    enabled: false,
    provider_name: "openrouter",
    allowed_roles: [],
    usages: ["agent"],
    price_override: null,
    gateway: {
      provider: "openai",
      upstream_model: "openrouter/openai/sunset-model",
      input_cost_per_1k: 0.001,
      output_cost_per_1k: 0.002,
      max_input_tokens: 32000,
      expires_at: "2027-03-01T00:00:00Z",
      data_handling: { hosting: "aggregator", assurance: "declared" },
    },
    tags: ["legacy"],
    data_handling: { hosting: "aggregator", assurance: "declared" },
    data_handling_set_by: "provider",
    allowed_classes: ["public", "internal"],
    last_seen_at: iso(30),
    missing_since: null,
    notes: "",
    updated_by: null,
  },
];

/**
 * The organisation's model catalogue (S39-07, ADR 0060), mutable for the length of the page: a model
 * disabled on `/admin/models` leaves the agent builder's picker, as it does against the API.
 */
export const modelCatalogue: ModelCatalogue = {
  mode: "open",
  gateway: { type: "openai-compatible", capabilities: ["list_models"] },
  tiers: { cheap: null, standard: null, strong: null, aux: null, embed: null, local: null },
  entries: [...platformModels.map((m, i): ModelCatalogue["entries"][number] => ({
    id: `mc-${i + 1}`,
    model_name: m.model_name,
    display_name: m.model_name,
    source: "gateway" as const,
    enabled: true,
    allowed_roles: [],
    usages: ["agent" as const],
    price_override: null,
    gateway: {
      provider: m.provider,
      upstream_model: m.litellm_model,
      // The strong model is an alias whose operator names the model behind it (S106-30).
      ...(m.model_name === "platform/strong" ? { provider_model: "anthropic/claude-opus-5-5" } : {}),
      input_cost_per_1k: m.input_cost_per_1k,
      output_cost_per_1k: m.output_cost_per_1k,
      max_input_tokens: 200000,
      supports_tool_calling: true,
      supports_vision: false,
      // The strong model is the one the demo gateway says reasons; it says nothing of the others.
      supports_reasoning: m.model_name === "platform/strong" ? true : null,
    },
    last_seen_at: iso(60),
    missing_since: null,
    notes: "",
    updated_by: null,
    ...(CATALOGUE_FACTS[m.model_name] ?? {}),
  })), ...CATALOGUE_EXTRA],
};

/** The rows whose text holds the query's `q`, as the server's `matches` reads it (ADR 0206). */
function searched<T>(rows: readonly T[], path: string, texts: (row: T) => (string | null | undefined)[]): T[] {
  const needle = (new URLSearchParams(path.split("?")[1] ?? "").get("q") ?? "").trim().toLowerCase();
  if (!needle) return [...rows];
  return rows.filter((row) => texts(row).some((text) => !!text && text.toLowerCase().includes(needle)));
}

/** What an agent may be given: the enabled entries, for the role and usage asked, searched and paged. */
export function usableModelsOf(path: string) {
  const query = new URLSearchParams(path.split("?")[1] ?? "");
  // S106-44: `include=all` adds the entries that are not enabled, and every model says its state.
  const rows = query.get("include") === "all" ? libraryModels(usableModelsAll(path), modelCatalogue, query.get("project")) : usableModelsAll(path);
  return pageOf(
    searched(rows, path, (m) => [m.model_name, m.display_name, m.provider, m.vendor, m.description]),
    query,
  );
}

function usableModelsAll(path: string): UsableModel[] {
  const query = new URLSearchParams(path.split("?")[1] ?? "");
  const role = query.get("role");
  const usage = query.get("usage") ?? "agent";
  // A grant admits the model in its project and nowhere else (ADR 0384).
  const project = query.get("project");
  return modelCatalogue.entries
    .filter((e) => (e.enabled || (!!project && priced(e) && !!e.granted_projects?.includes(project))) && (usage === "any" ? (e.usages ?? []).length > 0 : (e.usages ?? []).includes(usage as "agent")) && (!role || !(e.allowed_roles ?? []).length || (e.allowed_roles ?? []).includes(role)))
    .map((e): UsableModel => ({
      // The entries only an aggregator serves say the same facts once enabled or granted as before.
      ...(CATALOGUE_EXTRA.includes(e) ? entryAsModel(e) : {}),
      model_name: e.model_name,
      display_name: e.display_name,
      provider: e.gateway?.provider ?? "",
      upstream_model: e.gateway?.upstream_model ?? null,
      provider_model: e.gateway?.provider_model ?? null,
      input_cost_per_1k: e.price_override?.input_per_1k ?? e.gateway?.input_cost_per_1k ?? null,
      output_cost_per_1k: e.price_override?.output_per_1k ?? e.gateway?.output_cost_per_1k ?? null,
      priced_by: e.price_override ? ("override" as const) : e.gateway?.input_cost_per_1k != null ? ("gateway" as const) : ("none" as const),
      tiers: [],
      ...(!e.enabled ? { granted: true } : {}),
      ...(USABLE_FACTS[e.model_name] ?? {}),
      // `usage=any`: each model says what it is enabled for.
      ...(usage === "any" ? { usages: [...(e.usages ?? [])] } : {}),
    }))
    .concat(usage === "agent" ? USABLE_EXTRA : usage === "any" ? USABLE_EXTRA.map((m) => ({ ...m, usages: ["agent"] })) : [])
    .map((m) => withDataVerdict(m, project, query.get("agent")));
}

/**
 * Asked for a project (and an agent), each model carries the data policy's verdict (ADR 0351, S106-20). In the demo,
 * the billing-api agent reaches a connector called `hr-suite`, classified secret: the everyday model is cleared for
 * public and internal data only, so it is refused there, with the sentence the API would write. Without a project
 * the fields are absent, as in an API that was not asked for a context.
 */
function withDataVerdict(model: UsableModel, project: string | null, agent: string | null): UsableModel {
  // `off` (a fresh demo organisation's mode) says nothing, as the API does: the verdict is for `report` and `enforce`.
  if (!project || demoDataPolicyMode() === "off") return model;
  const granted = model.granted ? dataRefusal(model.display_name, model.allowed_classes, project) : null;
  if (granted) return { ...model, allowed: false, refusal: granted };
  if (model.model_name !== "platform/standard" || project !== "billing-api") return { ...model, allowed: true, refusal: null };
  const reached = agent
    ? `this agent reaches the connector "hr-suite", which is classified secret`
    : `the project's connector "hr-suite" is classified secret and every agent of the project may reach it`;
  return {
    ...model,
    allowed: false,
    refusal: `${model.display_name} is not allowed for secret data: ${reached}, and the model is cleared for public and internal data only. Allow it for secret data in the data classes, or lower the connector's class.`,
  };
}

/**
 * What the demo's gateway and data policy say of some models (S106-16, ADR 0350, ADR 0351): a vendor model under
 * contract (all three classes) and an aggregator's paid model (public and internal), each with the other states of
 * S106-17's page (unknown retention or training, on-premise hosting, nobody vouching, a terms link, tags). `platform/cheap` has none
 * of the facts, as a gateway that states nothing: the list says "not stated" and "not assessed yet" for it.
 */
const USABLE_FACTS: Record<string, Partial<UsableModel>> = {
  "platform/strong": {
    vendor: "anthropic",
    description: "The strongest model for long, careful work.",
    input_modalities: ["text", "image"],
    output_modalities: ["text"],
    max_input_tokens: 200000,
    max_output_tokens: 32000,
    supports_tool_calling: true,
    supports_vision: true,
    supports_reasoning: true,
    free: false,
    data_handling: { retention_days: 0, training_use: false, hosting: "vendor", region: "EU", assurance: "contract", terms_ref: "https://example.com/terms/strong" },
    tags: ["approved"],
    allowed_classes: ["public", "internal", "secret"],
  },
  "platform/standard": {
    vendor: "anthropic",
    provider_name: "Aggregator",
    description: "The everyday model.",
    input_modalities: ["text", "image"],
    output_modalities: ["text"],
    max_input_tokens: 200000,
    max_output_tokens: 16000,
    supports_tool_calling: true,
    supports_vision: true,
    free: false,
    data_handling: { retention_days: 30, training_use: false, hosting: "aggregator", assurance: "declared", terms_ref: "Master agreement, annex 3" },
    tags: ["everyday"],
    allowed_classes: ["public", "internal"],
  },
};

/** Two models only an aggregator serves: a free one whose facts are mostly unknown, and one that draws images. */
const USABLE_EXTRA: UsableModel[] = [
  {
    model_name: "aggregator/free-llama",
    display_name: "Llama (free tier)",
    provider: "meta",
    provider_name: "Aggregator",
    vendor: "meta",
    priced_by: "none",
    input_cost_per_1k: null,
    output_cost_per_1k: null,
    free: true,
    tiers: [],
    data_handling: { retention_days: null, training_use: null, hosting: "aggregator", region: null, assurance: "declared" },
    allowed_classes: ["public"],
  },
  {
    model_name: "aggregator/image-maker",
    display_name: "Image maker",
    provider: "google",
    provider_name: "Aggregator",
    vendor: "google",
    description: "Draws images from a text or an image.",
    input_modalities: ["text", "image"],
    output_modalities: ["image"],
    max_input_tokens: 32000,
    input_cost_per_1k: 0.0003,
    output_cost_per_1k: 0.03,
    priced_by: "gateway",
    free: false,
    tiers: [],
    data_handling: { retention_days: null, training_use: true, hosting: "vendor", assurance: null },
    allowed_classes: ["public"],
  },
];

/** The demo instance's GitHub App (S70-21): none yet, so the page shows the creation form. */
export const platformGitHubApp: GitHubAppRegistrationStatus = {
  source: "none",
  usable: false,
  blocked_by: null,
  suggested_name: "Tranibor tranibor.example.com",
  permissions: {
    contents: "write",
    issues: "write",
    pull_requests: "write",
    checks: "write",
    metadata: "read",
    organization_projects: "write",
    statuses: "read",
  },
  events: ["issues", "issue_comment", "projects_v2_item", "pull_request", "pull_request_review", "check_suite", "check_run"],
  webhook_url: "https://tranibor.example.com/api/v1/webhooks/github",
  callback_url: "https://tranibor.example.com/api/v1/github/setup",
  redirect_url: "https://tranibor.example.com/api/v1/github/manifest/callback",
};

export const platformBackends: AgentBackendInfo[] = [
  {
    name: "claude-code",
    enabled: true,
    version: "2.1.0",
    capabilities: ["mcp", "skills"],
    conformance: { passed: 24, total: 24, last_run_at: "2026-10-15T10:00:00Z", failures: [] },
  },
  {
    name: "codex",
    enabled: false,
    capabilities: ["mcp"],
    disabled_reason: "conformance below threshold",
    conformance: { passed: 18, total: 24, failures: ["structured_output"] },
  },
];

/** The images an operator named for agents written in code: names only, never references (ADR 0063). */
export const platformAgentImages: AgentImageInfo[] = [
  { name: "ticket-triager", digest_pinned: true },
  { name: "scratch-bench", digest_pinned: false },
];

/** One page of `rows` as the server returns it (ADR 0206): `limit` rows from the opaque `cursor` (here an offset). */
function pageInOrder<T>(rows: T[], path: string): { items: T[]; meta: { has_more: boolean; next_cursor: string | null } } {
  const search = new URLSearchParams(path.split("?")[1] ?? "");
  const limit = Math.min(200, Math.max(1, Number(search.get("limit") ?? 50) || 50));
  const start = Number(search.get("cursor") ?? 0) || 0;
  const hasMore = rows.length > start + limit;
  return { items: rows.slice(start, start + limit), meta: { has_more: hasMore, next_cursor: hasMore ? String(start + limit) : null } };
}

/** The memberships the API returns, by e-mail: the organisation's, or one project's with `?project=` (S30-06), filtered by `?q=`. */
function membersOf(path: string) {
  const search = new URLSearchParams(path.split("?")[1] ?? "");
  const project = search.get("project");
  const needle = (search.get("q") ?? "").toLowerCase();
  const rows = memberships
    .filter((m) => (!project || m.project_slug === project) && (!needle || (m.email ?? "").toLowerCase().includes(needle)))
    .sort((a, b) => (a.email ?? "").localeCompare(b.email ?? ""));
  return pageInOrder(rows, path);
}

/** The registry's columns, one line per agent (S30-04). */
export function agentMetricsList(): AgentMetricsSummary[] {
  return agents.map((agent) =>
    agent.slug === agentMetrics.agent
      ? { agent: agent.slug, days: 30, runs: agentMetrics.runs, success_rate: agentMetrics.success_rate, cost_usd: agentMetrics.cost_usd }
      : { agent: agent.slug, days: 30, runs: 0, success_rate: null, cost_usd: 0 },
  );
}

/** The project's implicit agents, as the API computes them from its active workflows (S30-04). */
export function implicitAgents(): ImplicitAgent[] {
  const registry = new Set(agents.map((a) => a.slug));
  const found: ImplicitAgent[] = [];
  for (const def of [workflow, hotfix]) {
    const actors = ((def.json ?? {}) as { actors?: Record<string, Record<string, unknown>> }).actors ?? {};
    for (const [actor, spec] of Object.entries(actors)) {
      if (spec?.type !== "agent") continue;
      const named = String(spec.agent ?? "").split("@")[0];
      if (named && registry.has(named)) continue;
      found.push({
        workflow: def.name,
        actor,
        role: (spec.role as string | undefined) ?? null,
        model: (spec.model as string | undefined) ?? null,
        backend: (spec.backend as string | undefined) ?? null,
        max_turns: (spec.max_turns as number | undefined) ?? null,
        max_minutes: (spec.max_minutes as number | undefined) ?? null,
      });
    }
  }
  return found;
}

/** Lea's Claude Code called the gate three minutes ago: the console says it is connected. */
export const agentCredentials: AgentCredential[] = [
  {
    id: "cred-1",
    kind: "token",
    token_id: "tok-claude",
    token_name: "claude-code",
    created_by: "lea@acme.dev",
    created_at: iso(60 * 24),
    last_used_at: iso(3),
    last_client: "claude-code/2.1.0",
  },
];

/** Where the demo keeps the time of the tab's last passkey re-authentication (S89-46). */
const DEMO_REAUTH_KEY = "demo-passkey-reauth-at";

/** Whether this tab re-authenticated with a passkey less than `minutes` ago. */
function reauthenticatedWithin(minutes: number): boolean {
  const at = Number(window.sessionStorage.getItem(DEMO_REAUTH_KEY) ?? 0);
  return at > 0 && Date.now() - at < minutes * 60_000;
}

/** The demo person's passkeys (ADR 0242 §4): the demo simulates a personal installation's relay door. */
let myPasskeys: Passkey[] = [];

/** Random bytes in base64url, as the API writes a WebAuthn challenge or user handle. */
function demoBase64url(length: number): string {
  const bytes = crypto.getRandomValues(new Uint8Array(length));
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** The demo person's browser sessions (ADR 0130): this one, a phone, and a laptop left signed in. */
let mySessions: BrowserSession[] = [
  {
    id: "ses-here",
    channel: "oidc",
    kind: "browser",
    created_at: iso(95),
    expires_at: iso(-385),
    last_seen_at: iso(0),
    user_agent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36",
    ip: "203.0.113.24",
    current: true,
  },
  {
    id: "ses-phone",
    channel: "oidc",
    kind: "browser",
    created_at: iso(240),
    expires_at: iso(-240),
    last_seen_at: iso(38),
    user_agent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
    ip: "198.51.100.7",
    current: false,
  },
  {
    id: "ses-laptop",
    channel: "saml",
    kind: "browser",
    created_at: iso(420),
    expires_at: iso(-60),
    last_seen_at: iso(300),
    user_agent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_1) Gecko/20100101 Firefox/144.0",
    ip: "192.0.2.51",
    current: false,
  },
];

export const myTokens: ApiToken[] = [
  {
    id: "tok-claude",
    name: "claude-code",
    created_at: iso(60 * 24),
    last_used_at: iso(3),
    last_client: "claude-code/2.1.0",
    scopes: ["mcp:write"],
    project: null,
  },
  { id: "tok-cursor", name: "cursor", created_at: iso(60 * 2), last_used_at: null, scopes: ["mcp:read"], project: null },
  { id: "tok-ci", name: "ci", created_at: iso(60 * 24 * 30), last_used_at: iso(60), scopes: ["*"], project: null },
];

export const projectAgents: ProjectAgent[] = [
  {
    agent: "onboarding-coordinator",
    version: 2,
    overrides: { budget: { daily_usd: 3 } },
    effective: { ...agents[0]!.versions![0]!.spec, budget: { run_usd: 1.5, daily_usd: 3 } },
  },
];

export const skills: Skill[] = [
  {
    slug: "onboarding-procedure",
    description: "The onboarding procedure: accounts, groups, laptop, badge, and who approves what.",
    status: "active",
    latest_version: 1,
    used_by: ["onboarding-coordinator@2"],
    risk: "medium",
    review_status: "approved",
    versions: [{ version: 1, digest: "sha256:7f3e2d1c0b9a8f7e6d5c4b3a2f1e0d9c", created_by: "lea@acme.dev", created_at: iso(60 * 24 * 3) }],
  },
];

export const knowledgeBase: KnowledgeBase = {
  slug: "architecture-framework",
  name: "Architecture framework",
  scope: "org",
  projects: [],
  groups: [],
  serving_mode: "files",
  status: "active",
  document_count: 2,
  documents_by_status: { ready: 2 },
  sources_count: 1,
  created_by: "lea@northwind.dev",
  created_at: iso(60 * 24 * 5),
  restricted: false,
  can: { edit: true, distill: true, share: true, archive: true, widen: true },
  my_role: "owner",
  grants: [],
  used_by: [{ agent: "onboarding-coordinator", display_name: "Onboarding coordinator", version: 2 }],
  sources: [
    {
      id: "ks-1",
      kind: "web",
      name: "Public architecture guide",
      connector: null,
      config: { url: "https://example.com/architecture/", max_depth: 2, max_pages: 50 },
      interval_minutes: 1440,
      refresh_mode: "interval",
      status: "idle",
      last_synced_at: iso(42),
      last_error: null,
      last_summary: { added: 1, updated: 0, deleted: 0, unchanged: 0 },
      document_count: 1,
      next_sync_at: new Date(Date.now() + 22 * 3_600_000).toISOString(),
    },
  ],
  documents: [
    {
      id: "kd-1",
      filename: "network-zoning.pptx",
      title: "Network zoning principles",
      mime: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
      size_bytes: 29_339,
      digest: "sha256:1d2c3b4a",
      source: "upload",
      status: "ready",
      created_by: "lea@northwind.dev",
      created_at: iso(60 * 24 * 5),
      markdown: "<!-- Slide number: 1 -->\n# Network zoning principles\nEvery zone has a firewall.\n",
    },
    {
      id: "kd-2",
      filename: "legacy-zones.md",
      title: "Legacy zones",
      mime: "text/markdown",
      size_bytes: 1_024,
      digest: "sha256:5e6f7a8b",
      source: "upload",
      status: "ready",
      created_by: "lea@northwind.dev",
      created_at: iso(60 * 24 * 4),
      okf: { type: "Policy", status: "deprecated", stale_after: null, stale: false },
    },
  ],
};

/** A base scoped to one project (S39-14): the runs of `billing-api` read it, nobody else's. */
export const projectKnowledgeBase: KnowledgeBase = {
  slug: "billing-runbooks",
  name: "Billing runbooks",
  scope: "projects",
  projects: ["billing-api"],
  groups: [],
  owner_project: "billing-api",
  serving_mode: "files",
  status: "active",
  document_count: 0,
  documents_by_status: {},
  created_by: "lea@northwind.dev",
  created_at: iso(60 * 24 * 2),
  restricted: false,
  can: { edit: true, distill: true, share: true, archive: true, widen: true },
  my_role: "owner",
  grants: [],
  documents: [],
};

/** A base the signed-in person only reads (S42-11): every gesture is disabled, with the server's reason. */
export const readOnlyKnowledgeBase: KnowledgeBase = {
  ...knowledgeBase,
  slug: "security-policy",
  name: "Security policy",
  restricted: true,
  can: { edit: false, distill: false, share: false, archive: false, widen: false },
  cannot_reason: "You read this knowledge base through a viewer grant: editors and owners change it.",
  my_role: "viewer",
  grants: null,
};

/** The grants written during the page's life, by base: the next read gives them back (S42-11). */
const writtenGrants = new Map<string, Array<Record<string, unknown>>>();

/** The name and description edited during the page's life, by base: the next read gives them back. */
const editedProperties = new Map<string, Pick<KnowledgeBase, "name" | "description">>();

/** A base with the grants and the properties the page wrote since it loaded. */
function withWrittenGrants(base: KnowledgeBase): KnowledgeBase {
  const written = writtenGrants.get(base.slug);
  const edited = { ...base, ...editedProperties.get(base.slug) };
  return written ? ({ ...edited, grants: written } as KnowledgeBase) : edited;
}

/** A base's health report in demo mode (S88-03): a few lines worth acting on, and an eval that ran. */
const knowledgeHealth: KnowledgeHealth = {
  computed_at: now.toISOString(),
  documents: 14,
  ready: 12,
  indexed: true,
  chunks: 318,
  eval: { questions: 24, ran_at: now.toISOString(), recall: 0.83, hit_at_1: 0.71, section_recall: 0.78, outdated: false },
  lines: [
    { key: "draft", level: "info", label: "Drafts", count: 1, items: [{ id: "d-draft", name: "rollback-checklist.md" }] },
    { key: "stale", level: "improve", label: "Not reviewed for a year", count: 2, items: [{ id: "d-old-1", name: "on-call.md" }, { id: "d-old-2", name: "escalation.md" }] },
    { key: "near_duplicates", level: "improve", label: "Near duplicates", count: 1, items: [{ id: "d-dup", name: "deploy-v2.md" }], note: "passages at least 70% alike" },
  ],
};

/** A base's conflict register in demo mode (S88-08): one open contradiction, one dismissed. */
const knowledgeConflicts: KnowledgeConflictPage = {
  items: [
    {
      id: "kc-1",
      verdict: "contradiction",
      subject: "Rollback window",
      reason: "One page allows a rollback for 24 hours after a release, the other for 72.",
      model: "claude-sonnet",
      state: "open",
      a: { document_id: "d-release-policy", filename: "release-policy.md", section: "Rollback", quote: "A release may be rolled back within 24 hours." },
      b: { document_id: "d-runbook", filename: "deploy-runbook.md", section: "Undo", quote: "Roll back at any time in the 72 hours that follow." },
      first_seen: now.toISOString(),
      last_seen: now.toISOString(),
    },
    {
      id: "kc-2",
      verdict: "outdated",
      subject: "Paging tool",
      model: "claude-sonnet",
      state: "dismissed",
      a: { document_id: "d-oncall", filename: "on-call.md", quote: "Pages go through the old pager." },
      b: { document_id: "d-escalation", filename: "escalation.md", quote: "Pages go through the incident tool." },
      first_seen: now.toISOString(),
      last_seen: now.toISOString(),
      decided_by: "lea@northwind.dev",
      decided_at: now.toISOString(),
      decision_reason: "Both are true: the old pager stays as a fallback.",
    },
  ],
  counts: { open: 1, dismissed: 1, accepted: 0, resolved: 0 },
  precision: null,
};

/** What an audit of a base would cost in demo mode (S88-09). */
const knowledgeAuditEstimate: KnowledgeAuditEstimate = {
  passages: 318,
  pairs: 142,
  left_out: 0,
  calls: 36,
  reused: 106,
  model: "claude-sonnet",
  price_usd: 0.42,
  mode: "embedding",
};

/** What `GET /orgs/{org}/knowledge` returns: the organisation's base, then the project's. */
export const knowledgeBases: KnowledgeBase[] = [knowledgeBase, projectKnowledgeBase];

/** A base's documents as `listKnowledgeDocuments` answers them (ADR 0206): `q` and `status`, then a page. */
function knowledgeDocumentsPage(route: string, path: string) {
  const slug = route.split("/")[4];
  const base = [knowledgeBase, projectKnowledgeBase, readOnlyKnowledgeBase].find((b) => b.slug === slug) ?? knowledgeBase;
  const query = new URLSearchParams(path.split("?")[1] ?? "");
  const needle = (query.get("q") ?? "").toLowerCase();
  const states = query.get("status")?.split(",");
  const kept = (base.documents ?? [])
    .filter((d) => !needle || d.title.toLowerCase().includes(needle) || d.filename.toLowerCase().includes(needle))
    .filter((d) => !states || states.includes(d.status))
    .map((d) => ({ ...d, markdown: null }));
  return mockPage(kept, path, (d) => d.created_at ?? "", { descending: true });
}

export const skillVersion: SkillVersion = {
  version: 1,
  digest: "sha256:7f3e2d1c0b9a8f7e6d5c4b3a2f1e0d9c",
  created_by: "lea@acme.dev",
  created_at: iso(60 * 24 * 3),
  files: {
    "SKILL.md": "---\nname: onboarding-procedure\ndescription: The onboarding procedure.\n---\n\n# Onboarding\n\n1. Entra accounts ten days before the start date.\n2. Groups according to the access profile.\n",
    "profiles.md": "| role | groups |\n|---|---|\n| developer | devs, vpn |\n",
  },
  risk: "medium",
  review_status: "approved",
  findings: [{ code: "licence_missing", severity: "warning", detail: "no licence found: the right to use it is unknown" }],
};

/** A repository at a commit, as the preview of a git import shows it (ADR 0050). */
export const skillGitPreview: SkillGitPreview = {
  repo: "https://github.com/anthropics/skills",
  ref: "main",
  sha: "0123456789abcdef0123456789abcdef01234567",
  path: "skills",
  allowed: true,
  skills: [
    { path: "skills/brand-guidelines", name: "brand-guidelines", description: "Apply the brand colours and type.", files: 2, bytes: 4200, licence: "Apache-2.0", risk: "medium", findings: [] },
    {
      path: "skills/pdf",
      name: "pdf",
      description: "Read, fill and merge PDF files.",
      files: 12,
      bytes: 61000,
      licence: "LicenseRef-proprietary",
      risk: "high",
      findings: [
        { code: "script", severity: "warning", detail: "an executable script ships with the skill", file: "scripts/fill_form.py" },
        { code: "licence_not_open", severity: "warning", detail: "`LicenseRef-proprietary` is not an open-source licence" },
      ],
    },
  ],
};

/** Types drawn from the registry (ADR 0034): jira is available, its secrets are named. */
/** The `repo` property of the GitHub types: a picker over the App's repositories, no installation id (ADR 0073). */
const githubRepoProperty = {
  type: "string",
  format: "github-repo",
  description: "The repository, as owner/repo; the Tranibor App must be installed on its owner.",
  "x-from-project": "delivery.repo.url",
};
const objet = (properties: Record<string, unknown>, required: string[] = []) => ({ type: "object", properties, required });
export const connectorTypes: ConnectorType[] = [
  { kind: "tracker", type: "internal", display: "internal (Tranibor holds the work items)", config_schema: objet({}), capabilities: ["tracker"], secret_fields: [] },
  {
    kind: "tracker",
    type: "jira",
    display: "Jira Cloud",
    config_schema: objet({ base_url: { type: "string" }, email: { type: "string" }, project_key: { type: "string" } }, ["base_url", "email", "project_key"]),
    capabilities: ["tracker"],
    secret_fields: ["api_token", "webhook_secret"],
  },
  {
    kind: "tracker",
    type: "github-issues",
    display: "GitHub Issues (App tranibor-bot)",
    config_schema: objet({ repo: githubRepoProperty }),
    capabilities: ["tracker"],
    secret_fields: ["webhook_secret"],
  },
  {
    kind: "tracker",
    type: "tracker-profile",
    display: "Custom tracker (tracker profile)",
    config_schema: objet({ url: { type: "string" } }, ["url"]),
    capabilities: ["tracker"],
    secret_fields: ["token"],
  },
  { kind: "scm", type: "github", display: "GitHub (App tranibor-bot)", config_schema: objet({ repo: { ...githubRepoProperty, "x-covers": "delivery.repositories" } }), capabilities: ["scm"], secret_fields: [] },
  { kind: "ci", type: "tekton", display: "Tekton Pipelines", config_schema: objet({ namespace: { type: "string" } }), capabilities: ["ci"], secret_fields: [] },
  { kind: "cd", type: "argocd", display: "Argo CD + Rollouts", config_schema: objet({"base_url": {"type": "string", "title": "Argo CD address", "description": "what you type in the browser to open Argo CD, without a path: https://argocd.example.com"}, "gitops_repo": {"type": "string", "title": "GitOps repository", "description": "owner/repo of the GitOps repository; blank: the project's", "x-from-project": "delivery.gitops.repo_url"}, "path_prefix": {"type": "string", "title": "Applications directory", "default": "apps", "description": "the directory of the GitOps repository that holds one folder per application; blank: apps"}, "app_pattern": {"type": "string", "title": "Application name pattern", "default": "{app}-{env}", "description": "leave it blank: not read yet, applications are looked up under the names the project lists"}}), capabilities: ["cd"], secret_fields: ["token"] },
  { kind: "cd", type: "demo", display: "Demo stand-in (simulated CD)", config_schema: objet({ url: { type: "string" } }), capabilities: ["cd"], secret_fields: [] },
  { kind: "runtime", type: "agent_sandbox", display: "Kubernetes · agent-sandbox (warm pool)", config_schema: objet({ runtime_class: { type: "string" } }), capabilities: ["runtime"], secret_fields: [] },
  { kind: "runtime", type: "k8s_job", display: "Kubernetes Job", config_schema: objet({ service_account: { type: "string" } }), capabilities: ["runtime"], secret_fields: [] },
  { kind: "gateway", type: "litellm", display: "LiteLLM", config_schema: objet({ base_url: { type: "string" } }), capabilities: ["gateway"], secret_fields: ["master_key"] },
  { kind: "notify", type: "slack", display: "Slack", config_schema: objet({ channel: { type: "string" } }), capabilities: ["notify"], secret_fields: ["webhook_url", "bot_token"] },
  // The three that carry a personal notice, as the registry declares them (ADR 0246).
  {
    kind: "chat",
    type: "slack",
    display: "Slack events (a member's mentions and messages reach them)",
    config_schema: {
      type: "object",
      properties: {
        team_id: {
          type: "string",
          description: "the Slack team id this connector is bound to (T0123...)"
        },
        mode: {
          type: "string",
          enum: [
            "events",
            "socket"
          ],
          description: "`events`: Slack posts here; `socket`: the platform opens the socket"
        }
      },
      required: [
        "team_id"
      ]
    },
    capabilities: [
      "chat"
    ],
    secret_fields: [
      "signing_secret",
      "bot_token",
      "app_token"
    ]
  },
  {
    kind: "chat",
    type: "teams",
    display: "Microsoft Teams bot (tells a member in person, or posts to a channel)",
    config_schema: {
      type: "object",
      properties: {
        app_id: {
          type: "string",
          description: "the bot's application (client) id, a GUID"
        },
        tenant_id: {
          type: "string",
          description: "the directory (tenant) id of the organisation, a GUID"
        }
      },
      required: [
        "app_id",
        "tenant_id"
      ]
    },
    capabilities: [
      "chat"
    ],
    secret_fields: [
      "client_secret"
    ]
  },
  {
    kind: "notify",
    type: "email",
    display: "E-mail (SMTP)",
    config_schema: {
      type: "object",
      properties: {
        host: {
          type: "string"
        },
        port: {
          type: "integer",
          default: 587
        },
        username: {
          type: "string"
        },
        from_address: {
          type: "string"
        },
        to: {
          type: "array",
          items: {
            type: "string"
          }
        },
        starttls: {
          type: "boolean",
          default: true
        },
        use_ssl: {
          type: "boolean",
          default: false
        }
      },
      required: [
        "host",
        "from_address"
      ]
    },
    capabilities: [
      "notify"
    ],
    secret_fields: [
      "password"
    ]
  },
  { kind: "identity", type: "entra", display: "Microsoft Entra ID", config_schema: objet({ tenant: { type: "string" } }, ["tenant"]), capabilities: ["identity"], secret_fields: ["client_secret"] },
  {
    kind: "documents",
    type: "sharepoint",
    display: "SharePoint / OneDrive",
    config_schema: objet({ tenant_id: { type: "string" }, client_id: { type: "string" }, username: { type: "string" } }, ["tenant_id", "client_id"]),
    capabilities: ["documents"],
    secret_fields: ["client_secret", "password"],
  },
  { kind: "mcp", type: "mcp", display: "MCP server (Streamable HTTP)", config_schema: objet({ url: { type: "string" } }, ["url"]), capabilities: ["mcp"], secret_fields: ["token"] },
  {
    kind: "mcp",
    type: "mcp-gateway",
    display: "MCP server through the organisation's MCP gateway",
    config_schema: objet({ server: { type: "string" } }, ["server"]),
    capabilities: ["mcp"],
    secret_fields: [],
  },
  {
    // The contract's `McpOutpostConnectorConfig`, closed: an outpost, an alias, a timeout; no URL, no secret (ADR 0149).
    kind: "mcp",
    type: "mcp-outpost",
    display: "MCP server at an outpost",
    config_schema: {
      type: "object",
      additionalProperties: false,
      required: ["outpost", "endpoint"],
      properties: {
        outpost: { type: "string", pattern: "^[a-z0-9][a-z0-9-]{0,62}$", description: "an outpost of the same organisation" },
        endpoint: { type: "string", pattern: "^[a-z][a-z0-9-]{0,62}$", description: "the alias of an endpoint in that outpost's policy file" },
        timeout_s: {
          type: "number",
          minimum: 1,
          maximum: 120,
          default: 30,
          description: "seconds before a call is abandoned, the wait for an instance to claim it included",
        },
      },
    },
    capabilities: ["mcp"],
    secret_fields: [],
  },
];

/**
 * The MCP catalogue (ADR 0065): the real shipped entries, generated into `mcp-catalogue.json` by
 * `make catalogues`, with the state this demo organisation gives them — an entry is installed once a
 * connector of the demo carries it.
 */
const mockProjectSlugs = ["billing-api", "checkout-web"];

const FAMILY_OF_KIND: Record<string, string> = {
  scm: "Source code",
  tracker: "Work trackers",
  ci: "CI",
  cd: "Deployment",
  documents: "Documents",
  identity: "Directory",
  notify: "Notifications",
  mcp: "MCP servers",
};
const PROJECT_KINDS = new Set(["tracker", "scm", "ci", "cd", "notify"]);
const FAMILY_ORDER = ["Source code", "Work trackers", "CI", "Deployment", "Documents", "Directory", "Notifications", "MCP servers"];
/** The project connectors this demo organisation has configured, by `kind/type`. */
const CONFIGURED_IN: Record<string, string[]> = {
  "scm/github": ["billing-api"],
  "tracker/github-issues": ["billing-api"],
  "cd/demo": ["billing-api"],
};

/** The connector catalogue (ADR 0074) as the API answers the demo's administrator. */
export function connectorCatalogue(): ConnectorCatalogue {
  // The registry already offers `mcp/mcp`: the API lists each type once, and so does the demo.
  const types = connectorTypes;
  const entries = types
    .filter((t) => !["runtime", "gateway", "memory"].includes(t.kind))
    .map((t) => {
      const project = PROJECT_KINDS.has(t.kind);
      const here = orgConnectors.filter((c) => c.kind === t.kind && c.type === t.type);
      const selected = here.some((c) => c.availability === "selected_projects");
      return {
        kind: t.kind,
        type: t.type,
        display: t.display,
        family: FAMILY_OF_KIND[t.kind] ?? "Other",
        scope: project ? ("project" as const) : ("organisation" as const),
        capabilities: t.capabilities ?? [],
        secret_fields: t.secret_fields ?? [],
        operations: here[0]?.operations?.length ?? 0,
        installed_as: here.map((c) => c.name),
        configured_in: CONFIGURED_IN[`${t.kind}/${t.type}`] ?? [],
        enablement: here.map((c) => ({
          connector: c.name,
          availability: c.availability ?? ("all_projects" as const),
          enabled_projects: c.enabled_projects ?? [],
        })),
        can: {
          install: !project,
          configure_projects: project ? mockProjectSlugs : [],
          enable_projects: !project && selected ? mockProjectSlugs : [],
        },
        cannot_reason: null,
      };
    })
    .sort((a, b) => FAMILY_ORDER.indexOf(a.family) - FAMILY_ORDER.indexOf(b.family) || a.display.localeCompare(b.display));
  return { entries };
}

/** How the organisation can install an entry, by the API's rule (ADR 0105): the gateway carries any entry once it is on. */
function mockInstallRoutes(entry: McpCatalogueEntry): Array<"direct" | "gateway"> {
  const mode = mockMcpGateway.gateway?.mode ?? "off";
  // An OAuth server installs directly too: each person signs in with their own account (ADR 0261).
  const direct = (entry.install === "installable" || entry.install === "needs_oauth") && mode !== "required";
  const gateway = mode !== "off";
  return [...(direct ? (["direct"] as const) : []), ...(gateway ? (["gateway"] as const) : [])];
}

/** What the demo's servers answer a probe (ADR 0261): a catalogue OAuth entry leads to its sign-in, any other address
 * answers without a credential with two tools. */
export function mockProbe(url: string): McpServerProbe {
  const host = (() => {
    try {
      return new URL(url).hostname;
    } catch {
      return url;
    }
  })();
  const entry = (mcpCatalogueFile as unknown as McpCatalogue).entries.find((e) => e.remote?.url === url);
  const base = {
    url,
    host,
    suggested_name: entry?.id ?? host.split(".")[0] ?? "mcp-server",
    egress: "unknown" as const,
    per_person_sign_in: true,
  };
  if (entry?.auth === "oauth") {
    const issuer = `https://${host.replace(/^mcp\./, "auth.")}`;
    return {
      ...base,
      auth: "oauth",
      server: null,
      tools: null,
      tool_count: null,
      oauth: {
        resource: url,
        authorization_server: issuer,
        authorization_endpoint: `${issuer}/authorize`,
        token_endpoint: `${issuer}/token`,
        registration_endpoint: `${issuer}/register`,
        revocation_endpoint: null,
        resource_metadata_url: `https://${host}/.well-known/oauth-protected-resource`,
        scopes: ["read", "offline_access"],
        pkce: true,
        dynamic_registration: true,
        redirect_uri: "http://localhost:8000/api/v1/me/connected-accounts/callback",
        problem: null,
      },
    };
  }
  return {
    ...base,
    auth: "none",
    server: { name: entry?.title ?? host, title: entry?.title ?? null, icons: [] },
    tools: [
      { name: "search", title: "Search", description: "Search the server's content", read_only: true },
      { name: "create_item", title: null, description: "Create an item", read_only: false },
    ],
    tool_count: 2,
    oauth: null,
  };
}

export function mcpCatalogue(): McpCatalogue {
  const file = mcpCatalogueFile as unknown as McpCatalogue;
  return {
    ...file,
    entries: file.entries.map((entry: McpCatalogueEntry) => {
      const installed = orgConnectors.filter((c) => c.catalogue_entry?.startsWith(`${entry.id}@`));
      const selected = installed.some((c) => c.availability === "selected_projects");
      const base = {
        ...entry,
        // What the API adds: the setup procedure the install shows (Atlassian's has its own).
        procedure: entry.id === "atlassian" ? "connector.mcp.mcp.atlassian-rovo" : "connector.mcp.mcp",
        install_routes: mockInstallRoutes(entry),
        can: {
          install: mockInstallRoutes(entry).length > 0,
          configure_projects: [],
          enable_projects: selected ? mockProjectSlugs : [],
        },
        cannot_reason: mockInstallRoutes(entry).length > 0 ? null : (entry.cannot_reason ?? null),
        enablement: installed.map((c) => ({
          connector: c.name,
          availability: c.availability ?? ("all_projects" as const),
          enabled_projects: c.enabled_projects ?? [],
        })),
      };
      return installed.length
        ? { ...base, state: "installed" as const, installed_as: installed.map((c) => c.name) }
        : base;
    }),
  };
}

/** The skills this demo organisation installed from the catalogue, by name (ADR 0065). */
const catalogueSkills = new Map<string, { skill: Skill; version: SkillVersion }>();

/**
 * The skills catalogue (ADR 0065): the real shipped entries, generated into `skill-catalogue.json` by
 * `make catalogues`, with the state this demo organisation gives them. A high-risk skill fetched from
 * git waits for a second administrator, as the API says.
 */
export function skillCatalogue(): SkillCatalogue {
  const file = skillCatalogueFile as unknown as SkillCatalogue;
  return {
    ...file,
    entries: file.entries.map((entry: SkillCatalogueEntry) => {
      const installed = catalogueSkills.get(entry.id);
      if (!installed) return entry;
      const waiting = installed.skill.review_status === "pending_review";
      return { ...entry, state: waiting ? ("pending_review" as const) : ("installed" as const), installed_version: 1 };
    }),
  };
}

/** An organisation directory (ADR 0034): every operation carries its policy. */
export const orgConnectors: OrgConnector[] = [
  {
    name: "entra-acme",
    kind: "identity",
    type: "entra",
    config: { tenant: "acme.onmicrosoft.com" },
    secret_refs: { client_secret: "env:CONNECTOR_ENTRA_CLIENT_SECRET" },
    // A reference an operator wrote: the console shows it as such (ADR 0058).
    secrets: [{ field: "client_secret", source: "reference", reference: "env:CONNECTOR_ENTRA_CLIENT_SECRET" }],
    status: "ok",
    // What its plugin declares (ADR 0351): the administrator's own class, when set, wins.
    data_class_declared: "secret",
    created_by: "lea@acme.dev",
    availability: "all_projects",
    enabled_projects: [],
    operations: [
      { name: "read_user", access: "read", policy: "allowed", groups: [] },
      { name: "create_account", access: "write", policy: "approval", groups: ["hr"], description: "creates an account" },
      { name: "disable_account", access: "write", policy: "approval", groups: ["hr"] },
    ],
  },
];

orgConnectors.push({
  name: "supplier-agent",
  kind: "mcp",
  type: "mcp",
  config: { url: "https://supplier.example/mcp" },
  secret_refs: { token: "store:connector/supplier-agent/token" },
  // A value typed in the console: the console only knows it is set, when and by whom.
  secrets: [{ field: "token", source: "store", version: 2, rotated_at: new Date(Date.now() - 3 * 86_400_000).toISOString(), rotated_by: "lea@acme.dev" }],
  status: "ok",
  availability: "all_projects",
  enabled_projects: [],
  operations: [
    { name: "track_order", access: "read", policy: "allowed", groups: [], schema_digest: "sha256:5e1f" },
    { name: "order_laptop", access: "write", policy: "forbidden", groups: [], schema_digest: "sha256:a07c", description: "orders a laptop" },
  ],
});

// The server of the default plugin `servicenow` (S43-08): an organisation connector named after it, not configured yet.
orgConnectors.push(serverConnectorOf("servicenow", "0.1.0", "servicenow"));

// Two connectors at an outpost (ADR 0149): one where an instance polls for its alias, one at an outpost
// nobody enrolled yet. No URL and no secret: the address and the credential are the outpost's.
orgConnectors.push(
  {
    name: "tracker-onsite",
    kind: "mcp",
    type: "mcp-outpost",
    config: { outpost: "factory-floor", endpoint: "tracker", timeout_s: 30 },
    secret_refs: {},
    secrets: [],
    status: "ok",
    availability: "all_projects",
    enabled_projects: [],
    operations: [
      { name: "search_issues", access: "read", policy: "allowed", groups: [], description: "the issues that match" },
      { name: "get_issue", access: "read", policy: "allowed", groups: [] },
      { name: "create_issue", access: "write", policy: "forbidden", groups: [], description: "opens an issue", input_schema: toolSchema("create_issue") },
    ],
  },
  {
    name: "erp-branch",
    kind: "mcp",
    type: "mcp-outpost",
    config: { outpost: "branch-office", endpoint: "erp" },
    secret_refs: {},
    secrets: [],
    status: "unknown",
    availability: "all_projects",
    enabled_projects: [],
    operations: [{ name: "stock_level", access: "read", policy: "allowed", groups: [], description: "what is in stock" }],
  },
);

export const projectOperations: ProjectOperation[] = [
  { connector: "entra-acme", operation: "read_user", access: "read", org_policy: "allowed", project_policy: "approval", effective_policy: "approval" },
  { connector: "entra-acme", operation: "create_account", access: "write", org_policy: "approval", project_policy: null, effective_policy: "approval" },
];

/** Governed actions (ADR 0035): one pending, proposed by an agent; one done; one undone. */
export const actions: Action[] = [
  {
    id: "act-poste",
    origin: "tool",
    kind: "supplier-agent.order_laptop",
    title: "Order Léa's laptop (supplier)",
    justification: "proposed by the agent onboarding-coordinator in run r9",
    params: { arguments: { model: "laptop-14" } },
    effects: [{ effect: "connector.call", with: { connector: "supplier-agent", operation: "order_laptop", arguments: { model: "laptop-14" } } }],
    proposed_by: { kind: "agent", id: "agent:onboarding-coordinator", run_id: "r9" },
    approval: { approvers: [{ role: "project_owner", min: 1 }], step_up_minutes: 10, separation_of_duties: true },
    decisions: [],
    status: "pending_approval",
    project_slug: "billing-api",
    created_at: iso(12),
    journal: [],
  },
  {
    id: "act-comptes",
    origin: "transition",
    kind: "onboarding.accounts",
    title: "Léa's accounts",
    params: { upn: "lea@acme.example" },
    effects: [
      { effect: "connector.call", with: { connector: "entra-acme", operation: "create_user" }, compensate: { effect: "connector.call", with: { operation: "disable_user" } } },
      { effect: "connector.call", with: { connector: "entra-acme", operation: "add_to_group" } },
    ],
    proposed_by: { kind: "system", id: "system" },
    approval: { step_up_minutes: 10 },
    decisions: [{ by: "lea@acme.dev", decision: "approve", at: iso(90), auth_age_seconds: 120 }],
    status: "succeeded",
    project_slug: "billing-api",
    created_at: iso(95),
    finished_at: iso(88),
    journal: [
      { position: 0, key: "act-comptes:0", effect: "connector.call", status: "done", attempts: 1 },
      { position: 1, key: "act-comptes:1", effect: "connector.call", status: "done", attempts: 2 },
    ],
  },
];

/** An ontology action (S20-08), proposed by a person from their MCP client. */
actions.push({
  id: "pr1",
  origin: "ontology",
  kind: "ontology.open_infra_pr",
  title: "open_infra_pr on os-reboot-required",
  justification: "Two nodes have been waiting for a reboot for a week: a pull request schedules the window.",
  params: {
    ontologie: {
      version_id: "v1",
      action_type: "open_infra_pr",
      target_ids: ["os-reboot-required"],
      params: { path: "platform/maintenance/os-reboot-required.yaml" },
      idempotency_key: "os-reboot-required:platform/maintenance/os-reboot-required.yaml",
    },
  },
  effects: [
    { effect: "ontology.effet", with: { index: 0 } },
    { effect: "ontology.preuve", with: { index: 0, position: 1 } },
  ],
  proposed_by: { kind: "user", id: "lea@acme.dev", via: "mcp" },
  approval: { approvers: [{ role: "project_owner", min: 1 }], step_up_minutes: 10, separation_of_duties: true },
  decisions: [],
  status: "pending_approval",
  project_slug: "billing-api",
  created_at: iso(42),
  journal: [],
});

/** What Billing API's workflows require: software, so a repository and a CI. */
export const projectRequirements: ProjectRequirement[] = [
  {
    capability: "tracker",
    reasons: ["work items live in a tracker: the internal one unless you connect another"],
    connector: { id: "c-tracker", kind: "tracker", type: "internal", config: {}, secret_refs: {}, status: "ok" },
    default_type: null,
  },
  { capability: "scm", reasons: ["default-simple: the guarantee scope_respected on t-implement"], connector: null, default_type: null },
  { capability: "ci", reasons: ["hotfix: the guarantee ci_green on t-ship"], connector: null, default_type: null },
  { capability: "runtime", reasons: ["default-simple: the agent dev runs somewhere"], connector: null, default_type: "k8s_job" },
  { capability: "gateway", reasons: ["default-simple: the agent dev calls models"], connector: null, default_type: "litellm" },
];

/** The Tranibor GitHub App on the mock: two accounts it is installed on, three repositories. */
const githubInstallations = [
  { id: 1001, account_login: "globex", account_type: "Organization", repository_selection: "selected", suspended: false, claimed: true, settings_url: "https://github.com/organizations/globex/settings/installations/1001" },
  { id: 1002, account_login: "acme", account_type: "Organization", repository_selection: "all", suspended: false, claimed: true, settings_url: "https://github.com/organizations/acme/settings/installations/1002" },
];
const githubRepositories = [
  { full_name: "globex/tranibor-sandbox-dev", private: true, default_branch: "main", installation_id: 1001 },
  { full_name: "acme/billing-api", private: true, default_branch: "main", installation_id: 1002 },
  { full_name: "acme/checkout-web", private: false, default_branch: "main", installation_id: 1002 },
];
const githubStatus = () => ({
  configured: true,
  app_slug: "tranibor-bot",
  app_name: "Tranibor",
  install_url: "https://github.com/apps/tranibor-bot/installations/new",
  multi_org_claim: "implicit",
  installations: structuredClone(githubInstallations),
});

/** What a project's connectors are on the mock, before any write (Checkout Web has its own). */
const checkoutWebConnectors = [
  { id: "c-jira", kind: "tracker", type: "jira", config: {}, secret_refs: {}, status: "ok" },
  { id: "c-gh", kind: "scm", type: "github", config: {}, secret_refs: {}, status: "ok" },
  { id: "c-argo", kind: "cd", type: "argocd", config: {}, secret_refs: {}, status: "error", last_error: "401 from Argo CD" },
];
/**
 * The project `dev` as `trials/dev-project/scenario_dev.py prepare` leaves it: a tracker, a repository, and
 * a CD that is the demo stand-in, never tested. The runtime is the deployment's own (agent-sandbox).
 */
const devConnectors = [
  { id: "c-dev-tracker", kind: "tracker", type: "github-issues", config: { repo: "globex/tranibor-sandbox-dev" }, secret_refs: {}, status: "ok", last_check_at: "2026-10-16T08:00:00Z" },
  { id: "c-dev-scm", kind: "scm", type: "github", config: { repo: "globex/tranibor-sandbox-dev" }, secret_refs: {}, status: "ok", last_check_at: "2026-10-16T08:00:00Z" },
  { id: "c-dev-cd", kind: "cd", type: "demo", config: { url: "http://tranibor-demo-fakes:8090/cd/mcp" }, secret_refs: {}, status: "unknown" },
];
/** The project `dev`: the sandbox project, as configured before anyone opens its settings. */
const devProject = (): ProjectDto => ({
  ...structuredClone(projects.items[0]!),
  id: "p-dev",
  slug: "dev",
  name: "Dev",
  template_ref: "github-tekton-argo-k8s@1.0.0",
  config: {
    slug: "dev",
    org: "acme",
    template_ref: "github-tekton-argo-k8s@1.0.0",
    delivery: { repo: { url: "https://github.com/globex/tranibor-sandbox-dev.git", default_branch: "main", language: "python" } },
    envs: ["dev", "staging", "prod"],
    agent: { default_backend: "claude-code", allowed_backends: [] },
    notify: {},
    tools: [],
    groups: ["dev"],
    labels: { team: "platform" },
  },
});
/** What a PATCH wrote, per project slug: the mock keeps it for the time of the page, as the API would. */
const writtenProjects = new Map<string, ProjectDto>();
const mockProject = (slug: string): ProjectDto => {
  const bare = decodeURIComponent(slug).split(":").at(-1) ?? slug;
  const written = writtenProjects.get(bare);
  if (written) return structuredClone(written);
  if (bare === "dev") return devProject();
  return structuredClone(/checkout-web$/.test(bare) ? projects.items[1]! : projects.items[0]!);
};

/**
 * What `GET /projects/{id}/readiness` answers on the mock, computed from the written configuration so
 * that setting a Slack channel or a test command turns the matching item done, as on the real API.
 */
const mockReadiness = (slug: string): ProjectReadiness => {
  const bare = decodeURIComponent(slug).split(":").at(-1) ?? slug;
  const config = mockProject(bare).config;
  const settings = `/p/${bare}/settings`;
  const items: ReadinessItem[] = [
    { id: "provisioned", section: "general", title: "Project provisioned", state: "done", detail: "Its repository, tracker and pipelines are in place.", fix: { by: "project_owner" } },
    { id: "workflow", section: "general", title: "A workflow published", state: "done", detail: "2 workflows, default-simple by default.", fix: { by: "project_owner" } },
    !config.delivery?.repo?.url
      ? { id: "repository", section: "general", title: "Repository", state: "todo", detail: "No repository URL: a run has nothing to clone.", fix: { href: `${settings}#general`, by: "project_owner" } }
      : !config.delivery.repo.test_command
        ? { id: "repository-checks", section: "general", title: "Measured checks", state: "check", detail: "No test command: the runner does not measure the tests.", fix: { href: `${settings}#general`, by: "project_owner" } }
        : { id: "repository-checks", section: "general", title: "Measured checks", state: "done", detail: "The runner runs the test command itself.", fix: { by: "project_owner" } },
    { id: "connector-tracker", section: "connections", title: "Work tracker", state: "done", detail: "github-issues, connected.", fix: { by: "project_owner" } },
    { id: "connector-scm", section: "connections", title: "Source code", state: "done", detail: "github, connected.", fix: { by: "project_owner" } },
    { id: "connector-cd", section: "connections", title: "Deployment (CD)", state: "check", detail: "demo is a stand-in: nothing real is deployed.", fix: { href: `${settings}#connections`, by: "project_owner" } },
    { id: "gitops-provider", section: "connections", title: "Argo CD connected", state: "todo", detail: "`advanced` deploys with Argo CD and this project reaches no such connector: an organisation administrator installs the plugin `gitops-argocd` and makes its connector available here.", fix: { href: "/library/plugins/gitops-argocd", by: "org_admin" } },
    { id: "connector-runtime", section: "connections", title: "Agent runtime", state: "done", detail: "Provided by the platform: agent_sandbox.", fix: { by: "platform_operator" } },
    { id: "backend", section: "agents", title: "Agent backend", state: "done", detail: `${config.agent?.default_backend ?? "claude-code"} is run by this deployment.`, fix: { by: "project_owner" } },
    { id: "budgets", section: "guardrails", title: "Budgets", state: "check", detail: "No daily project budget in the policy.", fix: { href: `${settings}#guardrails`, by: "project_owner" } },
    config.notify?.destinations?.length
      ? { id: "notifications", section: "notifications", title: "Notifications", state: "done", detail: `Announcements go to ${config.notify.destinations.map((d) => d.name).join(", ")}.`, fix: { by: "project_owner" } }
      : config.notify?.slack_channel
      ? { id: "notifications", section: "notifications", title: "Notifications", state: "done", detail: `Announcements go to ${config.notify.slack_channel}.`, fix: { by: "project_owner" } }
      : { id: "notifications", section: "notifications", title: "Notifications", state: "check", detail: "Findings and memory reviews announce themselves, and no Slack channel is set.", fix: { href: `${settings}#notifications`, by: "project_owner" } },
    { id: "tools", section: "tools", title: "Tools", state: "done", detail: "No catalogue tool opened.", fix: { by: "project_owner" } },
    { id: "first-item", section: "general", title: "A first request", state: "check", detail: "File one to see the workflow run end to end.", fix: { href: `/p/${bare}/board`, by: "project_owner" } },
  ];
  // A project that runs (the demo's billing-api) has nothing left to do: the overview shows no list (S23-03).
  if (bare === "billing-api") for (const item of items) item.state = "done";
  const count = (state: ReadinessItem["state"]) => items.filter((i) => i.state === state).length;
  return { ready: count("todo") === 0, summary: { done: count("done"), check: count("check"), todo: count("todo") }, items };
};

const devRequirements: ProjectRequirement[] = [
  { capability: "tracker", reasons: ["default-simple: work items live in a tracker"], connector: devConnectors[0] as unknown as ConnectorDto, default_type: null },
  { capability: "scm", reasons: ["default-simple: the guarantee scope_respected on t-implement", "hotfix: the agent dev opens a pull request"], connector: devConnectors[1] as unknown as ConnectorDto, default_type: null },
  { capability: "runtime", reasons: ["default-simple: the agent dev runs somewhere"], connector: null, default_type: "agent_sandbox" },
  { capability: "gateway", reasons: ["default-simple: the agent dev calls models"], connector: null, default_type: "litellm" },
];
const isDev = (project: string) => /(?:^|[:/])dev$/.test(decodeURIComponent(project));
const defaultProjectConnectors = [{ id: "c-tracker", kind: "tracker", type: "internal", config: {}, secret_refs: {}, status: "ok" }];
/** Connectors written during the page's life, by project: saving tests (S40-05), so the mock answers `ok`. */
const writtenConnectors = new Map<string, Array<Record<string, unknown>>>();

/**
 * The writes the demo received, in order: what a real API would have been sent. Playwright reads
 * them on `window.__mockWrites` to check a payload, since in demo mode no request leaves the page.
 */
function recordWrite(method: string, path: string, body: unknown): void {
  if (typeof window === "undefined") return;
  const target = window as unknown as { __mockWrites?: Array<{ method: string; path: string; body: unknown }> };
  (target.__mockWrites ??= []).push({ method, path, body });
}

/** The work items filed on Checkout Web (Jira) during this page's life, so the board shows them. */
const filedOnTheMock: WorkItemDto[] = [];

/** Fixtures router: reproduces the real API's paths. */
/** The organisation's ceiling, kept for the time of the page: the admin card writes it, the project's network reads it back (ADR 0070). */
/** The demo's photo: a drawn circle, since the demo stores no upload (ADR 0162). */
const MOCK_AVATAR =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" fill="#5b7cfa"/><circle cx="32" cy="26" r="12" fill="#fff"/><rect x="14" y="42" width="36" height="22" rx="11" fill="#fff"/></svg>',
  );

/** One member's profile as the API composes it (ADR 0162): the whole of it, the demo's person being an administrator. */
function mockMemberProfile(org: string, userId: string): MemberProfile {
  const rows = memberships.filter((m) => m.user_id === userId);
  if (rows.length === 0) throw new ApiError(404, { title: "Not Found", detail: `Member ${userId} not found` });
  const email = rows[0]!.email ?? "";
  const local = email.split("@")[0] ?? email;
  const self = userId === me.id;
  return {
    user_id: userId,
    org,
    view: "full",
    status: "active",
    display_name: self ? me.display_name : local.charAt(0).toUpperCase() + local.slice(1),
    given_name: self ? "Augustin" : null,
    family_name: self ? "Northwind" : null,
    job_title: self ? "Head of platform" : null,
    department: self ? "Engineering" : null,
    email,
    avatar_url: self ? (me.avatar_url ?? null) : null,
    org_role: rows.find((m) => !m.project_slug)?.role ?? null,
    provider_role: userId === "u3" ? "viewer" : null,
    project_roles: rows
      .filter((m) => m.project_slug)
      .map((m) => ({
        project_slug: m.project_slug!,
        project_name: projects.items.find((p) => p.slug === m.project_slug)?.name ?? m.project_slug!,
        role: m.role,
      })),
    groups: [
      { slug: "platform-team", name: "Platform team", source: "internal" },
      { slug: "release-captains", name: "release-captains", source: "identity_provider" },
      ...(userId === "u3" ? [{ slug: "viewers", name: "viewers", source: "identity_provider" as const }] : []),
    ],
    origin: self ? "identity_provider" : "manual",
    last_login_at: iso(90),
    sessions: { open: self ? 2 : 1, last_activity_at: iso(4) },
    work: {
      pending_requests: [
        {
          id: "hr-1",
          work_item_id: "w2",
          work_item_key: "acme/billing-api#124",
          work_item_title: "Export invoices as PDF",
          project_slug: "billing-api",
          kind: "approval",
          requested_at: iso(55),
          due_at: iso(15),
          via: "group",
          group: "release-captains",
        },
      ],
      decisions: [
        {
          request_id: "hr-0",
          work_item_id: "w3",
          work_item_key: "acme/billing-api#125",
          work_item_title: "Fix the rounding of discounts",
          project_slug: "billing-api",
          kind: "approval",
          approved: true,
          decided_at: iso(60 * 26),
        },
      ],
      runs: [
        {
          id: "r3",
          work_item_id: "w1",
          work_item_key: "acme/billing-api#123",
          project_slug: "billing-api",
          stage_role: "implement",
          status: "running",
          started_at: iso(70),
          cost_usd: 2.74,
        },
      ],
      spend_month_usd: 12.4,
    },
    administration: {
      api_tokens: 2,
      audit: [
        { id: "a-1", actor_id: me.id, actor_kind: "user", action: "member.add", target_type: "user", target_id: userId, payload: {}, ts: iso(60 * 24 * 12) },
      ],
    },
  };
}

/** The forge accounts the mock holds (ADR 0161): one verified by its member, the others declared. */
const MOCK_MEMBER_SECRET_SPEC = { name: "user_token", title: "Your BoondManager user token", description: "In BoondManager, your user menu > My Boond account, API section: the userToken shown for your workspace. https://ui.boondmanager.com/boondmanager/my-account/settings" };
const MOCK_MEMBER_SECRET_FIELD = { ...MOCK_MEMBER_SECRET_SPEC };
let mockMemberSecretSetAt: string | null = null;

/** The notice channels the demo's organisation offers (ADR 0294 §2): its Teams bot, then its mail relay. */
const MOCK_NOTICE_PROVIDERS: NoticeConnectors["providers"] = [
  { connector_type: "chat/slack", label: "Slack", needs: "bot_token", elsewhere: ["mode", "signing_secret", "app_token"], reaches: "account" },
  { connector_type: "chat/teams", label: "Microsoft Teams", needs: "client_secret", elsewhere: [], reaches: "account" },
  { connector_type: "notify/email", label: "E-mail", needs: null, elsewhere: ["to"], reaches: "email" },
];
const MOCK_NOTICE_TYPE: Record<string, string> = { "teams-bot": "chat/teams", "smtp-relay": "notify/email" };
let mockNoticeConnectors: string[] = ["teams-bot", "smtp-relay"];
let mockNoticeOrder: NoticeChannels["channels"] | null = null;

function mockNoticeSetting(connector: string): NoticeConnectors["offered"][number] {
  const type = MOCK_NOTICE_TYPE[connector] ?? mockOrgConnectorType(connector);
  const provider = MOCK_NOTICE_PROVIDERS.find((p) => p.connector_type === type);
  const account = provider?.reaches === "account";
  return {
    connector,
    state: provider ? "ready" : "missing",
    connector_type: provider?.connector_type ?? null,
    label: provider?.label ?? null,
    sign_in_type: account ? (type === "chat/teams" ? "chat_account/entra-oidc" : "chat_account/slack-oidc") : null,
    members_can_link: account ? true : null,
    package: type === "chat/teams" ? "tranibor-teams.zip" : null,
  };
}

const MOCK_NOTICE_PLACES: NoticeOptions["connectors"] = [
  {
    connector: "slack-acme",
    connector_type: "chat/slack",
    label: "Slack",
    target_schema: { type: "object", properties: { channel: { type: "string", title: "Channel" } }, required: ["channel"] },
    ready: true,
  },
  {
    connector: "smtp-relay",
    connector_type: "notify/email",
    label: "E-mail",
    target_schema: { type: "object", properties: { to: { type: "array", title: "Addresses", items: { type: "string" } } }, required: ["to"] },
    ready: true,
  },
  { connector: "teams-release", connector_type: "notify/teams", label: "Microsoft Teams", target_schema: { type: "object", properties: {} }, ready: true },
];
const MOCK_NOTICE_EVENTS: NoticeOptions["events"] = [
  { name: "finding.false_positives", label: "Too many findings are judged irrelevant" },
  { name: "finding.recorded", label: "An agent recorded a finding" },
  { name: "release.approval_requested", label: "A release train asks for an approval" },
  { name: "release.deployed", label: "A release train deployed" },
  { name: "work_item.decision_needed", label: "A decision or a task is waiting for someone" },
  { name: "work_item.decision_reminder", label: "A decision is still waiting" },
];
const MOCK_ORG_NOTICE_EVENTS: NoticeOptions["events"] = [
  { name: "agent.budget", label: "An agent nears or reaches its monthly budget" },
  { name: "assistant.budget", label: "An assistant nears or reaches its monthly budget" },
  { name: "memory.report", label: "The weekly report on the memory" },
  { name: "model.zero_spend", label: "A paid model's calls were counted at no cost" },
];
let mockOrgNoticeRules: Pick<OrgNoticeRules, "destinations" | "rules"> = { destinations: [], rules: [] };

const mockNotice = (
  id: string,
  event: string,
  title: string,
  line: string,
  over: Partial<NoticeRecordList["items"][number]> = {},
): NoticeRecordList["items"][number] => ({
  id,
  event,
  title,
  line,
  url: "/p/billing-api/board",
  destination: "team",
  status: "sent",
  attempts: 1,
  outcome: "sent",
  error: null,
  created_at: "2026-12-12T09:20:00Z",
  closed_at: "2026-12-12T09:20:04Z",
  ...over,
});

function mockProjectNotices(slug: string): NoticeRecordList {
  if (!mockProject(slug).config.notify?.destinations?.length) return { items: [] };
  return {
    items: [
      mockNotice("n-4", "work_item.decision_needed", "BILL-142 waits for a review", "Retry a declined card once"),
      mockNotice("n-3", "finding.recorded", "Critical finding recorded", "A token is written to the log", {
        destination: "on-call",
        status: "undelivered",
        attempts: 5,
        outcome: "failed",
        error: "ConnectTimeout",
      }),
      mockNotice("n-2", "release.deployed", "Release 1.42 is in production", "", {
        destination: "",
        status: "unrouted",
        attempts: 0,
        outcome: null,
      }),
      mockNotice("n-1", "work_item.decision_reminder", "BILL-137 still waits for a review", "", { status: "moot", attempts: 0, outcome: null }),
    ],
  };
}

function orgNoticeRulesApi(method: string, body: unknown): OrgNoticeRules {
  if (method === "PUT") {
    const { destinations = [], rules = [] } = body as OrgNoticeRulesPut;
    mockOrgNoticeRules = { destinations, rules };
  }
  return { ...mockOrgNoticeRules, events: MOCK_ORG_NOTICE_EVENTS, connectors: MOCK_NOTICE_PLACES };
}

/** The type of a connector a visitor of the demo has just set up. */
function mockOrgConnectorType(name: string): string | undefined {
  return MOCK_NOTICE_PROVIDERS.find((p) => name.startsWith(`notices-${p.connector_type.split("/")[1]}`))?.connector_type;
}

function noticeConnectorsApi(method: string, tried: string | undefined, body: unknown): NoticeConnectors | NoticeConnectorTest {
  if (tried) return { outcome: "sent", detail: null };
  if (method === "PUT") mockNoticeConnectors = [...(body as NoticeConnectorsPut).connectors];
  return {
    org: mockOrg.slug,
    web_push: true,
    offered: mockNoticeConnectors.map(mockNoticeSetting),
    available: Object.keys(MOCK_NOTICE_TYPE).filter((n) => !mockNoticeConnectors.includes(n)).map(mockNoticeSetting),
    providers: MOCK_NOTICE_PROVIDERS,
  };
}

function myNoticeChannelsApi(method: string, body: unknown): NoticeChannels {
  if (method === "PUT") mockNoticeOrder = (body as NoticeChannelsPut).channels;
  const offered: NoticeChannels["offered"] = [
    { channel: "web_push", label: null, reach: "no_device" },
    ...mockNoticeConnectors.map(mockNoticeSetting).map(({ connector, label, sign_in_type }) => ({
      channel: connector,
      label,
      reach: sign_in_type ? ("link_account" as const) : ("ready" as const),
    })),
  ];
  const names = offered.map((o) => o.channel);
  return {
    org: mockOrg.slug,
    channels: (mockNoticeOrder ?? names).filter((c) => names.includes(c)),
    offered,
    is_default: mockNoticeOrder === null,
  };
}

const mockLinkedAccounts: LinkedAccount[] = [
  {
    id: "la-1",
    org: "acme",
    user_id: "u1",
    provider: "github",
    base_url: "https://github.com",
    external_id: "583231",
    login: "octocat",
    avatar_url: null,
    profile_url: "https://github.com/octocat",
    verified: true,
    verified_at: "2026-11-02T09:00:00Z",
    connector: "github",
    created_by: "augustin@acme.dev",
    created_at: "2026-11-02T09:00:00Z",
  },
];
/** The forge instances the mock organisation configured. */
const mockForgeInstances = [
  { org: "acme", instance: "github", provider: "github", base_url: "https://github.com" },
  { org: "acme", instance: "forge", provider: "forgejo", base_url: "https://forge.acme.example" },
] as const;

let mockCeiling: { ceiling: Record<string, unknown> | null; updated_by?: string; updated_at?: string } = {
  ceiling: {
    budgets: { ticket_usd: { M: 20 } },
    network: { allow_domains: null, deny_domains: [], per_host_per_minute: 60 },
    permissions: { deny: ["egress(*.evil.example)", "mcp:*/delete_*"] },
    content: { secrets: "mask" },
  },
};

/** What the project's mock policy writes under `permissions:` (S91-25). */
const MOCK_PROJECT_PERMISSIONS: PermissionsIn = {
  deny: ["shell(terraform apply*)", "read(secrets/**)"],
  ask: ["connector:argocd.sync(application=*-prod)", "mcp:github/create_*"],
  allow: ["mcp:github/get_*"],
};

function globRegExp(glob: string): RegExp {
  return new RegExp(`^${glob.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*+/g, ".*")}$`);
}

/** The demo's decision function: the same grammar and precedence as the API's, enough to try a call. */
function mockTryCall(call: { kind: string; target?: string; name?: string; arguments?: Record<string, unknown> | null }) {
  const levels: Array<["ceiling" | "project", PermissionsIn]> = [
    ["ceiling", mockCeiling.ceiling?.permissions as PermissionsIn],
    ["project", MOCK_PROJECT_PERMISSIONS],
  ];
  const matches = (rule: string): boolean => {
    const r = parseRule(rule);
    if (!r || r.kind !== call.kind) return false;
    if (r.kind === "mcp") return globRegExp(r.target).test(call.target ?? "") && globRegExp(r.name).test(call.name ?? "");
    if (r.kind === "connector") {
      return (
        globRegExp(r.target).test(call.target ?? "") &&
        globRegExp(r.name).test(call.name ?? "") &&
        r.conditions.every((c) => globRegExp(c.pattern).test(String(call.arguments?.[c.argument] ?? "")) !== c.negated)
      );
    }
    return globRegExp(r.target).test(call.target ?? "");
  };
  const trail: Array<{ level: "ceiling" | "project"; effect: "allow" | "ask" | "deny"; rule: string | null }> = [];
  for (const [level, block] of levels) {
    let verdict: { effect: "allow" | "ask" | "deny"; rule: string | null } = { effect: block?.default ?? "allow", rule: null };
    for (const effect of ["deny", "ask", "allow"] as const) {
      const hit = (block?.[effect] ?? []).map(ruleText).find(matches);
      if (hit) {
        verdict = { effect, rule: hit };
        break;
      }
    }
    trail.push({ level, ...verdict });
  }
  const order = { deny: 0, ask: 1, allow: 2 };
  const decided = trail.reduce((a, b) => (order[b.effect] < order[a.effect] ? b : a));
  const sentence =
    decided.effect === "allow"
      ? decided.rule
        ? `Allowed by ${decided.rule} (${decided.level}).`
        : "Allowed: no rule says otherwise."
      : `${decided.effect === "deny" ? "Refused" : "A person must approve it"}${decided.rule ? ` by ${decided.rule}` : " by a default"} (${decided.level}).`;
  return { effect: decided.effect, rule: decided.rule, level: decided.rule ? decided.level : null, source: decided.rule ? "rule" : "default", trail, sentence };
}

/** The organisation's outbound proxy (ADR 0087), kept for the time of the page; the password is never stored here, as in the API. */
let mockOutboundProxy: OutboundProxyState = { proxy: null, updated_by: null, updated_at: null };
let mockProxyPassword = false;

/** The four outbound-proxy routes, as the API answers them (S40-26b implements the real ones). */
function outboundProxyApi(method: string, bare: string, body: unknown): unknown {
  if (!/^\/orgs\/[^/]+\/outbound-proxy(\/test)?$/.test(bare)) return undefined;
  if (bare.endsWith("/test")) {
    if (!mockOutboundProxy.proxy) throw new ApiError(404, { title: "Not Found", detail: "no outbound proxy is set" });
    const { endpoint, username } = mockOutboundProxy.proxy;
    if (username.includes("fail"))
      return { ok: false, exit_ip: null, country: null, error: `proxy ${endpoint} answered 407 Proxy Authentication Required`, elapsed_ms: 212, target: "https://ipinfo.io/json" };
    return { ok: true, exit_ip: "203.0.113.42", country: /country-([a-z]{2})/i.exec(username)?.[1]?.toUpperCase() ?? "FR", error: null, elapsed_ms: 640, target: "https://ipinfo.io/json" };
  }
  if (method === "PUT") {
    const put = body as OutboundProxyPut;
    if (put.password === undefined && !mockProxyPassword)
      throw new ApiError(422, { title: "Unprocessable Entity", detail: "a password is required the first time" });
    if (put.password !== undefined) mockProxyPassword = true;
    mockOutboundProxy = {
      proxy: {
        enabled: put.enabled,
        endpoint: put.endpoint,
        scheme: put.scheme,
        username: put.username,
        password_set: mockProxyPassword,
        applies_to: put.applies_to ?? ["web_fetch", "web_search", "knowledge_web", "search_engines"],
      },
      updated_by: me.email,
      updated_at: new Date().toISOString(),
    };
  }
  if (method === "DELETE") {
    mockOutboundProxy = { proxy: null, updated_by: null, updated_at: null };
    mockProxyPassword = false;
    return undefined;
  }
  return structuredClone(mockOutboundProxy);
}

/** The organisation's MCP gateway (ADR 0105), kept for the time of the page; the secret is never stored here, as in the API. */
let mockMcpGateway: McpGatewayState = {
  gateway: null,
  updated_by: null,
  updated_at: null,
  assertion: {
    issuer: "https://tranibor.example.com/orgs/acme",
    jwks_url: "https://tranibor.example.com/api/v1/orgs/acme/mcp-gateway/jwks.json",
    keys: [],
  },
};
let mockGatewaySecret = false;

function mockAssertionKey(): void {
  const keys = mockMcpGateway.assertion.keys.map((k) => ({ ...k, current: false }));
  keys.push({ kid: `key-${keys.length + 1}`, created_at: new Date().toISOString(), current: true });
  mockMcpGateway = { ...mockMcpGateway, assertion: { ...mockMcpGateway.assertion, keys } };
}

/** The five MCP-gateway routes, as the API answers them. */
function mcpGatewayApi(method: string, bare: string, body: unknown): unknown {
  if (!/^\/orgs\/[^/]+\/mcp-gateway(\/test|\/assertion-key)?$/.test(bare)) return undefined;
  if (bare.endsWith("/assertion-key")) {
    mockAssertionKey();
    return structuredClone(mockMcpGateway.assertion);
  }
  if (bare.endsWith("/test")) {
    if (!mockMcpGateway.gateway) throw new ApiError(404, { title: "Not Found", detail: "no MCP gateway is set" });
    const { server } = body as { server: string };
    if (server.includes("fail"))
      return { ok: false, server, protocol_version: null, server_info: null, tools: null, elapsed_ms: 212, error: "the gateway answered 502 Bad Gateway" };
    return { ok: true, server, protocol_version: "2025-06-18", server_info: { name: server, version: "1.0.0" }, tools: 3, elapsed_ms: 320, error: null };
  }
  if (method === "PUT") {
    const put = body as McpGatewayPut;
    if (put.auth.type !== "jwt_assertion" && put.secret === undefined && !mockGatewaySecret)
      throw new ApiError(422, { title: "Unprocessable Entity", detail: "a secret is required the first time" });
    if (put.auth.type === "jwt_assertion" && !put.audience)
      throw new ApiError(422, { title: "Unprocessable Entity", detail: "an audience is required for a signed assertion" });
    if (put.secret !== undefined) mockGatewaySecret = true;
    mockMcpGateway = {
      ...mockMcpGateway,
      gateway: {
        mode: put.mode,
        endpoint: put.endpoint,
        routing: put.routing,
        server_header: put.server_header ?? null,
        auth: put.auth,
        audience: put.audience ?? null,
        identity_header: put.identity_header ?? null,
        timeout_s: put.timeout_s ?? 30,
        secret_set: mockGatewaySecret,
      },
      updated_by: me.email,
      updated_at: new Date().toISOString(),
    };
    if (put.auth.type === "jwt_assertion" && mockMcpGateway.assertion.keys.length === 0) mockAssertionKey();
  }
  if (method === "DELETE") {
    const using = orgConnectors.filter((c) => c.type === "mcp-gateway").map((c) => c.name);
    if (using.length > 0)
      throw new ApiError(409, { title: "Conflict", detail: "connectors still go through the gateway", code: "gateway_in_use", connectors: using });
    mockMcpGateway = { ...mockMcpGateway, gateway: null, updated_by: null, updated_at: null };
    mockGatewaySecret = false;
    return undefined;
  }
  return structuredClone(mockMcpGateway);
}

/** The demo organisation, kept for the time of the page: the Organisation card on /admin renames it (S40-24). */
const mockOrg: { slug: string; name: string; role: string; currency: string; code_sessions: "on" | "off" } = {
  slug: "acme",
  name: "Northwind",
  role: "org_admin",
  currency: "EUR",
  // The demo's organisation has opened code sessions (ADR 0344), so that the door Code and its card show (S104-23).
  code_sessions: "on",
};

/** The demo project's policy, kept for the time of the page: the network card and the Policy editor write it (S41-22). */
/** What the demo agent asked for (S91-24): one granted, one refused, one waiting, one text that must stay text. */
const mockAsked: CapabilityAsked[] = [
  {
    kind: "host", name: "api.stripe.com", status: "granted", runs: 3, can_propose: true, proposed_version: null,
    reason: "Reconcile the refund the customer asked about.", refused_reason: null, decided_by: "marie@northwind.test",
    first_asked: iso(6 * 1440), last_asked: iso(1440), pending_request_id: null,
  },
  {
    kind: "tool", name: "jira_comment", status: "refused", runs: 1, can_propose: false, proposed_version: null,
    reason: "I would like to comment <b>on the ticket</b> directly.", refused_reason: "Comments go through the reviewer.", decided_by: "marie@northwind.test",
    first_asked: iso(3 * 1440), last_asked: iso(3 * 1440), pending_request_id: null,
  },
  {
    kind: "operation", name: "connector:entra.disable_account", status: "pending", runs: 1, can_propose: false, proposed_version: null,
    reason: "The leaver's account must be closed today.", refused_reason: null, decided_by: null,
    first_asked: iso(60), last_asked: iso(60), pending_request_id: "req-92",
  },
];

let mockPolicyYaml = [
  "budgets:",
  "  per_ticket_usd: 25",
  "delivery:",
  "  scope:",
  "    max_diff_files: 60",
  "sandbox:",
  "  network:",
  "    allow_domains:",
  "      - github.com",
  "      - pypi.org",
  "      - files.pythonhosted.org",
  "      - registry.npmjs.org",
  "    deny_domains: []",
  "    builtin_web_tools: allow",
  "permissions:",
  "  deny:",
  '    - "shell(terraform apply*)"',
  '    - "read(secrets/**)"',
  "  ask:",
  '    - "connector:argocd.sync(application=*-prod)"',
  '    - "mcp:github/create_*"',
  "  allow:",
  '    - "mcp:github/get_*"',
  "",
].join("\n");

/** The tighter of two caps, `null` being no cap. */
function lowest(a: number | null | undefined, b: number | null | undefined): number | null {
  const caps = [a, b].filter((c): c is number => typeof c === "number");
  return caps.length === 0 ? null : Math.min(...caps);
}

/** The demo project's effective network: its policy under the ceiling, plus the repository host (ADR 0070). */
function mockProjectNetwork(): ProjectNetwork {
  const own = readSandboxNetwork(mockPolicyYaml) ?? {};
  const ownAllow = own.allow_domains ?? [];
  const net = ((mockCeiling.ceiling ?? {}) as { network?: { allow_domains?: string[] | null; deny_domains?: string[]; per_host_per_minute?: number | null; per_run_per_minute?: number | null; builtin_web_tools?: string | null } }).network ?? {};
  const within = (host: string, outer: string) => outer === "*" || host === outer || host.endsWith(`.${outer}`);
  const cap = net.allow_domains;
  const outside = cap == null ? [] : ownAllow.filter((h) => !cap.some((o) => within(h, o)));
  const deny = net.deny_domains ?? [];
  const denied = (h: string) => deny.some((d) => within(h, d));
  return {
    policy: own,
    ceiling: (mockCeiling.ceiling as { network?: Record<string, unknown> } | null)?.network ?? null,
    effective: {
      allow: ownAllow.filter((h) => !outside.includes(h) && !denied(h)),
      deny: [...new Set([...deny, ...(own.deny_domains ?? [])])],
      implied: denied("github.com") ? [] : ["github.com"],
      per_host_per_minute: lowest(own.per_host_per_minute, net.per_host_per_minute),
      per_run_per_minute: lowest(own.per_run_per_minute, net.per_run_per_minute),
      org_per_host_per_minute: net.per_host_per_minute ?? null,
      builtin_web_tools: net.builtin_web_tools !== "deny" && own.builtin_web_tools !== "deny",
    },
    clamps: [
      ...outside.map((h) => `network.allow_domains: \`${h}\` is outside the organisation's allowed hosts`),
      ...ownAllow.filter(denied).map((h) => `network.allow_domains: \`${h}\` is denied by the organisation`),
    ],
  };
}

/**
 * A decision step's calibration (S52-06b): `route` measured on 42 observed decisions, a threshold
 * suggested; `urgent` on 12, too few for one.
 */
function stepCalibrationDemo(workflow: string, step: string): StepCalibration {
  const bins = (counts: number[], right: number[]) =>
    counts.map((count, index) => ({
      lower: index / 10,
      upper: (index + 1) / 10,
      count,
      mean_probability: count ? index / 10 + 0.05 : null,
      accuracy: count ? (right[index] ?? 0) / count : null,
    }));
  const thresholds = (points: Array<[number, number, number]>, observed: number) =>
    points.map(([threshold, count, right]) => ({
      threshold,
      count,
      coverage: observed ? count / observed : null,
      accuracy: count ? right / count : null,
    }));
  return {
    workflow,
    step,
    target_accuracy: 0.9,
    min_observed: 30,
    questions: [
      {
        question: "route",
        source: "decision_model",
        model: "platform/decide",
        model_version: "laya-0.4.21",
        count: 57,
        observed: 42,
        accuracy: 37 / 42,
        ece: 0.04,
        bins: bins([0, 0, 0, 0, 0, 2, 4, 6, 12, 18], [0, 0, 0, 0, 0, 1, 2, 5, 11, 18]),
        thresholds: thresholds(
          [
            [0.5, 42, 37],
            [0.55, 42, 37],
            [0.6, 40, 35],
            [0.65, 40, 35],
            [0.7, 36, 34],
            [0.75, 36, 34],
            [0.8, 30, 29],
            [0.85, 30, 29],
            [0.9, 18, 18],
            [0.95, 9, 9],
          ],
          42,
        ),
        suggested_threshold: 0.7,
        suggestion_reason: null,
      },
      {
        question: "urgent",
        source: "decision_model",
        model: "platform/decide",
        model_version: "laya-0.4.21",
        count: 15,
        observed: 12,
        accuracy: 10 / 12,
        ece: 0.09,
        bins: bins([0, 0, 0, 0, 0, 1, 1, 3, 3, 4], [0, 0, 0, 0, 0, 0, 1, 2, 3, 4]),
        thresholds: [],
        suggested_threshold: null,
        suggestion_reason: "12 observed decision(s): a threshold is suggested from 30 on",
      },
    ],
  };
}

/**
 * The routing's calibration (ADR 0123 §4, S52-12): the decision model's `workflow` answers, measured
 * like a step's `route`, beside a minimum confidence set below the suggested threshold.
 */
function routingCalibrationDemo(): RoutingCalibration {
  const { target_accuracy, min_observed, questions = [] } = stepCalibrationDemo("", "");
  // `router` is what the API answers for a routing record (S52-11); the contract's type does not name it yet.
  const routed = { ...questions[0]!, question: "workflow", source: "router" as string as QuestionCalibration["source"] };
  return { min_confidence: 0.5, target_accuracy, min_observed, questions: [routed] };
}

const mockNetworkActivity: NetworkActivity = {
  rows: [
    { host: "api.stripe.com", layer: "proxy", decision: "denied", reason: "not_allowed", count: 14, runs: 3, projects: ["billing-api"], agents: ["architect"], last_at: iso(35) },
    { host: "news.ycombinator.com", layer: "runner", decision: "denied", reason: "denied:news.ycombinator.com", count: 2, runs: 1, projects: ["checkout-web"], agents: [], last_at: iso(190) },
    { host: "vendor.example.com", layer: "broker", decision: "rate_limited", reason: "per_host_per_minute:60", count: 6, runs: 2, projects: ["billing-api"], agents: ["coordinator"], last_at: iso(75) },
    { host: "github.com", layer: "proxy", decision: "allowed", reason: "allowed:github.com", count: 412, runs: 38, projects: ["billing-api", "checkout-web"], agents: ["architect"], last_at: iso(2) },
  ],
};

/** The project's triggers as its configuration declares them, so that the demo lists what a form just wrote. */
const mockTriggers = (path: string): Trigger[] => {
  const slug = decodeURIComponent(/^\/projects\/([^/]+)/.exec(path)?.[1] ?? "").split(":").at(-1) ?? "";
  const declared = (mockProject(slug).config as { triggers?: TriggerConfig[] }).triggers ?? [];
  return declared.map(({ body: _body, responsible: _responsible, connector, ...trigger }) => ({
    ...trigger,
    connector: connector ?? null,
    url: connector ? null : `https://tranibor.example/api/v1/webhooks/triggers/acme/${slug}/${trigger.name}`,
    has_token: false,
    token_created_at: null,
  }));
};
const mockTriggerToken = {
  name: "incident",
  url: "https://tranibor.example/api/v1/webhooks/triggers/acme/billing-api/incident",
  token: "chtrg_demo",
  signing_secret: "chsig_demo",
};
const mockTriggerAck = {
  accepted: true,
  duplicate: false,
  outcome: "created_work_item",
  work_item_id: "wi-trigger-1",
  work_item_key: "BILLING-API-incident.demo",
  workflow: "default-simple",
};

/** A version that closes its catalogue and web, and leaves its model, extensions and memories to the project. */
function agentAccessFixture(agent: string, project: string): AgentAccess {
  return {
    guardrails: {
      rules: [
        { effect: "deny", rule: "egress(*.evil.example)", level: "ceiling", source: "rule", locked: true },
        { effect: "deny", rule: "mcp:*/delete_*", level: "ceiling", source: "rule", locked: true },
        { effect: "deny", rule: "shell(terraform apply*)", level: "project", source: "rule", locked: false },
        { effect: "ask", rule: "connector:argocd.sync(application=*-prod)", level: "project", source: "rule", locked: false },
        { effect: "ask", rule: "mcp:*/search_company", level: "agent", source: "rule", locked: false },
        { effect: "allow", rule: "mcp:github/get_*", level: "project", source: "rule", locked: false },
        { effect: "deny", rule: "write(secrets/**)", level: "project", source: "legacy", locked: false },
        { effect: "deny", rule: "write(.github/workflows/**)", level: "project", source: "legacy", locked: false },
        { effect: "deny", rule: "shell(kubectl)", level: "project", source: "legacy", locked: false },
        { effect: "deny", rule: "shell(git push --force)", level: "project", source: "legacy", locked: false },
        { effect: "deny", rule: "shell(sudo)", level: "project", source: "legacy", locked: false },
      ],
      defaults: [],
      content: [
        { name: "injection", value: "warn", level: "project", locked: false },
        { name: "secrets", value: "mask", level: "ceiling", locked: true },
      ],
      limits: [
        { name: "tool calls per run", value: "200", level: "platform" },
        { name: "budget per ticket (size M)", value: "$20", level: "ceiling", locked: true },
      ],
    },
    agent,
    version: 1,
    project,
    complete: false,
    inherits: ["model", "memory"],
    model: { requested: "profile:standard", resolved: "platform/standard", origin: "project" },
    tools: [
      { name: "run_step", source: "frame", origin: "frame" },
      { name: "read_file", source: "catalogue", origin: "agent", access: "read" },
      { name: "shell", source: "catalogue", origin: "refused", access: "write", reason: "the project does not open shell" },
      { name: "track_order", source: "connector", origin: "project", access: "read" },
      // The tools of the connectors at an outpost (ADR 0149 §10): where they live, and whether they answer now.
      ...orgConnectors
        .filter((c) => c.type === "mcp-outpost")
        .flatMap((c) =>
          (c.operations ?? [])
            .filter((o) => o.policy !== "forbidden")
            .map((o) => ({
              name: `${c.name}__${o.name}`,
              source: "connector" as const,
              origin: "agent" as const,
              access: o.access === "write" ? ("write" as const) : ("read" as const),
              outpost: whereItLivesNow(c),
            })),
        ),
      { name: "fetch", source: "web", origin: "agent" },
    ],
    knowledge: [{ name: "billing-runbooks", origin: "agent" }],
    memories: [{ name: "project:shared", origin: "project", mode: "write" }],
  };
}

/**
 * The artifacts the demo's search finds (S95-16), the latest first: those the person kept, by the title they have
 * now, and the one shared with them, by the title it was published under, while the organisation lets it be shared.
 */
function mockArtifactHits(needle: string): Omit<SearchHit, "kind">[] {
  const shared = (mockOrg as { artifacts_sharing?: string | null }).artifacts_sharing !== "off" ? [SHARED_GUIDE] : [];
  return [
    ...mockArtifacts.filter((a) => a.kept).map((a) => ({ key: a.id, title: a.title || a.name, detail: a.layout, layout: a.layout, at: a.updated_at })),
    ...shared.map((a) => ({ key: a.id, title: a.title, detail: a.owner.display_name, layout: null, at: a.published_at ?? "" })),
  ]
    .filter((a) => a.title.toLowerCase().includes(needle))
    .sort((a, b) => b.at.localeCompare(a.at))
    .map(({ key, title, detail, layout }) => ({ key, title, detail, layout }));
}

/** What the demo's search finds: its projects, artifacts, agents, skills, knowledge bases and connectors. */
function mockSearch(q: string, limit: number): SearchResults {
  const needle = q.trim().toLowerCase();
  const hits = (kind: SearchHit["kind"], found: Omit<SearchHit, "kind">[]): SearchGroup[] => {
    const kept = found.filter((h) => `${h.key} ${h.title} ${h.detail ?? ""}`.toLowerCase().includes(needle));
    return kept.length ? [{ kind, items: kept.slice(0, limit).map((h) => ({ kind, ...h })), more: kept.length > limit }] : [];
  };
  if (!needle) return { q, groups: [] };
  return {
    q,
    groups: [
      ...hits("project", projects.items.map((p) => ({ key: p.slug, title: p.name, detail: p.slug }))),
      ...hits("work_item", workItems.items.map((w) => ({ key: w.id, title: w.title, detail: `${w.tracker_key} · ${w.state}`, project: w.project_slug }))),
      ...hits("artifact", mockArtifactHits(needle)),
      ...hits("agent", agents.map((a) => ({ key: a.slug, title: a.display_name, detail: a.description ?? null }))),
      ...hits("skill", skills.map((k) => ({ key: k.slug, title: k.slug, detail: k.description ?? null }))),
      ...hits("knowledge_base", knowledgeBases.map((b) => ({ key: b.slug, title: b.name, detail: b.description ?? null }))),
      ...hits("connector", orgConnectors.map((c) => ({ key: c.name, title: c.name, detail: `${c.kind} · ${c.type}` }))),
    ],
  };
}

/** The demo person's discussions (S63-HOME), latest first: the home's "Pick up where you left off" and the Ask list. */
const mockDiscussions = [
  { id: "c-credit-notes", title: "Credit notes migration plan", scope_kind: "project", scope_ref: "p1", scope_name: "Billing API", needs_ok: true, pinned: false, last: 12, turns: 6, cost: 0.42 },
  { id: "c-scope-gate", title: "Why did the scope gate refuse BILL-142?", scope_kind: "organisation", scope_ref: null, scope_name: null, needs_ok: false, pinned: true, last: 120, turns: 3, cost: 0.11 },
  { id: "c-onboarding", title: "Onboarding checklist for the new joiner", scope_kind: "project", scope_ref: "p3", scope_name: "People Ops", needs_ok: false, pinned: false, last: 60 * 26, turns: 4, cost: 0.18 },
  { id: "c-release-notes", title: "Draft the release notes for 0.31", scope_kind: "organisation", scope_ref: null, scope_name: null, needs_ok: false, pinned: false, last: 60 * 50, turns: 2, cost: 0.07 },
].map((d) => ({
  id: d.id,
  title: d.title,
  agent: "ask",
  agent_version: 1,
  org: "acme",
  assistant: null,
  scope_kind: d.scope_kind as "organisation" | "project",
  scope_ref: d.scope_ref,
  scope_name: d.scope_name,
  pending_proposals: d.needs_ok ? 1 : 0,
  needs_ok: d.needs_ok,
  pinned: d.pinned,
  status: "idle" as const,
  turns: d.turns,
  cost_usd: d.cost,
  created_at: iso(d.last + 30),
  last_activity_at: iso(d.last),
  retention_days_left: 30,
  retention_days: 30,
}));

/**
 * The artifact the demo's Ask wrote in `c-release-notes` (S95-03, ADR 0295): a Markdown document in two versions,
 * the second from one edited passage. Its Office exports are the demo's sample files, not a layout of this text.
 */
const MOCK_NOTES_V1 = "# Release notes 0.31\n\n## What is new\n\n- Ask writes documents, previewed beside the discussion.\n- A work item's artifacts open in the same viewers.\n\n## Upgrading\n\nNo migration to run by hand.\n";
const MOCK_NOTES_V2 = MOCK_NOTES_V1.replace("No migration to run by hand.", "One migration runs at start-up; nothing to do by hand.");
const MOCK_NOTES_SOURCE: Record<number, string> = { 1: MOCK_NOTES_V1, 2: MOCK_NOTES_V2 };
const MOCK_NOTES_ID = "a-release-notes";
/** What its discussion had read when a version was written (S95-05): references and labels, never a content. */
const MOCK_NOTES_PROVENANCE: Artifact["provenance"] = {
  sources: [
    { kind: "knowledge", ref: { base: "engineering-handbook", document: "d-release-policy", version: "3" }, label: "Release policy", restricted: false },
    { kind: "connector", ref: { connector: "github", operation: "list_pull_requests" }, label: "github · list_pull_requests", restricted: false },
    { kind: "web", ref: { host: "semver.org" }, label: "semver.org", restricted: false },
  ],
  truncated: false,
  tainted: false,
};
const mockNotesVersion = (version: number, minutesAgo: number): Artifact => ({
  ...artifactOf("release-notes-0-31", version, "markdown", "markdown", "text/markdown", MOCK_NOTES_SOURCE[version]!.length, "assistant:c-release-notes", "", minutesAgo),
  produced_by: { run_id: "assistant:c-release-notes", stage: null, attempt: null, agent: null, agent_version: null },
  provenance: MOCK_NOTES_PROVENANCE,
  restricted: false,
});
const mockNotes = {
  id: MOCK_NOTES_ID,
  org: "acme",
  name: "release-notes-0-31",
  title: "Release notes 0.31",
  layout: "document" as "document" | "slides" | "sheet",
  origin: "c-release-notes",
  origin_exists: true,
  kept: true,
  kept_at: iso(60 * 48) as string | null,
  version: 2,
  type: "markdown",
  media_type: "text/markdown",
  size: MOCK_NOTES_V2.length,
  restricted: false,
  // Shared with nobody until the demo person shares it (S95-07): the first share publishes a version.
  shared: false,
  published_version: null as number | null,
  published_at: null as string | null,
  created_at: iso(60 * 50),
  updated_at: iso(60 * 49),
  versions: { items: [mockNotesVersion(2, 60 * 49), mockNotesVersion(1, 60 * 50)], meta: { has_more: false } },
  // The ticket's output it is a copy of (S95-11): none, an assistant wrote it.
  source: null as HeldArtifact["source"],
};
/**
 * A second kept artifact (S95-04): slides whose discussion was erased since, which only a kept one outlives. Its
 * version is restricted (S95-05): its discussion had read a restricted base, so sharing it asks twice (S95-07).
 */
const MOCK_REVIEW_SOURCE = "# Quarterly review\n\nWhat shipped\n\n# Next quarter\n\n- Sharing an artifact with a colleague\n";
const mockReview: typeof mockNotes = {
  ...mockNotes,
  id: "a-quarterly-review",
  name: "quarterly-review",
  title: "Quarterly review",
  layout: "slides",
  origin: "c-erased",
  origin_exists: false,
  kept_at: iso(60 * 24 * 20),
  version: 1,
  size: MOCK_REVIEW_SOURCE.length,
  restricted: true,
  created_at: iso(60 * 24 * 21),
  updated_at: iso(60 * 24 * 21),
  versions: {
    items: [
      {
        ...mockNotesVersion(1, 60 * 24 * 21),
        name: "quarterly-review",
        size: MOCK_REVIEW_SOURCE.length,
        produced_by: { run_id: "assistant:c-erased", stage: null, attempt: null, agent: null, agent_version: null },
        restricted: true,
        provenance: {
          sources: [
            { kind: "knowledge", ref: { base: "board-minutes", document: "d-q3", version: "1" }, label: "Board minutes", restricted: true },
            { kind: "file", ref: { file: "f-roadmap" }, label: "roadmap.xlsx", restricted: false },
          ],
          truncated: false,
          tainted: true,
        },
      },
    ],
    meta: { has_more: false },
  },
};
/** The demo person's artifacts, and the Markdown of each version. */
let mockArtifacts = [mockNotes, mockReview];
/** A head as a listing gives it: without its versions. */
const mockHeadOf = (artifact: typeof mockNotes) => Object.fromEntries(Object.entries(artifact).filter(([key]) => key !== "versions"));
const MOCK_ARTIFACT_SOURCE: Record<string, Record<number, string>> = { [MOCK_NOTES_ID]: MOCK_NOTES_SOURCE, [mockReview.id]: { 1: MOCK_REVIEW_SOURCE } };
/** A copy of an output of a ticket, held by the demo person from its first share (S95-11): no version copied yet. */
function mockCopyOf(item: string, revision: Artifact): typeof mockNotes {
  const ticket = ticketDetaille(item);
  const id = `a-${item}-${revision.name}`.replaceAll("_", "-");
  const copy: typeof mockNotes = {
    ...mockNotes,
    id,
    name: revision.name,
    title: revision.name,
    origin: `work-item:${item}`,
    origin_exists: false,
    kept: true,
    kept_at: iso(0),
    version: 0,
    type: revision.type,
    media_type: revision.media_type,
    size: revision.size,
    created_at: iso(0),
    updated_at: iso(0),
    versions: { items: [], meta: { has_more: false } },
    source: { output: revision.name, readable: true, work_item_id: item, key: ticket.tracker_key, title: ticket.title, project: ticket.project_slug, latest_version: null, version: null, published_version: null, suspended: false },
  };
  mockArtifacts = [copy, ...mockArtifacts];
  return copy;
}
const mockNotesMessages = [
  { role: "user", content: "Draft the release notes for 0.31 as a document." },
  { role: "assistant", content: "The notes are written: what is new, and how to upgrade.", response: 1, artifacts: [{ id: MOCK_NOTES_ID, name: mockNotes.name, title: mockNotes.title, version: 1, layout: mockNotes.layout }] },
  { role: "user", content: "Say that one migration runs at start-up." },
  { role: "assistant", content: "Done: the Upgrading section now says so.", response: 2, artifacts: [{ id: MOCK_NOTES_ID, name: mockNotes.name, title: mockNotes.title, version: 2, layout: mockNotes.layout }] },
];

/** A version of the demo's artifact as a file: its Markdown for `md`, a sample Office file otherwise. */
export async function mockArtifactExport(id: string, version: number, format?: string): Promise<Blob> {
  await new Promise((resolve) => setTimeout(resolve, 40));
  // A copy of a ticket's output says what the ticket's version of the same digest says (S95-11).
  const copied = mockArtifacts.find((each) => each.id === id && each.source)?.versions.items.find((each) => each.version === version)?.digest;
  const ticket = copied && artifacts.find((each) => each.digest === copied);
  const source = ticket ? String(ARTIFACT_CONTENT[`${ticket.name}@${ticket.version}`]?.[1]() ?? "") : (MOCK_ARTIFACT_SOURCE[id] ?? SHARED_SOURCE[id])?.[version];
  if (source === undefined) {
    const { ApiError } = await import("@/lib/api");
    throw new ApiError(404, { title: "Not found", detail: `Artifact ${id}@${version}` });
  }
  if (format === "md") return new Blob([source], { type: "text/markdown" });
  if (format === "pptx") return new Blob([fromBase64(DECK)], { type: PPTX_TYPE });
  if (format === "xlsx") return new Blob([fromBase64(WORKBOOK)], { type: XLSX_TYPE });
  return new Blob([fromBase64(MEMO)], { type: DOCX_TYPE });
}

export async function mockApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  await new Promise((resolve) => setTimeout(resolve, 40));
  const body: unknown = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
  // A test of an app's path (S112-35) is told the console's calls too: its pages must make none.
  if (typeof window !== "undefined" && !/^\/(me|public)\/apps\//.test(path))
    void (window as unknown as { __appWire?: (call: object) => unknown }).__appWire?.({ method, path, body: null, key: null });
  // The apps' own routes and their public ones (S112-12), in a module of their own.
  if (/^\/(me|public)\/apps\//.test(path)) {
    const { mockAppApi } = await import("./apps");
    return mockAppApi<T>(method, path, body, init.headers);
  }
  // The partner's page of customers (S112-34).
  if (/^\/orgs\/[^/]+\/(apps|app-catalogue|app-rollouts)(\/|\?|$)/.test(path)) {
    const { mockOrgAppApi } = await import("./apps");
    return mockOrgAppApi<T>(method, path, body);
  }
  // `@` and `/` in the box of a discussion (ADR 0362): reads sent as a POST, what is typed in the body.
  const offered = /^\/orgs\/[^/]+\/(mentionables|usable-skills)$/.exec(path);
  if (method === "POST" && offered) return (offered[1] === "mentionables" ? mockMentionables(body ?? {}) : mockUsableSkills(body ?? {})) as T;
  if (method !== "GET") recordWrite(method, path, body);
  const procedures = proceduresApi(method, path);
  if (procedures !== undefined) return procedures as T;
  const hr = peopleOpsApi(method, path.split("?")[0] ?? path, body);
  if (hr !== undefined) return hr as T;
  const own = scopedSkillsApi(method, path, body);
  if (own !== undefined) return own as T;
  const bare = path.split("?")[0] ?? path;
  const appearance = themeSwitchApi(method, bare, body);
  if (appearance !== undefined) return structuredClone(appearance) as T;
  // What a version reaches in a project (S60-03, ADR 0127): the five components, each with its origin.
  if (method === "GET" && /^\/orgs\/[^/]+\/agents\/[^/]+\/access$/.test(bare)) {
    const query = new URLSearchParams(path.split("?")[1] ?? "");
    return structuredClone(agentAccessFixture(decodeURIComponent(bare.split("/")[4] ?? ""), query.get("project") ?? "")) as T;
  }
  // The platform administrator's switch on a coding-agent backend (S42-07): the list answers with it.
  if (method === "PUT" && bare === "/platform/backends") {
    const update = body as { name: string; enabled: boolean; disabled_reason?: string | null };
    const target = platformBackends.find((b) => b.name === update.name);
    if (target) {
      target.enabled = update.enabled;
      target.disabled_reason = update.enabled ? null : (update.disabled_reason ?? null);
      return structuredClone(target) as T;
    }
  }
  const profileRoute = /^\/orgs\/([^/]+)\/members\/([^/]+)\/profile$/.exec(bare);
  if (method === "GET" && profileRoute) {
    return mockMemberProfile(decodeURIComponent(profileRoute[1] ?? ""), decodeURIComponent(profileRoute[2] ?? "")) as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/members\/[^/]+\/sessions\/revocation$/.test(bare)) {
    return { revoked: decodeURIComponent(bare.split("/")[4] ?? ""), ended: 1 } as T;
  }
  if (bare === "/me/avatar") {
    // The demo stores no file: a drawn photo stands in for the one uploaded (a `data:` image, allowed by the CSP).
    me.avatar_url = method === "PUT" ? MOCK_AVATAR : null;
    return (method === "PUT" ? { avatar_url: MOCK_AVATAR } : undefined) as T;
  }
  const memberLinks = /^\/orgs\/([^/]+)\/members\/([^/]+)\/linked-accounts(?:\/([^/]+))?$/.exec(bare);
  if (memberLinks) {
    const org = decodeURIComponent(memberLinks[1] ?? "");
    const userId = decodeURIComponent(memberLinks[2] ?? "");
    if (method === "POST") {
      const given = body as { provider?: LinkedAccount["provider"]; base_url?: string | null; external_id?: string | null; login: string };
      // Without an id, the API reads it from the forge's public profile (ADR 0245): the demo makes one up.
      const declared = {
        provider: given.provider ?? "github",
        base_url: given.base_url,
        login: given.login.trim(),
        external_id: given.external_id ?? String(583000 + mockLinkedAccounts.length),
      };
      const baseUrl = declared.base_url || (declared.provider === "gitlab" ? "https://gitlab.com" : "https://github.com");
      const sameInstance = (a: LinkedAccount) => a.org === org && a.provider === declared.provider && a.base_url === baseUrl;
      if (mockLinkedAccounts.some((a) => sameInstance(a) && a.external_id === declared.external_id && a.user_id !== userId)) {
        throw new ApiError(409, { title: "Conflict", detail: `this ${declared.provider} user id is already linked to another member` });
      }
      const kept = mockLinkedAccounts.findIndex((a) => sameInstance(a) && a.user_id === userId);
      const saved: LinkedAccount = {
        id: `la-${Date.now()}`,
        org,
        user_id: userId,
        provider: declared.provider,
        base_url: baseUrl,
        external_id: declared.external_id,
        login: declared.login,
        avatar_url: null,
        profile_url: null,
        verified: false,
        verified_at: null,
        connector: null,
        created_by: me.email,
        created_at: new Date().toISOString(),
      };
      if (kept >= 0) mockLinkedAccounts.splice(kept, 1, saved);
      else mockLinkedAccounts.push(saved);
      return structuredClone(saved) as T;
    }
    if (method === "DELETE") {
      const at = mockLinkedAccounts.findIndex((a) => a.id === decodeURIComponent(memberLinks[3] ?? ""));
      if (at >= 0) mockLinkedAccounts.splice(at, 1);
      return undefined as T;
    }
    const mine = mockLinkedAccounts
      .filter((a) => a.org === org && a.user_id === userId)
      .sort((a, b) => a.provider.localeCompare(b.provider) || a.base_url.localeCompare(b.base_url));
    return structuredClone(pageInOrder(mine, path)) as T;
  }
  // The home's reads (S63-HOME): what waits for the demo's person, the questions offered, their discussions.
  if (method === "GET" && bare === "/me/waiting") {
    const items = [...workItems.items, peopleOpsFixtures.waitingForBadge]
      .filter((w) => w.pending_request && !w.pending_request.decided_at)
      .map((w) => ({
        kind: "decision" as const,
        source: "human_step" as const,
        id: w.pending_request?.id ?? w.id,
        what: w.title,
        where: { org: "acme", project_slug: w.project_slug, work_item_id: w.id, work_item_key: w.tracker_key },
        since: w.pending_request?.requested_at ?? iso(0),
        open_path: `/p/${w.project_slug}/items/${w.id}`,
      }));
    return structuredClone({ count: items.length, items }) as T;
  }
  if (method === "GET" && bare === "/me/suggestions") {
    return structuredClone({
      about: "organisation",
      items: [
        { key: "waiting", params: { count: 2 } },
        { key: "item_moved", params: { key: "acme/billing-api#123", project: "Billing API" } },
        { key: "changed_everywhere", params: {} },
      ],
    }) as T;
  }
  // The MCP servers Ask can use (S63-119): what an administrator opened, and what a member may use as themselves.
  if (method === "GET" && /^\/orgs\/[^/]+\/ask\/connectors$/.test(bare)) {
    return structuredClone({
      items: [
        { name: "figures", description: "Group figures", identity: "user_exchange", not_offerable: null, availability: "all_projects", offered: true, read_operations: 24, offered_operations: 24, left_out: [] },
        { name: "jira", description: "Tickets", identity: "user_consent", not_offerable: null, availability: "selected_projects", offered: false, read_operations: 9, offered_operations: 0, left_out: [] },
        { name: "github", description: null, identity: null, not_offerable: "own_identity_only", availability: "all_projects", offered: false, read_operations: 0, offered_operations: 0, left_out: [] },
      ],
      tool_cap: 200,
      can_change: true,
      ask_installation: "ask",
    }) as T;
  }
  if (method === "GET" && bare === "/me/conversations/sources") {
    return structuredClone({
      items: [{ connector: "figures", title: "Group figures", identity: "user_exchange", state: "ready", connect_url: null, website_url: "https://figures.example.com", tools: 24 }],
    }) as T;
  }
  // What Ask can read (S63-71): the demo's bases, none kept from it.
  if (method === "GET" && /^\/orgs\/[^/]+\/ask\/knowledge$/.test(bare)) {
    const bases: AskKnowledge["bases"] = knowledgeBases.map((b) => ({
      slug: b.slug,
      name: b.name,
      scope: b.scope,
      serving_mode: "files",
      restricted: false,
      hidden_from_ask: false,
      groups: [],
      projects: b.scope === "projects" ? [projects.items[0]!.slug] : [],
      grants: [],
      searched_by_ask: true,
    }));
    return { max_bases_per_search: 8, bases, ask_installation: "ask" } satisfies AskKnowledge as T;
  }
  // A discussion opened in the demo lasts as long as the page; no model answers in it.
  if (method === "POST" && bare === "/me/conversations") {
    const about = (body as { about?: { kind?: string; ref?: string } } | undefined)?.about;
    const project = about?.kind === "project" ? projects.items.find((p) => p.slug === about.ref || p.id === about.ref) : undefined;
    const opened: (typeof mockDiscussions)[number] = {
      ...mockDiscussions[1]!,
      id: `c-demo-${mockDiscussions.length + 1}`,
      title: "",
      scope_kind: project ? "project" : "organisation",
      scope_ref: project?.id ?? null,
      scope_name: project?.name ?? null,
      pinned: false,
      turns: 0,
      cost_usd: 0,
      created_at: iso(0),
      last_activity_at: iso(0),
    };
    mockDiscussions.unshift(opened);
    return structuredClone({ ...opened, messages: [] }) as T;
  }
  if (method === "GET" && bare === "/me/conversations") {
    return structuredClone({ items: mockDiscussions, meta: { has_more: false } }) as T;
  }
  const myDiscussion = /^\/me\/conversations\/([^/]+)$/.exec(bare);
  if (method === "GET" && myDiscussion) {
    const found = mockDiscussions.find((d) => d.id === myDiscussion[1]);
    if (found) return structuredClone({ ...found, messages: found.id === mockNotes.origin ? mockNotesMessages : [] }) as T;
  }
  // The artifacts the person holds (S95-03, S95-04): the list of those kept, a head with the versions the server
  // numbered, keeping and erasing. Stopping to keep one whose discussion is gone is refused, as the API does.
  if (method === "GET" && bare === "/me/artifacts") {
    const asked = new URLSearchParams(path.split("?")[1] ?? "");
    const [kept, scheduled] = [asked.get("kept"), asked.get("scheduled")];
    // No demo artifact has a schedule (S108-04).
    const items = scheduled === "true" ? [] : mockArtifacts.filter((a) => kept === null || String(a.kept) === kept).map(mockHeadOf);
    return structuredClone({ items, meta: { has_more: false } }) as T;
  }
  // Sharing by grant (S95-07): who reads an artifact, the version they read, and what is shared with the person.
  const sharing = artifactSharingApi(method, bare, body, mockArtifacts, {
    sharing: () => (mockOrg as { artifacts_sharing?: "all" | "not_restricted" | "off" | null }).artifacts_sharing ?? "all",
    org: mockOrg,
    me: "u1",
    members: memberships,
    projects: projects.items,
    now: () => iso(0),
    outputs: (_item, output) => artifacts.filter((each) => each.name === output).reverse(),
    hold: mockCopyOf,
  });
  if (sharing !== undefined) return structuredClone(sharing) as T;
  // The demo declares no host for pages (`pages` in its edition): nothing runs, as the API answers it (S95-15).
  if (method === "POST" && /^\/(artifacts\/[^/]+\/versions|work-items\/[^/]+\/artifacts)\/[^/]+\/page$/.test(bare)) {
    throw new ApiError(409, { title: "The page does not run", detail: "this deployment declares no host for pages (TRANIBOR_CONTENT_ORIGIN)", code: "no_content_origin" });
  }
  // No demo artifact was made by a script (S102-06): it has no recipe, as the API answers, and so no automation.
  // Nor is any offered to a group (S102-11): its offers are refused the same way.
  const recipeOf = /^\/artifacts\/([^/]+)\/(?:recipe(\/params)?|offers)$/.exec(bare);
  if (method === "GET" && recipeOf && mockArtifacts.some((a) => a.id === recipeOf[1])) {
    throw new ApiError(409, { title: "Conflict", detail: "this artifact was not made by a script: it has no recipe", code: "no_recipe" });
  }
  // No tool is offered in the demo (S102-11): the members' list and the administrators' are empty.
  if (method === "GET" && (bare === "/me/tool-offers" || /^\/orgs\/[^/]+\/tool-offers$/.test(bare))) {
    return { items: [], meta: { has_more: false, next_cursor: null } } as T;
  }
  const myArtifact = /^\/artifacts\/([^/]+)(\/keep)?$/.exec(bare);
  const heldArtifact = myArtifact && mockArtifacts.find((a) => a.id === myArtifact[1]);
  if (heldArtifact && myArtifact) {
    if (method === "GET" && !myArtifact[2]) return structuredClone(heldArtifact) as T;
    if (method === "DELETE" && !myArtifact[2]) {
      mockArtifacts = mockArtifacts.filter((a) => a !== heldArtifact);
      return undefined as T;
    }
    if (method === "DELETE" && heldArtifact.shared) {
      // Others read it: it stays kept for them until its owner stops sharing it (S95-06).
      throw new ApiError(409, { title: "State conflict", detail: "this artifact is shared: stop sharing it first", code: "shared" });
    }
    if (method === "DELETE" && heldArtifact.source) {
      throw new ApiError(409, { title: "State conflict", detail: "this artifact is a copy of a ticket's output: it stays until you erase it", code: "from_a_work_item" });
    }
    if (method === "DELETE" && heldArtifact.kept && !heldArtifact.origin_exists) {
      throw new ApiError(409, { title: "State conflict", detail: "the discussion that wrote this artifact no longer exists: it stays kept until you erase it", code: "discussion_gone" });
    }
    if (method === "PUT" && !heldArtifact.kept) heldArtifact.kept_at = iso(0);
    if (method === "DELETE") heldArtifact.kept_at = null;
    heldArtifact.kept = method === "PUT";
    return structuredClone(mockHeadOf(heldArtifact)) as T;
  }
  // The secrets a plugin's server asks of each member (ADR 0278): the demo's server asks one, never shows it.
  if (method === "GET" && bare === "/me/connector-secrets") {
    return structuredClone({
      items: [
        {
          org: "acme",
          connector: "boondmanager",
          plugin: "boondmanager",
          fields: [{ ...MOCK_MEMBER_SECRET_FIELD, set: mockMemberSecretSetAt !== null, updated_at: mockMemberSecretSetAt }],
        },
      ],
    }) as T;
  }
  const mySecret = /^\/me\/connector-secrets\/([^/]+)\/([^/?]+)/.exec(bare);
  if (mySecret && method === "PUT") {
    mockMemberSecretSetAt = new Date().toISOString();
    return { ...MOCK_MEMBER_SECRET_FIELD, set: true, updated_at: mockMemberSecretSetAt } as T;
  }
  if (mySecret && method === "DELETE") {
    mockMemberSecretSetAt = null;
    return undefined as T;
  }
  if (method === "GET" && /^\/orgs\/[^/]+\/connectors\/[^/]+\/member-secrets$/.test(bare)) {
    return structuredClone({
      connector: "boondmanager",
      fields: [MOCK_MEMBER_SECRET_SPEC],
      members: [{ user_id: "u2", email: "claire@acme.dev", display_name: "Claire", fields: [{ name: "user_token", updated_at: "2026-12-08T09:00:00Z" }] }],
    }) as T;
  }
  if (method === "DELETE" && /^\/orgs\/[^/]+\/connectors\/[^/]+\/member-secrets\/[^/]+\/[^/]+$/.test(bare)) return undefined as T;
  if (bare === "/me/notice-channels") return myNoticeChannelsApi(method, body) as T;
  if (/\/notice-destinations\/[^/]+\/signing-key$/.test(bare)) return { key: "trnotice_demo", version: 1 } as T;
  if (/^\/(projects|orgs)\/[^/]+\/notice-destinations\/[^/]+\/test$/.test(bare)) return { outcome: "sent", detail: null } as T;
  const projectNotices = /^\/projects\/([^/]+)\/(notice-options|notices)$/.exec(bare);
  if (projectNotices?.[2] === "notices") return mockProjectNotices(projectNotices[1]!) as T;
  if (projectNotices) return { events: MOCK_NOTICE_EVENTS, connectors: MOCK_NOTICE_PLACES, own_connector: false } satisfies NoticeOptions as T;
  if (/^\/orgs\/[^/]+\/notice-rules$/.test(bare)) return orgNoticeRulesApi(method, body) as T;
  if (/^\/orgs\/[^/]+\/notices$/.test(bare)) return { items: [] } satisfies NoticeRecordList as T;
  const notices = /^\/orgs\/([^/]+)\/notice-connectors(?:\/([^/]+)\/test)?$/.exec(bare);
  if (notices) return noticeConnectorsApi(method, notices[2], body) as T;
  if (method === "GET" && bare === "/me/linked-accounts") {
    return structuredClone({ items: mockLinkedAccounts.filter((a) => a.user_id === "u1"), instances: [...mockForgeInstances] }) as T;
  }
  const myLink = /^\/me\/linked-accounts\/([^/]+)$/.exec(bare);
  if (method === "DELETE" && myLink) {
    const at = mockLinkedAccounts.findIndex((a) => a.id === decodeURIComponent(myLink[1] ?? "") && a.user_id === "u1");
    if (at >= 0) mockLinkedAccounts.splice(at, 1);
    return undefined as T;
  }
  if (method === "POST" && /^\/me\/linked-accounts\/[^/]+\/start$/.test(bare)) {
    // The demo has no forge to sign in to: the browser comes straight back as the callback would.
    return { authorization_url: "/account?link_error=forge_unreachable#linked-accounts" } as T;
  }
  if (method === "PATCH" && /^\/orgs\/[^/]+$/.test(bare)) {
    const update = body as { name?: string; slug?: string; currency?: string };
    if (update.slug === "taken") throw new ApiError(409, { title: "Conflict", detail: "organisation `taken` already exists" });
    Object.assign(mockOrg, Object.fromEntries(Object.entries(update).filter(([, v]) => v !== undefined)));
    return structuredClone(mockOrg) as T;
  }
  if (/^\/orgs\/[^/]+\/outbound-proxy/.test(bare)) return outboundProxyApi(method, bare, body) as T;
  if (/^\/orgs\/[^/]+\/mcp-gateway/.test(bare)) return mcpGatewayApi(method, bare, body) as T;
  if (method === "GET" && /^\/orgs\/[^/]+\/memory\/ab-report$/.test(bare)) {
    const weeks = Number(new URLSearchParams(path.split("?")[1] ?? "").get("weeks") ?? "4");
    return {
      org: "acme",
      weeks,
      since: "2026-10-01T00:00:00Z",
      with_memory: { projects: ["billing-api"], tickets: 18, first_pass_acceptance_rate: 0.72, cost_per_ticket_usd: 1.8 },
      without_memory: { projects: ["checkout-web"], tickets: 15, first_pass_acceptance_rate: 0.53, cost_per_ticket_usd: 2.4 },
      verdict: "Memory helps: more tickets merge at first pass, at a lower cost.",
      detail: `Over ${weeks} weeks, 33 tickets in two projects. The groups are small: read the gap as a signal, not a proof.`,
    } as T;
  }
  if (method === "GET" && /^\/orgs\/[^/]+\/budget-alerts$/.test(bare)) {
    // Filtered like the server (ADR 0206): status (open by default), then the project; the two demo alerts fit one page.
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const status = search.get("status") ?? "open";
    const project = search.get("project");
    const items = budgetAlerts.filter(
      (alert) => (status === "all" || alert.status === status) && (!project || (alert.scope === "project" && alert.subject === project)),
    );
    return { items, meta: { has_more: false, next_cursor: null } } as T;
  }
  // The three paged lists of the person (ADR 0206): the mock filters and pages as the server does, so a
  // screen that forgot "More" or filtered in the browser is caught here too.
  if (method === "GET" && (bare === "/orgs" || bare === "/me/tokens" || bare === "/me/sessions")) {
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const needle = (search.get("q") ?? "").toLowerCase();
    let rows: unknown[];
    if (bare === "/orgs") {
      const slug = search.get("slug");
      rows = [{ ...mockOrg, aliases: [] as string[] }].filter(
        (o) =>
          (!slug || o.slug === slug || o.aliases.includes(slug)) &&
          (!needle || o.slug.includes(needle) || o.name.toLowerCase().includes(needle)),
      );
    } else if (bare === "/me/tokens") {
      const kind = search.get("kind");
      const id = search.get("id");
      rows = myTokens.filter(
        (t) =>
          (!id || t.id === id) &&
          (!needle || t.name.toLowerCase().includes(needle)) &&
          (kind === null || (t.scopes ?? []).some((x) => x.startsWith("mcp:")) === (kind === "mcp")),
      );
    } else {
      const current = search.get("current");
      rows = mySessions.filter((x) => current === null || x.current === (current === "true"));
    }
    const limit = Number(search.get("limit") ?? 50);
    const start = Number(search.get("cursor") ?? 0);
    const items = rows.slice(start, start + limit);
    const more = start + limit < rows.length;
    return { items, meta: { has_more: more, next_cursor: more ? String(start + limit) : null } } as T;
  }
  if (method === "GET" && bare === "/platform/gateway/keys") {
    // Filtered like the server (ADR 0206); the two demo keys fit one page.
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const needle = (search.get("q") ?? "").toLowerCase();
    const state = search.get("state");
    const items = mockGatewayKeys.filter(
      (key) =>
        (state === null || key.revoked === (state === "revoked")) &&
        (!needle || [key.key_id, key.run_id, key.project_slug].some((field) => field?.toLowerCase().includes(needle))),
    );
    return { items, meta: { has_more: false, next_cursor: null } } as T;
  }
  if (/^\/orgs\/[^/]+\/policy-ceiling$/.test(bare)) {
    if (method === "PUT") {
      mockCeiling = { ceiling: (body as { ceiling: Record<string, unknown> | null }).ceiling, updated_by: me.email, updated_at: new Date().toISOString() };
    }
    return structuredClone(mockCeiling) as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/permissions\/try$/.test(bare)) {
    return mockTryCall((body as { call: Parameters<typeof mockTryCall>[0] }).call) as T;
  }
  if (method === "GET" && /^\/projects\/[^/]+\/network$/.test(bare)) return mockProjectNetwork() as T;
  if (method === "PUT" && /^\/projects\/[^/]+\/policy$/.test(bare)) mockPolicyYaml = (body as { yaml: string }).yaml;
  if (method === "GET" && /^\/orgs\/[^/]+\/network-activity$/.test(bare)) {
    const refused = new URLSearchParams(path.split("?")[1] ?? "").get("refused") === "true";
    return { rows: structuredClone(mockNetworkActivity.rows.filter((r) => !refused || r.decision !== "allowed")), has_more: false } as T;
  }
  // The release channels of the agents (S40-02): production, testing, the checks, the history.
  if (typeof window !== "undefined") (window as unknown as { __mockAgents?: Agent[] }).__mockAgents = agents;
  const channels = agentReleasesApi(method, path.split("?")[0] ?? path, path.split("?")[1] ?? "", body, agents, me.email);
  if (channels !== undefined) return structuredClone(channels) as T;
  const social = agentSocialApi(method, path.split("?")[0] ?? path, body, agents, me.email);
  if (social !== undefined) return structuredClone(social) as T;
  const network = egressApi(method, path.split("?")[0] ?? path, body);
  if (network !== undefined) return network as T;
  const mcpAsks = mcpRequestsApi(method, path.split("?")[0] ?? path, path.split("?")[1] ?? "", body);
  if (mcpAsks !== undefined) return mcpAsks as T;
  // The person's own AI accounts (ADR 0303).
  const lent = lentSubscriptionsApi(method, bare, body);
  if (lent !== undefined) return lent as T;
  // What the person agreed to accept in advance (ADR 0404).
  const agreed = standingAcceptancesApi(method, bare, body);
  if (agreed !== undefined) return agreed as T;
  // The organisation's data policy and its report (S106-19, ADR 0351).
  const dataPolicy = dataPolicyApi(method, path.split("?")[0] ?? path, body);
  if (dataPolicy !== undefined) return dataPolicy as T;
  // The model providers of the organisation and of the platform (S91-23, ADR 0258).
  const providers = providersApi(method, path.split("?")[0] ?? path, body);
  if (providers !== undefined) return providers as T;
  // The organisation's code sessions and their revocation (ADR 0344).
  const codeSessions = codeSessionsApi(method, path, body);
  if (codeSessions !== undefined) return codeSessions as T;
  // My space and Administration › Spaces (ADR 0348). A delete answers nothing, as the API's 204 does.
  if (/^\/orgs\/[^/]+\/(me\/space|space-policy|spaces)(\/|$|\?)/.test(path)) return mySpaceApi(method, path, body) as T;
  // The organisation's usage by month, and every organisation's (ADR 0383).
  const usage = method === "GET" ? usageApi(path, mockOrg, mockModelSpend) : undefined;
  if (usage !== undefined) return usage as T;
  // What is running, and stopping it (S64-06): the list, a run's cancel, an agent's stop.
  const activity = activityApi(method, path, body);
  if (activity !== undefined) return activity as T;
  const plugins = pluginsApi(method, bare, body, orgConnectors);
  if (plugins !== undefined) return plugins as T;
  // The person's own runner (S89-54): read-only in the demo.
  if (method === "GET" && bare === "/me/runners") return structuredClone(myRunners) as T;
  // The organisation's outposts (ADR 0147): the list, one outpost, its instances and its recent calls.
  if (/^\/orgs\/[^/]+\/outposts(\/|$)/.test(bare)) {
    return structuredClone(outpostsApi(method, bare, path.split("?")[1] ?? "", body, orgConnectors, me.email)) as T;
  }
  // A person hands files to a work item (ADR 0201): the stored artifacts, as the API answers 201.
  const handing = /^\/work-items\/([^/]+)\/files$/.exec(bare);
  if (method === "POST" && handing && init.body instanceof FormData) {
    const files = init.body.getAll("files").filter((part): part is File => typeof part !== "string");
    return files.map((file, index) => ({
      ...artifactOf(file.name.replace(/[^A-Za-z0-9_.-]+/g, "-"), 1, "file", "file", file.type || "application/octet-stream", file.size, "", "", 0 - index),
      produced_by: { run_id: "", stage: null, attempt: null, agent: null, agent_version: null },
      handed_by: "person" as const,
    })) as T;
  }
  const filed = /^\/projects\/([^/]+)\/work-items$/.exec(path.split("?")[0] ?? path);
  if (method === "POST" && filed) {
    // Filing on a project whose tracker is external: the issue is created there, the work item takes its key (ADR 0059).
    const reqBody = (body ?? {}) as WorkItemCreate;
    const jira = /checkout-web$/.test(decodeURIComponent(filed[1]!));
    const made = {
      ...item(`w-new-${filedOnTheMock.length + 1}`, jira ? `CHK-${101 + filedOnTheMock.length}` : `BILL-${900 + filedOnTheMock.length}`, reqBody.title, "inbox", "Inbox", { size: reqBody.size ?? undefined }),
      url: jira ? `https://jira.example/browse/CHK-${101 + filedOnTheMock.length}` : null,
    } as WorkItemDto;
    if (jira) filedOnTheMock.push(made);
    return made as T;
  }
  if (method === "GET" && /^\/projects\/[^/]*checkout-web\/work-items$/.test(path.split("?")[0] ?? path) && filedOnTheMock.length)
    return { items: filedOnTheMock, meta: { has_more: false } } as T;
  if (method === "POST" && path === "/workflows/validate") {
    // Like the API: a text without `states:` is not a workflow, and is not drawn.
    const yamlText = String((JSON.parse(String(init.body ?? "{}")) as { yaml?: string }).yaml ?? "");
    if (/name: release-full/.test(yamlText)) return releaseFullValidation as T;
    if (/name: dev-complex/.test(yamlText)) return devComplexValidation as T;
    if (!/^states:/m.test(yamlText)) {
      return { valid: false, errors: [{ code: "workflow.states", message: "a workflow declares its states", line: 1, column: 1 }], warnings: [] } as T;
    }
    return workflowValidation as T;
  }
  const grantsRoute = /^\/orgs\/[^/]+\/knowledge\/([^/]+)\/grants$/.exec(path);
  if (grantsRoute && method === "PUT") {
    const written = ((body as { grants?: Array<Record<string, unknown>> }).grants ?? []).map((g) => ({
      ...g,
      display: String(g.subject),
      pending: String(g.subject).includes("@"),
      created_by: "lea@northwind.dev",
    }));
    writtenGrants.set(decodeURIComponent(grantsRoute[1] ?? ""), written);
    return { grants: written } as T;
  }
  if (grantsRoute && method === "GET") return { grants: writtenGrants.get(decodeURIComponent(grantsRoute[1] ?? "")) ?? [] } as T;
  const baseRoute = /^\/orgs\/[^/]+\/knowledge\/([^/]+)$/.exec(path);
  if (baseRoute && method === "PATCH") {
    const slug = decodeURIComponent(baseRoute[1] ?? "");
    const known = [...knowledgeBases, readOnlyKnowledgeBase].find((b) => b.slug === slug) ?? knowledgeBase;
    const patch = body as Partial<KnowledgeBase>;
    if (patch.name !== undefined || patch.description !== undefined) {
      // Like the API: the name stays when absent, a null description removes it; the next read shows both.
      const before = editedProperties.get(known.slug) ?? { name: known.name, description: known.description };
      editedProperties.set(known.slug, {
        name: patch.name ?? before.name,
        description: patch.description === undefined ? before.description : patch.description,
      });
    }
    return { ...withWrittenGrants(known), ...(body as object) } as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/knowledge$/.test(path)) {
    // The base created, as the body says it (its slug, scope and projects): the page opens it next.
    return { ...knowledgeBase, documents: [], document_count: 0, documents_by_status: {}, ...(body as object) } as T;
  }
  if (method === "POST" && /^\/projects\/[^/]+\/knowledge$/.test(path)) {
    // A base owned by the project: scoped to it by the API, not by the body.
    const slug = decodeURIComponent(path.split("/")[2] ?? "");
    return {
      ...knowledgeBase,
      documents: [],
      document_count: 0,
      documents_by_status: {},
      ...(body as object),
      scope: "projects",
      projects: [slug],
      owner_project: slug,
    } as T;
  }
  if (method === "GET" && /^\/orgs\/[^/]+\/acme\/branding\/files\/[^/]+\/details$/.test(bare)) {
    // What the file in place is (S95-21): its name, size, type, when and by whom it was sent.
    return {
      name: "logo.svg",
      bytes: DEMO_LOGO_SVG.length,
      media_type: "image/svg+xml",
      uploaded_at: "2026-12-18T09:30:00Z",
      uploaded_by: "Augustin",
    } as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/acme\/branding\/files$/.test(path)) {
    // An upload (S42-13): the answer carries the `ref` the field then holds. A served sample file, so the thumbnail draws.
    return { ref: "/api/v1/mock-theme-assets/logo.svg" } as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/scim\/tokens$/.test(path)) {
    // The secret exists only here, once: the console shows it and does not keep it.
    return { id: "t2", name: "okta", token: "scim_demo_shown_once" } as T;
  }
  // A developer surface's sign-in code (S67-05): the demo knows one, for the page to show.
  const deviceCode = /^\/auth\/device\/requests\/([^/]+)(\/decision)?$/.exec(path);
  if (deviceCode && method === "GET") {
    return {
      user_code: decodeURIComponent(deviceCode[1]!).toUpperCase(),
      client_kind: "cli",
      client_name: "tranibor 0.27.8 on a laptop",
      org: null,
      expires_at: "2026-11-16T14:00:00Z",
    } as T;
  }
  if (deviceCode && method === "POST") return undefined as T;
  // The relay door of a personal installation, as a phone meets it (ADR 0242 §4, S89-46): the sign-in page lists
  // the passkey, a pairing link is exchanged, and a passkey assertion re-authenticates the session (the time kept
  // in the tab's storage, which a full navigation, as the step-up's, does not empty).
  if (method === "GET" && bare === "/auth/methods") {
    return { posture: "personal", door: "relay", methods: ["passkey", "device_pairing"] } as T;
  }
  if (method === "POST" && bare === "/auth/device/session") return undefined as T;
  if (method === "POST" && bare === "/auth/passkey") {
    window.sessionStorage.setItem(DEMO_REAUTH_KEY, String(Date.now()));
    return undefined as T;
  }
  // Passkeys (ADR 0242 §4): the options name the page's own host as RP ID, so a browser's authenticator (or a
  // test's virtual one) can answer them; the demo keeps what is registered and verifies nothing.
  if (method === "GET" && bare === "/me/passkeys") return { items: structuredClone(myPasskeys) } as T;
  if (method === "POST" && bare === "/me/passkeys/options") {
    return {
      public_key: {
        rp: { name: "Tranibor", id: window.location.hostname },
        user: { id: demoBase64url(16), name: me.email, displayName: me.display_name ?? me.email },
        challenge: demoBase64url(32),
        pubKeyCredParams: [
          { type: "public-key", alg: -8 },
          { type: "public-key", alg: -7 },
          { type: "public-key", alg: -257 },
        ],
        timeout: 300000,
        excludeCredentials: [],
        authenticatorSelection: { residentKey: "required", requireResidentKey: true, userVerification: "required" },
        attestation: "none",
      },
    } as T;
  }
  if (method === "POST" && bare === "/me/passkeys") {
    const registered = body as { name: string; credential: { id?: unknown; response?: { attestationObject?: unknown } } };
    if (typeof registered.credential?.response?.attestationObject !== "string") {
      throw new ApiError(422, { title: "Unprocessable entity", detail: "this passkey could not be registered" });
    }
    const passkey: Passkey = {
      id: `pk-${myPasskeys.length + 1}`,
      name: registered.name,
      created_at: new Date().toISOString(),
      last_used_at: null,
    };
    myPasskeys = [passkey, ...myPasskeys];
    return structuredClone(passkey) as T;
  }
  if (method === "DELETE" && /^\/me\/passkeys\/[^/]+$/.test(bare)) {
    const id = decodeURIComponent(bare.split("/").at(-1)!);
    myPasskeys = myPasskeys.filter((passkey) => passkey.id !== id);
    return undefined as T;
  }
  if (method === "POST" && path === "/me/sessions/end-others") {
    const ended = mySessions.filter((s) => !s.current).length;
    mySessions = mySessions.filter((s) => s.current);
    return { ended } as T;
  }
  if (method === "DELETE" && /^\/me\/sessions\/[^/]+$/.test(path)) {
    const id = decodeURIComponent(path.split("/").at(-1)!);
    mySessions = mySessions.filter((s) => s.id !== id);
    return undefined as T;
  }
  // Applications (ADR 0131), for the A2A steps of Integrations (S62-11): created, then a token shown once.
  const machineToken = /^\/projects\/[^/]+\/machine-accounts\/([^/]+)\/tokens$/.exec(path);
  if (method === "POST" && machineToken) {
    const reqBody = (body ?? {}) as { name?: string };
    const account = mockMachineAccounts.find((a) => a.slug === machineToken[1]);
    const token = {
      id: `tok-machine-${(account?.tokens.length ?? 0) + 1}`,
      name: reqBody.name ?? "token",
      created_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + 90 * 86_400_000).toISOString(),
      last_used_at: null,
      scopes: ["a2a" as const],
      project: "acme:billing-api",
    };
    account?.tokens.push(token);
    return { ...token, token: "chg_demo_application_token_shown_once" } as T;
  }
  if (method === "POST" && /^\/projects\/[^/]+\/machine-accounts$/.test(path)) {
    const reqBody = (body ?? {}) as { slug: string; display_name?: string | null };
    const account: MachineAccount = {
      slug: reqBody.slug,
      display_name: reqBody.display_name ?? reqBody.slug,
      address: `${reqBody.slug}.p1@machines.tranibor.invalid`,
      writes_per_day: 500,
      created_by: me.email,
      created_at: new Date().toISOString(),
      tokens: [],
    };
    mockMachineAccounts.push(account);
    return account as T;
  }
  if (method === "POST" && path === "/me/tokens") {
    // The token is returned only once, at creation: the Integrations page slips it into its snippets.
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { name?: string; scopes?: string[]; project?: string | null };
    return {
      id: "tok-demo",
      name: reqBody.name ?? "demo",
      created_at: new Date().toISOString(),
      scopes: reqBody.scopes ?? ["*"],
      project: reqBody.project ?? null,
      token: "chg_demo_jeton_affiche_une_fois",
    } as T;
  }
  if (method === "POST" && path === "/workflows/edit") {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { yaml: string; operations: WorkflowOperation[] };
    return editionSimulee(reqBody.yaml, reqBody.operations) as T;
  }
  if (method === "PUT" && /^\/projects\/[^/]+\/workflows\/[^/]+$/.test(path)) {
    // Publishing creates the version after the one that was read (S16-02); creating a taken name is refused (#336).
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { yaml: string; base_version?: number | null; create_only?: boolean };
    const wfName = decodeURIComponent(path.split("/").at(-1)!);
    if (reqBody.create_only) {
      if (workflowSummaries.some((w) => w.name === wfName))
        throw new ApiError(409, { detail: `\`${wfName}\` already exists: open it to publish its next version, or choose another name` });
      workflowSummaries.push({ name: wfName, version: 1, is_default: false, open_items: 0, created_by: me.email, updated_at: new Date().toISOString() });
      return { ...workflow, name: wfName, yaml: reqBody.yaml, version: 1, is_default: false } as T;
    }
    return { ...workflow, yaml: reqBody.yaml, version: (reqBody.base_version ?? workflow.version) + 1 } as T;
  }
  const [chemin] = path.split("?");
  if (/^\/orgs\/[^/]+\/github(\/refresh)?$/.test(chemin ?? "")) return githubStatus() as T;
  if (method === "GET" && /^\/orgs\/[^/]+\/github\/repositories$/.test(chemin ?? "")) {
    const q = (new URLSearchParams(path.split("?")[1] ?? "").get("q") ?? "").toLowerCase();
    const items = githubRepositories.filter((r) => r.full_name.toLowerCase().includes(q));
    return { items, meta: { has_more: false } } as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/github\/install-link$/.test(chemin ?? ""))
    return { url: "https://github.com/apps/tranibor-bot/installations/new?state=mock-signed-state" } as T;
  const projectRoot = /^\/projects\/([^/]+)$/.exec(chemin ?? "");
  if (projectRoot && method === "PATCH") {
    const reqBody = (body ?? {}) as { name?: string; config?: ProjectDto["config"] };
    const bare = decodeURIComponent(projectRoot[1]!).split(":").at(-1) ?? "";
    const base = mockProject(bare);
    const updated = { ...base, name: reqBody.name ?? base.name, config: reqBody.config ?? base.config, updated_at: new Date().toISOString() };
    writtenProjects.set(bare, updated);
    return structuredClone(updated) as T;
  }
  if (projectRoot && method === "GET" && /(?:^|[:/])dev$/.test(decodeURIComponent(projectRoot[1]!))) return mockProject("dev") as T;
  if (projectRoot && method === "GET" && writtenProjects.has(decodeURIComponent(projectRoot[1]!).split(":").at(-1) ?? "")) return mockProject(projectRoot[1]!) as T;
  const readinessRoute = /^\/projects\/([^/]+)\/readiness$/.exec(chemin ?? "");
  if (readinessRoute && method === "GET") return mockReadiness(readinessRoute[1]!) as T;
  const projectConnectors = /^\/projects\/([^/]+)\/connectors(?:\/([a-z_]+))?$/.exec(chemin ?? "");
  if (projectConnectors) {
    const [, project = "", kind] = projectConnectors;
    const base = /checkout-web$/.test(decodeURIComponent(project))
      ? checkoutWebConnectors
      : isDev(project)
        ? devConnectors
        : defaultProjectConnectors;
    const current = writtenConnectors.get(project) ?? base;
    if (method === "GET" && !kind) return structuredClone(current) as T;
    if (method === "PUT" && kind) {
      const reqBody = (body ?? {}) as { type?: string; config?: Record<string, unknown>; secret_refs?: Record<string, string> };
      const repo = typeof reqBody.config?.repo === "string" ? reqBody.config.repo : "";
      const owner = repo.split("/")[0] ?? "";
      if ((reqBody.type === "github" || reqBody.type === "github-issues") && owner && !githubInstallations.some((i) => i.account_login.toLowerCase() === owner.toLowerCase()))
        throw new ApiError(422, {
          detail: `The Tranibor GitHub App is not installed on \`${owner}\` for this organisation. Install it: https://github.com/apps/tranibor-bot/installations/new`,
        });
      const saved = {
        id: `c-${kind}`,
        kind,
        type: reqBody.type ?? "demo",
        config: reqBody.config ?? {},
        secret_refs: reqBody.secret_refs ?? {},
        // Saving tests the connector (S40-05): the mock's adapters all answer.
        status: "ok",
        last_check_at: new Date().toISOString(),
      };
      writtenConnectors.set(project, [...current.filter((c) => c.kind !== kind), saved]);
      return saved as T;
    }
  }
  if (method === "GET" && /^\/projects\/[^/]+\/workflow-routing\/calibration$/.test(chemin ?? ""))
    return routingCalibrationDemo() as T;
  // A person's comment on a work item (S63-83): the demo keeps it nowhere and posts it nowhere.
  if (method === "POST" && /^\/work-items\/[^/]+\/comments$/.test(chemin ?? ""))
    return { ref: "demo", tracker: "internal", posted_to_tracker: false, url: null } as T;
  // A ticket changes workflow (ADR 0123): the API's refusals, played in the same order.
  const rerouted = /^\/work-items\/([^/]+)\/actions$/.exec(chemin ?? "");
  if (method === "POST" && rerouted && (body as { action?: string } | undefined)?.action === "reroute") {
    const ticket = ticketDetaille(rerouted[1]!);
    const workflow = (body as { workflow?: string }).workflow;
    if (!workflow) throw new ApiError(422, { detail: "reroute needs workflow: the name of the workflow to move the work item to" });
    if (ticket.closed_at) throw new ApiError(409, { detail: "the work item has ended: it can no longer change workflow" });
    if (!workflowSummaries.some((w) => w.name === workflow))
      throw new ApiError(422, { detail: `workflow \`${workflow}\` is unknown or inactive in this project` });
    if (ticket.workflow_name === workflow) throw new ApiError(409, { detail: `the work item already follows \`${workflow}\`` });
    if (ticket.current_run && ["queued", "running"].includes(ticket.current_run.status))
      throw new ApiError(409, {
        detail: "a run of this work item is in progress: stop the work item or let the run finish, then change its workflow",
      });
    return { status: "accepted", action: "reroute" } as T;
  }
  // Routing and deactivation change the demo's state for the time of the page: the screens re-read
  // as on the real API, and the same refusals play out there (S23-13).
  if (method === "PUT" && /^\/projects\/[^/]+\/workflow-routing$/.test(chemin ?? "")) {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as WorkflowRouting;
    const actifs = new Set(workflowSummaries.map((w) => w.name));
    const inconnus = [reqBody.default, ...reqBody.rules.map((r) => r.workflow)].filter((n) => !actifs.has(n));
    if (inconnus.length) throw new ApiError(422, { detail: `unknown or inactive workflow(s): ${inconnus.join(", ")}` });
    workflowRouting.default = reqBody.default;
    workflowRouting.rules = reqBody.rules;
    if (reqBody.strategy) workflowRouting.strategy = reqBody.strategy;
    if (reqBody.hints) workflowRouting.hints = Object.fromEntries(Object.entries(reqBody.hints).filter(([, h]) => h.trim()));
    if (reqBody.min_confidence !== undefined) workflowRouting.min_confidence = reqBody.min_confidence;
    for (const w of workflowSummaries) w.is_default = w.name === reqBody.default;
    return workflowRouting as T;
  }
  if (method === "POST" && /^\/projects\/[^/]+\/workflow-routing\/preview$/.test(chemin ?? "")) {
    // The demo plays the API's order (ADR 0116): the rules, then a "model" that matches the hints'
    // words, then the default.
    const reqBody = JSON.parse(String(init.body ?? "{}")) as RoutingPreviewRequest;
    const labels = new Set(reqBody.labels ?? []);
    const strategy = workflowRouting.strategy ?? "labels";
    if (strategy !== "llm") {
      const index = workflowRouting.rules.findIndex(
        (r) =>
          (!r.when.labels_any?.length || r.when.labels_any.some((l) => labels.has(l))) &&
          (r.when.labels_all ?? []).every((l) => labels.has(l)) &&
          (!r.when.item_type || r.when.item_type === reqBody.item_type) &&
          Boolean(r.when.labels_any?.length || r.when.labels_all?.length || r.when.item_type),
      );
      if (index >= 0) return { workflow: workflowRouting.rules[index]!.workflow, by: "rule", reason: `routing rule ${index + 1}`, model: null } as T;
    }
    if (strategy === "labels") return { workflow: workflowRouting.default, by: "default", reason: null, model: null } as T;
    const text = `${reqBody.title} ${reqBody.body ?? ""}`.toLowerCase();
    const chosen = Object.entries(workflowRouting.hints ?? {}).find(([, hint]) =>
      hint.toLowerCase().split(/[^a-z0-9]+/).some((w) => w.length >= 4 && text.includes(w)),
    );
    return (
      chosen
        ? { workflow: chosen[0], by: "llm", reason: `the request speaks of ${chosen[1]}`, model: "mock/router" }
        : { workflow: workflowRouting.default, by: "default", reason: "no workflow clearly fits", model: "mock/router" }
    ) as T;
  }
  if (method === "POST" && /^\/projects\/[^/]+\/workflow-adoptions$/.test(chemin ?? "")) {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as WorkflowAdopt;
    const entry = workflowCatalogue.find((e) => e.source === reqBody.source && e.name === reqBody.name);
    if (!entry) throw new ApiError(404, { detail: `Catalogue workflow ${reqBody.source}/${reqBody.name} not found` });
    const missing = entry.agents.filter((a) => a.resolution === "unresolved").map((a) => `\`${a.slug}\``);
    if (missing.length)
      throw new ApiError(422, {
        detail: `\`${entry.name}\` names agents this organisation does not have and no catalogue provides: ${missing.join(", ")}. An organisation administrator installs the plugin that ships them first; adopting never installs one.`,
      });
    const name = reqBody.as || entry.name;
    if (workflowSummaries.some((w) => w.name === name))
      throw new ApiError(409, { detail: `\`${name}\` already exists: open it to publish its next version, or choose another name` });
    workflowSummaries.push({ name, version: 1, is_default: false, open_items: 0, created_by: "you", updated_at: new Date().toISOString() });
    if (reqBody.make_default) {
      workflowRouting.default = name;
      for (const w of workflowSummaries) w.is_default = w.name === name;
    }
    return { ...workflow, name, version: 1, source: "catalogue", origin: `${entry.source}/${entry.name}@${entry.version}`, is_default: !!reqBody.make_default } as T;
  }
  const desactive = /^\/projects\/[^/]+\/workflows\/([^/]+)\/deactivate$/.exec(chemin ?? "");
  if (method === "POST" && desactive) {
    const wfName = decodeURIComponent(desactive[1]!);
    if (wfName === workflowRouting.default)
      throw new ApiError(409, { detail: `\`${wfName}\` is the default workflow: choose another one before deactivating it` });
    if (workflowRouting.rules.some((r) => r.workflow === wfName))
      throw new ApiError(409, { detail: `\`${wfName}\` is the target of a routing rule: remove the rule first` });
    workflowSummaries.splice(workflowSummaries.findIndex((w) => w.name === wfName), 1);
    return undefined as T;
  }
  const agentEcrit = /^\/orgs\/[^/]+\/agents\/([^/]+)(\/[a-z]+)?$/.exec(chemin ?? "");
  if (method === "POST" && /^\/orgs\/[^/]+\/agents$/.test(chemin ?? "")) {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as AgentCreate;
    evalGate(reqBody.spec ?? {});
    const cree = {
      slug: reqBody.slug,
      kind: reqBody.kind ?? "internal",
      display_name: reqBody.display_name,
      description: reqBody.description ?? null,
      tags: reqBody.tags ?? [],
      status: "active",
      lifecycle: reqBody.lifecycle ?? "active",
      owner: me.email,
      latest_version: 1,
      versions: [{ version: 1, spec: reqBody.spec ?? {}, checksum: "sha256:nouvelle", created_by: me.email }],
    } as Agent;
    // The agent joins the registry for the time of the page (S32-01): its page reads it back.
    if (!agents.some((a) => a.slug === cree.slug)) {
      agents.push(cree);
      applyPolicy(cree, reqBody.release_policy);
    }
    return structuredClone(cree) as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/agent-drafts$/.test(chemin ?? "")) {
    // A fixed proposal (S39-05): nothing is saved, as on the real endpoint.
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { display_name: string; description: string };
    return {
      display_name: reqBody.display_name,
      slug: "release-notes-writer",
      description: reqBody.description,
      spec: {
        instructions: "You are a release notes writer.\n\n1. Read {{ ticket.title }}.\n2. List the merged pull requests.\n\n## Output\nThe notes, grouped by theme.",
        skills: [{ slug: "onboarding-procedure" }],
        limits: { max_turns: 20, max_minutes: 30 },
        budget: { run_usd: 1 },
        evals: [{ name: "groups by theme", input: { title: "Release 1.2", body: "" }, must_contain: ["theme"] }],
      },
      sample: { title: "Release notes for 1.2", body: "Merged: 14 pull requests since v1.1." },
      notes: ["dropped skill `ghost`: not in the organisation, or not usable yet"],
      model: "mock/drafter",
    } as T;
  }
  if (method === "DELETE" && agentEcrit && !agentEcrit[2]) {
    // The demo has no runs or pins to count: it deletes a draft and refuses the rest, as the API
    // refuses an agent that served (retire it instead).
    const index = agents.findIndex((a) => a.slug === agentEcrit[1]);
    if (index < 0) throw new ApiError(404, { detail: `agent \`${agentEcrit[1]}\` not found` });
    if (agents[index]!.lifecycle !== "draft") {
      throw new ApiError(409, { detail: `agent \`${agentEcrit[1]}\` cannot be deleted: it has run. Retire it instead` });
    }
    agents.splice(index, 1);
    return undefined as T;
  }
  if (method === "POST" && agentEcrit?.[2] === "/fork") {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as AgentFork;
    const source = agents.find((a) => a.slug === agentEcrit[1]) ?? agents[0]!;
    if (agents.some((a) => a.slug === reqBody.slug)) throw new ApiError(409, { detail: `\`${reqBody.slug}\` already exists: a fork takes a new slug` });
    const copied = source.versions?.find((v) => v.version === (reqBody.version ?? source.latest_version)) ?? source.versions![0]!;
    const fork = {
      slug: reqBody.slug,
      kind: source.kind,
      display_name: reqBody.display_name || `${source.display_name} (fork)`,
      description: source.description ?? null,
      status: "active",
      owner: me.email,
      latest_version: 1,
      scope: reqBody.scope,
      project: reqBody.scope === "project" ? (reqBody.project ?? null) : null,
      forked_from: { slug: source.slug, version: copied.version, scope: source.scope ?? "org", latest_version: source.latest_version, behind: copied.version < source.latest_version, available: true },
      can: { publish: true, manage: true, pin: reqBody.scope !== "personal", fork_scopes: ["org", "project", "personal"] },
      cannot_reason: null,
      versions: [{ version: 1, spec: copied.spec, checksum: copied.checksum, created_by: me.email }],
    } as Agent;
    agents.push(fork);
    return structuredClone(fork) as T;
  }
  if (method === "POST" && agentEcrit?.[2] === "/scope") {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as AgentScopeChange;
    const agent = agents.find((a) => a.slug === agentEcrit[1]) ?? agents[0]!;
    agent.scope = reqBody.scope;
    agent.project = reqBody.scope === "project" ? (reqBody.project ?? null) : null;
    return structuredClone(agent) as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/agent-trials$/.test(chemin ?? "")) {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as AgentTrialCreate;
    const publiee = agents.find((a) => a.slug === reqBody.agent);
    let budget = Math.min(0.5, reqBody.budget_usd ?? 0.25, reqBody.spec.budget?.run_usd ?? 0.5);
    const conversation = reqBody.conversation ?? null;
    // A conversation's turns share the one cap, as the API holds it (S91-28).
    const turns = conversation ? (mockTrialTurns.get(conversation) ?? []) : [];
    const committed = turns.reduce((sum, t) => sum + t.budget_usd, 0);
    if (conversation && committed >= 0.5) {
      const { ApiError } = await import("@/lib/api");
      throw new ApiError(409, { title: "Conflict", detail: "this conversation has used its trial cap of $0.50: start a new one to keep trying the draft" });
    }
    if (conversation) budget = Math.round(Math.min(budget, 0.5 - committed) * 10000) / 10000;
    const turn = conversation ? turns.length + 1 : null;
    const runId = turn ? `trial-run-${turn}` : trialRun.id;
    if (conversation && turn) {
      mockTrialTurns.set(conversation, [
        ...turns,
        { turn, run_id: runId, work_item_id: `trial-wi-${turn}`, project: reqBody.project, budget_usd: budget, status: "succeeded", cost_usd: null },
      ]);
    }
    return {
      run_id: runId,
      work_item_id: turn ? `trial-wi-${turn}` : "trial-wi-1",
      project: reqBody.project,
      budget_usd: budget,
      status: "queued",
      evals: evalsOf(reqBody.spec, [...(publiee?.versions?.[0]?.spec.evals ?? []), ...(reqBody.spec.evals ?? [])]),
      conversation,
      turn,
      remaining_usd: conversation ? Math.round((0.5 - committed - budget) * 10000) / 10000 : null,
    } as T;
  }
  const trialConversation = /^\/orgs\/[^/]+\/agent-trials\/([^/]+)$/.exec(chemin ?? "");
  if (method === "GET" && trialConversation) {
    const turns = mockTrialTurns.get(trialConversation[1]!) ?? [];
    // The demo's spend is never collected: a turn counts for its budget, as for a run still open.
    const committed = turns.reduce((sum, t) => sum + t.budget_usd, 0);
    return {
      conversation: trialConversation[1],
      cap_usd: 0.5,
      committed_usd: Math.round(committed * 10000) / 10000,
      remaining_usd: Math.round((0.5 - committed) * 10000) / 10000,
      turns,
    } as T;
  }
  // The import (ADR 0260, S91-27): a preview of four items, one per gate, then the answer per item.
  if (method === "POST" && /^\/orgs\/[^/]+\/agent-imports\/preview$/.test(bare)) {
    const item = (path: string, shape: string, name: string, outcome: string, extra: object = {}) => ({
      path, shape, name, applicable: outcome === "creates", outcome, notes: [], ignored: [], problem: null, why: null, ...extra,
    });
    return {
      source: "https://github.com/acme/agents", sha: "0123456789abcdef0123456789abcdef01234567", digest: "sha256:demo",
      items: [
        item("agents/triage.yaml", "declarative_agent", "triage", "creates"),
        item("hosted/summarizer", "hosted_sources", "summarizer", "creates"),
        item("plugins/acme", "plugin", "acme", "waits"),
        item("skills/shell", "skill", "shell", "listed", { why: "a script skill keeps its own gate" }),
      ],
    } as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/agent-imports\/apply-items$/.test(bare)) {
    return {
      created: [{ path: "agents/triage.yaml", shape: "declarative_agent", ref: "triage", detail: "created, ready to use" }],
      waiting: [{ path: "plugins/acme", shape: "plugin", ref: "acme", detail: "install requested", waits_for: "a second administrator's approval of the plugin install", request: "r1" }],
      refused: [{ path: "hosted/summarizer", shape: "hosted_sources", ref: null, detail: "refused: the folder holds a link" }],
    } as T;
  }
  const duCatalogue = /^\/orgs\/[^/]+\/agent-catalogue\/([^/]+)\/(install|connect)$/.exec(chemin ?? "");
  if (method === "POST" && duCatalogue) {
    const foundEntry = agentCatalogue.find((e) => e.slug === duCatalogue[1])!;
    const agent = {
      slug: foundEntry.slug, kind: foundEntry.kind, display_name: foundEntry.display_name, status: "active", owner: null, latest_version: 1,
      versions: [{ version: 1, spec: {}, checksum: "sha256:catalogue", created_by: `catalogue:${foundEntry.slug}@1` }],
    };
    if (duCatalogue[2] === "install") return agent as T;
    const lecture = (JSON.parse(String(init.body ?? "{}")) as { read_only?: boolean }).read_only;
    return {
      agent,
      token: { id: "tok-catalogue", name: foundEntry.display_name, created_at: iso(0), scopes: [lecture ? "mcp:read" : "mcp:write"], token: "chg_demo_shown_once" },
      oauth_client_id: null,
    } as T;
  }
  // What the agent asked for through `request_capability`, and "Add it to the agent" (S91-24, ADR 0256).
  const askedRoute = /^\/orgs\/[^/]+\/agents\/([^/]+)\/capability-requests(\/propose)?$/.exec(chemin ?? "");
  if (askedRoute) {
    const agent = agents.find((a) => a.slug === askedRoute[1]) ?? agents[0]!;
    if (method === "GET") return { items: structuredClone(mockAsked) } as T;
    const body = JSON.parse(String(init.body ?? "{}")) as { kind: string; name: string };
    const target = mockAsked.find((c) => c.kind === body.kind && c.name === body.name);
    if (!target || target.status !== "granted") throw new ApiError(422, { detail: "no run of this agent was granted this capability: there is nothing to add" });
    if (target.proposed_version != null) throw new ApiError(409, { detail: "this capability is already proposed for the agent", code: "already_proposed" });
    const latest = agent.versions?.find((v) => v.version === agent.latest_version);
    const spec = structuredClone(latest?.spec ?? {}) as AgentSpec;
    if (body.kind === "host") spec.network = { ...(spec.network ?? {}), domains: [...(spec.network?.domains ?? []), body.name] };
    touchAgent(agent);
    const version = {
      version: agent.latest_version + 1,
      spec,
      checksum: `sha256:${agent.latest_version + 1}`.padEnd(40, "0"),
      created_by: me.email,
      created_at: iso(0),
      message: `proposed by run run-7f3a on request req-91: ${target.reason ?? ""}`,
      restored_from: null,
    };
    agent.latest_version = version.version;
    agent.versions = [version, ...(agent.versions ?? [])];
    target.proposed_version = version.version;
    target.can_propose = false;
    return { ...structuredClone(version), channels: [] } as T;
  }
  // Publish with a message, from a base; restore as a new version (S40-12). The same refusals as the API.
  const versionsEcrit = /^\/orgs\/[^/]+\/agents\/([^/]+)\/versions\/(?:publish|(\d+)\/restore)$/.exec(chemin ?? "");
  if (method === "POST" && versionsEcrit) {
    const agent = agents.find((a) => a.slug === versionsEcrit[1]) ?? agents[0]!;
    const body = JSON.parse(String(init.body ?? "{}")) as { spec?: AgentSpec; message?: string | null; base_version: number };
    const latest = agent.versions?.find((v) => v.version === agent.latest_version);
    const source = versionsEcrit[2] ? agent.versions?.find((v) => v.version === Number(versionsEcrit[2])) : undefined;
    if (versionsEcrit[2] && !source) throw new ApiError(404, { detail: `Agent version \`${agent.slug}@${versionsEcrit[2]}\` does not exist` });
    if (body.base_version !== agent.latest_version)
      throw new ApiError(409, {
        detail: `v${agent.latest_version} was published since you started from v${body.base_version}`,
        code: "stale_base",
        latest_version: agent.latest_version,
        latest_author: latest?.created_by ?? null,
      });
    const spec = (source ? source.spec : body.spec) ?? {};
    if (JSON.stringify(normalizeSpec(spec)) === JSON.stringify(normalizeSpec(latest?.spec)))
      throw new ApiError(409, { detail: `nothing changed since v${agent.latest_version}`, code: "no_change", latest_version: agent.latest_version });
    evalGate(spec, latest?.spec);
    touchAgent(agent);
    const version = {
      version: agent.latest_version + 1,
      spec: structuredClone(spec),
      checksum: source ? source.checksum : `sha256:${agent.latest_version + 1}`.padEnd(40, "0"),
      created_by: me.email,
      created_at: iso(0),
      message: (body.message ?? "").trim() || (source ? `Restore v${source.version}` : null),
      restored_from: source?.version ?? null,
    };
    agent.latest_version = version.version;
    agent.versions = [version, ...(agent.versions ?? [])];
    // What saving does to the channels is the agent's policy (S40-02), for a restore too.
    return { ...structuredClone(version), channels: savedRevision(agent, version.version) } as T;
  }
  if (method === "POST" && agentEcrit?.[2] === "/versions") {
    // The published version is added to the agent for the time of the page: its sheet re-reads it (S23-13).
    const agent = agents.find((a) => a.slug === agentEcrit[1]) ?? agents[0]!;
    const spec = JSON.parse(String(init.body ?? "{}")) as AgentSpec;
    evalGate(spec, agent.versions?.find((v) => v.version === agent.latest_version)?.spec);
    touchAgent(agent);
    const version = { version: agent.latest_version + 1, spec, checksum: "sha256:suivante", created_by: me.email };
    agent.latest_version = version.version;
    agent.versions = [version, ...(agent.versions ?? [])];
    // What saving does to the channels is the agent's policy (S40-02): production, testing, or nothing.
    return { ...version, channels: savedRevision(agent, version.version) } as T;
  }
  if (method === "POST" && agentEcrit?.[2] === "/credentials") {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { token_id?: string };
    const foundToken = myTokens.find((t) => t.id === reqBody.token_id);
    return { id: "cred-2", kind: "token", token_id: reqBody.token_id, token_name: foundToken?.name, created_by: me.email } as T;
  }
  if (method === "PATCH" && agentEcrit && !agentEcrit[2]) {
    const agent = agents.find((a) => a.slug === agentEcrit[1]) ?? agents[0]!;
    const patch = JSON.parse(String(init.body ?? "{}")) as Partial<Agent>;
    // The details live for the time of the page, as the API's PATCH would keep them (S40-10).
    if (patch.display_name != null) agent.display_name = patch.display_name;
    if ("description" in patch) agent.description = patch.description ?? null;
    if (patch.tags != null) agent.tags = patch.tags;
    return { ...agent, ...patch } as T;
  }
  if (method === "PUT" && /^\/projects\/[^/]+\/agents\/[^/]+$/.test(chemin ?? "")) {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as ProjectAgentPut;
    return { agent: chemin?.split("/").at(-1), version: reqBody.version, overrides: reqBody.overrides ?? {}, effective: {} } as T;
  }
  const accuse = /^\/orgs\/[^/]+\/budget-alerts\/([^/]+)\/acknowledge$/.exec(chemin ?? "");
  if (method === "POST" && accuse) {
    const alerte = budgetAlerts.find((a) => a.id === accuse[1]) ?? budgetAlerts[0]!;
    return { ...alerte, status: "acknowledged", acknowledged_by: "lea@northwind.dev" } as T;
  }
  const changedSkill = /^\/orgs\/[^/]+\/skills\/([^/]+)$/.exec(chemin ?? "");
  if (method === "PATCH" && changedSkill) {
    const found = catalogueSkills.get(changedSkill[1]!)?.skill ?? skills.find((k) => k.slug === changedSkill[1]) ?? skills[0]!;
    found.status = (body as { status: string }).status;
    return structuredClone(found) as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/skills\/import$/.test(chemin ?? "")) return skills[0] as T;
  if (method === "POST" && /^\/orgs\/[^/]+\/skills\/import-git\/preview$/.test(chemin ?? "")) return skillGitPreview as T;
  if (method === "POST" && /^\/orgs\/[^/]+\/skills\/import-git$/.test(chemin ?? "")) return [skills[0]] as T;
  if (method === "POST" && /^\/orgs\/[^/]+\/skills\/[^/]+\/versions\/\d+\/approve$/.test(chemin ?? "")) return skillVersion as T;
  const settlement = /^\/projects\/[^/]+\/actions\/([^/]+)\/settlement$/.exec(chemin ?? "");
  if (method === "POST" && settlement) {
    // As the API: an action in doubt resumes (`approved`), its effect in doubt recorded with what was found.
    const reqBody = JSON.parse(String(init.body ?? "{}")) as {
      outcome: "made" | "not_made";
      note: string;
      result?: Record<string, unknown> | null;
    };
    const action = actions.find((a) => a.id === settlement[1]) ?? actions[0]!;
    const record = {
      position: 0,
      outcome: reqBody.outcome,
      by: me.email,
      at: new Date().toISOString(),
      note: reqBody.note,
      result: reqBody.outcome === "made" ? (reqBody.result ?? {}) : null,
      in_doubt: [],
    };
    return { ...action, status: "approved", error: null, settlement: record } as T;
  }
  const decision = /^\/projects\/[^/]+\/actions\/([^/]+)\/decision$/.exec(chemin ?? "");
  if (method === "POST" && decision) {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { decision: string; reason?: string };
    const action = actions.find((a) => a.id === decision[1]) ?? actions[0]!;
    // An approval under a rule with a `step_up_minutes` asks for a recent authentication; the demo's relay door
    // answers as the API does (S89-14), naming the passkey's re-authentication, until one was made in this tab.
    const minutes = action.approval?.step_up_minutes as number | undefined;
    if (reqBody.decision === "approve" && minutes != null && !reauthenticatedWithin(minutes)) {
      throw new ApiError(401, {
        title: "Step-up required",
        detail: "this decision needs a recent sign-in",
        errors: [{ error: "step_up_required", reauth: "POST /api/v1/auth/passkey" }],
      });
    }
    action.status = reqBody.decision === "approve" ? "approved" : "rejected";
    action.decisions = [
      { by: me.email, decision: reqBody.decision as "approve" | "reject", reason: reqBody.reason ?? null, at: new Date().toISOString(), auth_age_seconds: 0 },
    ];
    return structuredClone({ ...action, temporal_wf_id: `action-${action.id}` }) as T;
  }
  // An operation's rule (`updateConnectorOperation`): applied as the API applies it, and at an outpost the
  // two statements of a write judged first, as the API judges them (ADR 0149 §6).
  const operationRule = /^\/orgs\/[^/]+\/connectors\/([^/]+)\/operations\/([^/]+)$/.exec(chemin ?? "");
  if (method === "PATCH" && operationRule) {
    const connector = orgConnectors.find((c) => c.name === decodeURIComponent(operationRule[1]!));
    const name = decodeURIComponent(operationRule[2]!);
    const operation = connector?.operations?.find((o) => o.name === name);
    if (!connector || !operation) throw new ApiError(404, { title: "Not found", detail: `no operation \`${name}\`` });
    const patch = JSON.parse(String(init.body ?? "{}")) as OperationPatch;
    if (connector.type === "mcp-outpost") changeOperationAtOutpost(connector, name, patch);
    if (patch.policy) operation.policy = patch.policy;
    if ("groups" in patch) operation.groups = patch.groups ?? [];
    if ("approver_group" in patch) operation.approver_group = patch.approver_group ?? null;
    if ("result_max_bytes" in patch) operation.result_max_bytes = patch.result_max_bytes ?? null;
    if ("approval_when" in patch) operation.approval_when = patch.approval_when ?? null;
    if ("data_class" in patch) operation.data_class = patch.data_class ?? null;
    return structuredClone(operation) as T;
  }
  // Connector secrets (ADR 0058): the mock keeps what the console may know — set, version, who — and,
  // like the API, never a value.
  if (/^\/orgs\/[^/]+\/connectors(\/|$)/.test(chemin ?? "") && !/\/(discover|operations)/.test(chemin ?? "")) {
    const [, , , , wfName, , champ] = (chemin ?? "").split("/");
    const reqBody = JSON.parse(String(init.body ?? "{}")) as {
      name?: string;
      kind?: string;
      type?: string;
      config?: Record<string, unknown>;
      secret_refs?: Record<string, string>;
      secret_values?: Record<string, string>;
      availability?: "all_projects" | "selected_projects";
      description?: string | null;
      title?: string | null;
      website_url?: string | null;
    };
    const maintenant = new Date().toISOString();
    const secretState = (field: string, version = 1): NonNullable<OrgConnector["secrets"]>[number] => ({
      field,
      source: "store",
      version,
      rotated_at: maintenant,
      rotated_by: me.email,
    });
    // A connector at an outpost is judged as the API judges it, at its declaration and at every edit (ADR 0149 §1).
    if (method === "POST" && !wfName && reqBody.type === "mcp-outpost") checkOutpostConnector(reqBody.config);
    if (method === "PATCH" && reqBody.config && orgConnectors.find((c) => c.name === wfName)?.type === "mcp-outpost") checkOutpostConnector(reqBody.config);
    if (method === "POST" && !wfName) {
      const cree: OrgConnector = {
        name: reqBody.name ?? "new",
        kind: reqBody.kind ?? "mcp",
        type: reqBody.type ?? "mcp",
        config: reqBody.config ?? {},
        secret_refs: {
          ...(reqBody.secret_refs ?? {}),
          ...Object.fromEntries(Object.keys(reqBody.secret_values ?? {}).map((f) => [f, `store:connector/${reqBody.name}/${f}`])),
        },
        secrets: [
          ...Object.keys(reqBody.secret_values ?? {}).map((f) => secretState(f)),
          ...Object.entries(reqBody.secret_refs ?? {}).map(([f, r]) => ({ field: f, source: "reference" as const, reference: r })),
        ],
        status: "unknown",
        operations: [],
        description: reqBody.description?.trim() || null,
        description_source: reqBody.description?.trim() ? "organisation" : null,
        created_at: maintenant,
        created_by: me.email,
        auth_mode: Object.keys({ ...reqBody.secret_refs, ...reqBody.secret_values }).length ? "token" : "none",
      };
      orgConnectors.push(cree);
      return cree as T;
    }
    const target = orgConnectors.find((c) => c.name === wfName);
    // Uninstalling: the connector goes, with its operations (a plugin's server is the plugin's to remove).
    if (target && method === "DELETE" && !champ) {
      if (target.server) throw new ApiError(409, { title: "Conflict", detail: `\`${target.name}\` is the server of the plugin \`${target.server.plugin}\`: uninstall the plugin to remove it` });
      orgConnectors.splice(orgConnectors.indexOf(target), 1);
      return undefined as T;
    }
    if (target && method === "PUT" && champ) {
      const avant = target.secrets?.find((s) => s.field === champ);
      target.secrets = [...(target.secrets ?? []).filter((s) => s.field !== champ), secretState(champ, (avant?.version ?? 0) + 1)];
      return structuredClone(target) as T;
    }
    if (target && method === "DELETE" && champ) {
      target.secrets = (target.secrets ?? []).filter((s) => s.field !== champ);
      return structuredClone(target) as T;
    }
    if (target && method === "PATCH") {
      if ("description" in reqBody) {
        target.description = reqBody.description?.trim() || null;
        target.description_source = target.description ? "organisation" : null;
      }
      if ("title" in reqBody) {
        target.title = reqBody.title?.trim() || target.name;
        target.title_source = reqBody.title?.trim() ? "organisation" : "name";
      }
      if ("website_url" in reqBody) {
        target.website_url = reqBody.website_url?.trim() || null;
        target.website_url_source = target.website_url ? "organisation" : null;
      }
      if ("data_class" in reqBody) target.data_class = (reqBody as { data_class?: OrgConnector["data_class"] }).data_class ?? null;
      const { implements: said } = reqBody as { implements?: string[] };
      if (said) target.profiles = said.map((profile) => ({ profile, problems: [] }));
      target.config = reqBody.config ?? target.config;
      if (reqBody.availability && reqBody.availability !== target.availability) {
        // As the API does: restricting turns it on for no project.
        target.availability = reqBody.availability;
        target.enabled_projects = [];
      }
      return structuredClone(target) as T;
    }
  }
  const enablement = /^\/projects\/([^/]+)\/org-connectors\/([^/]+)\/enablement$/.exec(chemin ?? "");
  if (enablement && (method === "PUT" || method === "DELETE")) {
    const slug = decodeURIComponent(enablement[1]!).replace(/^[^:/]+[:/]/, "");
    const target = orgConnectors.find((c) => c.name === enablement[2]);
    if (!target) throw new ApiError(404, { title: "Not found" });
    if (target.availability !== "selected_projects") {
      throw new ApiError(409, { title: "Conflict", detail: `${target.name} is on for every project: its administrator restricts it first` });
    }
    const on = new Set(target.enabled_projects ?? []);
    if (method === "PUT") on.add(slug);
    else on.delete(slug);
    target.enabled_projects = [...on].sort();
    if (method === "DELETE") return undefined as T;
    return { name: target.name, kind: target.kind, type: target.type, availability: target.availability, enabled: true, can_toggle: true } as T;
  }
  const skillInstall = /^\/orgs\/[^/]+\/skill-catalogue\/([^/]+)\/install$/.exec(chemin ?? "");
  if (method === "POST" && skillInstall) {
    // As the API does: the skill is published at version 1 with where it came from, and a high-risk
    // one fetched from git waits for a second administrator.
    const entry = skillCatalogue().entries.find((e) => e.id === skillInstall[1]);
    if (!entry) throw new ApiError(404, { title: "Not found" });
    const waiting = entry.risk === "high" && entry.delivery === "git";
    const source = {
      repo: entry.repo,
      sha: entry.sha,
      path: entry.path,
      licence: entry.licence,
      catalogue: `${entry.id}@${skillCatalogueFile.meta.catalogue_version}`,
      delivery: entry.delivery,
    };
    const version: SkillVersion = {
      version: 1,
      digest: entry.digest,
      created_by: me.email,
      created_at: new Date().toISOString(),
      files: { "SKILL.md": `---\nname: ${entry.id}\ndescription: ${entry.description}\n---\n` },
      source,
      risk: entry.risk,
      review_status: waiting ? "pending_review" : "approved",
      reviewed_by: waiting ? undefined : "platform",
      findings: [],
    };
    const skill: Skill = {
      slug: entry.id,
      description: entry.description,
      status: "active",
      latest_version: 1,
      used_by: [],
      risk: entry.risk,
      review_status: version.review_status,
      versions: [version],
    };
    catalogueSkills.set(entry.id, { skill, version });
    return skill as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/mcp-servers\/probe$/.test(chemin ?? "")) {
    const { url } = JSON.parse(String(init.body ?? "{}")) as { url: string };
    return mockProbe(url) as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/mcp-servers\/oauth-client$/.test(chemin ?? "")) {
    const { url } = JSON.parse(String(init.body ?? "{}")) as { url: string };
    const oauth = mockProbe(url).oauth;
    if (!oauth) throw new ApiError(422, { title: "Unprocessable", detail: "there is no authorization server to register at" });
    return {
      authorization_endpoint: oauth.authorization_endpoint,
      token_endpoint: oauth.token_endpoint,
      client_id: "tranibor-demo-client",
      client_secret: null,
      scopes: oauth.scopes,
      revocation_endpoint: oauth.revocation_endpoint,
      resource: oauth.resource,
    } as T;
  }
  const catalogueInstall = /^\/orgs\/[^/]+\/mcp-catalogue\/([^/]+)\/install$/.exec(chemin ?? "");
  if (method === "POST" && catalogueInstall) {
    // As the API does: a connector declared with the entry's URL, no operation until a discovery.
    const entry = mcpCatalogue().entries.find((e) => e.id === catalogueInstall[1]);
    const reqBody = JSON.parse(String(init.body ?? "{}")) as McpCatalogueInstall;
    if (!entry || !entry.install_routes?.length) throw new ApiError(422, { title: "Unprocessable", detail: "not installable" });
    if (reqBody.route === "gateway") {
      if (!entry.install_routes.includes("gateway")) throw new ApiError(422, { title: "Unprocessable", detail: "no MCP gateway is available" });
      if (Object.keys(reqBody.secret_refs ?? {}).length || Object.keys(reqBody.secret_values ?? {}).length || reqBody.auth_header)
        throw new ApiError(422, { title: "Unprocessable", detail: "the gateway holds the credential: send no secret" });
      const through: OrgConnector = {
        name: reqBody.name || entry.id,
        kind: "mcp",
        type: "mcp-gateway",
        config: { server: reqBody.gateway_server || entry.id },
        secret_refs: {},
        status: "unknown",
        created_by: me.email,
        catalogue_entry: `${entry.id}@${mcpCatalogueFile.meta.catalogue_version}`,
        availability: reqBody.availability ?? "all_projects",
        enabled_projects: [],
        operations: [],
      };
      orgConnectors.push(through);
      return through as T;
    }
    if (!entry.install_routes.includes("direct")) throw new ApiError(422, { title: "Unprocessable", detail: "not installable directly" });
    const connector: OrgConnector = {
      name: reqBody.name || entry.id,
      kind: "mcp",
      type: "mcp",
      config: reqBody.user_consent
        ? { url: entry.remote?.url, identity_modes: ["user_consent"], user_consent: { ...reqBody.user_consent, client_secret: undefined } }
        : { url: entry.remote?.url },
      secret_refs: reqBody.secret_refs ?? {},
      status: "unknown",
      created_by: me.email,
      catalogue_entry: `${entry.id}@${mcpCatalogueFile.meta.catalogue_version}`,
      availability: reqBody.availability ?? "all_projects",
      enabled_projects: [],
      operations: [],
    };
    orgConnectors.push(connector);
    return connector as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/connectors\/[^/]+\/discover$/.test(chemin ?? "")) {
    const atOutpost = orgConnectors.find((c) => c.name === decodeURIComponent((chemin ?? "").split("/")[4] ?? "") && c.type === "mcp-outpost");
    if (atOutpost) return discoverAtOutpost(atOutpost) as T;
    return { added: ["annuler_commande"], changed: ["order_laptop"], removed: [], unchanged: 1 } as T;
  }
  const catalogueEcrit = /^\/orgs\/[^/]+\/models(?:\/([^/?]+))?$/.exec(chemin ?? "");
  if (method === "PUT" && catalogueEcrit?.[1] === "settings") {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { mode: "open" | "curated"; tiers?: ModelCatalogue["tiers"] };
    modelCatalogue.mode = reqBody.mode;
    modelCatalogue.tiers = { ...modelCatalogue.tiers, ...(reqBody.tiers ?? {}) };
    return { mode: modelCatalogue.mode, tiers: modelCatalogue.tiers } as T;
  }
  if (method === "POST" && catalogueEcrit?.[1] === "sync") return { added: 0, missing: 0, seen: modelCatalogue.entries.length } as T;
  if (method === "POST" && catalogueEcrit && !catalogueEcrit[1]) {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { model_name: string };
    const foundEntry: ModelCatalogue["entries"][number] = {
      id: `mc-${modelCatalogue.entries.length + 1}`,
      model_name: reqBody.model_name,
      display_name: reqBody.model_name,
      source: "manual",
      enabled: true,
      allowed_roles: [],
      usages: ["agent"],
      price_override: null,
      gateway: null,
      last_seen_at: null,
      missing_since: null,
      notes: "",
      updated_by: me.email,
    };
    modelCatalogue.entries.push(foundEntry);
    return foundEntry as T;
  }
  if (method === "PATCH" && catalogueEcrit?.[1]) {
    const foundEntry = modelCatalogue.entries.find((e) => e.id === catalogueEcrit[1]) ?? modelCatalogue.entries[0]!;
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { clear_price_override?: boolean; clear_provider_name?: boolean; clear_data_handling_override?: boolean } & Partial<ModelCatalogue["entries"][number]>;
    const { clear_price_override: effacer, clear_provider_name: effacerFournisseur, clear_data_handling_override: effacerAttestation, ...champs } = reqBody;
    Object.assign(foundEntry, champs);
    foundEntry.granted_projects?.sort();
    if (effacerAttestation) foundEntry.data_handling_override = null;
    if (champs.data_handling_override || effacerAttestation) {
      foundEntry.data_handling = { ...(foundEntry.gateway?.data_handling ?? {}), ...(foundEntry.data_handling_override ?? {}) };
      foundEntry.data_handling_set_by = foundEntry.data_handling_override ? "administrator" : foundEntry.gateway?.data_handling ? "provider" : null;
    }
    if (effacer) foundEntry.price_override = null;
    if (effacerFournisseur) foundEntry.provider_name = null;
    // A copy, as over the wire: the same object handed back would look unchanged to the page's cache.
    return structuredClone(foundEntry) as T;
  }
  if (method === "DELETE" && catalogueEcrit?.[1]) {
    modelCatalogue.entries = modelCatalogue.entries.filter((e) => e.id !== catalogueEcrit[1]);
    return undefined as T;
  }
  if (method === "POST" && /^\/orgs\/[^/]+\/agents\/discover$/.test(chemin ?? "")) return rovoDiscovery as T;
  if (method === "POST" && /^\/orgs\/[^/]+\/remote-credentials$/.test(chemin ?? "")) {
    const reqBody = JSON.parse(String(init.body ?? "{}")) as { name: string; type: RemoteCredential["type"]; card_url?: string };
    return { name: reqBody.name, type: reqBody.type, status: reqBody.type === "oauth2_authorization_code" ? "pending" : "connected", card_url: reqBody.card_url ?? null, host: null, scopes: [] } as T;
  }
  const autorise = /^\/orgs\/[^/]+\/remote-credentials\/([^/]+)\/authorize$/.exec(chemin ?? "");
  if (method === "POST" && autorise) return { redirect_url: `/admin/remote-agents?connected=${autorise[1]}` } as T;
  const memoryWrite = /^\/(orgs|projects)\/([^/]+)\/memories(?:\/([^/]+))?$/.exec(path.split("?")[0] ?? path);
  if (memoryWrite && method === "POST" && !memoryWrite[3]) {
    const reqBody = (body ?? {}) as { slug: string; display_name: string; description?: string; reach?: "org" | "projects"; projects?: string[] };
    const project = memoryWrite[1] === "projects" ? bareSlug(memoryWrite[2]!) : null;
    if (["shared", "own"].includes(reqBody.slug)) throw new ApiError(422, { detail: `\`${reqBody.slug}\` is reserved for the implicit memories of every project` });
    if (!project && reqBody.slug === "new") throw new ApiError(422, { detail: "`new` is reserved: the console's page `/memories/new` creates a memory" });
    if (memoryStores.some((m) => m.slug === reqBody.slug && m.scope === (project ? "project" : "global") && (project === null || m.project === project)))
      throw new ApiError(409, { detail: `memory \`${reqBody.slug}\` already exists` });
    const made: MemoryStore = {
      slug: reqBody.slug,
      display_name: reqBody.display_name,
      description: reqBody.description ?? null,
      scope: project ? "project" : "global",
      project,
      reach: project ? null : (reqBody.reach ?? "org"),
      projects: project ? [project] : reqBody.reach === "projects" ? (reqBody.projects ?? []) : [],
      status: "active",
      implicit: false,
      created_by: me.email,
      created_at: new Date().toISOString(),
      used_by: [],
    };
    memoryStores.push(made);
    return structuredClone(made) as T;
  }
  if (memoryWrite && method === "PATCH" && memoryWrite[3]) {
    const project = memoryWrite[1] === "projects" ? bareSlug(memoryWrite[2]!) : null;
    const found = memoryStores.find((m) => m.slug === memoryWrite[3] && (project ? m.scope === "project" && m.project === project : m.scope === "global"));
    if (!found) throw new ApiError(404, { detail: "memory not found" });
    Object.assign(found, body ?? {});
    return structuredClone(found) as T;
  }
  const memoryDecision = /^\/orgs\/[^/]+\/memories\/([^/]+)\/pending$/.exec(path.split("?")[0] ?? path);
  if (memoryDecision && method === "POST") {
    const decided = (body ?? {}) as { id?: string };
    const at = proposedToGlobal.findIndex((m) => m.id === decided.id);
    if (at >= 0) proposedToGlobal.splice(at, 1);
    return { status: "accepted" } as T;
  }
  // S106-43, S106-44: the requests for a model, asked and decided (ADR 0384).
  const modelRequest = modelRequestsApi(method, path, body, modelCatalogue);
  if (modelRequest !== undefined) return modelRequest as T;
  // The re-import is scheduled, as the API's 202 says (S47-17): no body.
  if (method === "POST" && /^\/projects\/[^/]+\/memory\/reimport$/.test(path.split("?")[0] ?? path)) return undefined as T;
  // The console's search (OR-1204-23, ADR 0266): the demo's own fixtures, grouped by kind like the API; a
  // read that comes as a POST, what is searched in its body, so it is answered before the writes' catch-all.
  if (method === "POST" && /^\/orgs\/[^/]+\/search$/.test(path.split("?")[0] ?? path)) {
    const asked = (body ?? {}) as { q?: string; limit?: number };
    return mockSearch(asked.q ?? "", asked.limit ?? 5) as T;
  }
  if (method !== "GET") return { ok: true } as T;
  const [route] = path.split("?");
  if (/^\/orgs\/[^/]+\/models$/.test(route ?? "")) return structuredClone(modelCatalogue) as T;
  if (/^\/orgs\/[^/]+\/models\/usable$/.test(route ?? "")) return usableModelsOf(path) as T;
  if (/^\/orgs\/[^/]+\/models\/curate-preview$/.test(route ?? "")) {
    return { refused: [{ kind: "agent", ref: agents[0]?.slug ?? "an-agent", model: "platform/strong" }] } as T;
  }
  const installedVersion = /^\/orgs\/[^/]+\/skills\/([^/]+)\/versions\/1$/.exec(route ?? "");
  if (installedVersion && catalogueSkills.has(installedVersion[1]!)) return catalogueSkills.get(installedVersion[1]!)!.version as T;
  const installedSkill = /^\/orgs\/[^/]+\/skills\/([^/]+)$/.exec(route ?? "");
  if (installedSkill && catalogueSkills.has(installedSkill[1]!)) return catalogueSkills.get(installedSkill[1]!)!.skill as T;
  // The skill library and the knowledge bases, paged by slug like the server (ADR 0206).
  if (method === "GET" && /^\/orgs\/[^/]+\/skills$/.test(route ?? "")) {
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    return pageBySlug([...skills, ...[...catalogueSkills.values()].map((c) => c.skill)], search, (k) => `${k.slug} ${k.description ?? ""}`) as T;
  }
  if (method === "GET" && /^\/orgs\/[^/]+\/knowledge$/.test(route ?? "")) {
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const reach = search.get("scope");
    return pageBySlug(knowledgeBases.filter((b) => !reach || b.scope === reach).map((b) => ({ ...b, documents: null })), search, (b) => `${b.slug} ${b.name}`) as T;
  }
  if (/^\/orgs\/[^/]+\/memories$/.test(route ?? "")) {
    const wanted = new URLSearchParams(path.split("?")[1] ?? "").get("scope");
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    return pageBySlug(
      memoryStores.filter((m) => !wanted || m.scope === wanted),
      search,
      (m) => `${m.slug} ${m.display_name} ${m.description ?? ""}`,
    ) as T;
  }
  const memoryOf = /^\/orgs\/[^/]+\/memories\/([^/]+)(\/search|\/pending)?$/.exec(route ?? "");
  if (memoryOf) {
    if (memoryOf[2] === "/search") return memories.filter((m) => m.content.toLowerCase().includes((new URLSearchParams(path.split("?")[1] ?? "").get("q") ?? "").toLowerCase().split(" ")[0] ?? "")) as T;
    if (memoryOf[2] === "/pending") return pageOf(proposedToGlobal, path.split("?")[1] ?? "") as T;
    const global = memoryStores.find((m) => m.scope === "global" && m.slug === memoryOf[1]);
    if (!global) throw new ApiError(404, { detail: "memory not found" });
    return structuredClone(global) as T;
  }
  const projectMemories = /^\/projects\/([^/]+)\/memories$/.exec(route ?? "");
  if (projectMemories) {
    // The two implicit memories open the first page, outside its limit, as the server does.
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const all = projectMemoryList(bareSlug(projectMemories[1]!));
    const page = pageBySlug(
      all.filter((m) => !m.implicit),
      search,
      (m) => `${m.slug} ${m.display_name} ${m.description ?? ""}`,
    );
    const needle = (search.get("q") ?? "").trim().toLowerCase();
    const implicit = search.get("cursor") ? [] : all.filter((m) => m.implicit && (!needle || `${m.slug} ${m.display_name}`.toLowerCase().includes(needle)));
    return { items: [...structuredClone(implicit), ...page.items], meta: page.meta } as T;
  }
  const actionLue = /^\/projects\/[^/]+\/actions\/([^/]+)$/.exec(route ?? "");
  if (actionLue) return structuredClone(actions.find((a) => a.id === actionLue[1]) ?? actions[0]) as T;
  if (/^\/orgs\/[^/]+\/actions$/.test(route ?? "")) {
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const statusFilter = search.get("status");
    const project = search.get("project");
    return pageOfMock(
      structuredClone(actions.filter((a) => (!statusFilter || a.status === statusFilter) && (!project || a.project_slug === project))),
      search,
    ) as T;
  }
  if (method === "GET" && /^\/projects\/[^/]+\/actions$/.test(route ?? "")) {
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const statusFilter = search.get("status");
    return pageOfMock(actions.filter((a) => !statusFilter || a.status === statusFilter), search) as T;
  }
  if (method === "GET" && /^\/projects\/[^/]+\/operations$/.test(route ?? "")) {
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const needle = (search.get("q") ?? "").toLowerCase();
    const connector = search.get("connector");
    return pageOfMock(
      projectOperations.filter(
        (o) =>
          (!connector || o.connector === connector) &&
          (!needle || o.connector.toLowerCase().includes(needle) || o.operation.toLowerCase().includes(needle)),
      ),
      search,
    ) as T;
  }
  // A copy: the mock keeps connectors across writes (ADR 0058), and a list returned as the same array
  // would be seen by the query cache as unchanged.
  if (/^\/orgs\/[^/]+\/connectors$/.test(route ?? "")) {
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    // `summary` leaves the operations out and counts them, as the API does (OR-1204-22).
    const summary = search.get("summary") === "true";
    const rows = connectorsFiltered(orgConnectors, search).map((c) => ({
      ...c,
      operation_count: c.operations?.length ?? 0,
      operations: summary ? [] : c.operations,
    }));
    return structuredClone(pageOfMock(rows, search)) as T;
  }
  const oneConnector = /^\/orgs\/[^/]+\/connectors\/([^/]+)$/.exec(route ?? "");
  if (oneConnector) {
    const found = orgConnectors.find((c) => c.name === decodeURIComponent(oneConnector[1] ?? ""));
    if (!found) throw new ApiError(404, { title: "Not found", detail: `no connector ${oneConnector[1]}` });
    return structuredClone({ ...found, operation_count: found.operations?.length ?? 0 }) as T;
  }
  if (/^\/orgs\/[^/]+\/agents$/.test(route ?? "")) {
    // Filtered, sorted and paged like the API (ADR 0206): `tag` repeated is an AND (S40-10).
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    const wanted = search.getAll("tag");
    const needle = (search.get("q") ?? "").trim().toLowerCase();
    const scope = search.get("scope");
    const decorated = agents.map(decorateAgent);
    const kept = decorated
      .filter(
        (a) =>
          wanted.every((t) => (a.tags ?? []).includes(t)) &&
          (!scope || (a.scope ?? "org") === scope) &&
          (search.get("starred") !== "true" || a.social?.starred_by_me === true) &&
          (search.get("retired") !== "false" || a.lifecycle !== "retired") &&
          (search.get("awaiting_approval") !== "true" || a.pending_release != null) &&
          (!needle || a.slug.toLowerCase().includes(needle) || a.display_name.toLowerCase().includes(needle)),
      )
      .sort((x, y) =>
        search.get("sort") === "stars" && (y.social?.stars ?? 0) !== (x.social?.stars ?? 0)
          ? (y.social?.stars ?? 0) - (x.social?.stars ?? 0)
          : x.slug.localeCompare(y.slug),
      );
    return pageOf(kept, search) as T;
  }
  const projectOrg = /^\/projects\/([^/]+)\/org-connectors$/.exec(route ?? "");
  if (projectOrg) {
    const slug = decodeURIComponent(projectOrg[1]!).replace(/^[^:/]+[:/]/, "");
    const search = new URLSearchParams(path.split("?")[1] ?? "");
    return pageOfMock(
      connectorsFiltered(orgConnectors, search).map((c) => ({
        name: c.name,
        kind: c.kind,
        type: c.type,
        availability: c.availability ?? "all_projects",
        enabled: c.availability !== "selected_projects" || (c.enabled_projects ?? []).includes(slug),
        can_toggle: c.availability === "selected_projects",
      })),
      search,
    ) as T;
  }
  const agentLu = /^\/orgs\/[^/]+\/agents\/([^/]+)$/.exec(route ?? "");
  // A copy: the agent changes for the time of the page (S23-13), and a read must see it as new.
  if (agentLu) return structuredClone(decorateAgent(agents.find((a) => a.slug === agentLu[1]) ?? agents[0]!)) as T;
  // A ticket's journey and its detail, by identifier: each its own (S22-02).
  const journeyMatch = /^\/work-items\/([^/]+)\/journey$/.exec(route ?? "");
  if (journeyMatch) return journeyOf(journeyMatch[1]!) as T;
  const ticket = /^\/work-items\/([^/]+)$/.exec(route ?? "");
  if (ticket) return ticketDetaille(ticket[1]!) as T;
  if (/^\/orgs\/[^/]+\/agent-credentials$/.test(route ?? "")) {
    return pageOf(agentCredentials.map((c) => ({ ...c, agent: "leas-claude-code" })), path.split("?")[1] ?? "") as T;
  }
  if (/^\/orgs\/[^/]+\/agent-metrics$/.test(route ?? ""))
    return pageOf([...agentMetricsList()].sort((x, y) => x.agent.localeCompare(y.agent)), path.split("?")[1] ?? "") as T;
  if (/^\/orgs\/[^/]+\/agents\/rovo\/runs$/.test(route ?? "")) return pageOf([remoteRunDrifted, remoteRun], path.split("?")[1] ?? "") as T;
  if (/^\/orgs\/[^/]+\/remote-credentials$/.test(route ?? "")) return pageInOrder([...remoteCredentials].sort((a, b) => a.name.localeCompare(b.name)), path) as T;
  if (/^\/runs\/r-remote\/events$/.test(route ?? "")) return onePage(remoteEvents(false)) as T;
  if (/^\/runs\/r-remote-drift\/events$/.test(route ?? "")) return onePage(remoteEvents(true)) as T;
  if (/^\/runs\/r-remote(-drift)?$/.test(route ?? "")) return (route?.endsWith("drift") ? remoteRunDrifted : remoteRun) as T;
  // The runs of an agent, newest first (S30-05).
  if (/^\/orgs\/[^/]+\/agents\/[^/]+\/runs$/.test(route ?? "")) return pageOf([...runs].reverse(), path.split("?")[1] ?? "") as T;
  const actorKey = (a: ImplicitAgent) => `${a.workflow}\u0000${a.actor}`;
  if (/^\/projects\/[^/]+\/implicit-agents$/.test(route ?? "")) return mockPage(implicitAgents(), path, actorKey) as T;
  if (/^\/projects\/[^/]+\/workflow-agents$/.test(route ?? ""))
    return mockPage(
      implicitAgents().map((a) => ({ ...a, agent: null, registered: false })),
      path,
      actorKey,
    ) as T;
  if (/^\/projects\/[^/]+\/agent-resolution$/.test(route ?? "")) return resolutionDemo(path) as T;
  if (/^\/projects\/[^/]+\/builtin-agent$/.test(route ?? "")) return builtinAgentDemo(path) as T;
  const groupMatch = /^\/projects\/[^/]+\/groups\/([^/]+)\/members$/.exec(route ?? "");
  if (groupMatch)
    return {
      group: decodeURIComponent(groupMatch[1]!),
      members: [
        { email: "lea@acme.dev", display_name: "Léa", can_decide: true },
        { email: "max@acme.dev", display_name: "Max", can_decide: false },
      ],
    } as T;
  const activityMatch = /^\/projects\/[^/]+\/workflows\/([^/]+)\/activity$/.exec(route ?? "");
  if (activityMatch)
    return {
      workflow: decodeURIComponent(activityMatch[1]!),
      days: 30,
      states: [{ state: "ready", open_items: 2, waiting_since: new Date(Date.now() - 3 * 86_400_000).toISOString() }],
      steps: [{ transition: "t-implement", runs: 4, succeeded: 3, failed: 1, cost_usd: 6.4, median_minutes: 18 }],
    } as T;
  const calibrationMatch = /^\/projects\/[^/]+\/workflows\/([^/]+)\/steps\/([^/]+)\/calibration$/.exec(route ?? "");
  if (calibrationMatch)
    return stepCalibrationDemo(decodeURIComponent(calibrationMatch[1]!), decodeURIComponent(calibrationMatch[2]!)) as T;
  const credentials = /^\/orgs\/[^/]+\/agents\/([^/]+)\/credentials$/.exec(route ?? "");
  if (credentials) return pageOf(credentials[1] === "leas-claude-code" ? agentCredentials : [], path.split("?")[1] ?? "") as T;
  if (method === "GET" && /^\/(orgs|projects)\/[^/]+\/costs$/.test(chemin ?? "") && path.includes("group_by=")) {
    // The project overview's own two reads (`day`, `kind`, no period) keep their fixed fixture.
    const onPage = /^\/projects\//.test(chemin ?? "") && !/since=|group_by=(?!day&|day$|kind)/.test(path);
    if (!onPage) return mockCostReport(path) as T;
  }
  const table: Array<[RegExp, unknown]> = [
    [/^\/me$/, me],
    [/^\/platform\/github-app$/, platformGitHubApp],
    [/^\/edition$/, {
        edition: "community",
        features: ["app_fleet"],
        version: "0.13.1",
        publisher: null,
        edition_version: null,
        licence: "Apache-2.0",
        edition_licence: null,
        build: { revision: "0123abc4567def890123abc4567def890123abc4" },
        pages: { available: false, reason: "no_content_origin" },
      }],
    [
      /^\/integrations$/,
      { mcp_url: "http://localhost:3000/mcp", protocol_versions: ["2025-11-25", "2025-06-18"], oauth: { enabled: false }, version: "0.13.1" },
    ],
    [/^\/orgs\/[^/]+\/agents$/, agents.map(decorateAgent)],
    [
      /^\/orgs\/[^/]+\/agent-catalogue$/,
      pageOf(
        searched(
          agentCatalogue.filter((e) => {
            const kind = new URLSearchParams(path.split("?")[1] ?? "").get("kind");
            return !kind || e.kind === kind;
          }),
          path,
          (e) => [e.slug, e.display_name, e.role, e.summary, ...(e.tags ?? [])],
        ),
        path.split("?")[1] ?? "",
      ),
    ],
    [/^\/orgs\/[^/]+\/agents\/[^/]+\/metrics$/, agentMetrics],
    [/^\/projects\/[^/]+\/agents$/, mockPage(projectAgents, path, (pin) => pin.agent)],
    [/^\/orgs\/[^/]+\/skill-catalogue$/, skillCatalogue()],
    [/^\/orgs\/[^/]+\/knowledge\/[^/]+\/documents\/[^/]+$/, knowledgeBase.documents![0]],
    [/^\/orgs\/[^/]+\/knowledge\/[^/]+\/documents$/, knowledgeDocumentsPage(route ?? "", path)],
    // A base's health, its conflicts and an audit's estimate (S88, ADR 0346): without them the page's cards read `{}`.
    [/^\/orgs\/[^/]+\/knowledge\/[^/]+\/health$/, knowledgeHealth],
    [/^\/orgs\/[^/]+\/knowledge\/[^/]+\/conflicts$/, knowledgeConflicts],
    [/^\/orgs\/[^/]+\/knowledge\/[^/]+\/audit\/estimate$/, knowledgeAuditEstimate],
    [/^\/orgs\/[^/]+\/knowledge\/billing-runbooks$/, withWrittenGrants(projectKnowledgeBase)],
    [/^\/orgs\/[^/]+\/knowledge\/security-policy$/, readOnlyKnowledgeBase],
    [/^\/orgs\/[^/]+\/knowledge\/[^/]+$/, { ...withWrittenGrants(knowledgeBase), documents: knowledgeBase.documents!.map((d) => ({ ...d, markdown: null })) }],
    [/^\/orgs\/[^/]+\/skills\/[^/]+\/versions\/\d+$/, skillVersion],
    [/^\/orgs\/[^/]+\/skills\/[^/]+$/, skills[0]],
    [/^\/platform\/capacity$/, { scope: "organisations", read_at: new Date().toISOString(), agents_running: 3, jobs_running: 1, queued: 0, projects: [], executors: [], report_every_s: 60 }],
    [/^\/platform\/data-retention$/, { items: [{ kind: "run_detail", days: 90, min_days: 30, size_bytes: 433061888, rows: 184320, oldest: "2026-09-01T08:00:00Z", last_pass_at: "2026-12-20T03:00:00Z", last_deleted: 1200, last_failed: false }, { kind: "events", days: 0, min_days: 30, size_bytes: 52428800, rows: 41000, oldest: "2026-09-01T08:00:00Z", last_pass_at: null, last_deleted: null, last_failed: false }, { kind: "webhook_deliveries", days: 30, min_days: 7, size_bytes: 10485760, rows: 9000, oldest: "2026-09-01T08:00:00Z", last_pass_at: "2026-12-20T03:00:00Z", last_deleted: 40, last_failed: false }, { kind: "received_events", days: 0, min_days: 30, size_bytes: 2097152, rows: 800, oldest: "2026-09-01T08:00:00Z", last_pass_at: null, last_deleted: null, last_failed: false }, { kind: "network_decisions", days: 0, min_days: 30, size_bytes: 1048576, rows: 300, oldest: "2026-09-01T08:00:00Z", last_pass_at: null, last_deleted: null, last_failed: false }, { kind: "assistant_reads", days: 0, min_days: 90, size_bytes: 524288, rows: 120, oldest: "2026-09-01T08:00:00Z", last_pass_at: null, last_deleted: null, last_failed: false }], compaction: { enabled: false, after_hours: 24, last_pass_at: null, last_deleted: null, last_failed: false } }],
    [/^\/ui\/admin-sections$/, [sectionScim, sectionAcmeLayered, sectionAppearance, sectionIdentity]],
    [
      /^\/platform\/identity$/,
      {
        items: [
          { key: "oidc.issuer", label: "OIDC issuer", value: "https://sso.example.test/realms/a-very-long-realm-name-that-must-not-overflow", source: "settings" },
          { key: "oidc.client_id", label: "OIDC client id", value: "tranibor-console-0123456789abcdef0123456789abcdef", source: "settings" },
          { key: "oidc.client_secret", label: "OIDC client secret", value: "set", source: "settings" },
          { key: "oidc.scopes", label: "OIDC scopes", value: "openid email profile", source: "default" },
          { key: "oidc.redirect_uri", label: "Redirect URI to register at the identity provider", value: "https://tranibor.example.test/api/v1/auth/callback", source: "derived" },
          { key: "mcp.oauth.enabled", label: "MCP door accepts OAuth tokens", value: "disabled", source: "default" },
          { key: "session.max_age", label: "Session lifetime", value: "8 h", source: "default" },
          { key: "dev_login.enabled", label: "Development sign-in", value: "disabled", source: "default" },
          { key: "bootstrap.org", label: "Bootstrap organisation", value: "none", source: "default" },
        ],
      },
    ],
    [
      /^\/orgs\/[^/]+\/saml$/,
      {
        idp_entity_id: "https://idp.example.test/saml/metadata",
        idp_sso_url: "https://idp.example.test/saml/sso",
        idp_certificate: "-----BEGIN CERTIFICATE-----\nMIIC8DCCAdigAwIBAgIQ\n-----END CERTIFICATE-----",
        group_map: { "eng-admins": "org-admins", "eng-readers": "viewers" },
        sp_entity_id: "https://tranibor.example.test/api/v1/saml/acme/metadata",
        acs_url: "https://tranibor.example.test/api/v1/saml/acme/acs",
      },
    ],
    [
      /^\/orgs\/[^/]+\/oidc$/,
      {
        issuer: "",
        client_id: "",
        email_domains: [],
        redirect_uri: "https://tranibor.example.test/api/v1/oidc/acme/callback",
        sign_in_link: "https://tranibor.example.test/login?org=acme",
        client_secret_state: "missing",
      },
    ],
    [/^\/orgs\/[^/]+\/scim\/settings$/, { enabled: true, default_role: "viewer" }],
    [/^\/orgs\/[^/]+\/scim\/tokens$/, { items: [{ id: "t1", name: "okta", created_at: iso(60 * 24 * 12) }] }],
    [/^\/orgs\/[^/]+\/members$/, membersOf(path)],
    // The organisation's groups, which every group field of the console suggests.
    [
      /^\/orgs\/[^/]+\/groups$/,
      {
        items: [
          ["hr", "Human resources", 4],
          ["product-owners", "Product owners", 3],
          ["release-captains", "Release captains", 2],
          ["service-desk", "Service desk", 6],
        ].map(([slug, name, member_count]) => ({ slug, name, member_count, source: "internal", created_at: iso(60 * 24 * 30) })),
      },
    ],
    [/^\/templates$/, [{ name: "github-tekton-argo-k8s", version: "1.0.0", display: "GitHub · Tekton · Argo CD · Kubernetes", is_published: true }]],
    [/^\/connectors\/types$/, connectorTypes],
    [/^\/projects\/(?:[^/]*:)?dev\/requirements$/, devRequirements],
    [/^\/projects\/[^/]+\/requirements$/, projectRequirements],
    [/^\/orgs\/[^/]+\/mcp-catalogue$/, mcpCatalogue()],
    [/^\/orgs\/[^/]+\/connector-catalogue$/, connectorCatalogue()],
    [
      /^\/platform\/models$/,
      pageOf(searched(platformModels, path, (m) => [m.model_name, m.litellm_model, m.provider]), path.split("?")[1] ?? ""),
    ],
    [/^\/platform\/backends$/, platformBackends],
    [/^\/platform\/agent-images$/, platformAgentImages],
    [
      /^\/platform\/identity$/,
      {
        items: [
          { key: "oidc.issuer", label: "OIDC issuer", value: "https://sso.example.test/realms/tranibor", source: "settings" },
          { key: "oidc.client_id", label: "OIDC client id", value: "tranibor", source: "settings" },
          { key: "oidc.client_secret", label: "OIDC client secret", value: "set", source: "settings" },
          { key: "oidc.redirect_uri", label: "Redirect URI to register at the identity provider", value: "https://api.example.test/api/v1/auth/callback", source: "derived" },
          { key: "mcp.oauth.enabled", label: "MCP door accepts OAuth tokens", value: "enabled", source: "settings" },
          { key: "session.max_age", label: "Session lifetime", value: "8 h", source: "default" },
        ],
      },
    ],
    // What a deployment on agent-sandbox answers (ADR 0072): the others are not run there.
    [
      /^\/platform\/executors$/,
      [
        { kind: "agent_sandbox", enabled: true },
        { kind: "k8s_job", enabled: true },
        { kind: "tekton", enabled: false },
        { kind: "aca", enabled: false },
        { kind: "local_docker", enabled: false },
      ],
    ],
    [/^\/projects\/[^/]+\/models$/, { profiles: {}, allow_unvalidated: false, inherited: {} }],
    [/^\/projects\/[^/]+\/provision$/, { project_id: "p1", status: "succeeded", steps: [] }],
    [
      /^\/projects\/[^/]+\/policy$/,
      {
        name: "solo",
        version: 1,
        yaml: mockPolicyYaml,
        json: {
          apiVersion: "tranibor/v1",
          kind: "Policy",
          metadata: { name: "solo", version: 1 },
          budgets: { per_ticket_usd: 25 },
          delivery: { scope: { max_diff_files: 60 } },
          permissions: MOCK_PROJECT_PERMISSIONS,
        },
        is_active: true,
      },
    ],
    [/^\/orgs\/[^/]+\/projects$/, projects],
    [/^\/projects\/[^/]*checkout-web$/, projects.items[1]],
    [/^\/projects\/[^/]+$/, projects.items[0]],
    // Checkout Web is being provisioned: no ticket yet, so the inbox does not count Billing API's twice.
    [/^\/projects\/[^/]*checkout-web\/work-items$/, { items: [], meta: { has_more: false } }],
    [/^\/projects\/[^/]+\/work-items$/, workItems],
    // The demo's person may answer every waiting request (#2399): its inbox offers each of them to decide.
    [
      /^\/me\/pending$/,
      {
        // The people-ops project's ticket waits for its badge task too (S30-08): the demo's person may do it.
        items: [...workItems.items, peopleOpsFixtures.waitingForBadge]
          .filter((w) => w.pending_request && !w.pending_request.decided_at)
          .map((w) => ({
            kind: "human_step",
            id: w.pending_request?.id ?? "",
            what: w.title,
            where: { org: "acme", project_slug: w.project_slug, work_item_id: w.id, work_item_key: w.tracker_key },
            since: w.pending_request?.requested_at ?? iso(0),
            decision: { method: "POST", path: `/work-items/${w.id}/decisions`, url: `/p/${w.project_slug}/items/${w.id}` },
          })),
      },
    ],
    [/^\/projects\/[^/]+\/findings$/, findings],
    [/^\/projects\/[^/]+\/costs$/, costs],
    [/^\/projects\/[^/]+\/metrics\/dora$/, dora],
    [/^\/projects\/[^/]+\/metrics\/cross-backend$/, crossBackend],
    [/^\/projects\/[^/]+\/metrics\/health$/, projectHealth],
    [/^\/projects\/[^/]+\/workflow$/, workflow],
    [/^\/projects\/[^/]+\/workflows$/, mockPage(workflowSummaries, path, (w) => w.name)],
    [/^\/projects\/[^/]+\/workflows\/[^/]+\/versions$/, mockPage(workflowVersions, path, (w) => w.version, { descending: true })],
    [/^\/projects\/[^/]+\/workflows\/hotfix$/, hotfix],
    [/^\/projects\/[^/]+\/workflows\/release-full$/, releaseFull],
    [/^\/projects\/[^/]+\/workflows\/dev-complex$/, devComplexDef],
    [/^\/projects\/[^/]+\/workflows\/[^/]+$/, workflow],
    [/^\/projects\/[^/]+\/workflow-routing$/, workflowRouting],
    // HTTP triggers (S56-02): one declared trigger, its token minted once, a manual firing.
    [/^\/projects\/[^/]+\/machine-accounts$/, mockPage(mockMachineAccounts, path, (a) => a.slug)],
    [/^\/projects\/[^/]+\/triggers\/[^/]+\/token$/, mockTriggerToken],
    [/^\/projects\/[^/]+\/triggers\/[^/]+\/fire$/, mockTriggerAck],
    [
      /^\/projects\/[^/]+\/triggers$/,
      pageOf(searched(mockTriggers(path), path, (t) => [t.name, t.title, t.workflow]), path.split("?")[1] ?? ""),
    ],
    [/^\/workflows\/templates$/, [{ name: "default-simple", version: 1, display: "default-simple", description: "", yaml: workflow.yaml }]],
    [
      /^\/orgs\/[^/]+\/workflow-catalogue$/,
      pageOf(
        searched(
          workflowCatalogue.filter((e) => {
            const wanted = new URLSearchParams(path.split("?")[1] ?? "").get("needs_workspace");
            return wanted === null || (e.needs_workspace ?? false) === (wanted === "true");
          }),
          path,
          (e) => [e.name, e.title, e.summary, e.source, ...e.tags],
        ),
        path.split("?")[1] ?? "",
      ),
    ],
    [/^\/projects\/[^/]+\/memory\/search$/, memories],
    [/^\/projects\/[^/]+\/memory\/pending$/, pageOf(pendingMemories, path.split("?")[1] ?? "")],
    [/^\/work-items\/[^/]+\/timeline$/, onePage(timeline)],
    [/^\/work-items\/[^/]+\/hand-offs$/, onePage(handOffs)],
    [/^\/work-items\/[^/]+\/artifacts$/, { ...onePage(artifacts), org: mockOrg.slug, my_shares: mySharesOf(mockArtifacts, /^\/work-items\/([^/]+)/.exec(route ?? "")?.[1] ?? "") }],
    [/^\/work-items\/[^/]+\/runs$/, onePage(runs)],
    // A project's runs, newest first, each with its work item (OR-1204A-project-runs).
    [/^\/projects\/[^/]+\/runs$/, onePage(projectRuns())],
    [/^\/runs\/[^/]+\/events$/, onePage(runEvents)],
    [/^\/runs\/r-oom\/logs$/, runLogsOom],
    [/^\/runs\/[^/]+\/logs$/, runLogsLive],
    [/^\/runs\/[^/]+\/access$/, runAccess],
    [/^\/runs\/[^/]+\/diff$/, runDiff],
    [/^\/runs\/[^/]+\/context-breakdown$/, runContext],
    [/^\/runs\/trial-run-\d+$/, trialRun],
    [/^\/runs\/[^/]+$/, runs[2]],
    // Three traces, so the audit log is not empty in the demo and each family has a page to open (ADR 0276).
    [/^\/audit\/[^/]+$/, auditEntries[0]],
    [/^\/audit$/, { items: auditEntries, meta: { has_more: false } }],
    // The models a discussion may use (S63-92): one, so the Ask home shows no model chip. Without this route the demo
    // answered `{}` and the chip read `items.length` of nothing: the home, where a paired phone lands, fell to the
    // error page.
    [/^\/me\/conversations\/models$/, { items: [{ name: "demo-model", label: "Demo model", default: true }], default: null }],
  ];
  for (const [pattern, value] of table) {
    if (pattern.test(route ?? "")) return value as T;
  }
  return {} as T;
}

/** A list the server pages (ADR 0206): the demo data fits one page, so the whole of it and no cursor. */
function onePage<T>(items: readonly T[]) {
  return { items: [...items], meta: { has_more: false, next_cursor: null } };
}

const mockGatewayKeys: GatewayKeyInfo[] = [
  { key_id: "gk-7f3a91", run_id: "run-1042", project_slug: "billing-api", budget_usd: 5, spend_usd: 1.37, expires_at: "2026-10-30T12:00:00Z", revoked: false, created_at: "2026-10-29T09:00:00Z" },
  { key_id: "gk-2c84be", run_id: "run-1031", project_slug: "checkout-web", budget_usd: 2, spend_usd: 2, expires_at: null, revoked: true, created_at: "2026-10-28T14:30:00Z" },
];

/**
 * A page of a list, the way the server answers one (ADR 0206): `limit` rows from the cursor, which here is
 * the offset of the next row, and `has_more`. The filters are applied by the caller before this.
 */
function pageOfMock<T>(rows: T[], search: URLSearchParams): { items: T[]; meta: { has_more: boolean; next_cursor: string | null } } {
  const start = Number(search.get("cursor") ?? "0") || 0;
  const limit = Number(search.get("limit") ?? "50") || 50;
  const items = rows.slice(start, start + limit);
  const more = start + limit < rows.length;
  return { items, meta: { has_more: more, next_cursor: more ? String(start + limit) : null } };
}

/** The organisation's connectors by name, with the server's filters: `q` (part of the name), `kind` and `type`. */
function connectorsFiltered<T extends { name: string; kind: string; type: string }>(rows: T[], search: URLSearchParams): T[] {
  const needle = (search.get("q") ?? "").toLowerCase();
  const kind = search.get("kind");
  const type = search.get("type");
  return rows
    .filter((c) => (!needle || c.name.toLowerCase().includes(needle)) && (!kind || c.kind === kind) && (!type || c.type === type))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** Demo audit entries (ADR 0276): one per shape the entry page draws, newest first. */
const auditEntries = [
  {
    id: "01a25b4d-a11c-7614-b87a-69fc671160de",
    ts: "2026-12-08T10:12:00Z",
    org: "acme",
    actor_id: "u-1",
    actor_kind: "user",
    actor_email: "lea@acme.dev",
    actor_name: "Léa Martin",
    action: "org.connector.availability",
    target_type: "org_connector",
    target_id: "c-1",
    payload: { name: "jira", previous: "projects", availability: "organisation" },
    integrity: null,
  },
  {
    id: "01a25b4c-6f20-7a31-9c1d-0b7a5e2f9a10",
    ts: "2026-12-08T09:40:00Z",
    org: "acme",
    actor_id: "u-1",
    actor_kind: "user",
    actor_email: "lea@acme.dev",
    actor_name: "Léa Martin",
    action: "member.add",
    target_type: "user",
    target_id: "u-2",
    payload: { role: "contributor" },
    integrity: null,
  },
  {
    id: "01a25b4b-0c11-7e52-8d4f-3a1c6d7b2e55",
    ts: "2026-12-07T16:05:00Z",
    org: "acme",
    actor_id: "agent-triager",
    actor_kind: "agent",
    actor_email: null,
    actor_name: null,
    action: "run.cancel",
    target_type: "run",
    target_id: "r-1",
    payload: { reason: "superseded", work_item_id: "wi-1" },
    integrity: null,
  },
];
