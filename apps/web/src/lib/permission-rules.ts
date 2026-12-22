// SPDX-License-Identifier: Apache-2.0

/**
 * Permission rules (ADR 0257) said as sentences, and built from pickers.
 *
 * The rule is the data; the sentence is generated from it by one function, `ruleSentence`, tested for each
 * of the seven forms. The grammar is the API's (`tranibor_contracts.permissions`): the console reads a rule
 * with the same forms and never decides anything itself, the decision is the API's (`POST /permissions/try`).
 */
import { type MessageKey, tl } from "./i18n";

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

/** A translator: `t` of `useMessages` in a component, `tl` (the rendered locale) by default. */
export type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

/** A glob said as a phrase about a text: `*-prod` ends in -prod, `prod-*` starts with prod-. */
export function globPhrase(pattern: string, t: Translate = tl): string {
  if (pattern === "*" || pattern === "**") return t("lib.rules.glob.any");
  const stars = pattern.split("*").length - 1;
  if (stars === 0) return t("lib.rules.glob.is", { value: pattern });
  if (stars === 1 && pattern.startsWith("*")) return t("lib.rules.glob.endsIn", { value: pattern.slice(1) });
  if (stars === 1 && pattern.endsWith("*")) return t("lib.rules.glob.startsWith", { value: pattern.slice(0, -1) });
  if (stars === 2 && pattern.startsWith("*") && pattern.endsWith("*")) return t("lib.rules.glob.contains", { value: pattern.slice(1, -1) });
  return t("lib.rules.glob.matches", { value: pattern });
}

function asTools(name: string, t: Translate): string {
  if (name === "*") return t("lib.rules.tools.any");
  if (!name.includes("*")) return t("lib.rules.tools.one", { name });
  if (name.endsWith("*") && !name.slice(0, -1).includes("*")) {
    return t("lib.rules.tools.family", { prefix: name.slice(0, -1).replace(/[_.-]+$/, "") });
  }
  return t("lib.rules.tools.matching", { name });
}

/** What a rule covers, without the verb: a noun phrase. */
function covers(parsed: ParsedRule, t: Translate): string {
  switch (parsed.kind) {
    case "mcp": {
      const of = parsed.target === "*" ? t("lib.rules.mcp.ofAny") : t("lib.rules.mcp.ofServer", { server: brand(parsed.target) });
      return parsed.name === "*" ? t("lib.rules.mcp.everyTool", { of }) : `${asTools(parsed.name, t)} ${of}`;
    }
    case "connector": {
      const of = parsed.target === "*" ? t("lib.rules.connector.ofAny") : t("lib.rules.connector.ofType", { type: brand(parsed.target) });
      const operation = parsed.name === "*" ? t("lib.rules.connector.anyOperation") : t("lib.rules.connector.operation", { name: parsed.name });
      const when = parsed.conditions.map((c) =>
        c.negated ? t("lib.rules.condition.not", { argument: c.argument, pattern: c.pattern }) : `${c.argument} ${globPhrase(c.pattern, t)}`,
      );
      const said = `${operation} ${of}`;
      return when.length > 0 ? `${said} ${t("lib.rules.when", { conditions: when.join(` ${t("lib.rules.and")} `) })}` : said;
    }
    case "shell":
      return parsed.target.endsWith("*") && !parsed.target.slice(0, -1).includes("*")
        ? t("lib.rules.shell.startsWith", { prefix: parsed.target.slice(0, -1).trimEnd() })
        : t("lib.rules.shell.matching", { pattern: parsed.target });
    case "read":
    case "write":
      return filesPhrase(parsed.target, t);
    case "egress": {
      if (parsed.target === "*") return t("lib.rules.host.any");
      if (parsed.target.startsWith("*.")) return t("lib.rules.host.under", { domain: parsed.target.slice(2) });
      return t("lib.rules.host.one", { host: parsed.target });
    }
    case "model": {
      if (parsed.target === "*") return t("lib.rules.model.any");
      const [provider, ...rest] = parsed.target.split("/");
      const id = rest.join("/");
      return id === "*" ? t("lib.rules.model.anyOf", { provider: brand(provider ?? "") }) : t("lib.rules.model.one", { model: parsed.target });
    }
  }
}

function filesPhrase(glob: string, t: Translate): string {
  if (glob.endsWith("/**")) return t("lib.rules.files.under", { path: glob.slice(0, -2) });
  if (!glob.includes("*")) return t("lib.rules.files.named", { name: glob });
  return t("lib.rules.files.matching", { glob });
}

/** The verb of a rule's kind, said after "may" or "may not". */
const ACTION: Record<Exclude<RuleKind, "mcp" | "connector">, MessageKey> = {
  egress: "lib.rules.action.reach",
  shell: "lib.rules.action.run",
  read: "lib.rules.action.read",
  write: "lib.rules.action.write",
  model: "lib.rules.action.use",
};

/** "{subject} may {action}" and "{subject} may not {action}" per level: a whole clause, so each language agrees its verb. */
const MAY: Record<Level, Record<"allow" | "deny", MessageKey>> = {
  ceiling: { allow: "lib.rules.may.ceiling", deny: "lib.rules.mayNot.ceiling" },
  project: { allow: "lib.rules.may.project", deny: "lib.rules.mayNot.project" },
  agent: { allow: "lib.rules.may.agent", deny: "lib.rules.mayNot.agent" },
};

/** The same of runs, for the network: a run reaches a host, not an agent. */
const RUNS_MAY: Record<Level, Record<"allow" | "deny", MessageKey>> = {
  ceiling: { allow: "lib.rules.runsMay.ceiling", deny: "lib.rules.runsMayNot.ceiling" },
  project: { allow: "lib.rules.runsMay.project", deny: "lib.rules.runsMayNot.project" },
  agent: { allow: "lib.rules.runsMay.agent", deny: "lib.rules.runsMayNot.agent" },
};

const EFFECT_WORD: Record<Effect, MessageKey> = {
  deny: "lib.rules.effect.deny",
  ask: "lib.rules.effect.ask",
  allow: "lib.rules.effect.allow",
};

/** One rule as one sentence, in the reader's language. A rule the grammar cannot read is said as written. */
export function ruleSentence(effect: Effect, rule: RuleIn, level: Level = "project", t: Translate = tl): string {
  const text = ruleText(rule);
  const parsed = parseRule(text);
  if (!parsed) return t("lib.rules.unreadable", { effect: t(EFFECT_WORD[effect]), rule: text });
  const withSchema = typeof rule !== "string" && rule.when != null ? `, ${t("lib.rules.withSchema")}` : "";
  const what = covers(parsed, t);
  let sentence: string;
  if (effect === "ask") {
    sentence = t(parsed.kind === "write" ? "lib.rules.ask.writes" : "lib.rules.ask.calls", { what });
  } else if (parsed.kind === "mcp" || parsed.kind === "connector") {
    sentence = t(MAY[level][effect], { action: t("lib.rules.action.call", { what }) });
  } else {
    const clauses = parsed.kind === "egress" ? RUNS_MAY : MAY;
    sentence = t(clauses[level][effect], { action: t(ACTION[parsed.kind], { what }) });
  }
  return `${sentence}${withSchema}.`;
}

/**
 * What a rule is about, without who and without the verb, for a list that already says both: its kind, and
 * either the pattern (`code`: a command, a path, a host, a model) or a phrase (a server's tools, a connector's
 * operation). A folder reads `dist/` for `dist/**`; every other pattern stays as written.
 */
export function ruleTarget(rule: RuleIn, t: Translate = tl): { kind: RuleKind | null; text: string; code: boolean } {
  const text = ruleText(rule);
  const parsed = parseRule(text);
  if (!parsed) return { kind: null, text, code: true };
  if (parsed.kind === "mcp" || parsed.kind === "connector") return { kind: parsed.kind, text: covers(parsed, t), code: false };
  const folder = (parsed.kind === "read" || parsed.kind === "write") && parsed.target.endsWith("/**");
  return { kind: parsed.kind, text: folder ? parsed.target.slice(0, -2) : parsed.target, code: true };
}

/** A level's `default`, said. `allow` says nothing: it is what no rule changes. */
export function defaultSentence(value: Effect, level: Level = "project", t: Translate = tl): string | null {
  if (value === "allow") return null;
  return t(value === "deny" ? `lib.rules.default.onlyAllowed.${level}` : `lib.rules.default.mustAsk.${level}`);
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
