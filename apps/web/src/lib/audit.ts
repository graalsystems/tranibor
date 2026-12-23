// SPDX-License-Identifier: Apache-2.0
/**
 * Reading an audit entry (ADR 0276): the pure helpers behind the audit log and its entry page.
 *
 * An entry is `action` plus a free `payload`. There are more than 260 actions, so the console does not
 * translate each: it groups them by family (the action's longest known prefix) and says the verb
 * (its last segment) when it knows it. What it cannot place falls to `other`, whose page shows every field.
 */
import type { AuditEntryDetail, AuditPage } from "@/lib/types";
import type { MessageKey } from "@/lib/i18n";

export type AuditEntry = AuditPage["items"][number];

export type FamilyKey =
  | "connector"
  | "member"
  | "plugin"
  | "agent"
  | "work"
  | "credential"
  | "policy"
  | "knowledge"
  | "project"
  | "door"
  | "chain"
  | "personal";

/** The longest prefix wins: `org.connector` before `org`, `assistant.knowledge` before `assistant`. */
export const FAMILIES: readonly { prefix: string; key: FamilyKey }[] = [
  { prefix: "org.connector", key: "connector" },
  { prefix: "connector", key: "connector" },
  { prefix: "project.operation", key: "connector" },
  { prefix: "remote_credential", key: "connector" },
  { prefix: "mcp_server", key: "connector" },
  { prefix: "mcp.request", key: "connector" },
  { prefix: "member", key: "member" },
  { prefix: "group", key: "member" },
  { prefix: "user", key: "member" },
  { prefix: "session", key: "member" },
  { prefix: "passkey", key: "member" },
  { prefix: "auth", key: "member" },
  { prefix: "linked_account", key: "member" },
  { prefix: "connected_account", key: "member" },
  { prefix: "device", key: "member" },
  { prefix: "push", key: "member" },
  { prefix: "plugin", key: "plugin" },
  { prefix: "assistant", key: "plugin" },
  { prefix: "conversation", key: "personal" },
  { prefix: "assistant.memory", key: "personal" },
  { prefix: "assistant.memory.decide", key: "knowledge" },
  { prefix: "assistant.task", key: "personal" },
  { prefix: "write_batch", key: "work" },
  { prefix: "personal_seed", key: "plugin" },
  { prefix: "agent", key: "agent" },
  { prefix: "capability", key: "agent" },
  { prefix: "workitem", key: "work" },
  { prefix: "run", key: "work" },
  { prefix: "action", key: "work" },
  { prefix: "event_proposal", key: "work" },
  { prefix: "event_rule", key: "work" },
  { prefix: "tracker", key: "work" },
  { prefix: "finding", key: "work" },
  { prefix: "release", key: "work" },
  { prefix: "train", key: "work" },
  { prefix: "token", key: "credential" },
  { prefix: "machine_account", key: "credential" },
  { prefix: "trigger.token", key: "credential" },
  { prefix: "org.temporal_keys", key: "credential" },
  { prefix: "org.secret", key: "credential" },
  { prefix: "mcp_gateway.assertion_key", key: "credential" },
  { prefix: "github_app", key: "credential" },
  { prefix: "github.installation", key: "credential" },
  { prefix: "policy", key: "policy" },
  { prefix: "egress", key: "policy" },
  { prefix: "outbound_proxy", key: "policy" },
  { prefix: "mcp_gateway", key: "policy" },
  { prefix: "org", key: "policy" },
  { prefix: "models", key: "policy" },
  { prefix: "model", key: "policy" },
  { prefix: "backend", key: "policy" },
  { prefix: "budget_alert", key: "policy" },
  { prefix: "notice", key: "policy" },
  { prefix: "knowledge", key: "knowledge" },
  { prefix: "assistant.knowledge", key: "knowledge" },
  { prefix: "memory", key: "knowledge" },
  { prefix: "template.knowledge", key: "knowledge" },
  { prefix: "project", key: "project" },
  { prefix: "workflow", key: "project" },
  { prefix: "template", key: "project" },
  { prefix: "skill", key: "project" },
  { prefix: "demo_history", key: "project" },
  { prefix: "outpost", key: "project" },
  { prefix: "mcp.call", key: "door" },
  { prefix: "a2a.call", key: "door" },
  { prefix: "mcp.admin", key: "door" },
  { prefix: "audit", key: "chain" },
  { prefix: "trace", key: "chain" },
  { prefix: "outpost.poll_conflict", key: "chain" },
];

const BY_LENGTH = [...FAMILIES].sort((a, b) => b.prefix.length - a.prefix.length);

/** The family of an action, `other` when no prefix is known. */
export function actionFamily(action: string): FamilyKey | "other" {
  const found = BY_LENGTH.find((f) => action === f.prefix || action.startsWith(`${f.prefix}.`));
  return found?.key ?? "other";
}

export const FAMILY_LABELS: Record<FamilyKey | "other", MessageKey> = {
  connector: "admin.audit.family.connector",
  member: "admin.audit.family.member",
  plugin: "admin.audit.family.plugin",
  agent: "admin.audit.family.agent",
  work: "admin.audit.family.work",
  credential: "admin.audit.family.credential",
  policy: "admin.audit.family.policy",
  knowledge: "admin.audit.family.knowledge",
  project: "admin.audit.family.project",
  door: "admin.audit.family.door",
  chain: "admin.audit.family.chain",
  personal: "admin.audit.family.personal",
  other: "admin.audit.family.other",
};

/** The verbs the console says; any other last segment is shown as it is. */
export const VERBS: Record<string, MessageKey> = {
  create: "admin.audit.verb.create",
  update: "admin.audit.verb.update",
  delete: "admin.audit.verb.delete",
  remove: "admin.audit.verb.remove",
  revoke: "admin.audit.verb.revoke",
  install: "admin.audit.verb.install",
  uninstall: "admin.audit.verb.uninstall",
  upgrade: "admin.audit.verb.upgrade",
  approve: "admin.audit.verb.approve",
  refuse: "admin.audit.verb.refuse",
  deny: "admin.audit.verb.deny",
  reject: "admin.audit.verb.reject",
  enable: "admin.audit.verb.enable",
  disable: "admin.audit.verb.disable",
  rotate: "admin.audit.verb.rotate",
  stop: "admin.audit.verb.stop",
  resume: "admin.audit.verb.resume",
  add: "admin.audit.verb.add",
  set: "admin.audit.verb.set",
  put: "admin.audit.verb.put",
  bind: "admin.audit.verb.bind",
  upsert: "admin.audit.verb.upsert",
  claim: "admin.audit.verb.claim",
  release: "admin.audit.verb.release",
  register: "admin.audit.verb.register",
  verify: "admin.audit.verb.verify",
  login: "admin.audit.verb.login",
  logout: "admin.audit.verb.logout",
  connect: "admin.audit.verb.connect",
  disconnect: "admin.audit.verb.disconnect",
  tighten: "admin.audit.verb.tighten",
  relax: "admin.audit.verb.relax",
  cancel: "admin.audit.verb.cancel",
  reroute: "admin.audit.verb.reroute",
  model: "admin.audit.verb.model",
  edit: "admin.audit.verb.edit",
  erase: "admin.audit.verb.erase",
  export: "admin.audit.verb.export",
  transfer: "admin.audit.verb.transfer",
  finish: "admin.audit.verb.finish",
};

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

/** "Connectors · Revoke" for `org.connector.revoke`; the raw last segment when the verb is not one we say. */
export function actionLabel(t: Translate, action: string): string {
  const family = actionFamily(action);
  const last = action.split(".").pop() ?? action;
  const verb = VERBS[last];
  const said = verb ? t(verb) : last;
  return family === "other" ? said : `${t(FAMILY_LABELS[family])} · ${said}`;
}

/** The first 8 characters of an id: enough to tell two entries apart on a screen. */
export function shortId(id: string | null | undefined): string {
  return id ? id.slice(0, 8) : "";
}

export type Outcome = "ok" | "failed" | "refused" | `decided:${string}`;

const OK = new Set(["ok", "success", "succeeded", "applied", "done"]);
const FAILED = new Set(["failed", "failure", "error", "errored"]);
const REFUSED = new Set(["refused", "denied", "deny", "rejected", "blocked"]);
const REFUSING_VERBS = new Set(["refuse", "refused", "registration_refused", "deny", "reject"]);

function named(value: string): Outcome {
  const lower = value.toLowerCase();
  if (OK.has(lower)) return "ok";
  if (FAILED.has(lower)) return "failed";
  if (REFUSED.has(lower)) return "refused";
  return `decided:${value}`;
}

/**
 * What came of the gesture, when the entry says. INFERRED: the log has no outcome column, so this reads what the
 * payload happens to carry, in this order: `ok` (boolean), `outcome`, `decision`, `status`, then a refusing verb.
 * `null` is "the entry does not say", never "it succeeded".
 */
export function outcomeOf(entry: Pick<AuditEntry, "action" | "payload">): Outcome | null {
  const payload = entry.payload ?? {};
  if (typeof payload.ok === "boolean") return payload.ok ? "ok" : "failed";
  for (const key of ["outcome", "decision", "status"]) {
    const value = payload[key];
    if (typeof value === "string" && value) return named(value);
  }
  const last = entry.action.split(".").pop() ?? "";
  return REFUSING_VERBS.has(last) ? "refused" : null;
}

/** `[before key, after key, field]`: the named shapes of a change. */
const SHAPES: [string, string, string][] = [
  ["previous", "availability", "availability"],
  ["previous_version", "version", "version"],
  ["mode_before", "mode", "mode"],
  ["from_workflow", "to_workflow", "workflow"],
];

export type Change = { field: string; before: unknown; after: unknown };

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/**
 * The before/after pairs a payload carries, in the shapes the API writes: `{before, after}` (objects are split
 * by field, only the fields that differ), `{previous, availability}`, `{previous_version, version}`,
 * `{mode_before, mode}`, `{from_workflow, to_workflow}`. Empty when the payload has none of them.
 */
export function changePairs(payload: Record<string, unknown>): Change[] {
  const pairs: Change[] = [];
  if ("before" in payload && "after" in payload) {
    const { before, after } = payload;
    if (isObject(before) && isObject(after)) {
      for (const field of new Set([...Object.keys(before), ...Object.keys(after)])) {
        if (!same(before[field], after[field])) pairs.push({ field, before: before[field], after: after[field] });
      }
    } else {
      pairs.push({ field: "value", before, after });
    }
  }
  for (const [from, to, field] of SHAPES) {
    if (from in payload && to in payload) pairs.push({ field, before: payload[from], after: payload[to] });
  }
  return pairs;
}

/** The payload keys `changePairs` consumed (only the shapes the payload really has), so a view does not show them twice. */
export function consumedKeys(payload: Record<string, unknown>): Set<string> {
  const keys = new Set<string>();
  if ("before" in payload && "after" in payload) ["before", "after"].forEach((key) => keys.add(key));
  for (const [from, to] of SHAPES) {
    if (from in payload && to in payload) [from, to].forEach((key) => keys.add(key));
  }
  return keys;
}

const text = (value: unknown): string | null => (typeof value === "string" && value ? value : null);

/**
 * The console page of an entry's target, or null. ALWAYS null when the entry is of another organisation than
 * the session's: the console's routes are those of the current organisation. A run or a work item is
 * resolved by the renderer (their route needs the project's slug, which an id does not give).
 */
export function targetHref(
  entry: Pick<AuditEntry, "org" | "target_type" | "target_id" | "payload">,
  sessionOrg: string | null | undefined,
): string | null {
  if (!sessionOrg || entry.org !== sessionOrg) return null;
  const id = entry.target_id ? encodeURIComponent(entry.target_id) : null;
  const payload = entry.payload ?? {};
  const slug = (key: string) => {
    const value = text(payload[key]);
    return value ? encodeURIComponent(value) : null;
  };
  switch (entry.target_type) {
    case "user":
      return id ? `/admin/members/${id}` : null;
    case "egress_rule":
      return id ? `/admin/egress/${id}` : null;
    case "org_connector": {
      const name = slug("name") ?? slug("connector");
      return name ? `/connectors/installed/${name}` : null;
    }
    case "outpost": {
      const outpost = slug("outpost");
      return outpost ? `/admin/outposts/${outpost}` : null;
    }
    case "group": {
      const group = slug("group");
      return group ? `/admin/groups/${group}` : null;
    }
    case "run": {
      // Only an entry that names its project (`run.finish`) can be linked: a run's route needs the slug.
      const project = slug("project");
      return project && id ? `/p/${project}/runs/${id}` : null;
    }
    case "plugin":
      return "/library/plugins/installed";
    case "agent": {
      const agent = slug("slug");
      return agent ? `/agents/${agent}` : null;
    }
    case "project": {
      const project = slug("slug");
      return project ? `/p/${project}` : null;
    }
    default:
      return null;
  }
}

/** The name an entry's target goes by, when the payload gives one, else the short id. */
export function targetName(entry: Pick<AuditEntry, "target_id" | "payload">): string {
  const payload = entry.payload ?? {};
  return text(payload.name) ?? text(payload.slug) ?? shortId(entry.target_id);
}

/** The ids a payload points at, for the entry page's "related" line. */
export function correlatedIds(entry: Pick<AuditEntryDetail, "payload">): { key: string; value: string }[] {
  const payload = entry.payload ?? {};
  return ["request_id", "work_item_id", "release_id", "installation"].flatMap((key) => {
    const value = payload[key];
    return typeof value === "string" || typeof value === "number" ? [{ key, value: String(value) }] : [];
  });
}
