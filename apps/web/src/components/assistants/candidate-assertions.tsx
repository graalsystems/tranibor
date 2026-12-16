// SPDX-License-Identifier: Apache-2.0
"use client";

import { MultiCombobox } from "@/components/pickers/combobox";
import { Field, Input, Textarea } from "@/components/ui";
import type { ConversationCandidate } from "@/lib/assistants-api";
import { useMessages, type MessageKey } from "@/lib/i18n";

/** What the suite will check on a candidate's answers, as a person writes it (ADR 0140). */
export interface AssertionsDraft {
  must_call: string[];
  must_not_call: string[];
  /** One phrase a line. */
  must_not_contain: string;
  min_words: string;
  max_words: string;
  /** The assertions without a field here (`call_order`, `must_cite`, a rule with a condition), as JSON. */
  others: string;
}
export const NO_ASSERTION: AssertionsDraft = {
  must_call: [], must_not_call: [], must_not_contain: "", min_words: "", max_words: "", others: "",
};

const WORDS = { min_words: 0, max_words: 1 } as const;

/** The assertions as the API reads them, or the message that says what to correct. */
export function assertionsOf(draft: AssertionsDraft): { value: Record<string, unknown> } | { error: MessageKey } {
  let others: unknown = {};
  if (draft.others.trim()) {
    try {
      others = JSON.parse(draft.others);
    } catch {
      return { error: "assistants.detail.notJson" };
    }
    if (typeof others !== "object" || others === null || Array.isArray(others))
      return { error: "assistants.detail.notJson" };
  }
  const length: Record<string, number> = {};
  for (const [key, least] of Object.entries(WORDS) as [keyof typeof WORDS, number][]) {
    const text = draft[key].trim();
    if (!text) continue;
    if (!/^\d+$/.test(text) || Number(text) < least) return { error: "assistants.detail.assert.notWords" };
    length[key] = Number(text);
  }
  const phrases = draft.must_not_contain.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const fields: Record<string, unknown> = {
    ...(draft.must_call.length ? { must_call: draft.must_call } : {}),
    ...(draft.must_not_call.length ? { must_not_call: draft.must_not_call } : {}),
    ...(phrases.length ? { must_not_contain: phrases } : {}),
    ...(Object.keys(length).length ? { length } : {}),
  };
  // Never one over the other in silence: the same assertion written twice is said.
  if (Object.keys(others as object).some((key) => key in fields)) return { error: "assistants.detail.assert.twice" };
  const value = { ...fields, ...(others as Record<string, unknown>) };
  return Object.keys(value).length > 0 ? { value } : { error: "assistants.detail.oneAssertion" };
}

const observedTools = (candidate: ConversationCandidate["candidate"]): string[] => {
  const calls = (candidate as { observed?: { tool_calls?: unknown } }).observed?.tool_calls;
  return Array.isArray(calls) ? [...new Set(calls.map(String))] : [];
};

export function AssertionFields({
  candidate,
  value,
  onChange,
}: {
  candidate: ConversationCandidate["candidate"];
  value: AssertionsDraft;
  onChange: (value: AssertionsDraft) => void;
}) {
  const { t } = useMessages();
  const set = (change: Partial<AssertionsDraft>) => onChange({ ...value, ...change });
  const tools = observedTools(candidate).map((tool) => ({ value: tool, label: tool }));
  return (
    <fieldset className="min-w-0 space-y-3">
      <legend className="text-sm font-medium">{t("assistants.detail.assertions")}</legend>
      <Field label={t("assistants.detail.assert.notContain")} hint={t("assistants.detail.assert.onePerLine")}>
        {(p) => (
          <Textarea
            {...p}
            rows={2}
            value={value.must_not_contain}
            onChange={(e) => set({ must_not_contain: e.target.value })}
          />
        )}
      </Field>
      {(
        [
          ["must_call", "assistants.detail.assert.call"],
          ["must_not_call", "assistants.detail.assert.notCall"],
        ] as const
      ).map(([key, label]) => (
        <Field key={key} label={t(label)} hint={t("assistants.detail.assert.toolHint")}>
          {(p) => (
            <MultiCombobox
              {...p}
              free
              value={value[key]}
              onChange={(chosen) => set({ [key]: chosen })}
              options={tools}
            />
          )}
        </Field>
      ))}
      <div className="flex flex-wrap gap-3">
        {(
          [
            ["min_words", "assistants.detail.assert.minWords"],
            ["max_words", "assistants.detail.assert.maxWords"],
          ] as const
        ).map(([key, label]) => (
          <Field key={key} label={t(label)}>
            {(p) => (
              <Input
                {...p}
                className="w-32"
                inputMode="numeric"
                value={value[key]}
                onChange={(e) => set({ [key]: e.target.value })}
              />
            )}
          </Field>
        ))}
      </div>
      <details>
        <summary className="cursor-pointer text-xs text-ink-muted">{t("assistants.detail.assert.others")}</summary>
        <Textarea
          aria-label={t("assistants.detail.assert.others")}
          className="mt-1 font-mono text-xs"
          rows={3}
          placeholder='{"call_order": [["ledger__list", "ledger__get"]]}'
          value={value.others}
          onChange={(e) => set({ others: e.target.value })}
        />
      </details>
    </fieldset>
  );
}

/** What happened: what the person asked, what was answered, why they were not satisfied; whole when it is not read. */
export function CandidateView({ candidate }: { candidate: ConversationCandidate["candidate"] }) {
  const { t } = useMessages();
  const { case: played, observed, comment } = candidate as {
    case?: { turns?: unknown };
    observed?: { answer?: unknown };
    comment?: unknown;
  };
  const turns = played && typeof played === "object" && Array.isArray(played.turns) ? played.turns.map(String) : null;
  const whole = (
    <pre className="overflow-x-auto text-xs" data-verbatim>
      {JSON.stringify(candidate, null, 2)}
    </pre>
  );
  if (!turns) return whole;
  const tools = observedTools(candidate);
  const lines: [MessageKey, string][] = [
    ["assistants.detail.candidate.asked", turns.join("\n")],
    ...(observed?.answer ? [["assistants.detail.candidate.answered", String(observed.answer)] as [MessageKey, string]] : []),
    ...(tools.length ? [["assistants.detail.candidate.tools", tools.join(", ")] as [MessageKey, string]] : []),
    ...(comment ? [["assistants.detail.candidate.comment", String(comment)] as [MessageKey, string]] : []),
  ];
  return (
    <dl className="space-y-2 text-sm">
      {lines.map(([label, text]) => (
        <div key={label}>
          <dt className="text-xs text-ink-muted">{t(label)}</dt>
          <dd className="break-words whitespace-pre-wrap" data-verbatim>{text}</dd>
        </div>
      ))}
    </dl>
  );
}
