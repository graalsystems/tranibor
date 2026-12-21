// SPDX-License-Identifier: Apache-2.0

/**
 * The organisation's data policy (ADR 0351) said as sentences, and edited through a form.
 *
 * A class's rule is a list of alternatives (any one may hold), each a conjunction of conditions on a model's
 * facts: `{}` is any model, and a fact a model does not state satisfies no condition. The rule is the data;
 * the sentence is generated from it by one function, `alternativeSentence`, which the page, the form's preview
 * and the report all use, as the permission rules have theirs (`permission-rules.ts`). The console decides
 * nothing: the checks here only give feedback before a save, and the API refuses the same faults.
 */
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { globPhrase, type Translate } from "./permission-rules";
import type { DataClass, DataPolicy, DataPolicyMode, DataPolicyRules, ModelFilter } from "./types";

export const CLASSES: readonly DataClass[] = ["public", "internal", "secret"];
export const HOSTINGS = ["on_premise", "vendor", "aggregator"] as const;
export const ASSURANCES = ["contract", "declared"] as const;

/** One alternative: a conjunction of conditions, every key optional. */
export type Alternative = ModelFilter;

/** The three modes as the page names them: the contract's own words. */
export type ModeKey = "off" | "report" | "enforce";
export const MODES: readonly ModeKey[] = ["off", "report", "enforce"];
export const modeKey = (mode: DataPolicyMode): ModeKey => mode;
export const modeValue = (key: ModeKey): DataPolicyMode => key;

/**
 * The organisation's data-policy mode, for a screen that must follow it (S106-26): a policy that is `off` (the
 * default of every organisation) changes nothing a member sees. One cache entry, shared with the administrator's
 * page. While the policy loads, or when it cannot be read, the answer is `off`: a picker must never block
 * because the policy could not be read (the API stays the judge).
 */
export function useDataPolicyMode(org: string): ModeKey {
  const policy = useQuery({ queryKey: ["data-policy", org], queryFn: () => api.dataPolicy(org), retry: false });
  const mode = policy.isError ? undefined : policy.data?.mode;
  return mode === "report" || mode === "enforce" ? mode : "off";
}

const HOSTING_WORDS = {
  on_premise: "partsB.dataClasses.sentence.hosting.onPremise",
  vendor: "partsB.dataClasses.sentence.hosting.vendor",
  aggregator: "partsB.dataClasses.sentence.hosting.aggregator",
} as const;
const ASSURANCE_WORDS = {
  contract: "partsB.dataClasses.sentence.assurance.contract",
  declared: "partsB.dataClasses.sentence.assurance.declared",
} as const;

const either = (t: Translate, words: string[]): string => words.join(` ${t("partsB.dataClasses.or")} `);

/**
 * One alternative in plain words: "Any model" for `{}`, else "A model", then what it must be: the clauses on
 * what the model is (tag, vendor, provider, name) follow it, those on how it handles data come after commas.
 */
export function alternativeSentence(t: Translate, alternative: Alternative): string {
  const who: string[] = [];
  if (alternative.tag) who.push(t("partsB.dataClasses.sentence.tag", { tag: alternative.tag }));
  if (alternative.vendor) who.push(t("partsB.dataClasses.sentence.vendor", { vendor: alternative.vendor }));
  if (alternative.provider) who.push(t("partsB.dataClasses.sentence.provider", { provider: alternative.provider }));
  if (alternative.model) {
    const glob = alternative.model;
    who.push(
      glob === "*" || glob === "**"
        ? t("partsB.dataClasses.sentence.anyName")
        : t("partsB.dataClasses.sentence.name", { glob: globPhrase(glob, t) }),
    );
  }
  const how: string[] = [];
  if (alternative.hosting?.length) how.push(either(t, alternative.hosting.map((h) => t(HOSTING_WORDS[h]))));
  if (alternative.region?.length) how.push(t("partsB.dataClasses.sentence.region", { regions: either(t, alternative.region) }));
  if (alternative.max_retention_days !== undefined) {
    const days = alternative.max_retention_days;
    how.push(
      days === 0
        ? t("partsB.dataClasses.sentence.retentionNone")
        : t(days === 1 ? "partsB.dataClasses.sentence.retentionOne" : "partsB.dataClasses.sentence.retentionDays", { n: days }),
    );
  }
  if (alternative.training_use === false) how.push(t("partsB.dataClasses.sentence.noTraining"));
  if (alternative.assurance?.length) how.push(either(t, alternative.assurance.map((a) => t(ASSURANCE_WORDS[a]))));
  if (who.length === 0 && how.length === 0) return t("partsB.dataClasses.sentence.any");
  const parts = [...who, ...how];
  return [`${t("partsB.dataClasses.sentence.model")} ${parts[0]}`, ...parts.slice(1)].join(", ");
}

/** The sentences of a class's alternatives, in order: the page puts a visible "or" between them. */
export function ruleSentences(t: Translate, alternatives: readonly Alternative[]): string[] {
  return alternatives.map((alternative) => alternativeSentence(t, alternative));
}

/** A new alternative: it accepts every model until a condition is added. */
export const emptyAlternative = (): Alternative => ({});

/** The keys of an alternative that a form control edits, in the order the form shows them. */
export type AlternativeKey = keyof ModelFilter;
export const ALTERNATIVE_KEYS: readonly AlternativeKey[] = [
  "tag",
  "vendor",
  "provider",
  "model",
  "max_retention_days",
  "training_use",
  "assurance",
  "hosting",
  "region",
];

/**
 * The faults the API would refuse an alternative for, one sentence per key (ADR 0351 §6): a rule is written on
 * facts and never on versions, a list is never empty, a number of days is a whole number from zero. An unknown
 * key cannot be written here. `{}` is valid.
 */
export function validateAlternative(t: Translate, alternative: Alternative): Partial<Record<AlternativeKey, string>> {
  const faults: Partial<Record<AlternativeKey, string>> = {};
  for (const key of ["tag", "vendor", "provider", "model"] as const) {
    const value = alternative[key];
    if (value !== undefined && value.trim() === "") faults[key] = t("partsB.dataClasses.fault.empty");
  }
  if (alternative.model && /[<>=]/.test(alternative.model)) faults.model = t("partsB.dataClasses.fault.version");
  const days = alternative.max_retention_days;
  if (days !== undefined && (!Number.isInteger(days) || days < 0)) faults.max_retention_days = t("partsB.dataClasses.fault.days");
  for (const key of ["assurance", "hosting", "region"] as const) {
    const list = alternative[key];
    if (list !== undefined && list.length === 0) faults[key] = t("partsB.dataClasses.fault.emptyList");
  }
  if (alternative.region?.some((r) => r.trim() === "")) faults.region = t("partsB.dataClasses.fault.empty");
  return faults;
}

/** A class with no alternative left admits no model: it cannot be saved. */
export function policyProblems(t: Translate, rules: DataPolicyRules): Partial<Record<DataClass, string>> {
  const problems: Partial<Record<DataClass, string>> = {};
  for (const c of CLASSES) {
    if (rules[c].length === 0) problems[c] = t("partsB.dataClasses.fault.noAlternative");
  }
  return problems;
}

/** The core's rules (ADR 0351 §7): what a class's card goes back to. Only what the facts can prove. */
export const DEFAULT_RULES: Readonly<DataPolicyRules> = {
  public: [{}],
  internal: [{ max_retention_days: 0 }, { hosting: ["on_premise"] }],
  secret: [{ max_retention_days: 0, assurance: ["contract"] }, { hosting: ["on_premise"] }],
};

/** The default rules of one class, as a copy a draft may change. */
export const defaultRulesOf = (c: DataClass): Alternative[] => structuredClone(DEFAULT_RULES[c]) as Alternative[];

/** Whether two rule lists say the same thing (key order does not matter). */
export function sameRules(a: readonly Alternative[], b: readonly Alternative[]): boolean {
  const canon = (list: readonly Alternative[]) =>
    JSON.stringify(
      list.map((x) =>
        Object.fromEntries(Object.entries(x).sort(([p], [q]) => (p < q ? -1 : p > q ? 1 : 0))),
      ),
    );
  return canon(a) === canon(b);
}

export const samePolicy = (a: DataPolicy, b: DataPolicy): boolean =>
  a.mode === b.mode && a.default_class === b.default_class && CLASSES.every((c) => sameRules(a.rules[c], b.rules[c]));

/** Where the API put a fault: the alternative of a class and the key, or a field of the policy. */
export type Fault =
  | { kind: "alternative"; class: DataClass; index: number; key: string; message: string }
  | { kind: "field"; field: string; message: string }
  | { kind: "general"; message: string };

const ALTERNATIVE_LOC = /^(public|internal|secret)\[(\d+)\]\.(\w+)$/;

/**
 * The faults of a 422 (`errors[].loc` is `["body", "<class>[<index>].<key>"]`, or `mode`, `default_class`):
 * each placed on the alternative and the key it names, the rest as general sentences.
 */
export function policyFaults(errors: unknown[] | undefined): Fault[] {
  const faults: Fault[] = [];
  for (const entry of errors ?? []) {
    const { loc, msg, detail } = (entry ?? {}) as { loc?: unknown; msg?: unknown; detail?: unknown };
    const message = typeof msg === "string" ? msg : typeof detail === "string" ? detail : null;
    if (message === null) continue;
    const last = Array.isArray(loc) ? String(loc[loc.length - 1] ?? "") : "";
    const found = ALTERNATIVE_LOC.exec(last);
    if (found) {
      faults.push({ kind: "alternative", class: found[1] as DataClass, index: Number(found[2]), key: found[3] ?? "", message });
    } else if (last === "mode" || last === "default_class") faults.push({ kind: "field", field: last, message });
    else faults.push({ kind: "general", message });
  }
  return faults;
}
