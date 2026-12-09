// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { Button, Textarea } from "@/components/ui";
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

/**
 * An approval condition (ADR 0250): a JSON Schema over a call's arguments; a call that satisfies it asks a
 * person before it runs, whatever the policy says. Shown as the arguments it reads, then the schema itself,
 * as written: the console never paraphrases a rule it does not evaluate.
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
  const read = argumentsRead(condition);
  return (
    <div className="space-y-1 text-xs" data-testid={testId}>
      <p>
        <span className="font-medium">
          {t("admin.connectors.condition.asksWhen", { level: levelName(level, t) })}
        </span>
        {read.length > 0 && (
          <span className="text-ink-muted"> {t("admin.connectors.condition.reads", { names: read.join(", ") })}</span>
        )}
      </p>
      <pre className="max-h-48 overflow-auto rounded border border-line bg-surface p-2 text-xs" data-verbatim>
        {JSON.stringify(condition, null, 2)}
      </pre>
    </div>
  );
}

/** A condition, or a call's arguments, as written: a JSON object, else null (the button stays closed). */
export function parsedJsonObject(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

/**
 * Writes one level's approval condition (ADR 0250 §3), as JSON. The API refuses what it cannot read (an invalid
 * schema, a `$ref`, an argument the operation does not declare, a level that already asks a person) and says
 * why; the editor only keeps its button closed until the text is a JSON object that differs from what is in
 * force. The help says the rule that surprises: a property the call omits satisfies `properties`.
 */
export function ConditionEditor({
  id,
  name,
  current,
  onSave,
}: {
  id: string;
  name: string;
  current: Record<string, unknown> | null | undefined;
  onSave: (condition: Record<string, unknown> | null) => Promise<void>;
}) {
  const { t } = useMessages();
  const written = current ? JSON.stringify(current, null, 2) : "";
  const [text, setText] = useState(written);
  const [busy, setBusy] = useState(false);
  const parsed = parsedJsonObject(text);
  const unchanged = parsed != null && JSON.stringify(parsed) === JSON.stringify(current ?? null);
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
      className="space-y-1"
      data-testid={id}
      onSubmit={(event) => {
        event.preventDefault();
        if (parsed) void save(parsed);
      }}
    >
      <label className="block text-xs text-ink-muted" htmlFor={`${id}-text`}>
        {t("admin.connectors.condition.editOf", { name })}
      </label>
      <Textarea
        id={`${id}-text`}
        className="w-full font-mono text-xs"
        rows={4}
        placeholder='{"properties": {"amount": {"minimum": 1000}}}'
        aria-invalid={text.trim() !== "" && parsed === null}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <p className="text-xs text-ink-muted">{t("admin.connectors.condition.help")}</p>
      <div className="flex gap-2">
        <Button size="sm" type="submit" disabled={busy || parsed === null || unchanged}>
          {t("admin.connectors.panel.set")}
        </Button>
        {current && (
          <Button size="sm" disabled={busy} onClick={() => void save(null).then(() => setText(""))}>
            {t("admin.connectors.condition.clear")}
          </Button>
        )}
      </div>
    </form>
  );
}
