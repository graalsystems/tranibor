// SPDX-License-Identifier: Apache-2.0
/**
 * Network access (S39-22, ADR 0066): what the console says about the hosts a governed "add" needs.
 *
 * The API answers a 409 `egress_required` when an add needs a host its organisation has not opened.
 * Pure helpers here (the sentences, the family names, the reading of that 409); the modal and the
 * `withEgress` gesture live in `components/egress/`.
 */
import { ApiError } from "./api";
import { tl, type MessageKey } from "./i18n";
import type { EgressOverview, EgressRule, EgressVerdict } from "./types";

export type Family = EgressVerdict["used_by"];

/** The pod family that makes the call, in the words a person uses. English: `familyLabel(family)` follows the locale. */
export const FAMILY_LABEL: Record<Family, string> = {
  api: "the API",
  workers: "the workers",
  runners: "agent pods",
};

const FAMILY_KEYS: Record<Family, MessageKey> = {
  api: "lib.egress.family.api",
  workers: "lib.egress.family.workers",
  runners: "lib.egress.family.runners",
};

/** `FAMILY_LABEL[family]` in the rendered locale. */
export function familyLabel(family: Family): string {
  return tl(FAMILY_KEYS[family]);
}

/** The verdicts a 409 `egress_required` carries, or `null` for any other error. */
export function egressRequired(error: unknown): EgressVerdict[] | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const { code, verdicts } = error.problem;
  return code === "egress_required" && Array.isArray(verdicts) && verdicts.length > 0 ? verdicts : null;
}

export function hostLabel(verdict: Pick<EgressVerdict, "host" | "port">): string {
  return verdict.port === 443 ? verdict.host : `${verdict.host}:${verdict.port}`;
}

/** "This organisation": `allowed`, `requested by X on D`, or `not allowed`. */
export function orgLine(verdict: EgressVerdict): string {
  if (verdict.org === "allowed") return tl("lib.egress.org.allowed");
  if (verdict.org === "requested") {
    const by = verdict.requested_by ? tl("lib.egress.org.by", { who: verdict.requested_by }) : "";
    const on = verdict.requested_at
      ? tl("lib.egress.org.on", { date: new Date(verdict.requested_at).toISOString().slice(0, 10) })
      : "";
    return tl("lib.egress.org.requested", { by, on });
  }
  return tl("lib.egress.org.notAllowed");
}

/** "The platform's network", as this deployment declares it. */
export function ceilingLine(verdict: EgressVerdict): string {
  if (verdict.ceiling === "open") return tl("lib.egress.ceiling.open");
  if (verdict.ceiling === "outside") return tl("lib.egress.ceiling.outside");
  return tl("lib.egress.ceiling.undeclared");
}

/** Whether a host needs a change the platform team makes (the app cannot). */
export function needsPlatformChange(verdicts: EgressVerdict[]): boolean {
  return verdicts.some((v) => v.platform_change.needed);
}

/** The approvers of the first verdict that lists some: the same people decide every host. */
export function approversOf(verdicts: EgressVerdict[]): { display_name: string; email: string }[] {
  return verdicts.find((v) => (v.approvers ?? []).length > 0)?.approvers ?? [];
}

/** Thrown by the guard when the person closes the modal without choosing: the add did not happen. */
export class EgressCancelled extends Error {
  constructor() {
    super("cancelled: the hosts were not opened");
    this.name = "EgressCancelled";
  }
}

/** Thrown after a request to the administrators was filed: the add waits for their decision. */
export class EgressRequested extends Error {
  constructor(readonly hosts: string[]) {
    super(`requested: an administrator must open ${hosts.join(", ")} first — retry once it is approved`);
    this.name = "EgressRequested";
  }
}

/** What an approval says it read: the API refuses it when the request was widened since. */
export function seenIn(rule: EgressRule): { ports: number[]; used_by: Family[] } {
  return { ports: rule.ports, used_by: rule.used_by };
}

/** Why the organisation's own bounds refuse a listed host, in words; `null` when they do not. */
export function boundsLine(rule: EgressRule): string | null {
  const why = rule.refused_by_bounds;
  if (!why) return null;
  return why.startsWith("denied:")
    ? tl("admin.egress.boundsDenied", { pattern: why.slice("denied:".length) })
    : tl("admin.egress.boundsNotAllowed");
}

/** `*.x.y` covers `a.x.y`, never `x.y`; anything else is exact (the server's own rule). */
export function hostMatches(pattern: string, host: string): boolean {
  if (pattern.startsWith("*.")) return host.endsWith(pattern.slice(1)) && host.length > pattern.length - 1;
  return pattern === host;
}

/**
 * The allowed hosts the deployment's ceiling does not cover, per family: what the platform must
 * still open for them to work. A family without a declared ceiling is unknown, so never listed.
 */
export function outsideCeiling(overview: EgressOverview): { rule: EgressRule; family: Family }[] {
  const out: { rule: EgressRule; family: Family }[] = [];
  for (const rule of overview.rules) {
    if (rule.status !== "allowed") continue;
    for (const family of rule.used_by) {
      const patterns = overview.ceiling[family] ?? [];
      if (patterns.length > 0 && !patterns.some((p) => hostMatches(p, rule.host))) out.push({ rule, family });
    }
  }
  return out;
}

/** Ports typed with commas or spaces: the valid ones, sorted once each, and a sentence per refusal. */
export function parsePorts(text: string): { ports: number[]; problems: string[] } {
  const ports = new Set<number>();
  const problems: string[] = [];
  for (const part of text.split(/[\s,]+/).filter(Boolean)) {
    const port = /^\d+$/.test(part) ? Number(part) : Number.NaN;
    if (Number.isInteger(port) && port >= 1 && port <= 65535) ports.add(port);
    else problems.push(tl("admin.egress.badPort", { raw: part }));
  }
  return { ports: [...ports].sort((a, b) => a - b), problems };
}

const FAMILIES: readonly Family[] = ["api", "workers", "runners"];

/**
 * What a link to `/admin/egress/new` fills in (OR-1204-16): `host` (several, comma-separated),
 * `reason`, `used_by` and `ports` (comma-separated). Another page sends a person there when a host is
 * missing, e.g. a linked account that cannot reach its forge: `?host=api.github.com&reason=…`.
 */
export function egressPrefill(params: { get(name: string): string | null }): {
  hosts: string;
  reason: string;
  usedBy: Family[];
  ports: string;
  prefilled: boolean;
} {
  const split = (value: string | null) => (value ?? "").split(/[\s,]+/).map((v) => v.trim()).filter(Boolean);
  const hosts = split(params.get("host"));
  const usedBy = split(params.get("used_by")).filter((f): f is Family => (FAMILIES as string[]).includes(f));
  const ports = split(params.get("ports"));
  const reason = (params.get("reason") ?? "").slice(0, 500);
  return {
    hosts: hosts.join("\n"),
    reason,
    usedBy: usedBy.length > 0 ? FAMILIES.filter((f) => usedBy.includes(f)) : ["api"],
    ports: ports.length > 0 ? ports.join(", ") : "443",
    prefilled: hosts.length > 0 || reason !== "",
  };
}

/** The link that fills `/admin/egress/new` in: what another page hands a person to open hosts. */
export function egressNewHref(prefill: { hosts?: string[]; reason?: string; usedBy?: Family[]; ports?: number[] }): string {
  const query = new URLSearchParams();
  if (prefill.hosts?.length) query.set("host", prefill.hosts.join(","));
  if (prefill.reason) query.set("reason", prefill.reason);
  if (prefill.usedBy?.length) query.set("used_by", prefill.usedBy.join(","));
  if (prefill.ports?.length) query.set("ports", prefill.ports.join(","));
  const text = query.toString();
  return text ? `/admin/egress/new?${text}` : "/admin/egress/new";
}

/** Where the organisation's MCP gateway is set: a view of the MCP servers page. */
export const GATEWAY_HREF = "/connectors/mcp-servers?view=gateway";

/** What a rule's origin is, in words, and the page of what asked for the host when there is one. */
export interface OriginReading {
  label: string;
  href?: string;
}

/** The kinds of origin the platform writes, `<kind>:<name>`; the name is what the sentence says. */
const NAMED_ORIGINS: Record<string, { key: MessageKey; href?: (name: string) => string }> = {
  "org-connector": {
    key: "admin.egress.origin.connector",
    href: (name) => `/connectors/installed/${encodeURIComponent(name)}`,
  },
  "mcp-catalogue": { key: "admin.egress.origin.mcpServer" },
  "mcp-server": { key: "admin.egress.origin.mcpServer" },
  "knowledge-source": { key: "admin.egress.origin.knowledgeSource" },
  "skill-import": { key: "admin.egress.origin.skill" },
  "skill-catalogue": { key: "admin.egress.origin.skill" },
  "agent-import": { key: "admin.egress.origin.agentImport" },
  "model-provider": {
    key: "admin.egress.origin.modelProvider",
    href: () => "/admin/models/providers",
  },
  "remote-agent": {
    key: "admin.egress.origin.remoteAgent",
    href: () => "/admin/remote-agents",
  },
  "forge-lookup": { key: "admin.egress.origin.linkedAccount" },
};

const PLAIN_ORIGINS: Record<string, { key: MessageKey; href?: string }> = {
  manual: { key: "admin.egress.origin.manual" },
  migration: { key: "admin.egress.origin.migration" },
  knowledge: { key: "admin.egress.origin.knowledge" },
  "mcp-custom": { key: "admin.egress.origin.mcpCustom" },
  "mcp-gateway": { key: "admin.gateway.title", href: GATEWAY_HREF },
};

/** `org-connector:jira` → "Connector jira", linked to it. An origin this console does not know is shown as written. */
export function readOrigin(origin: string = "manual"): OriginReading {
  const at = origin.indexOf(":");
  const kind = at < 0 ? origin : origin.slice(0, at);
  const name = at < 0 ? "" : origin.slice(at + 1);
  const plain = Object.hasOwn(PLAIN_ORIGINS, kind) ? PLAIN_ORIGINS[kind] : undefined;
  if (plain) return { label: tl(plain.key), href: plain.href };
  const named = name && Object.hasOwn(NAMED_ORIGINS, kind) ? NAMED_ORIGINS[kind] : undefined;
  if (named) return { label: tl(named.key, { name }), href: named.href?.(name) };
  return { label: origin };
}
