// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { PolicyCeilingForm } from "@/components/admin/policy-ceiling-form";
import { Card, ErrorNote, Textarea, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const message = (cause: unknown, t: Translate) =>
  cause instanceof Error ? cause.message : t("admin.policyCeiling.refused");
const english: Translate = (key, values) => translate("en", key, values);

/** The JSON a person types, or `null` to remove the ceiling; an error message when it is not JSON. */
export function parseCeiling(
  text: string,
  t: Translate = english,
): { ceiling: Record<string, unknown> | null } | { error: string } {
  if (!text.trim()) return { ceiling: null };
  try {
    const value: unknown = JSON.parse(text);
    if (value === null || typeof value !== "object" || Array.isArray(value))
      return { error: t("admin.policyCeiling.notObject") };
    return { ceiling: value as Record<string, unknown> };
  } catch (cause) {
    return {
      error:
        cause instanceof Error
          ? cause.message
          : t("admin.policyCeiling.notJson"),
    };
  }
}

/**
 * The organisation's policy ceiling (S27-05): caps every project policy stays under — budgets, turns,
 * minutes, attempts, tool calls, scope sizes. A project policy above it is refused when saved; one
 * saved before runs clamped, and its page says what was clamped. S42-08: a structured form
 * ({@link PolicyCeilingForm}); the raw JSON stays under "Advanced".
 */
export function PolicyCeilingCard({
  org,
  canEdit,
}: {
  org: string;
  canEdit: boolean;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const ceiling = useQuery({
    queryKey: ["policy-ceiling", org],
    queryFn: () => api.policyCeiling(org),
  });
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const shown =
    text ??
    (ceiling.data?.ceiling
      ? JSON.stringify(ceiling.data.ceiling, null, 2)
      : "");
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["policy-ceiling", org] });
  async function saveRaw() {
    setSaved(false);
    setError(null);
    const parsed = parseCeiling(shown, t);
    if ("error" in parsed) return setError(parsed.error);
    try {
      await api.putPolicyCeiling(org, parsed.ceiling);
      setText(null);
      await refresh();
    } catch (cause) {
      setError(message(cause, t));
    }
  }
  // Nothing to edit until the stored ceiling is read: what is typed before would be lost when it arrives,
  // and the raw text, still empty, would remove the ceiling if it were saved.
  if (!ceiling.data)
    return (
      <Card title={t("admin.policyCeiling.title")} id="policy-ceiling">
        {ceiling.isError ? (
          <ErrorNote>{message(ceiling.error, t)}</ErrorNote>
        ) : (
          <p className="text-sm text-ink-muted">{t("admin.common.loading")}</p>
        )}
      </Card>
    );
  return (
    <Card title={t("admin.policyCeiling.title")} id="policy-ceiling">
      <div className="space-y-3 text-sm">
        {/* Keyed by the stored ceiling: a save, or another card's, resets the form to what is stored. */}
        <PolicyCeilingForm
          key={`${ceiling.data.updated_at ?? ""}|${JSON.stringify(ceiling.data.ceiling ?? null)}`}
          org={org}
          stored={ceiling.data.ceiling}
          canEdit={canEdit}
          saved={saved}
          onSaved={async () => {
            setSaved(true);
            await refresh();
          }}
          onEdited={() => setSaved(false)}
        />
        {ceiling.data.updated_by && (
          <p className="text-xs text-ink-muted">
            {ceiling.data.updated_at
              ? t("admin.policyCeiling.setByOn", {
                  who: ceiling.data.updated_by,
                  date: ceiling.data.updated_at.slice(0, 10),
                })
              : t("admin.policyCeiling.setBy", {
                  who: ceiling.data.updated_by,
                })}
          </p>
        )}
        <details className="rounded border border-line px-3 py-2">
          <summary className="cursor-pointer text-xs font-medium">
            {t("admin.policyCeiling.advanced")}
          </summary>
          <div className="mt-2 space-y-2">
            <p className="text-xs text-ink-muted">
              {t("admin.policyCeiling.rawIntro")}{" "}
              <code>
                {
                  '{"budgets": {"ticket_usd": {"M": 20}, "max_turns": {"default": 60}}, "attempts": {"default_max": 2}}'
                }
              </code>
            </p>
            <Textarea
              aria-label={t("admin.policyCeiling.title")}
              rows={8}
              value={shown}
              readOnly={!canEdit}
              onChange={(e) => setText(e.target.value)}
            />
            {canEdit && (
              <button
                type="button"
                className={buttonClasses("secondary", "sm")}
                onClick={() => void saveRaw()}
              >
                {t("admin.policyCeiling.saveRaw")}
              </button>
            )}
            {error && <ErrorNote>{error}</ErrorNote>}
          </div>
        </details>
      </div>
    </Card>
  );
}
