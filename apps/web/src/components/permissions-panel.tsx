// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Alert, Badge, Button, Code, Field, Input, LEGENDE, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { type MessageKey, useMessages } from "@/lib/i18n";
import {
  ASKABLE,
  addRuleToYaml,
  defaultSentence,
  draftRule,
  EMPTY_DRAFT,
  parseRule,
  type Effect,
  type Level,
  type RuleDraft,
  type RuleKind,
  ruleSentence,
  ruleTarget,
  ruleText,
  type RuleIn,
} from "@/lib/permission-rules";
import type { TriedCall, TryAnswer } from "@/lib/types";

/**
 * The permission rules (ADR 0257) in plain words (S91-25). Three groups, by what happens: never, a person
 * decides, allowed. Each row says which level wrote it and whether the level above locks it. The rule is the
 * data and its words are generated from it; the decision stays the API's (`/permissions/try`).
 */

export type ShownRule = { effect: Effect; rule: RuleIn; level: Level; locked?: boolean; legacy?: boolean };

const GROUPS: Array<{ effect: Effect; title: MessageKey; hint: MessageKey }> = [
  { effect: "deny", title: "agents.rules.group.deny", hint: "agents.rules.group.denyHint" },
  { effect: "ask", title: "agents.rules.group.ask", hint: "agents.rules.group.askHint" },
  { effect: "allow", title: "agents.rules.group.allow", hint: "agents.rules.group.allowHint" },
];

/** The level's word, a catalogue key: read it with `t`. */
export const LEVEL_KEYS: Record<Level | "platform", MessageKey> = {
  ceiling: "agents.rules.level.ceiling",
  project: "agents.rules.level.project",
  agent: "agents.rules.level.agent",
  platform: "agents.rules.level.platform",
};

export function LevelBadge({ level, locked }: { level: Level | "platform"; locked?: boolean }) {
  const { t } = useMessages();
  return (
    <Badge tone={locked ? "warn" : "neutral"} data-testid={`level-${level}`}>
      {locked && <Lock aria-hidden="true" className="mr-1 inline size-3" />}
      {t(LEVEL_KEYS[level])}
      {locked && <span className="sr-only"> {t("agents.rules.locked")}</span>}
    </Badge>
  );
}

/** One row of a guardrails list: what it is about, what it says, and the level that wrote it, in three aligned columns. */
export const GUARDRAIL_ROW = "grid gap-x-4 gap-y-1 py-2 text-sm sm:grid-cols-[14rem_minmax(0,1fr)_8.5rem] sm:items-baseline";

/** The line above a guardrails list: its name, and what its last column says (once, for lists that follow each other). */
export function GuardrailHead({ children, named = true }: { children: ReactNode; named?: boolean }) {
  const { t } = useMessages();
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line pb-1.5 sm:grid sm:grid-cols-[minmax(0,1fr)_8.5rem]">
      {children}
      {named && <span className={cn(LEGENDE, "hidden sm:block")}>{t("agents.rules.setBy")}</span>}
    </div>
  );
}

const LEVELS: Level[] = ["ceiling", "project", "agent"];

type RuleRow = { key: string; kind: RuleKind | null; level: Level; locked: boolean; rules: ShownRule[] };

/** The rules of one effect, one row per kind of call and level: seven commands refused are one row, not seven sentences. */
function rowsOf(rules: ShownRule[]): RuleRow[] {
  const rows = new Map<string, RuleRow>();
  for (const r of rules) {
    const kind = parseRule(ruleText(r.rule))?.kind ?? null;
    const key = `${kind}:${r.level}:${Boolean(r.locked)}`;
    const row = rows.get(key) ?? { key, kind, level: r.level, locked: Boolean(r.locked), rules: [] };
    row.rules.push(r);
    rows.set(key, row);
  }
  const rank = (row: RuleRow) => (row.kind ? KINDS.indexOf(row.kind) : KINDS.length) * LEVELS.length + LEVELS.indexOf(row.level);
  return [...rows.values()].sort((a, b) => rank(a) - rank(b));
}

function Target({ rule }: { rule: ShownRule }) {
  const { t } = useMessages();
  const { text, code } = ruleTarget(rule.rule, t);
  const conditional = typeof rule.rule !== "string" && rule.rule.when != null;
  return (
    <li data-testid="rule-target" className={cn("min-w-0", !code && "basis-full")}>
      {code ? <Code className="[overflow-wrap:anywhere]">{text}</Code> : text}
      {conditional && <span className="text-ink-muted"> {t("agents.rules.conditional")}</span>}
    </li>
  );
}

/**
 * The rules, grouped by what happens, then by kind of call. `defaults` are the levels' `default`s that are not
 * `allow`. Each rule's full sentence and its text as written are one click below, for who checks the exact words.
 */
export function RuleSentences({ rules, defaults = [] }: { rules: ShownRule[]; defaults?: Array<{ level: Level; value: Effect }> }) {
  const { t } = useMessages();
  const said = defaults.filter((d) => d.value !== "allow");
  if (rules.length === 0 && said.length === 0) {
    return (
      <p className="text-sm text-ink-muted" data-testid="rules-none">
        {t("agents.rules.none")}
      </p>
    );
  }
  return (
    <div className="space-y-4" data-testid="rule-sentences">
      {said.map((d) => (
        <p key={d.level} className="grid gap-x-4 gap-y-1 text-sm font-medium sm:grid-cols-[minmax(0,1fr)_8.5rem] sm:items-baseline" data-testid="default-sentence">
          <span>{defaultSentence(d.value, d.level, t)}</span>
          <span>
            <LevelBadge level={d.level} />
          </span>
        </p>
      ))}
      {GROUPS.filter((g) => rules.some((r) => r.effect === g.effect)).map((g, at) => {
        const own = rules.filter((r) => r.effect === g.effect);
        return (
          <section key={g.effect} data-testid={`group-${g.effect}`} aria-label={t(g.title)}>
            <GuardrailHead named={at === 0}>
              <h4 className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                <Badge tone={VERDICT[g.effect].tone}>{t(g.title)}</Badge>
                <span className="text-xs font-normal text-ink-muted">{t(g.hint)}</span>
              </h4>
            </GuardrailHead>
            <ul className="divide-y divide-line">
              {rowsOf(own).map((row) => (
                <li key={row.key} className={GUARDRAIL_ROW} data-testid="rule-row">
                  <span className="font-medium">{t(row.kind ? KIND_NAME[row.kind] : "agents.rules.name.other")}</span>
                  <ul className="flex min-w-0 flex-wrap gap-x-1.5 gap-y-1">
                    {row.rules.map((r, i) => (
                      <Target key={`${ruleText(r.rule)}:${i}`} rule={r} />
                    ))}
                  </ul>
                  <span>
                    <LevelBadge level={row.level} locked={row.locked} />
                  </span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      {rules.length > 0 && (
        <details data-testid="rules-written">
          <summary className="cursor-pointer text-xs text-ink-muted hover:text-ink">{t("agents.rules.written")}</summary>
          <ul className="mt-2 space-y-2 text-xs">
            {rules.map((r, i) => (
              <li key={`${r.effect}:${r.level}:${ruleText(r.rule)}:${i}`}>
                <span data-testid="rule-sentence">{ruleSentence(r.effect, r.rule, r.level, t)}</span>
                <span className="block text-ink-muted">
                  <code className="[overflow-wrap:anywhere]">{ruleText(r.rule)}</code>
                  {r.legacy && <span> · {t("agents.rules.legacy")}</span>}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

const KINDS: RuleKind[] = ["mcp", "connector", "shell", "read", "write", "egress", "model"];

const KIND_LABEL: Record<RuleKind, MessageKey> = {
  mcp: "agents.rules.kind.mcp",
  connector: "agents.rules.kind.connector",
  shell: "agents.rules.kind.shell",
  read: "agents.rules.kind.read",
  write: "agents.rules.kind.write",
  egress: "agents.rules.kind.egress",
  model: "agents.rules.kind.model",
};

/** The kind as the name of a row of rules, short. */
const KIND_NAME: Record<RuleKind, MessageKey> = {
  mcp: "agents.rules.name.mcp",
  connector: "agents.rules.name.connector",
  shell: "agents.rules.name.shell",
  read: "agents.rules.name.read",
  write: "agents.rules.name.write",
  egress: "agents.rules.name.egress",
  model: "agents.rules.name.model",
};

/** What the target field asks for: short in the tester, with an example in the builder. */
const TARGET_LABEL: Record<RuleKind, MessageKey> = {
  mcp: "agents.rules.target.mcp",
  connector: "agents.rules.target.connector",
  shell: "agents.rules.target.shell",
  read: "agents.rules.target.read",
  write: "agents.rules.target.write",
  egress: "agents.rules.target.egress",
  model: "agents.rules.target.model",
};

const TARGET_HINT: Record<RuleKind, MessageKey> = {
  mcp: "agents.rules.targetHint.mcp",
  connector: "agents.rules.targetHint.connector",
  shell: "agents.rules.targetHint.shell",
  read: "agents.rules.targetHint.read",
  write: "agents.rules.targetHint.write",
  egress: "agents.rules.targetHint.egress",
  model: "agents.rules.targetHint.model",
};

/** Builds one rule from pickers and shows the sentence as it is built. */
export function RuleBuilder({ onAdd }: { onAdd: (effect: Effect, rule: string) => void }) {
  const { t } = useMessages();
  const [draft, setDraft] = useState<RuleDraft>(EMPTY_DRAFT);
  const [effect, setEffect] = useState<Effect>("deny");
  const rule = draftRule(draft);
  const set = (patch: Partial<RuleDraft>) => setDraft((d) => ({ ...d, ...patch }));
  const askable = ASKABLE.includes(draft.kind);
  const pair = draft.kind === "mcp" || draft.kind === "connector";
  return (
    <div className="space-y-3" data-testid="rule-builder">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("agents.rules.whatHappens")}>
          {(p) => (
            <Select {...p} value={effect} onChange={(e) => setEffect(e.target.value as Effect)}>
              <option value="deny">{t("agents.rules.neverAllowed")}</option>
              {askable && <option value="ask">{t("agents.rules.group.ask")}</option>}
              <option value="allow">{t("agents.rules.group.allow")}</option>
            </Select>
          )}
        </Field>
        <Field label={t("agents.rules.whichKind")}>
          {(p) => (
            <Select
              {...p}
              value={draft.kind}
              onChange={(e) => {
                const kind = e.target.value as RuleKind;
                set({ kind });
                if (!ASKABLE.includes(kind) && effect === "ask") setEffect("deny");
              }}
            >
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(KIND_LABEL[k])}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={t(TARGET_HINT[draft.kind])}>{(p) => <Input {...p} value={draft.target} onChange={(e) => set({ target: e.target.value })} />}</Field>
        {pair && (
          <Field label={t(draft.kind === "mcp" ? "agents.rules.toolHint" : "agents.rules.operationHint")}>
            {(p) => <Input {...p} value={draft.name} onChange={(e) => set({ name: e.target.value })} />}
          </Field>
        )}
        {draft.kind === "connector" && (
          <>
            <Field label={t("agents.rules.argument")}>
              {(p) => <Input {...p} value={draft.argument} onChange={(e) => set({ argument: e.target.value })} />}
            </Field>
            <Field label={t("agents.rules.pattern")}>{(p) => <Input {...p} value={draft.pattern} onChange={(e) => set({ pattern: e.target.value })} />}</Field>
          </>
        )}
      </div>
      <p className="text-sm" data-testid="rule-preview" aria-live="polite">
        {rule ? (
          <>
            <span>{ruleSentence(effect, rule, "project", t)}</span> <code className="text-xs text-ink-muted">{rule}</code>
          </>
        ) : (
          <span className="text-ink-muted">{t("agents.rules.previewEmpty")}</span>
        )}
      </p>
      <Button
        tone="primary"
        disabled={!rule}
        onClick={() => {
          if (!rule) return;
          onAdd(effect, rule);
          setDraft(EMPTY_DRAFT);
        }}
      >
        {t("agents.rules.add")}
      </Button>
    </div>
  );
}

const VERDICT: Record<Effect, { words: MessageKey; tone: "ok" | "warn" | "danger" }> = {
  allow: { words: "agents.rules.verdict.allow", tone: "ok" },
  ask: { words: "agents.rules.verdict.ask", tone: "warn" },
  deny: { words: "agents.rules.verdict.deny", tone: "danger" },
};

/** Try a call: the API's decision for one call, and what each level said. Nothing runs. */
export function TryCall({ org, project, agent, version }: { org: string; project: string; agent?: string; version?: number }) {
  const { t } = useMessages();
  const [kind, setKind] = useState<RuleKind>("mcp");
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const [args, setArgs] = useState("");
  const [bad, setBad] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: (call: TriedCall) => api.tryPermissionCall(org, { project, agent: agent ?? null, version: version ?? null, call }),
  });
  const pair = kind === "mcp" || kind === "connector";
  const submit = () => {
    let parsed: Record<string, unknown> | undefined;
    if (kind === "connector" && args.trim()) {
      parsed = {};
      for (const term of args.split(",")) {
        const [k = "", ...v] = term.split("=");
        if (!k.trim() || v.length === 0) {
          setBad(t("agents.rules.argumentsBad"));
          return;
        }
        parsed[k.trim()] = v.join("=").trim();
      }
    }
    setBad(null);
    run.mutate({ kind, target: target.trim(), name: name.trim(), arguments: parsed });
  };
  const answer: TryAnswer | undefined = run.data;
  return (
    <div className="space-y-3" data-testid="try-call">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("agents.rules.whichKind")}>
          {(p) => (
            <Select {...p} value={kind} onChange={(e) => setKind(e.target.value as RuleKind)}>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(KIND_LABEL[k])}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={t(TARGET_LABEL[kind])}>{(p) => <Input {...p} value={target} onChange={(e) => setTarget(e.target.value)} />}</Field>
        {pair && <Field label={t(kind === "mcp" ? "agents.rules.tool" : "agents.rules.operation")}>{(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} />}</Field>}
        {kind === "connector" && (
          <Field label={t("agents.rules.arguments")} error={bad}>
            {(p) => <Input {...p} value={args} onChange={(e) => setArgs(e.target.value)} />}
          </Field>
        )}
      </div>
      <Button onClick={submit} disabled={!target.trim() || run.isPending}>
        {t("agents.rules.try")}
      </Button>
      {run.isError && <Alert tone="danger" title={t("agents.rules.tryFailed")}>{(run.error as Error).message}</Alert>}
      {answer && (
        <div className="space-y-2 rounded border border-line p-3" data-testid="try-answer">
          <p className="flex flex-wrap items-baseline gap-x-2 text-sm font-medium">
            <Badge tone={VERDICT[answer.effect].tone}>{t(VERDICT[answer.effect].words)}</Badge>
            <span data-testid="try-sentence">{answer.sentence}</span>
          </p>
          <p className="text-xs text-ink-muted" data-testid="try-why">
            {answer.rule ? (
              <>
                {t("agents.rules.decidedBy")} <code>{answer.rule}</code>
              </>
            ) : (
              t("agents.rules.noRuleMatched")
            )}
            {answer.level ? ` ${t("agents.rules.atLevel", { level: t(LEVEL_KEYS[answer.level]) })}` : ""}.
          </p>
          <ol className="space-y-0.5 text-xs" aria-label={t("agents.rules.trailLabel")}>
            {answer.trail.map((v) => (
              <li key={v.level} data-testid={`trail-${v.level}`}>
                {t(LEVEL_KEYS[v.level])}: {t(VERDICT[v.effect].words).toLowerCase()}
                {v.rule ? ` (${v.rule})` : ` ${t("agents.rules.itsDefault")}`}
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

/** What the builder adds to the policy text: a line, or the line to paste when the text is shaped otherwise. */
export function useRuleInYaml(yaml: string, setYaml: (yaml: string) => void) {
  const [paste, setPaste] = useState<string | null>(null);
  return {
    paste,
    add: (effect: Effect, rule: string) => {
      const next = addRuleToYaml(yaml, effect, rule);
      if (next) {
        setYaml(next);
        setPaste(null);
      } else {
        setPaste(`${effect}: ${JSON.stringify(rule)}`);
      }
    },
  };
}
