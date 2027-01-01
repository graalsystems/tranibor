// SPDX-License-Identifier: Apache-2.0
/** Plugins as the console reads them (ADR 0093, S43-08): the pure parts of Library → Plugins. */
import { ApiError } from "./api";
import { tl, type MessageKey } from "./i18n";
import type {
  InstalledPlugin,
  MeDto,
  OrgConnector,
  PluginContents,
  PluginApproval,
  PluginGateReason,
  PluginInstallPending,
  PluginProfile,
  PluginRef,
  PluginRequirement,
  PluginServerInstance,
  PluginSource,
  PluginSourceEntry,
  PluginTrust,
} from "./types";

/** A 202 of install or upgrade: nothing was installed, a second administrator must approve. */
export function isPending(answer: object): answer is PluginInstallPending {
  return (answer as { status?: unknown }).status === "pending_approval";
}

/** One reason a second administrator must approve, in the rendered locale; `other` is the API's sentence. */
export function reasonText(reason: PluginGateReason): string {
  if (reason.kind === "server")
    return tl("lib.plugins.reason.server", { name: reason.name, image: reason.detail });
  if (reason.kind === "skill_risk")
    return tl("lib.plugins.reason.skillRisk", { name: reason.name, findings: reason.detail });
  if (reason.kind === "app_page")
    return tl("lib.plugins.reason.appPage", { name: reason.name, page: reason.detail });
  if (reason.kind === "git_source")
    return tl("lib.plugins.reason.gitSource", { url: reason.detail });
  return reason.detail;
}

/**
 * Why a request waits for a second administrator, in the rendered locale (S102-20): its structured
 * `reasons`, or the API's English `reason` for a request recorded before them.
 */
export function pendingReason(pending: Pick<PluginInstallPending, "reason" | "reasons">): string {
  if (!pending.reasons || pending.reasons.length === 0) return pending.reason;
  return pending.reasons.map(reasonText).join(tl("lib.plugins.reason.separator"));
}

/** "notes 1.0.1, shelf 1.0.0": plugins at their versions. */
export function pluginRefs(refs: readonly Pick<PluginRef, "name" | "version">[]): string {
  return refs.map((r) => `${r.name} ${r.version}`).join(", ");
}

/** The refusal codes of a gesture whose plugin requires plugins the organisation lacks (S102-20). */
export const REQUIRED_MISSING = "required_plugins_missing";
const REQUIRED_CODES: Record<string, MessageKey> = {
  required_plugins_missing: "lib.plugins.required.missing",
  required_plugin_unavailable: "lib.plugins.required.unavailable",
  required_plugin_needs_approval: "lib.plugins.required.needsApproval",
};

/** A refusal about required plugins: its code and the plugins it lists; `null` for any other error. */
export function requiredRefusal(
  cause: unknown,
): { code: string; plugins: PluginRequirement[] } | null {
  if (!(cause instanceof ApiError)) return null;
  const code = cause.problem.code;
  if (!code || !(code in REQUIRED_CODES)) return null;
  return { code, plugins: cause.problem.required_plugins ?? [] };
}

/** A refusal about required plugins said in the rendered locale; `null` for any other error. */
export function requiredRefusalText(cause: unknown): string | null {
  const refusal = requiredRefusal(cause);
  if (!refusal) return null;
  const key = REQUIRED_CODES[refusal.code];
  if (!key) return null;
  const { plugins } = refusal;
  const names = (picked: PluginRequirement[]) =>
    picked.map((p) => (p.version ? `${p.name} ${p.version}` : `${p.name} ${p.range}`)).join(", ");
  if (refusal.code === "required_plugin_unavailable")
    return tl(key, { list: names(plugins.filter((p) => !p.version)) });
  if (refusal.code === "required_plugin_needs_approval")
    return tl(key, { list: names(plugins.filter((p) => p.needs_approval)) });
  return tl(key, { list: names(plugins) });
}

/** `sha256:` and the first 12 hex digits: enough to compare two digests by eye. */
export function shortDigest(digest: string): string {
  const hex = digest.startsWith("sha256:") ? digest.slice("sha256:".length) : digest;
  return `sha256:${hex.slice(0, 12)}`;
}

/** How a source's signatures are checked, said in one line. */
export function trustLabel(trust: PluginTrust): string {
  if (trust.mode === "keyless") return tl("lib.plugins.trust.keyless", { identity: trust.identity ?? "?", issuer: trust.issuer ?? "?" });
  if (trust.mode === "key") return tl("lib.plugins.trust.key", { fingerprint: trust.key_fingerprint ?? "?" });
  return tl("lib.plugins.trust.offline");
}

export type ContentKind = keyof PluginContents;

/** The kinds of what a plugin brings, in the order the manifest lists them. English: `contentKindLabel(key)` follows the locale. */
export const CONTENT_KINDS: { key: ContentKind; label: string }[] = [
  { key: "agents", label: "Agents" },
  { key: "skills", label: "Skills" },
  { key: "templates", label: "Templates" },
  { key: "evals", label: "Evals" },
  { key: "procedures", label: "Procedures" },
  { key: "servers", label: "Servers" },
  { key: "apps", label: "Apps" },
];

/** The kinds whose label differs in French; "Agents" is the same word in both. */
const CONTENT_KIND_KEYS: Partial<Record<ContentKind, MessageKey>> = {
  skills: "lib.plugins.kind.skills",
  templates: "lib.plugins.kind.templates",
  evals: "lib.plugins.kind.evals",
  procedures: "lib.plugins.kind.procedures",
  servers: "lib.plugins.kind.servers",
};

/** A content kind's label (`CONTENT_KINDS`), in the rendered locale. */
export function contentKindLabel(kind: ContentKind): string {
  const message = CONTENT_KIND_KEYS[kind];
  return message ? tl(message) : (CONTENT_KINDS.find((entry) => entry.key === kind)?.label ?? kind);
}

/** The versions this core admits, newest first (the index's order). */
export function admissibleVersions(entry: PluginSourceEntry): string[] {
  return entry.versions.filter((v) => v.admissible).map((v) => v.version);
}

/** Install, upgrade, uninstall and approve are an organisation administrator's (ADR 0074); members read. */
export function isOrgAdmin(me: MeDto | null, org: string): boolean {
  return (me?.memberships ?? []).some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
}

/** English: `notAdmin()` follows the locale. */
export const NOT_ADMIN = "Only an organisation administrator installs, upgrades, uninstalls or approves plugins. You can read them.";

/** `NOT_ADMIN` in the rendered locale. */
export function notAdmin(): string {
  return tl("lib.plugins.notAdmin");
}

/** The connector a plugin's server runs as: the organisation `mcp` connector named after the server. */
export function serverConnector(connectors: OrgConnector[] | undefined, server: string): OrgConnector | undefined {
  return (connectors ?? []).find((c) => c.name === server && c.kind === "mcp");
}

/** A server connector's state in words: `deployed`, or `unconfigured` until its schema is satisfied. */
export function serverState(connector: OrgConnector | undefined): { label: string; tone: "ok" | "warn" | "danger" | "neutral" } {
  if (!connector) return { label: tl("lib.plugins.server.notRunning"), tone: "neutral" };
  if (connector.status === "deployed") return { label: tl("lib.plugins.server.deployed"), tone: "ok" };
  if (connector.status === "unconfigured") return { label: tl("lib.plugins.unconfigured"), tone: "warn" };
  if (connector.status === "error") return { label: tl("lib.plugins.server.error"), tone: "danger" };
  return { label: connector.status, tone: "neutral" };
}

/** Where a server is configured: its connector, in the administration's connector page, opened on it. */
export function configureHref(server: string): string {
  return `/connectors/installed/${encodeURIComponent(server)}?settings=open`;
}

/** The installed plugin of that name, if any. */
export function installedOf(installed: InstalledPlugin[] | undefined, name: string): InstalledPlugin | undefined {
  return (installed ?? []).find((p) => p.name === name);
}

/** A server's instance name: what the API accepts (ADR 0224 §3, `^[a-z][a-z0-9-]{1,47}$`), said before it asks. */
export const INSTANCE_NAME = /^[a-z][a-z0-9-]{1,47}$/;

/** English: `instanceNameHint()` follows the locale. */
export const INSTANCE_NAME_HINT = "2 to 48 characters: lower-case letters, digits and hyphens, starting with a letter.";

/** `INSTANCE_NAME_HINT` in the rendered locale. */
export function instanceNameHint(): string {
  return tl("lib.plugins.instanceNameHint");
}

/** An instance's state in words and tone: `unconfigured`, `starting`, `ready` or `failing`. */
export function instanceState(instance: PluginServerInstance): { label: string; tone: "ok" | "warn" | "danger" | "neutral" } {
  if (instance.state === "ready") return { label: tl("lib.plugins.instance.ready"), tone: "ok" };
  if (instance.state === "failing") return { label: tl("lib.plugins.instance.failing"), tone: "danger" };
  if (instance.state === "starting") return { label: tl("lib.plugins.instance.starting"), tone: "neutral" };
  return { label: tl("lib.plugins.unconfigured"), tone: "warn" };
}

/** The profiles a plugin declares, by the profile's own plugin. */
export function profilesOf(profiles: PluginProfile[] | undefined, plugin: string): PluginProfile[] {
  return (profiles ?? []).filter((p) => p.plugin === plugin);
}

/** The profiles a server says it implements (what the organisation's profile list shows of it). */
export function implementedBy(profiles: PluginProfile[] | undefined, plugin: string, server: string): string[] {
  return (profiles ?? [])
    .filter((p) => p.implementations.some((i) => i.plugin === plugin && i.server === server))
    .map((p) => p.profile);
}

/** Where a profile's page is: `<plugin>/<name>@<version>` in the query, so that no path segment carries the `@`. */
export function profileHref(profile: string): string {
  return `/library/plugins/profile?name=${encodeURIComponent(profile)}`;
}

/** What a plugin brought of one kind: a row stored before a kind existed has no list of it. */
export function contentsOf(contents: PluginContents, kind: ContentKind): string[] {
  return contents[kind] ?? [];
}

/** How many of each kind a plugin brought, as a person reads it: "Agents 2 · Skills 1". */
export function contentsSummary(contents: PluginContents): string {
  return CONTENT_KINDS.filter(({ key }) => contentsOf(contents, key).length > 0)
    .map(({ key }) => `${contentKindLabel(key)} ${contentsOf(contents, key).length}`)
    .join(" · ");
}

/** How many things a plugin brought, all kinds together. */
export function contentsCount(contents: PluginContents): number {
  return CONTENT_KINDS.reduce((n, { key }) => n + contentsOf(contents, key).length, 0);
}

/** A source's offer of a plugin: the source it comes from and its entry in that index. */
export interface PluginOffer {
  source: string;
  entry: PluginSourceEntry;
}

/**
 * One plugin of the organisation's list (rule A, ADR 0265): installed or not, offered by sources or not,
 * with the installs waiting for a second administrator. The organisation identifies a plugin by its name
 * (a second install of a name is refused), so the name is the row's key.
 */
export interface PluginRow {
  name: string;
  description: string | null;
  installed?: InstalledPlugin;
  offers: PluginOffer[];
  pending: PluginApproval[];
  decided: PluginApproval[];
}

/**
 * The union of what is installed, what the readable sources offer and what waits for approval: an
 * approval for a plugin no source offers any more must not vanish. Sorted by name.
 */
export function pluginRows(
  installed: readonly InstalledPlugin[],
  sources: readonly PluginSource[] | undefined,
  approvals: readonly PluginApproval[],
): PluginRow[] {
  const rows = new Map<string, PluginRow>();
  const row = (name: string): PluginRow => {
    let found = rows.get(name);
    if (!found) {
      found = { name, description: null, offers: [], pending: [], decided: [] };
      rows.set(name, found);
    }
    return found;
  };
  for (const plugin of installed) {
    const r = row(plugin.name);
    r.installed = plugin;
    r.description = plugin.description ?? r.description;
  }
  for (const source of sources ?? []) {
    for (const entry of source.plugins) {
      const r = row(entry.name);
      r.offers.push({ source: source.name, entry });
      r.description = r.description ?? entry.description ?? null;
    }
  }
  for (const approval of approvals) {
    const r = row(approval.name);
    (approval.status === "pending" ? r.pending : r.decided).push(approval);
  }
  return [...rows.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** The filters of the list: every plugin, or those that need or allow something. */
export type PluginFilter =
  "all" | "installed" | "updates" | "waiting" | "available";
export const PLUGIN_FILTERS: readonly PluginFilter[] = [
  "all",
  "installed",
  "updates",
  "waiting",
  "available",
];

/** Whether a plugin belongs to a filter. */
export function inFilter(row: PluginRow, filter: PluginFilter): boolean {
  switch (filter) {
    case "all":
      return true;
    case "installed":
      return !!row.installed;
    case "updates":
      return !!row.installed?.latest;
    case "waiting":
      return row.pending.length > 0;
    case "available":
      return (
        !row.installed &&
        row.offers.some((o) => admissibleVersions(o.entry).length > 0)
      );
  }
}

/** The status filter a query string names, or `all`. */
export function filterOf(value: string | null | undefined): PluginFilter {
  return PLUGIN_FILTERS.find((f) => f === value) ?? "all";
}

/** What needs a person first: waiting 0, update 1, installed 2, available 3, nothing admissible 4. */
export function statusRank(row: PluginRow): number {
  if (row.pending.length > 0) return 0;
  if (row.installed?.latest) return 1;
  if (row.installed) return 2;
  return inFilter(row, "available") ? 3 : 4;
}

/**
 * What a bulk Install does for a row: the one source that offers an admissible version, at its newest.
 * Without exactly one such source (or when the plugin is installed or waits) the choice is made on the
 * plugin's own page.
 */
export function installOffer(
  row: PluginRow,
): { source: string; version: string } | null {
  if (row.installed || row.pending.length > 0) return null;
  const usable = row.offers.flatMap((o) => {
    const version = admissibleVersions(o.entry)[0];
    return version ? [{ source: o.source, version }] : [];
  });
  return usable.length === 1 ? (usable[0] ?? null) : null;
}

/** The newest admissible version each source offers: "1.2.0", or "1.2.0 (northwind), 1.1.0 (partner)". */
export function newestOffered(row: PluginRow): string {
  const found = row.offers.flatMap((o) => {
    const version = admissibleVersions(o.entry)[0];
    return version ? [{ source: o.source, version }] : [];
  });
  if (found.length === 0) return "";
  const [only] = found;
  if (found.length === 1 && only) return only.version;
  return found.map((f) => `${f.version} (${f.source})`).join(", ");
}

/** Names a plugin may carry that are static segments of the library: such a plugin opens by its query form. */
export const RESERVED_PLUGIN_SEGMENTS = ["installed", "profile"] as const;

/**
 * Where a plugin's own page is, installed or not: `/library/plugins/<name>`. A plugin called like a
 * static segment (`installed`, `profile`) opens `/library/plugins/installed?name=`, which shows the same
 * page, as `skillHref` does for a reserved skill slug.
 */
export function pluginHref(name: string): string {
  return (RESERVED_PLUGIN_SEGMENTS as readonly string[]).includes(name)
    ? `/library/plugins/installed?name=${encodeURIComponent(name)}`
    : `/library/plugins/${encodeURIComponent(name)}`;
}

/** The list with its filters in the address: `/library/plugins?status=updates&source=northwind`. */
export function pluginsListHref(query: {
  status?: PluginFilter;
  source?: string;
}): string {
  const params = new URLSearchParams();
  if (query.status && query.status !== "all")
    params.set("status", query.status);
  if (query.source) params.set("source", query.source);
  const text = params.toString();
  return text ? `/library/plugins?${text}` : "/library/plugins";
}
