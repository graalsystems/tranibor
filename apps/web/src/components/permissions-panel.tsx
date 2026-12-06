// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import { useState } from "react";
import { Alert, Badge, Button, Field, Input, LEGENDE, Select } from "@/components/ui";
import { api } from "@/lib/api";
import {
  ASKABLE,
  addRuleToYaml,
  defaultSentence,
  draftRule,
  EMPTY_DRAFT,
  type Effect,
  type Level,
  type RuleDraft,
  type RuleKind,
  ruleSentence,
  ruleText,
  type RuleIn,
} from "@/lib/permission-rules";
import type { TriedCall, TryAnswer } from "@/lib/types";

/**
 * The permission rules (ADR 0257) in plain words (S91-25). Three groups, by what happens: never, a person
 * decides, allowed. Each sentence says which level wrote it and whether the level above locks it. The rule
 * is the data and the sentence is generated from it; the decision stays the API's (`/permissions/try`).
 */

export type ShownRule = { effect: Effect; rule: RuleIn; level: Level; locked?: boolean; legacy?: boolean };

const GROUPS: Array<{ effect: Effect; title: string; hint: string }> = [
  { effect: "deny", title: "Never", hint: "Refused, whoever asks." },
  { effect: "ask", title: "A person decides", hint: "The run pauses until someone approves." },
  { effect: "allow", title: "Allowed", hint: "No one is asked." },
];

export const LEVEL_WORDS: Record<Level | "platform", string> = {
  ceiling: "organisation",
  project: "project",
  agent: "agent",
  platform: "platform",
};

export function LevelBadge({ level, locked }: { level: Level | "platform"; locked?: boolean }) {
  return (
    <Badge tone={locked ? "warn" : "neutral"} data-testid={`level-${level}`}>
      {locked && <Lock aria-hidden="true" className="mr-1 inline size-3" />}
      {LEVEL_WORDS[level]}
      {locked && <span className="sr-only"> (locked: lower levels cannot change it)</span>}
    </Badge>
  );
}

/** The rules as sentences, grouped. `defaults` are the levels' `default`s that are not `allow`. */
export function RuleSentences({ rules, defaults = [] }: { rules: ShownRule[]; defaults?: Array<{ level: Level; value: Effect }> }) {
  const said = defaults.filter((d) => d.value !== "allow");
  if (rules.length === 0 && said.length === 0) {
    return (
      <p className="text-sm text-ink-muted" data-testid="rules-none">
        No rule is written: agents may do what the tools they are given allow.
      </p>
    );
  }
  return (
    <div className="space-y-4" data-testid="rule-sentences">
      {said.map((d) => (
        <p key={d.level} className="text-sm font-medium" data-testid="default-sentence">
          {defaultSentence(d.value, d.level)} <LevelBadge level={d.level} />
        </p>
      ))}
      {GROUPS.map((g) => {
        const own = rules.filter((r) => r.effect === g.effect);
        if (own.length === 0) return null;
        return (
          <section key={g.effect} data-testid={`group-${g.effect}`} aria-label={g.title}>
            <h4 className="text-sm font-semibold">
              {g.title} <span className="font-normal text-ink-muted">· {g.hint}</span>
            </h4>
            <ul className="mt-1 space-y-1.5">
              {own.map((r, i) => (
                <li key={`${r.level}:${ruleText(r.rule)}:${i}`} className="flex flex-wrap items-baseline gap-x-2 text-sm">
                  <span data-testid="rule-sentence">{ruleSentence(r.effect, r.rule, r.level)}</span>
                  <LevelBadge level={r.level} locked={r.locked} />
                  {r.legacy && <span className={LEGENDE}>from an older list</span>}
                  <code className="text-xs text-ink-muted">{ruleText(r.rule)}</code>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

const KIND_LABEL: Record<RuleKind, string> = {
  mcp: "A tool of an MCP server",
  connector: "An operation of a connector",
  shell: "A shell command",
  read: "Reading files",
  write: "Writing files",
  egress: "Reaching a host",
  model: "Using a model",
};

const TARGET_LABEL: Record<RuleKind, string> = {
  mcp: "Server (or * for any)",
  connector: "Connector type (argocd, github, ...)",
  shell: "Command (a prefix ends in *)",
  read: "Path (secrets/**)",
  write: "Path (dist/**)",
  egress: "Host (*.example.com)",
  model: "Provider/model (openai/*)",
};

/** Builds one rule from pickers and shows the sentence as it is built. */
export function RuleBuilder({ onAdd }: { onAdd: (effect: Effect, rule: string) => void }) {
  const [draft, setDraft] = useState<RuleDraft>(EMPTY_DRAFT);
  const [effect, setEffect] = useState<Effect>("deny");
  const rule = draftRule(draft);
  const set = (patch: Partial<RuleDraft>) => setDraft((d) => ({ ...d, ...patch }));
  const askable = ASKABLE.includes(draft.kind);
  const pair = draft.kind === "mcp" || draft.kind === "connector";
  return (
    <div className="space-y-3" data-testid="rule-builder">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="What happens">
          {(p) => (
            <Select {...p} value={effect} onChange={(e) => setEffect(e.target.value as Effect)}>
              <option value="deny">Never allowed</option>
              {askable && <option value="ask">A person decides</option>}
              <option value="allow">Allowed</option>
            </Select>
          )}
        </Field>
        <Field label="Which kind of call">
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
              {(Object.keys(KIND_LABEL) as RuleKind[]).map((k) => (
                <option key={k} value={k}>
                  {KIND_LABEL[k]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={TARGET_LABEL[draft.kind]}>{(p) => <Input {...p} value={draft.target} onChange={(e) => set({ target: e.target.value })} />}</Field>
        {pair && (
          <Field label={draft.kind === "mcp" ? "Tool (delete_* for a family)" : "Operation (sync, ...)"}>
            {(p) => <Input {...p} value={draft.name} onChange={(e) => set({ name: e.target.value })} />}
          </Field>
        )}
        {draft.kind === "connector" && (
          <>
            <Field label="Only when this argument ... (optional)">
              {(p) => <Input {...p} value={draft.argument} onChange={(e) => set({ argument: e.target.value })} />}
            </Field>
            <Field label="... matches (a * glob)">{(p) => <Input {...p} value={draft.pattern} onChange={(e) => set({ pattern: e.target.value })} />}</Field>
          </>
        )}
      </div>
      <p className="text-sm" data-testid="rule-preview" aria-live="polite">
        {rule ? (
          <>
            <span>{ruleSentence(effect, rule)}</span> <code className="text-xs text-ink-muted">{rule}</code>
          </>
        ) : (
          <span className="text-ink-muted">Fill in the fields: the sentence appears here.</span>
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
        Add this rule
      </Button>
    </div>
  );
}

const VERDICT: Record<Effect, { words: string; tone: "ok" | "warn" | "danger" }> = {
  allow: { words: "Allowed", tone: "ok" },
  ask: { words: "A person must approve", tone: "warn" },
  deny: { words: "Refused", tone: "danger" },
};

/** Try a call: the API's decision for one call, and what each level said. Nothing runs. */
export function TryCall({ org, project, agent, version }: { org: string; project: string; agent?: string; version?: number }) {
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
          setBad("Write the arguments as name=value, separated by commas.");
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
        <Field label="Which kind of call">
          {(p) => (
            <Select {...p} value={kind} onChange={(e) => setKind(e.target.value as RuleKind)}>
              {(Object.keys(KIND_LABEL) as RuleKind[]).map((k) => (
                <option key={k} value={k}>
                  {KIND_LABEL[k]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={TARGET_LABEL[kind].replace(/ \(.*/, "")}>{(p) => <Input {...p} value={target} onChange={(e) => setTarget(e.target.value)} />}</Field>
        {pair && <Field label={kind === "mcp" ? "Tool" : "Operation"}>{(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} />}</Field>}
        {kind === "connector" && (
          <Field label="Arguments (name=value, ...)" error={bad}>
            {(p) => <Input {...p} value={args} onChange={(e) => setArgs(e.target.value)} />}
          </Field>
        )}
      </div>
      <Button onClick={submit} disabled={!target.trim() || run.isPending}>
        Try this call
      </Button>
      {run.isError && <Alert tone="danger" title="The call could not be tried">{(run.error as Error).message}</Alert>}
      {answer && (
        <div className="space-y-2 rounded border border-line p-3" data-testid="try-answer">
          <p className="flex flex-wrap items-baseline gap-x-2 text-sm font-medium">
            <Badge tone={VERDICT[answer.effect].tone}>{VERDICT[answer.effect].words}</Badge>
            <span data-testid="try-sentence">{answer.sentence}</span>
          </p>
          <p className="text-xs text-ink-muted" data-testid="try-why">
            {answer.rule ? (
              <>
                Decided by <code>{answer.rule}</code>
              </>
            ) : (
              "No rule matched: the default decided"
            )}
            {answer.level ? ` at the ${LEVEL_WORDS[answer.level]} level` : ""}.
          </p>
          <ol className="space-y-0.5 text-xs" aria-label="What each level said">
            {answer.trail.map((v) => (
              <li key={v.level} data-testid={`trail-${v.level}`}>
                {LEVEL_WORDS[v.level]}: {VERDICT[v.effect].words.toLowerCase()}
                {v.rule ? ` (${v.rule})` : " (its default)"}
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
