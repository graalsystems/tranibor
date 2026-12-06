// SPDX-License-Identifier: Apache-2.0
/**
 * The connector kinds, said in plain words. The review of 07/10 read "identity", "mdm" and "mcp"
 * side by side without knowing what tells them apart: a label says what the system IS.
 */
import { tl, type MessageKey } from "./i18n";

const LIBELLES: Record<string, string> = {
  identity: "directory (identity)",
  mdm: "device fleet (MDM)",
  shipping: "carrier (shipping)",
  access_control: "physical access (badges)",
  marketdata: "market data (prices)",
  web_search: "web search",
  mcp: "MCP server",
  tracker: "work tracker",
  scm: "source code",
  ci: "CI pipelines",
  cd: "deployment (CD)",
  runtime: "agent runtime",
  gateway: "model gateway",
  memory: "memory",
  notify: "notifications",
};

/** The title of a connector card (S40-03b): what the system is for, as a person would name it. */
const TITRES: Record<string, string> = {
  tracker: "Work tracker",
  scm: "Source code",
  ci: "CI pipelines",
  cd: "Deployment (CD)",
  runtime: "Agent runtime",
  gateway: "Model gateway",
  memory: "Memory",
  notify: "Notifications",
};

/** The kinds whose words differ in French (`notify` reads "notifications" in both). */
const LABEL_KEYS: Record<string, MessageKey> = {
  identity: "lib.connectorKinds.label.identity",
  mdm: "lib.connectorKinds.label.mdm",
  shipping: "lib.connectorKinds.label.shipping",
  access_control: "lib.connectorKinds.label.access_control",
  marketdata: "lib.connectorKinds.label.marketdata",
  web_search: "lib.connectorKinds.label.web_search",
  mcp: "lib.connectorKinds.label.mcp",
  tracker: "lib.connectorKinds.label.tracker",
  scm: "lib.connectorKinds.label.scm",
  ci: "lib.connectorKinds.label.ci",
  cd: "lib.connectorKinds.label.cd",
  runtime: "lib.connectorKinds.label.runtime",
  gateway: "lib.connectorKinds.label.gateway",
  memory: "lib.connectorKinds.label.memory",
};
const TITLE_KEYS: Record<string, MessageKey> = {
  tracker: "lib.connectorKinds.title.tracker",
  scm: "lib.connectorKinds.title.scm",
  ci: "lib.connectorKinds.title.ci",
  cd: "lib.connectorKinds.title.cd",
  runtime: "lib.connectorKinds.title.runtime",
  gateway: "lib.connectorKinds.title.gateway",
  memory: "lib.connectorKinds.title.memory",
};

/** The message a kind has in `keys`, in the rendered locale, or `undefined`. */
function said(keys: Record<string, MessageKey>, kind: string): string | undefined {
  const key = Object.hasOwn(keys, kind) ? keys[kind] : undefined;
  return key ? tl(key) : undefined;
}

export function kindTitle(kind: string): string {
  const title = said(TITLE_KEYS, kind) ?? TITRES[kind];
  if (title) return title;
  const label = kindLabel(kind);
  return label.charAt(0).toUpperCase() + label.slice(1);
}

/** What a kind designates, in the rendered locale; a kind that an extension brings keeps its own name. */
export function kindLabel(kind: string): string {
  return said(LABEL_KEYS, kind) ?? LIBELLES[kind] ?? kind;
}

/**
 * The delivery tools of a PROJECT (ADR 0034): they are set in each project's settings, never at
 * organisation level. The order is that of the requirements (`tranibor_core.dsl.requirements`).
 */
export const PROJECT_KINDS = ["tracker", "scm", "ci", "cd", "runtime", "gateway", "memory"] as const;

export function isProjectKind(kind: string): boolean {
  return (PROJECT_KINDS as readonly string[]).includes(kind);
}

/**
 * A kind an ORGANISATION may declare (S44-04): every kind but a project's delivery tools, except the
 * model gateway — an organisation that brings its own LLM gateway declares it once, and its model
 * catalogue and its runs use it (ADR 0060). The `direct` gateway measures no cost: never offered here.
 */
export function isOrgDeclarable(kind: string, type?: string): boolean {
  if (kind === "gateway") return type !== "direct";
  return !isProjectKind(kind);
}
