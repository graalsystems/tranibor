// SPDX-License-Identifier: Apache-2.0

/**
 * Permission rules (ADR 0257) said as sentences, and built from pickers.
 *
 * The rule is the data; the sentence is generated from it by one function, `ruleSentence`, tested for each
 * of the seven forms. The grammar is the API's (`tranibor_contracts.permissions`): the console reads a rule
 * with the same forms and never decides anything itself, the decision is the API's (`POST /permissions/try`).
 */

export type RuleKind = "mcp" | "connector" | "shell" | "read" | "write" | "egress" | "model";
export type Effect = "deny" | "ask" | "allow";
export type Level = "ceiling" | "project" | "agent";
/** A rule as stored: its text, or an object with a `when` schema over the call's arguments. */
export type RuleIn = string | { match: string; when?: unknown };
export type PermissionsIn = { deny?: RuleIn[]; ask?: RuleIn[]; allow?: RuleIn[]; default?: Effect } | null | undefined;

export type ParsedRule = {
  kind: RuleKind;
  /** The server, the connector type, the command, the path, the host or the provider/model. */
  target: string;
  /** The tool or the operation (`mcp`, `connector`). */
  name: string;
  conditions: { argument: string; negated: boolean; pattern: string }[];
};

const NAME = "[A-Za-z0-9_.*-]+";
const MCP = new RegExp(`^mcp:(${NAME})/(${NAME})$`);
const CONNECTOR = /^connector:([A-Za-z0-9_*-]+)\.([A-Za-z0-9_.*-]+?)(?:\((.*)\))?$/;
const CALLED = /^(shell|read|write|egress|model)\((.*)\)$/s;
const TERM = /^([A-Za-z_][A-Za-z0-9_.-]*)(!?=)(.*)$/;

export const ruleText = (rule: RuleIn): string => (typeof rule === "string" ? rule : rule.match);

/** The rule read into its parts, or null when it does not follow the grammar (the API refuses those at PUT). */
export function parseRule(text: string): ParsedRule | null {
  const mcp = MCP.exec(text);
  if (mcp) return { kind: "mcp", target: mcp[1] ?? "", name: mcp[2] ?? "", conditions: [] };
  const connector = CONNECTOR.exec(text);
  if (connector) {
    const conditions: ParsedRule["conditions"] = [];
    for (const term of connector[3] ? connector[3].split(",") : []) {
      const found = TERM.exec(term.trim());
      if (!found) return null;
      conditions.push({ argument: found[1] ?? "", negated: found[2] === "!=", pattern: found[3] ?? "" });
    }
    return { kind: "connector", target: connector[1] ?? "", name: connector[2] ?? "", conditions };
  }
  const called = CALLED.exec(text);
  if (called) return { kind: called[1] as RuleKind, target: called[2] ?? "", name: "", conditions: [] };
  return null;
}

const BRANDS: Record<string, string> = {
  github: "GitHub",
  gitlab: "GitLab",
  argocd: "Argo CD",
  jira: "Jira",
  slack: "Slack",
  kubernetes: "Kubernetes",
  servicenow: "ServiceNow",
  openai: "OpenAI",
  anthropic: "Anthropic",
};
const brand = (name: string): string => BRANDS[name.toLowerCase()] ?? name;

/** A glob said as a phrase about a text: `*-prod` ends in -prod, `prod-*` starts with prod-. */
export function globPhrase(pattern: string): string {
  if (pattern === "*" || pattern === "**") return "anything";
  const stars = pattern.split("*").length - 1;
  if (stars === 0) return `is ${pattern}`;
  if (stars === 1 && pattern.startsWith("*")) return `ends in ${pattern.slice(1)}`;
  if (stars === 1 && pattern.endsWith("*")) return `starts with ${pattern.slice(0, -1)}`;
  if (stars === 2 && pattern.startsWith("*") && pattern.endsWith("*")) return `contains ${pattern.slice(1, -1)}`;
  return `matches ${pattern}`;
}

const asTools = (name: string): string => {
  if (name === "*") return "any tool";
  if (!name.includes("*")) return `the tool ${name}`;
  if (name.endsWith("*") && !name.slice(0, -1).includes("*")) {
    return `the ${name.slice(0, -1).replace(/[_.-]+$/, "")} tools`;
  }
  return `the tools matching ${name}`;
};

/** What a rule covers, without the verb: a noun phrase. */
function covers(parsed: ParsedRule): string {
  switch (parsed.kind) {
    case "mcp": {
      const where = parsed.target === "*" ? "any MCP server" : `the ${brand(parsed.target)} server`;
      return parsed.name === "*" ? `every tool of ${where}` : `${asTools(parsed.name)} of ${where}`;
    }
    case "connector": {
      const type = parsed.target === "*" ? "any connector" : `the ${brand(parsed.target)} connector`;
      const operation = parsed.name === "*" ? "any operation" : `the ${parsed.name} operation`;
      const when = parsed.conditions.map((c) => `${c.argument} ${c.negated ? "does not match: " : ""}${negatedPhrase(c)}`);
      return `${operation} of ${type}${when.length > 0 ? ` when ${when.join(" and ")}` : ""}`;
    }
    case "shell":
      return parsed.target.endsWith("*") && !parsed.target.slice(0, -1).includes("*")
        ? `shell commands that start with \`${parsed.target.slice(0, -1).trimEnd()}\``
        : `shell commands matching \`${parsed.target}\``;
    case "read":
    case "write":
      return `files ${filesPhrase(parsed.target)}`;
    case "egress": {
      if (parsed.target === "*") return "any host";
      if (parsed.target.startsWith("*.")) return `any host under ${parsed.target.slice(2)}`;
      return `the host ${parsed.target}`;
    }
    case "model": {
      if (parsed.target === "*") return "any model";
      const [provider, ...rest] = parsed.target.split("/");
      const id = rest.join("/");
      return id === "*" ? `any model of ${brand(provider ?? "")}` : `the model ${parsed.target}`;
    }
  }
}

function negatedPhrase(c: { negated: boolean; pattern: string }): string {
  if (!c.negated) return globPhrase(c.pattern);
  return c.pattern;
}

function filesPhrase(glob: string): string {
  if (glob.endsWith("/**")) return `under ${glob.slice(0, -2)}`;
  if (!glob.includes("*")) return `named ${glob}`;
  return `matching \`${glob}\``;
}

const SUBJECT: Record<Level, string> = {
  ceiling: "Agents in this organisation",
  project: "Agents in this project",
  agent: "This agent",
};

const SUBJECT_RUNS: Record<Level, string> = {
  ceiling: "Runs in this organisation",
  project: "Runs in this project",
  agent: "Runs of this agent",
};

const capital = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

/** One rule as one sentence. A rule the grammar cannot read is said as written. */
export function ruleSentence(effect: Effect, rule: RuleIn, level: Level = "project"): string {
  const text = ruleText(rule);
  const parsed = parseRule(text);
  if (!parsed) return `${capital(effect)}: ${text}`;
  const withSchema = typeof rule !== "string" && rule.when != null ? ", when the call's arguments match the condition written beside it" : "";
  const what = covers(parsed);
  let sentence: string;
  if (effect === "ask") {
    sentence = `A person must approve ${parsed.kind === "connector" ? `calls of ${what}` : parsed.kind === "write" ? `writes to ${what.replace(/^files /, "files ")}` : `calls of ${what}`}`;
  } else if (parsed.kind === "egress") {
    sentence = `${SUBJECT_RUNS[level]} ${effect === "deny" ? "may not" : "may"} reach ${what}`;
  } else if (parsed.kind === "shell") {
    sentence = `${SUBJECT[level]} ${effect === "deny" ? "may not" : "may"} run ${what}`;
  } else if (parsed.kind === "read") {
    sentence = `${SUBJECT[level]} ${effect === "deny" ? "may not" : "may"} read ${what}`;
  } else if (parsed.kind === "write") {
    sentence = `${SUBJECT[level]} ${effect === "deny" ? "may not" : "may"} write ${what}`;
  } else if (parsed.kind === "model") {
    sentence = `${SUBJECT[level]} ${effect === "deny" ? "may not" : "may"} use ${what}`;
  } else {
    sentence = `${SUBJECT[level]} ${effect === "deny" ? "may not" : "may"} call ${what}`;
  }
  return `${sentence}${withSchema}.`;
}

/** A level's `default`, said. `allow` says nothing: it is what no rule changes. */
export function defaultSentence(value: Effect, level: Level = "project"): string | null {
  if (value === "allow") return null;
  const who = SUBJECT[level];
  return value === "deny" ? `${who} may only do what the rules below allow.` : `${who} must ask a person before anything the rules below do not allow.`;
}

// ───────────────────────── the builder ─────────────────────────

export type RuleDraft = {
  kind: RuleKind;
  /** `mcp`: server; `connector`: type; `shell`/`read`/`write`/`egress`/`model`: the pattern. */
  target: string;
  /** `mcp`: tool; `connector`: operation. */
  name: string;
  /** `connector`: one optional condition. */
  argument: string;
  negated: boolean;
  pattern: string;
};

export const EMPTY_DRAFT: RuleDraft = { kind: "mcp", target: "", name: "", argument: "", negated: false, pattern: "" };

/** The rule a draft builds, or null while it is incomplete. */
export function draftRule(draft: RuleDraft): string | null {
  const target = draft.target.trim();
  if (!target) return null;
  if (draft.kind === "mcp") return draft.name.trim() ? `mcp:${target}/${draft.name.trim()}` : null;
  if (draft.kind === "connector") {
    if (!draft.name.trim()) return null;
    const condition = draft.argument.trim() && draft.pattern.trim() ? `(${draft.argument.trim()}${draft.negated ? "!=" : "="}${draft.pattern.trim()})` : "";
    return `connector:${target}.${draft.name.trim()}${condition}`;
  }
  return `${draft.kind}(${target})`;
}

/** The kinds a person can be asked about (ADR 0257 §2): a run cannot pause on the others. */
export const ASKABLE: RuleKind[] = ["mcp", "connector", "write"];

/**
 * The policy YAML with `rule` added to `permissions.<effect>`, or null when the text is shaped in a way this
 * does not edit safely (the person then pastes the rule under `permissions:`). Comments are kept: it adds a
 * line, it does not rewrite the document.
 */
export function addRuleToYaml(yaml: string, effect: Effect, rule: string): string | null {
  const quoted = JSON.stringify(rule);
  const lines = yaml.replace(/\s+$/, "").split("\n");
  const at = lines.findIndex((l) => /^permissions:\s*$/.test(l));
  if (at < 0) {
    if (lines.some((l) => /^permissions:/.test(l))) return null;
    return `${lines.join("\n")}\npermissions:\n  ${effect}:\n    - ${quoted}\n`;
  }
  let end = at + 1;
  while (end < lines.length && (/^\s+/.test(lines[end] ?? "") || lines[end] === "")) end++;
  const block = lines.slice(at + 1, end);
  const key = block.findIndex((l) => new RegExp(`^  ${effect}:`).test(l));
  if (key < 0) {
    const out = [...lines.slice(0, at + 1), `  ${effect}:`, `    - ${quoted}`, ...block, ...lines.slice(end)];
    return `${out.join("\n")}\n`;
  }
  const keyLine = block[key] ?? "";
  if (/^  \w+:\s*\[\s*\]\s*$/.test(keyLine)) {
    block[key] = `  ${effect}:\n    - ${quoted}`;
  } else if (/^  \w+:\s*\[.*\]\s*$/.test(keyLine)) {
    block[key] = keyLine.replace(/\]\s*$/, `, ${quoted}]`);
  } else if (/^  \w+:\s*$/.test(keyLine)) {
    let last = key;
    while (last + 1 < block.length && /^    -/.test(block[last + 1] ?? "")) last++;
    block.splice(last + 1, 0, `    - ${quoted}`);
  } else {
    return null;
  }
  return `${[...lines.slice(0, at + 1), ...block, ...lines.slice(end)].join("\n")}\n`;
}
