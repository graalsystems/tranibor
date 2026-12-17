// SPDX-License-Identifier: Apache-2.0
"use client";

import { useId, useState } from "react";
import { MultiCombobox } from "@/components/pickers/combobox";
import { Button, Input, Select, Textarea } from "@/components/ui";
import {
  TESTS,
  conditionOf,
  isBound,
  isList,
  problemOf,
  sameJson,
  schemaOf,
  type Condition,
  type Problem,
  type Rule,
  type Test,
} from "@/lib/approval-condition";
import { useMessages, type MessageKey } from "@/lib/i18n";

/** Where an approval condition is written (ADR 0250 §3), as the API's `approval.reason.level` names it. */
export const CONDITION_LEVEL: Record<string, MessageKey> = {
  plugin: "admin.connectors.condition.level.plugin",
  organisation: "admin.connectors.condition.level.organisation",
  project: "admin.connectors.condition.level.project",
  agent: "admin.connectors.condition.level.agent",
};

/** A level's name, or the API's word when the console does not know it. */
export function levelName(level: string, t: (key: MessageKey) => string): string {
  const key = CONDITION_LEVEL[level];
  return key ? t(key) : level;
}

/** The arguments a condition reads: its top-level properties and what it requires, in order, once each. */
export function argumentsRead(condition: Record<string, unknown>): string[] {
  const named = Object.keys((condition.properties as Record<string, unknown> | undefined) ?? {});
  const required = Array.isArray(condition.required) ? condition.required.map(String) : [];
  return [...new Set([...named, ...required])];
}

const TEST: Record<Test, MessageKey> = {
  at_least: "admin.connectors.condition.test.at_least",
  above: "admin.connectors.condition.test.above",
  at_most: "admin.connectors.condition.test.at_most",
  below: "admin.connectors.condition.test.below",
  one_of: "admin.connectors.condition.test.one_of",
  not_one_of: "admin.connectors.condition.test.not_one_of",
  starts: "admin.connectors.condition.test.starts",
  ends: "admin.connectors.condition.test.ends",
  contains: "admin.connectors.condition.test.contains",
  given: "admin.connectors.condition.test.given",
};
/** What is written and wrong. A field still empty is not said: the button stays closed. */
const PROBLEM: Record<Extract<Problem, "unknown" | "number">, MessageKey> = {
  unknown: "admin.connectors.condition.problem.unknown",
  number: "admin.connectors.condition.problem.number",
};

/** A rule in words: "amount is at least 1000". */
function useRuleInWords() {
  const { t, locale } = useMessages();
  const or = new Intl.ListFormat(locale, { type: "disjunction" });
  return ({ argument, test, values }: Rule) => [argument, t(TEST[test]), or.format(values)].filter(Boolean).join(" ");
}

/**
 * An approval condition (ADR 0250): a JSON Schema over a call's arguments; a call that satisfies it asks a
 * person before it runs, whatever the policy says. Said in words when it is, to the last keyword, what the form
 * writes (`conditionOf`), with the schema folded below; any other is shown as written: the console never
 * paraphrases a rule it is not sure to have read.
 */
export function ApprovalCondition({
  level,
  condition,
  testId,
}: {
  level: string;
  condition: Record<string, unknown>;
  testId?: string;
}) {
  const { t } = useMessages();
  const words = useRuleInWords();
  const read = argumentsRead(condition);
  const said = conditionOf(condition);
  const schema = (
    <pre className="max-h-48 overflow-auto rounded border border-line bg-surface p-2 text-xs" data-verbatim>
      {JSON.stringify(condition, null, 2)}
    </pre>
  );
  return (
    <div className="space-y-1 text-xs" data-testid={testId}>
      <p>
        <span className="font-medium">
          {t("admin.connectors.condition.asksWhen", { level: levelName(level, t) })}
        </span>
        {!said && read.length > 0 && (
          <span className="text-ink-muted"> {t("admin.connectors.condition.reads", { names: read.join(", ") })}</span>
        )}
      </p>
      {said ? (
        <>
          {said.rules.length > 1 && (
            <p>{t(said.mode === "any" ? "admin.connectors.condition.any" : "admin.connectors.condition.all")}</p>
          )}
          <ul className="list-disc space-y-0.5 pl-5 text-sm">
            {said.rules.map((rule, index) => (
              <li key={index}>{words(rule)}</li>
            ))}
          </ul>
          {said.rules.some((rule) => rule.test !== "given") && (
            <p className="text-ink-muted">{t("admin.connectors.condition.omitted")}</p>
          )}
          <details>
            <summary className="cursor-pointer text-ink-muted">{t("admin.connectors.condition.asStored")}</summary>
            {schema}
          </details>
        </>
      ) : (
        schema
      )}
    </div>
  );
}

/** A condition, as written: a JSON object, else null (the button stays closed). */
export function parsedJsonObject(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

const NEW_RULE: Rule = { argument: "", test: "at_least", values: [] };

/**
 * Writes one level's approval condition (ADR 0250 §3) as rules: an argument, a test, a value. Every test but "is
 * given" also asks a person when the call leaves the argument out, as ADR 0250 §2 wants. A condition these rules
 * cannot say is written as the JSON Schema it is stored as, which stays within reach for the others. The API refuses
 * what it cannot read and says why; the button stays closed until the condition is whole and differs from what is
 * in force.
 */
export function ConditionEditor({
  id,
  name,
  current,
  declared,
  onSave,
}: {
  id: string;
  name: string;
  current: Record<string, unknown> | null | undefined;
  /** The operation's arguments, when the console knows them: they are offered, and a typo is said. */
  declared?: string[];
  onSave: (condition: Record<string, unknown> | null) => Promise<void>;
}) {
  const { t } = useMessages();
  const [rules, setRules] = useState<Condition>(conditionOf(current) ?? { mode: "any", rules: [NEW_RULE] });
  const [text, setText] = useState(current ? JSON.stringify(current, null, 2) : "");
  const [asSchema, setAsSchema] = useState(Boolean(current) && conditionOf(current) === null);
  const [busy, setBusy] = useState(false);
  const whole = rules.rules.every((rule) => problemOf(rule, declared) === null);
  const written = asSchema ? parsedJsonObject(text) : whole ? schemaOf(rules) : null;
  const unchanged = written !== null && sameJson(written, current ?? null);
  // What the schema says once edited may no longer be what the rules can: then there is no way back to them.
  const back = !text.trim() ? rules : conditionOf(parsedJsonObject(text));
  async function save(condition: Record<string, unknown> | null) {
    setBusy(true);
    try {
      await onSave(condition);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="space-y-2"
      data-testid={id}
      onSubmit={(event) => {
        event.preventDefault();
        if (written && !unchanged) void save(written);
      }}
    >
      {asSchema ? (
        <div className="space-y-1">
          <label className="block text-xs text-ink-muted" htmlFor={`${id}-text`}>
            {t("admin.connectors.condition.editOf", { name })}
          </label>
          <Textarea
            id={`${id}-text`}
            className="w-full font-mono text-xs"
            rows={4}
            placeholder='{"properties": {"amount": {"minimum": 1000}}}'
            aria-invalid={text.trim() !== "" && written === null}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <p className="text-xs text-ink-muted">{t("admin.connectors.condition.help")}</p>
        </div>
      ) : (
        <Rules name={name} value={rules} onChange={setRules} declared={declared} />
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" type="submit" disabled={busy || written === null || unchanged}>
          {t("admin.connectors.panel.set")}
        </Button>
        {current && (
          <Button
            size="sm"
            disabled={busy}
            onClick={() =>
              void save(null).then(() => {
                setText("");
                setRules({ mode: "any", rules: [NEW_RULE] });
                setAsSchema(false);
              })
            }
          >
            {t("admin.connectors.condition.clear")}
          </Button>
        )}
        {asSchema ? (
          back && (
            <button
              type="button"
              className="text-xs underline"
              onClick={() => {
                setRules(back);
                setAsSchema(false);
              }}
            >
              {t("admin.connectors.condition.asRules")}
            </button>
          )
        ) : (
          <button
            type="button"
            className="text-xs text-ink-muted underline"
            onClick={() => {
              setText(written ? JSON.stringify(written, null, 2) : "");
              setAsSchema(true);
            }}
          >
            {t("admin.connectors.condition.asSchema")}
          </button>
        )}
      </div>
    </form>
  );
}

function Rules({
  name,
  value,
  onChange,
  declared,
}: {
  name: string;
  value: Condition;
  onChange: (value: Condition) => void;
  declared?: string[];
}) {
  const { t } = useMessages();
  const list = useId();
  const { mode, rules } = value;
  const set = (at: number, change: Partial<Rule>) =>
    onChange({ mode, rules: rules.map((rule, i) => (i === at ? { ...rule, ...change } : rule)) });
  return (
    <fieldset className="min-w-0 space-y-2">
      <legend className="text-xs text-ink-muted">{t("admin.connectors.condition.rulesOf", { name })}</legend>
      {rules.length > 1 && (
        <Select
          className="w-auto max-w-full"
          aria-label={t("admin.connectors.condition.mode")}
          value={mode}
          onChange={(e) => onChange({ mode: e.target.value as Condition["mode"], rules })}
        >
          <option value="any">{t("admin.connectors.condition.any")}</option>
          <option value="all">{t("admin.connectors.condition.all")}</option>
        </Select>
      )}
      {declared && declared.length > 0 && (
        <datalist id={list}>
          {declared.map((argument) => (
            <option key={argument} value={argument} />
          ))}
        </datalist>
      )}
      {rules.map((rule, index) => {
        const problem = problemOf(rule, declared);
        const wrong =
          problem === "unknown" || (problem === "number" && Boolean(rule.values[0]?.trim())) ? problem : null;
        const valueName = t("admin.connectors.condition.valueOf", { n: index + 1 });
        return (
          <div key={index} className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Input
                className="w-40"
                list={list}
                aria-label={t("admin.connectors.condition.argumentOf", { n: index + 1 })}
                aria-invalid={wrong === "unknown" ? true : undefined}
                placeholder={t("admin.connectors.condition.argument")}
                value={rule.argument}
                onChange={(e) => set(index, { argument: e.target.value })}
              />
              <Select
                className="w-auto max-w-full"
                aria-label={t("admin.connectors.condition.testOf", { n: index + 1 })}
                value={rule.test}
                onChange={(e) => {
                  const test = e.target.value as Test;
                  const kept = test === "given" ? [] : isList(test) ? rule.values.filter(Boolean) : rule.values.slice(0, 1);
                  set(index, { test, values: kept });
                }}
              >
                {TESTS.map((test) => (
                  <option key={test} value={test}>
                    {t(TEST[test])}
                  </option>
                ))}
              </Select>
              {isList(rule.test) ? (
                <MultiCombobox
                  className="min-w-40 flex-1"
                  aria-label={valueName}
                  free
                  value={rule.values}
                  onChange={(values) => set(index, { values })}
                  options={[]}
                />
              ) : (
                rule.test !== "given" && (
                  <Input
                    className="w-40"
                    inputMode={isBound(rule.test) ? "decimal" : undefined}
                    aria-label={valueName}
                    aria-invalid={wrong === "number" ? true : undefined}
                    value={rule.values[0] ?? ""}
                    onChange={(e) => set(index, { values: [e.target.value] })}
                  />
                )
              )}
              {rules.length > 1 && (
                <Button
                  size="sm"
                  aria-label={t("admin.connectors.condition.removeRule", { n: index + 1 })}
                  onClick={() => onChange({ mode, rules: rules.filter((_, i) => i !== index) })}
                >
                  {t("partsB.objectFields.remove")}
                </Button>
              )}
            </div>
            {wrong && (
              <p className="text-xs text-danger-text">
                {t(PROBLEM[wrong], { names: (declared ?? []).join(", ") })}
              </p>
            )}
          </div>
        );
      })}
      <Button size="sm" onClick={() => onChange({ mode, rules: [...rules, NEW_RULE] })}>
        {t("admin.connectors.condition.addRule")}
      </Button>
      <p className="text-xs text-ink-muted">{t("admin.connectors.condition.omitted")}</p>
    </fieldset>
  );
}
