// SPDX-License-Identifier: Apache-2.0
import { CATALOGUES, type MessageKey } from "@/lib/i18n";
import type { AdminFact, AdminForm, AdminSection } from "@/lib/types";

/** The core route the instance sign-in card reads: a plugin block reading it again would show the same rows twice. */
const CORE_IDENTITY_ROUTE = "/platform/identity";

/** A plugin's identity section, without the blocks that only repeat the core's sign-in card. */
export function withoutCoreRows(section: AdminSection): AdminSection {
  const blocks = section.blocks.filter((block) => {
    const read =
      block.kind === "form"
        ? block.read
        : block.kind === "table"
          ? block.list
          : null;
    return read?.split("?")[0] !== CORE_IDENTITY_ROUTE;
  });
  return { ...section, blocks };
}

/** A block of a section with the index it has in the section as declared (the row pages hang under it). */
export type KeptBlock = { bloc: AdminSection["blocks"][number]; index: number };

/**
 * The blocks `withoutCoreRows` keeps, each with its ORIGINAL index: a table's row pages are addressed by
 * the index in the declared section (`sectionBlockHref`), so dropping a block in front must not shift it.
 */
export function keptBlocks(section: AdminSection): KeptBlock[] {
  const kept = withoutCoreRows(section).blocks;
  return section.blocks
    .map((bloc, index) => ({ bloc, index }))
    .filter(({ bloc }) => kept.includes(bloc));
}

/** One row of `GET /platform/identity`. */
export type InstanceRow = {
  key: string;
  label: string;
  value: string;
  source: string;
};

export type InstanceGroupId = "oidc" | "mcp" | "session" | "other";

const GROUP_ORDER: InstanceGroupId[] = ["oidc", "mcp", "session", "other"];

function groupOf(key: string): InstanceGroupId {
  if (key.startsWith("oidc.")) return "oidc";
  if (key.startsWith("mcp.")) return "mcp";
  if (
    key.startsWith("session.") ||
    key.startsWith("dev_login.") ||
    key.startsWith("bootstrap.")
  )
    return "session";
  return "other";
}

/** The sign-in rows grouped by what they configure, in a fixed order; the API's order is kept inside a group. */
export function groupInstanceRows(
  rows: InstanceRow[],
): { group: InstanceGroupId; rows: InstanceRow[] }[] {
  return GROUP_ORDER.map((group) => ({
    group,
    rows: rows.filter((row) => groupOf(row.key) === group),
  })).filter((entry) => entry.rows.length > 0);
}

export type InstanceValueKind =
  "missing" | "set" | "enabled" | "disabled" | "unset" | "identifier" | "text";

/** How a row's value is drawn: a state as a badge, an absence muted, an identifier copyable. */
export function instanceValueKind(row: InstanceRow): InstanceValueKind {
  const value = row.value;
  if (value === "missing") return "missing";
  if (value === "set") return "set";
  if (value === "enabled") return "enabled";
  if (value === "disabled") return "disabled";
  if (value === "not configured" || value === "none") return "unset";
  if (
    value.includes("://") ||
    row.key === "oidc.client_id" ||
    row.key === "mcp.oauth.audience" ||
    row.key.startsWith("mcp.oauth.client.")
  )
    return "identifier";
  return "text";
}

/** What the at-a-glance strip says of the instance's sign-in. */
export function instanceStatus(rows: InstanceRow[]): {
  issuerHost: string | null;
  secret: "set" | "missing" | null;
  devLogin: boolean;
  mcpOAuth: boolean;
} {
  const value = (key: string) => rows.find((row) => row.key === key)?.value;
  const issuer = value("oidc.issuer");
  let issuerHost: string | null = null;
  if (issuer && issuer !== "not configured") {
    try {
      issuerHost = new URL(issuer).host;
    } catch {
      issuerHost = issuer;
    }
  }
  const secret = value("oidc.client_secret");
  return {
    issuerHost,
    secret: secret === "set" || secret === "missing" ? secret : null,
    devLogin: value("dev_login.enabled") === "enabled",
    mcpOAuth: value("mcp.oauth.enabled") === "enabled",
  };
}

function filled(value: unknown): boolean {
  if (value === undefined || value === null || value === "") return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value).length > 0;
  return true;
}

/**
 * Whether a form block holds a configuration: with required fields, when none is empty; without, when any
 * field has a value. `null` while what the route returned is not known. `values` is what the route
 * returned, not the form's defaults: a default is not something somebody set.
 */
export function formStatus(
  schema: { properties?: Record<string, unknown>; required?: string[] },
  values: Record<string, unknown> | undefined,
): "configured" | "not_set_up" | null {
  if (!values) return null;
  if (schema.required && schema.required.length > 0)
    return schema.required.every((name) => filled(values[name]))
      ? "configured"
      : "not_set_up";
  return Object.keys(schema.properties ?? {}).some((name) =>
    filled(values[name]),
  )
    ? "configured"
    : "not_set_up";
}

/**
 * The facts a form's read returned, in the order the block declares them: one whose value is missing,
 * `null` or empty is not drawn (the platform has nothing to say about it yet).
 */
export function shownFacts(
  facts: readonly AdminFact[] | undefined,
  values: Record<string, unknown> | undefined,
): AdminFact[] {
  return (facts ?? []).filter((fact) => {
    const value = values?.[fact.key];
    return value !== undefined && value !== null && value !== "";
  });
}

/**
 * The form blocks `bloc` excludes (`excludes` names titles): never `bloc` itself, and a title with no
 * block among `blocks` (the viewer's permissions filtered it out) is ignored.
 */
export function excludingBlocks(
  bloc: AdminForm,
  blocks: AdminSection["blocks"],
): AdminForm[] {
  const titles = new Set(bloc.excludes ?? []);
  return blocks.filter(
    (other): other is AdminForm =>
      other.kind === "form" && other !== bloc && titles.has(other.title),
  );
}

/**
 * The `secret_once` block a table block creates the rows of: the same route (a token is listed where it is
 * minted). Maps the table's index to the secret's index.
 */
export function pairedSecret(
  blocks: AdminSection["blocks"],
): Map<number, number> {
  const pairs = new Map<number, number>();
  blocks.forEach((bloc, index) => {
    if (bloc.kind !== "table") return;
    const secret = blocks.findIndex(
      (other, at) =>
        other.kind === "secret_once" &&
        at !== index &&
        other.path.split("?")[0] === bloc.list.split("?")[0] &&
        ![...pairs.values()].includes(at),
    );
    if (secret >= 0) pairs.set(index, secret);
  });
  return pairs;
}

const PATH_PATTERN =
  /(?<![\w/.>])(?:\/[^\s,;()]*[^\s,;().]|<[A-Za-z_-]+>\/[^\s,;()]*[^\s,;().])/g;

/** Prose split into text and the paths it names (`/api/v1/saml/<slug>/metadata`), to draw the paths as code. */
export function pathSpans(
  text: string,
): { kind: "text" | "path"; text: string }[] {
  const spans: { kind: "text" | "path"; text: string }[] = [];
  let last = 0;
  for (const match of text.matchAll(PATH_PATTERN)) {
    const at = match.index ?? 0;
    if (at > last) spans.push({ kind: "text", text: text.slice(last, at) });
    spans.push({ kind: "path", text: match[0] });
    last = at + match[0].length;
  }
  if (last < text.length) spans.push({ kind: "text", text: text.slice(last) });
  return spans;
}

const MCP_CLIENT_PREFIX = "mcp.oauth.client.";

/**
 * A sign-in row's label in the console's language (#2957): the catalogue's `admin.instanceIdentity.row.<key>`,
 * a `mcp.oauth.client.<name>` row sharing one entry that takes the `name`. A key this console does not know
 * (a newer server) keeps the API's English `label`.
 */
export function rowLabel(
  row: InstanceRow,
  t: (key: MessageKey, values?: Record<string, string | number>) => string,
): string {
  const client = row.key.startsWith(MCP_CLIENT_PREFIX);
  const key = `admin.instanceIdentity.row.${client ? "mcp.oauth.client" : row.key}`;
  if (!(key in CATALOGUES.en)) return row.label;
  return t(
    key as MessageKey,
    client ? { name: row.key.slice(MCP_CLIENT_PREFIX.length) } : undefined,
  );
}
