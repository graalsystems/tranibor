// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { Alert, Badge, Button, Select } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { ConnectorOperation, OperationPatch } from "@/lib/types";

type OperationEffect = NonNullable<ConnectorOperation["effects"]>[number];

/** What an operation does beyond `access` (ADR 0253 §1). */
export const EFFECTS = ["destructive", "external", "exports_data"] as const;
export type Effect = (typeof EFFECTS)[number];
/** Only a write removes something or reaches someone outside (ADR 0253 §1). */
const WRITE_ONLY: ReadonlySet<string> = new Set(["destructive", "external"]);
const EFFECT_LABEL: Record<Effect, MessageKey> = {
  destructive: "admin.connectors.effect.destructive",
  external: "admin.connectors.effect.external",
  exports_data: "admin.connectors.effect.exportsData",
};
const PART_LABEL: Record<string, MessageKey> = {
  inputSchema: "admin.connectors.drift.part.inputSchema",
  description: "admin.connectors.drift.part.description",
  title: "admin.connectors.drift.part.title",
  annotations: "admin.connectors.drift.part.annotations",
  access: "admin.connectors.drift.part.access",
  effects: "admin.connectors.drift.part.effects",
};

/** An effect's word in the rendered locale, or the API's word for one the console does not know. */
export function effectLabel(effect: string, t: (key: MessageKey) => string): string {
  return effect in EFFECT_LABEL ? t(EFFECT_LABEL[effect as Effect]) : effect;
}

/**
 * The policy the console suggests when a person opens an operation (ADR 0253 §5): `approval` for a write that
 * is destructive, external or exports data, `allowed` otherwise. A default in a form, never a rule.
 */
export function suggestedPolicy(operation: Pick<ConnectorOperation, "access" | "effects">): "allowed" | "approval" {
  return operation.access === "write" && (operation.effects ?? []).length > 0 ? "approval" : "allowed";
}

/** The operation's effects, one badge each; nothing when it has none. */
export function EffectBadges({ name, effects }: { name: string; effects: readonly string[] | undefined }) {
  const { t } = useMessages();
  if (!effects || effects.length === 0) return null;
  return (
    <span className="inline-flex flex-wrap gap-1" data-testid={`effects-${name}`}>
      {effects.map((effect) => (
        <Badge key={effect} tone={effect === "destructive" ? "danger" : "warn"}>
          {effectLabel(effect, t)}
        </Badge>
      ))}
    </span>
  );
}

const sameSet = (a: readonly string[] | undefined, b: readonly string[] | undefined) =>
  [...(a ?? [])].sort().join(",") === [...(b ?? [])].sort().join(",");

/**
 * The organisation's classification of an operation and the server's suggestion beside it (ADR 0253 §2-3):
 * what the server's hints said, who set what is in force, and a form to confirm or correct it. The API
 * enforces the floors (a declared effect, a write a plugin declares) and asks for a fresh authentication to
 * turn a write into a read; the form only offers what a person may write.
 */
export function Classification({
  connector,
  operation,
  onChange,
}: {
  connector: string;
  operation: ConnectorOperation;
  onChange: (body: OperationPatch) => Promise<void>;
}) {
  const { t } = useMessages();
  const [access, setAccess] = useState<"read" | "write">(operation.access);
  const [effects, setEffects] = useState<OperationEffect[]>([...(operation.effects ?? [])]);
  const kept = access === "read" ? effects.filter((effect) => !WRITE_ONLY.has(effect)) : effects;
  const unchanged = access === operation.access && sameSet(kept, operation.effects);
  const id = `classification-${connector}-${operation.name}`;
  const hinted = operation.hinted_access;
  const differs = hinted != null && (hinted !== operation.access || !sameSet(operation.hinted_effects, operation.effects));
  const none = t("admin.connectors.classification.noEffect");
  return (
    <form
      className="space-y-2 sm:col-span-3"
      aria-labelledby={`${id}-title`}
      data-testid={id}
      onSubmit={(event) => {
        event.preventDefault();
        void onChange({ access, effects: kept });
      }}
    >
      <p id={`${id}-title`} className="text-xs font-medium">
        {t("admin.connectors.classification.of", { name: operation.name })}
      </p>
      <p className="text-xs text-ink-muted" data-testid={`suggestion-of-${operation.name}`}>
        {hinted == null
          ? t("admin.connectors.classification.noHint")
          : t("admin.connectors.classification.serverSuggests", {
              access: hinted,
              effects: (operation.hinted_effects ?? []).map((effect) => effectLabel(effect, t)).join(", ") || none,
            })}{" "}
        {t(
          operation.access_set_by_person
            ? "admin.connectors.classification.setByPerson"
            : "admin.connectors.classification.fromHints",
        )}
        {differs && (
          <>
            {" "}
            <Badge tone="accent">{t("admin.connectors.classification.differs")}</Badge>
          </>
        )}
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-1 text-xs">
          <span className="text-ink-muted">{t("admin.connectors.classification.access")}</span>
          <Select
            className="w-auto"
            aria-label={t("admin.connectors.classification.accessOf", { name: operation.name })}
            value={access}
            onChange={(event) => setAccess(event.target.value as "read" | "write")}
          >
            <option value="read">read</option>
            <option value="write">write</option>
          </Select>
        </label>
        {EFFECTS.map((effect) => (
          <label key={effect} className="flex items-center gap-1 text-xs">
            <input
              type="checkbox"
              checked={kept.includes(effect)}
              disabled={access === "read" && WRITE_ONLY.has(effect)}
              onChange={(event) =>
                setEffects(event.target.checked ? [...effects, effect] : effects.filter((e) => e !== effect))
              }
            />
            {t(EFFECT_LABEL[effect])}
          </label>
        ))}
        <Button size="sm" type="submit" disabled={unchanged}>
          {t("admin.connectors.panel.set")}
        </Button>
      </div>
      {operation.access === "write" && access === "read" && (
        <p className="text-xs text-ink-muted">{t("admin.connectors.classification.toReadStepUp")}</p>
      )}
    </form>
  );
}

const asText = (value: unknown): string =>
  value == null ? "—" : typeof value === "string" ? value : JSON.stringify(value, null, 2);

/**
 * A tool whose server changed its definition (ADR 0254 §3): the operation is closed, the definition in force is
 * what agents still read, and the held one waits for a person. Shows which parts changed, each part's text in
 * force beside the held one, the constraint's arguments the new schema drops, and the acceptance, which names
 * the held digest and keeps the operation closed: opening it is a separate gesture.
 */
export function HeldDefinitionReview({
  operation,
  onAccept,
}: {
  operation: ConnectorOperation;
  onAccept: (body: OperationPatch) => Promise<void>;
}) {
  const { t } = useMessages();
  const [busy, setBusy] = useState(false);
  const held = operation.pending_definition;
  if (!held) return null;
  const inForce: Record<string, unknown> = operation.definition ?? {
    inputSchema: operation.input_schema,
    description: operation.description,
  };
  const next: Record<string, unknown> = held.definition ?? {};
  const changed = held.changed ?? [];
  const orphaned = held.orphaned_arguments ?? [];
  const textual = changed.filter((part) => ["inputSchema", "description", "title", "annotations"].includes(part));
  return (
    <div className="mt-2" data-testid={`drift-${operation.name}`}>
      <Alert tone="warn" title={t("admin.connectors.drift.title")}>
        <p>
          {t("admin.connectors.drift.changed", {
            parts: changed.map((part) => (part in PART_LABEL ? t(PART_LABEL[part]!) : part)).join(", ") || "—",
          })}
        </p>
        <p>{t("admin.connectors.drift.closed")}</p>
        {textual.map((part) => (
          <div key={part} className="mt-2 grid gap-2 sm:grid-cols-2" data-testid={`drift-${operation.name}-${part}`}>
            <div>
              <p className="text-xs font-medium text-ink">
                {t("admin.connectors.drift.inForce", { part: t(PART_LABEL[part]!) })}
              </p>
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded border border-line bg-surface p-2 text-xs" data-verbatim>
                {asText(inForce[part])}
              </pre>
            </div>
            <div>
              <p className="text-xs font-medium text-ink">
                {t("admin.connectors.drift.held", { part: t(PART_LABEL[part]!) })}
              </p>
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded border border-line bg-surface p-2 text-xs" data-verbatim>
                {asText(next[part])}
              </pre>
            </div>
          </div>
        ))}
        {(changed.includes("access") || changed.includes("effects")) && (
          <p className="mt-2" data-testid={`drift-${operation.name}-classification`}>
            {t("admin.connectors.drift.classification", {
              before: [operation.access, ...(operation.effects ?? []).map((e) => effectLabel(e, t))].join(", "),
              after: [held.access, ...(held.effects ?? []).map((e) => effectLabel(e, t))].join(", "),
            })}{" "}
            {operation.access_set_by_person ? t("admin.connectors.drift.personKeeps") : ""}
          </p>
        )}
        {orphaned.length > 0 && (
          <p className="mt-2 text-danger-text" data-testid={`drift-${operation.name}-orphaned`}>
            {t("admin.connectors.drift.orphaned", { names: orphaned.join(", ") })}
          </p>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            tone="primary"
            disabled={busy || orphaned.length > 0}
            onClick={() => {
              setBusy(true);
              void onAccept({ definition_digest: held.definition_digest }).finally(() => setBusy(false));
            }}
          >
            {t("admin.connectors.drift.accept")}
          </Button>
          <span className="text-xs">{t("admin.connectors.drift.acceptKeepsClosed")}</span>
        </div>
      </Alert>
    </div>
  );
}
