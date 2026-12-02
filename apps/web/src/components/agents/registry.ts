// SPDX-License-Identifier: Apache-2.0
import { translate, type MessageKey } from "@/lib/i18n";
import { neutralRole } from "@/lib/roles";
import type {
  AgentCredential,
  AgentResolution,
  AgentSpec,
  ApiToken,
  ImplicitAgent,
} from "@/lib/types";

/** A translator, `useMessages().t` in a component (ADR 0241); the helpers below speak English when none is given. */
export type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
export const english: Translate = (key, values) => translate("en", key, values);

/** The scopes that open the MCP door (ADR 0030): a token that carries one is an MCP client. */
const MCP_SCOPES = new Set(["mcp:read", "mcp:write"]);

export function isMcpClient(token: Pick<ApiToken, "scopes">): boolean {
  return (token.scopes ?? []).some((scope) => MCP_SCOPES.has(scope));
}

/**
 * What is said about an attached client: whether it called the door, when, and with what. Nothing is
 * invented: a client that never called is not "connected".
 */
export function clientState(
  client: Pick<AgentCredential, "last_used_at" | "last_client" | "revoked_at">,
  maintenant: Date = new Date(),
): { connecte: boolean; recent: boolean } {
  if (client.revoked_at || !client.last_used_at)
    return { connecte: false, recent: false };
  const ecart = maintenant.getTime() - new Date(client.last_used_at).getTime();
  return { connecte: true, recent: ecart < 24 * 3600 * 1000 };
}

/** A version in one line: model, backend, skills, daily budget, tools. */
export function versionSummary(
  spec: AgentSpec | undefined | null,
  t: Translate = english,
): string {
  if (!spec) return "—";
  const morceaux: string[] = [];
  if (spec.model) morceaux.push(spec.model);
  if (spec.runtime?.kind === "code")
    morceaux.push(`code · ${spec.runtime.image}`);
  else if (spec.backend) morceaux.push(spec.backend);
  const skills = spec.skills?.length ?? 0;
  if (skills)
    morceaux.push(
      skills > 1
        ? t("agents.summary.skillsMany", { count: skills })
        : t("agents.summary.skillsOne"),
    );
  const tools = (spec.mcp_servers ?? []).reduce(
    (total, server) => total + (server.tools?.length ?? 0),
    0,
  );
  if (tools)
    morceaux.push(
      tools > 1
        ? t("agents.summary.toolsMany", { count: tools })
        : t("agents.summary.toolsOne"),
    );
  if (spec.budget?.daily_usd != null)
    morceaux.push(t("agents.summary.perDay", { usd: spec.budget.daily_usd }));
  if (spec.budget?.monthly_usd != null)
    morceaux.push(
      t("agents.summary.perMonth", { usd: spec.budget.monthly_usd }),
    );
  return morceaux.length > 0
    ? morceaux.join(" · ")
    : t("agents.summary.platformDefaults");
}

export type AgentImplicite = {
  workflow: string;
  acteur: string;
  role?: string;
  model?: string;
  backend?: string;
  max_turns?: number;
  max_minutes?: number;
};

/**
 * A project's "implicit agents": the `agent` actors of a workflow that name no
 * agent from the registry. The API computes them (S30-04, `GET /projects/{id}/implicit-agents`): the
 * console used to read every workflow of the project, one request each. Here they take the
 * console's shape.
 */
export function implicitFromApi(list: ImplicitAgent[]): AgentImplicite[] {
  return list.map((a) => ({
    workflow: a.workflow,
    acteur: a.actor,
    role: a.role ?? undefined,
    model: a.model ?? undefined,
    backend: a.backend ?? undefined,
    max_turns: a.max_turns ?? undefined,
    max_minutes: a.max_minutes ?? undefined,
  }));
}

/** An actor name makes an agent slug: lowercase, digits and dashes. */
export function actorSlug(acteur: string): string {
  const slug = acteur
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug.length > 0 ? slug.slice(0, 63) : "agent";
}

/**
 * The version an implicit actor becomes: what the workflow said of it, nothing more. Its
 * instructions stay those of its role's playbook, until a version writes some.
 */
export function actorVersion(
  implicite: AgentImplicite,
  instructions?: string | null,
): AgentSpec {
  const spec: AgentSpec = {};
  // The built-in agent's prompt (`instructions_template`): the registered agent starts from what it ran.
  if (instructions) spec.instructions = instructions;
  if (implicite.model) spec.model = implicite.model;
  if (implicite.backend) spec.backend = implicite.backend;
  if (implicite.max_turns != null || implicite.max_minutes != null) {
    spec.limits = {
      max_turns: implicite.max_turns ?? null,
      max_minutes: implicite.max_minutes ?? null,
    };
  }
  return spec;
}

/** Who owns an agent (ADR 0061). */
export type AgentScope = "platform" | "org" | "project" | "personal";
/** The scopes a person can create or fork into: a common agent only comes from the catalogue. */
export type MakeScope = Exclude<AgentScope, "platform">;

export const SCOPES: AgentScope[] = ["platform", "org", "project", "personal"];

/** The word the console uses for a scope: "Common" is the platform's catalogue agents. */
export function scopeLabel(
  scope: AgentScope | undefined,
  project?: string | null,
  t: Translate = english,
): string {
  switch (scope) {
    case "platform":
      return t("agents.scope.common");
    case "project":
      return project
        ? t("agents.scope.projectNamed", { project })
        : t("agents.scope.project");
    case "personal":
      return t("agents.scope.personal");
    default:
      // An API that predates the scopes sends none: every agent was an organisation's.
      return t("agents.scope.org");
  }
}

/** One sentence on what a scope means, for the filters and the dialogs. */
export function scopeHint(scope: AgentScope, t: Translate = english): string {
  switch (scope) {
    case "platform":
      return t("agents.scope.commonHint");
    case "org":
      return t("agents.scope.orgHint");
    case "project":
      return t("agents.scope.projectHint");
    default:
      return t("agents.scope.personalHint");
  }
}

/**
 * The slug a fork proposes: `<source>-<project>` into a project, `<source>-<user>` into a personal
 * scope, `<source>-copy` into the organisation. 2 to 63 characters, starting with a letter.
 */
export function forkSlug(
  source: string,
  scope: MakeScope,
  project: string | null | undefined,
  email: string | null | undefined,
): string {
  const suffix =
    scope === "project"
      ? (project ?? "")
      : scope === "personal"
        ? (email ?? "").split("@")[0]!
        : "copy";
  const clean = (s: string) =>
    s
      .toLowerCase()
      .replace(/[^a-z0-9-]+/g, "-")
      .replace(/^-+|-+$/g, "");
  const tail = clean(suffix) || "copy";
  return `${clean(source)
    .slice(0, 63 - tail.length - 1)
    .replace(/-+$/, "")}-${tail}`;
}

/** What a person may create, from their memberships; the API stays the judge (ADR 0061). */
export type Creatable = { org: boolean; personal: boolean; projects: string[] };

export function creatableScopes(
  memberships: Array<{
    org: string;
    role: string;
    project_slug?: string | null;
  }>,
  org: string,
): Creatable {
  const mine = memberships.filter((m) => m.org === org);
  const admin = mine.some((m) => m.role === "org_admin" && !m.project_slug);
  const personal =
    admin ||
    mine.some((m) =>
      ["contributor", "approver", "project_owner", "org_admin"].includes(
        neutralRole(m.role),
      ),
    );
  const projects = mine
    .filter((m) => m.role === "project_owner" && m.project_slug)
    .map((m) => m.project_slug!);
  return { org: admin, personal, projects: [...new Set(projects)] };
}

/** The scopes, among the creatable ones, in the order the form offers them. */
export function makeScopes(c: Creatable, allProjects: string[]): MakeScope[] {
  const out: MakeScope[] = [];
  if (c.org) out.push("org");
  if ((c.org ? allProjects : c.projects).length > 0) out.push("project");
  if (c.personal) out.push("personal");
  return out;
}

/**
 * Whether the page must hold an edit back: the server says `can.publish` is false. An API that sends
 * no `can` has no governance: nothing is held back.
 */
export function readOnly(agent: { can?: { publish?: boolean } }): boolean {
  return agent.can?.publish === false;
}

/**
 * Why a run of the project would load this revision, in a word (S40-02, ADR 0071): the label that follows
 * `v3 ·` on a process step. An answer from before channels carries no `source`: it says what it always said.
 */
export function sourceLabel(
  r: Pick<AgentResolution, "source" | "pinned" | "channel">,
  t: Translate = english,
): string {
  switch (r.source) {
    case "stable":
      return t("agents.source.production");
    case "latest":
      return t("agents.source.latest");
    case "project_channel":
      return t("agents.source.testing");
    case "pin_channel":
      return r.channel === "candidate"
        ? t("agents.source.pinnedTesting")
        : t("agents.source.pinnedProduction");
    case "canary":
      return t("agents.source.canary");
    case "pin":
      return t("agents.source.pinned");
    case "explicit":
      return t("agents.source.explicit");
    default:
      return r.pinned ? t("agents.source.pinned") : t("agents.source.latest");
  }
}

/** "10 % of work items run v5": what the project's answer cannot apply (it has no work item) but the page can say. */
export function canarySentence(
  r: Pick<
    AgentResolution,
    "candidate_version" | "candidate_percent" | "source"
  >,
  t: Translate = english,
): string | null {
  if (r.candidate_version == null || !r.candidate_percent) return null;
  if (
    r.source === "explicit" ||
    r.source === "pin" ||
    r.source === "pin_channel"
  )
    return null;
  return t("agents.source.canarySentence", {
    percent: r.candidate_percent,
    version: r.candidate_version,
  });
}
