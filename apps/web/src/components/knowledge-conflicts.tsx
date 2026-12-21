// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A knowledge base's conflicts (S88-08, S88-09, S88-11; ADR 0346 §7): the register, open first, each conflict
 * as its two sentences side by side with where they come from; curators dismiss or accept one with a reason,
 * and start an audit after reading what it would judge and cost. The card says what a conflict is not: a
 * verdict on which document is right.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Card, ErrorNote, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { KnowledgeAuditEstimate, KnowledgeBase, KnowledgeConflict } from "@/lib/types";

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

/** `.one` or `.many` of a counted message. */
function counted(t: Translate, key: string, count: number): string {
  return t(`${key}.${count === 1 ? "one" : "many"}` as MessageKey, { count });
}

/** The last audit, in one sentence. */
export function auditLine(audit: Record<string, unknown> | null | undefined, t: Translate): string {
  if (!audit) return t("partsA.knowledgeConflicts.never");
  if (audit.status === "running") return t("partsA.knowledgeConflicts.running");
  const pairs = Number(audit.pairs ?? 0);
  const left = Number(audit.left_out ?? 0);
  const found = Number(audit.conflicts ?? 0);
  const dropped = Number(audit.dropped ?? 0);
  const spent = Number(audit.spent_usd ?? 0);
  const head = audit.status === "over_budget" ? t("partsA.knowledgeConflicts.overBudget") : "";
  return (
    `${head}${counted(t, "partsA.knowledgeConflicts.pairs", pairs)}` +
    `${left ? t("partsA.knowledgeConflicts.leftOut", { count: left }) : ""}, ` +
    counted(t, "partsA.knowledgeConflicts.found", found) +
    `${dropped ? counted(t, "partsA.knowledgeConflicts.dropped", dropped) : ""}` +
    `${spent > 0 ? ` · $${spent.toFixed(2)}` : ""}.`
  );
}

function Side({ side }: { side: KnowledgeConflict["a"] }) {
  const { t } = useMessages();
  return (
    <div className="space-y-1 rounded border border-line p-2">
      <p className="font-mono text-xs text-ink-muted">
        {side.filename}
        {side.section ? ` § ${side.section}` : ""}
        {side.document_id ? "" : t("partsA.knowledgeConflicts.leftBase")}
      </p>
      <blockquote className="text-sm">“{side.quote}”</blockquote>
    </div>
  );
}

function Conflict({
  conflict,
  canDecide,
  onDecide,
}: {
  conflict: KnowledgeConflict;
  canDecide: boolean;
  onDecide: (state: "dismissed" | "accepted", reason: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const [reason, setReason] = useState("");
  return (
    <li data-testid={`conflict-${conflict.id}`} className="space-y-2 rounded border border-line p-3">
      <p className="flex flex-wrap items-baseline gap-2">
        <span className="font-medium">{conflict.subject || t("partsA.knowledgeConflicts.untitled")}</span>
        <span className="text-xs text-ink-muted">
          {t(`partsA.knowledgeConflicts.verdict.${conflict.verdict}` as MessageKey)} ·{" "}
          {t(`partsA.knowledgeConflicts.state.${conflict.state}` as MessageKey)}
        </span>
      </p>
      <div className="grid gap-2 md:grid-cols-2">
        <Side side={conflict.a} />
        <Side side={conflict.b} />
      </div>
      {conflict.reason && <p className="text-xs text-ink-muted">{conflict.reason}</p>}
      {conflict.state !== "open" && conflict.decision_reason && (
        <p className="text-xs text-ink-muted">
          {conflict.decided_by}: {conflict.decision_reason}
        </p>
      )}
      {conflict.state === "open" && canDecide && (
        <div className="flex flex-wrap items-center gap-2">
          <input
            aria-label={t("partsA.knowledgeConflicts.reasonLabel")}
            className="min-w-48 flex-1 rounded border border-line px-2 py-1 text-sm"
            placeholder={t("partsA.knowledgeConflicts.reasonPlaceholder")}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <button
            type="button"
            className={buttonClasses("secondary", "sm")}
            disabled={reason.trim().length < 3}
            onClick={() => void onDecide("dismissed", reason)}
          >
            {t("partsA.knowledgeConflicts.dismiss")}
          </button>
          <button
            type="button"
            className={buttonClasses("secondary", "sm")}
            disabled={reason.trim().length < 3}
            onClick={() => void onDecide("accepted", reason)}
          >
            {t("partsA.knowledgeConflicts.accept")}
          </button>
        </div>
      )}
    </li>
  );
}

export function KnowledgeConflictsCard({
  org,
  slug,
  base,
  canEdit,
  onChanged,
}: {
  org: string;
  slug: string;
  base: KnowledgeBase;
  canEdit: boolean;
  onChanged: () => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [estimate, setEstimate] = useState<KnowledgeAuditEstimate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const page = useQuery({
    queryKey: ["knowledge-conflicts", org, slug, base.audit?.at, base.audit?.status],
    queryFn: () => api.listKnowledgeConflicts(org, slug),
    enabled: Boolean(base.indexed),
  });
  async function act(gesture: () => Promise<unknown>) {
    setError(null);
    try {
      await gesture();
      await client.invalidateQueries({ queryKey: ["knowledge-conflicts", org, slug] });
      onChanged();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("partsA.knowledgeConflicts.refused"));
    }
  }
  const counts = page.data?.counts ?? {};
  return (
    <Card title={t("partsA.knowledgeConflicts.title")}>
      <div className="space-y-3 text-sm" data-testid="knowledge-conflicts">
        <p className="text-xs text-ink-muted">{t("partsA.knowledgeConflicts.intro")}</p>
        {!base.indexed ? (
          <p data-testid="conflicts-not-indexed">{t("partsA.knowledgeConflicts.notIndexed")}</p>
        ) : (
          <>
            <p data-testid="audit-line">{auditLine(base.audit, t)}</p>
            {canEdit && base.audit?.status !== "running" && (
              <div className="flex flex-wrap items-center gap-2">
                {!estimate ? (
                  <button
                    type="button"
                    className={buttonClasses("secondary", "sm")}
                    onClick={() => void act(async () => setEstimate(await api.estimateKnowledgeAudit(org, slug)))}
                  >
                    {t("partsA.knowledgeConflicts.audit")}
                  </button>
                ) : (
                  <>
                    <span data-testid="audit-estimate">
                      {t("partsA.knowledgeConflicts.estimate", { pairs: estimate.pairs, calls: estimate.calls })}
                      {estimate.price_usd != null
                        ? t("partsA.knowledgeConflicts.estimate.price", { price: estimate.price_usd.toFixed(2) })
                        : t("partsA.knowledgeConflicts.estimate.unpriced")}
                      {estimate.left_out
                        ? t("partsA.knowledgeConflicts.estimate.leftOut", { count: estimate.left_out })
                        : ""}
                      .
                    </span>
                    <button
                      type="button"
                      className={buttonClasses("primary", "sm")}
                      onClick={() =>
                        void act(async () => {
                          await api.startKnowledgeAudit(org, slug);
                          setEstimate(null);
                        })
                      }
                    >
                      {t("partsA.knowledgeConflicts.start")}
                    </button>
                  </>
                )}
              </div>
            )}
            {canEdit && (
              <label className="flex items-center gap-2 text-xs">
                <input
                  type="checkbox"
                  aria-label={t("partsA.knowledgeConflicts.afterSyncLabel")}
                  checked={Boolean(base.audit_after_sync)}
                  onChange={(e) =>
                    void act(() => api.updateKnowledgeBase(org, slug, { audit_after_sync: e.target.checked }))
                  }
                />
                {t("partsA.knowledgeConflicts.afterSync")}
              </label>
            )}
            {page.data && (
              <p className="text-xs text-ink-muted" data-testid="conflict-counts">
                {t("partsA.knowledgeConflicts.counts", {
                  open: counts.open ?? 0,
                  dismissed: counts.dismissed ?? 0,
                  accepted: counts.accepted ?? 0,
                  resolved: counts.resolved ?? 0,
                })}
                {page.data.precision != null
                  ? t("partsA.knowledgeConflicts.confirmed", { pct: Math.round(page.data.precision * 100) })
                  : ""}
              </p>
            )}
            <ul className="space-y-2">
              {(page.data?.items ?? []).map((conflict) => (
                <Conflict
                  key={conflict.id}
                  conflict={conflict}
                  canDecide={canEdit}
                  onDecide={(state, reason) =>
                    act(() => api.decideKnowledgeConflict(org, slug, conflict.id, { state, reason }))
                  }
                />
              ))}
            </ul>
          </>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}
