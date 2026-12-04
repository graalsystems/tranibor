// SPDX-License-Identifier: Apache-2.0
/** Plugins as the console reads them (ADR 0093, S43-08): the pure parts of Library → Plugins. */
import { tl, type MessageKey } from "./i18n";
import type {
  InstalledPlugin,
  MeDto,
  OrgConnector,
  PluginContents,
  PluginInstallPending,
  PluginProfile,
  PluginServerInstance,
  PluginSourceEntry,
  PluginTrust,
} from "./types";

/** A 202 of install or upgrade: nothing was installed, a second administrator must approve. */
export function isPending(answer: object): answer is PluginInstallPending {
  return (answer as { status?: unknown }).status === "pending_approval";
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

/** The kinds of what a plugin brings, in the order the manifest lists them. English: `contentKindLabel(key)` follows the locale. */
export const CONTENT_KINDS: { key: keyof PluginContents; label: string }[] = [
  { key: "agents", label: "Agents" },
  { key: "skills", label: "Skills" },
  { key: "templates", label: "Templates" },
  { key: "evals", label: "Evals" },
  { key: "procedures", label: "Procedures" },
  { key: "servers", label: "Servers" },
];

/** The kinds whose label differs in French; "Agents" is the same word in both. */
const CONTENT_KIND_KEYS: Partial<Record<keyof PluginContents, MessageKey>> = {
  skills: "lib.plugins.kind.skills",
  templates: "lib.plugins.kind.templates",
  evals: "lib.plugins.kind.evals",
  procedures: "lib.plugins.kind.procedures",
  servers: "lib.plugins.kind.servers",
};

/** A content kind's label (`CONTENT_KINDS`), in the rendered locale. */
export function contentKindLabel(kind: keyof PluginContents): string {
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
