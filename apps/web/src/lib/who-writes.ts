// SPDX-License-Identifier: Apache-2.0
/**
 * Who writes, and with which account (S42-06g, ADR 0107 story 1), in words.
 *
 * The platform writes a work item's bookkeeping (its state, status comment, fields, questions) to the
 * tracker through the project's tracker connector, under that connector's account; an agent's own
 * actions go through the MCP tools of its version, under each connector's account. Never a secret:
 * an email or a username from the configuration, else the kind of credential.
 */
import { tl } from "@/lib/i18n";
import type { ToolConnector, TrackerWrite } from "@/lib/types";

const TRACKER_NAMES: Record<string, string> = {
  jira: "Jira",
  github: "GitHub",
  "github-issues": "GitHub Issues",
  "gitlab-issues": "GitLab Issues",
  servicenow: "ServiceNow",
  plugin: "a plugin tracker",
  internal: "the internal tracker",
};

/** A tracker's name: the product's own, or words for a plugin's and the internal one, in the rendered locale. */
export function trackerName(type: string): string {
  if (type === "plugin") return tl("lib.whoWrites.pluginTracker");
  // An in-house tool that serves the tracker profile itself (ADR 0378).
  if (type === "tracker-profile") return tl("lib.whoWrites.customTracker");
  if (type === "internal") return tl("lib.whoWrites.internalTracker");
  return TRACKER_NAMES[type] ?? type;
}

function text(
  config: Record<string, unknown> | undefined,
  key: string,
): string | null {
  const value = config?.[key];
  return typeof value === "string" && value ? value : null;
}

/** The account a tracker connector writes under; `null` for the internal tracker, which writes nowhere. */
export function trackerAccount(
  type: string,
  config?: Record<string, unknown>,
): string | null {
  switch (type) {
    case "internal":
      return null;
    case "jira":
      return text(config, "email") ?? tl("lib.whoWrites.jiraAccount");
    case "github":
    case "github-issues":
      return tl("lib.whoWrites.githubApp");
    case "gitlab-issues":
      return tl("lib.whoWrites.gitlabAccount");
    case "servicenow":
      // An integration user (`basic`), or an OAuth client (`oauth`, the default): never a secret (ADR 0228).
      return config?.auth === "basic"
        ? (text(config, "username") ?? tl("lib.whoWrites.servicenowUser"))
        : (text(config, "client_id") ?? tl("lib.whoWrites.servicenowClient"));
    case "plugin": {
      const plugin = text(config, "plugin");
      const server = text(config, "server");
      return plugin && server
        ? tl("lib.whoWrites.pluginServer", { plugin, server })
        : tl("lib.whoWrites.pluginsServer");
    }
    default:
      return tl("lib.whoWrites.credential");
  }
}

/** A timeline entry's tracker write: `via Jira as bot@acme.example`. */
export function viaInWords(via: TrackerWrite): string {
  return tl("lib.whoWrites.via", {
    tracker: trackerName(via.type),
    account:
      via.account ?? trackerAccount(via.type) ?? tl("lib.whoWrites.platform"),
  });
}

/** The account a run's tool connector calls as. */
export function toolAccount(connector: ToolConnector): string {
  if (connector.account) return connector.account;
  return tl(
    connector.auth_scheme === "bearer"
      ? "lib.whoWrites.key"
      : "lib.whoWrites.credential",
  );
}

/** Who started a work item or a run, `<kind>:<subject>` (ADR 0077), in words. */
export function initiatorInWords(
  initiatedBy: string | null | undefined,
): string | null {
  if (!initiatedBy) return null;
  const [kind, ...rest] = initiatedBy.split(":");
  const subject = rest.join(":");
  switch (kind) {
    case "person":
      return subject;
    case "mcp":
      return tl("lib.whoWrites.initiator.mcp", { subject });
    case "a2a":
      return tl("lib.whoWrites.initiator.a2a", { subject });
    case "machine":
      // An application's account (ADR 0131): `<slug>.<project id>@machines.tranibor.invalid`.
      return tl("lib.whoWrites.initiator.machine", {
        name: subject.split("@")[0]!.split(".")[0]!,
      });
    case "schedule":
      return tl("lib.whoWrites.initiator.schedule", { subject });
    case "tracker":
      return tl("lib.whoWrites.initiator.tracker", {
        tracker: trackerName(subject),
      });
    case "work_item":
      return tl("lib.whoWrites.initiator.workItem", { subject });
    case "finding":
      return tl("lib.whoWrites.initiator.finding", { subject });
    case "trial":
      return tl("lib.whoWrites.initiator.trial", { subject });
    case "subscriber":
      // A person's standing subscription or own rule, while they were away (ADR 0273 §12): not the person.
      return tl("lib.whoWrites.initiator.subscriber", { subject });
    default:
      return initiatedBy;
  }
}

/** A person as `fields.tracker` holds it (S51-04): their name, and their email when the tracker gave it. */
function personInWords(person: unknown): string | null {
  if (!person || typeof person !== "object") return null;
  const found = person as Record<string, unknown>;
  const name =
    typeof found.display_name === "string" && found.display_name
      ? found.display_name
      : null;
  const email =
    typeof found.email === "string" && found.email ? found.email : null;
  if (name && email) return `${name} (${email})`;
  return (
    name ??
    email ??
    (typeof found.account_id === "string" && found.account_id
      ? found.account_id
      : null)
  );
}

/** Who filed the ticket and who created it, as the tracker said (`fields.tracker`, S51-04); `null` when absent. */
export function filedBy(
  fields?: Record<string, unknown> | null,
): { reporter: string | null; creator: string | null } | null {
  const tracker = fields?.tracker;
  if (!tracker || typeof tracker !== "object") return null;
  const block = tracker as Record<string, unknown>;
  const reporter = personInWords(block.reporter);
  const creator = personInWords(block.creator);
  return reporter || creator ? { reporter, creator } : null;
}
