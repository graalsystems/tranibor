// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A knowledge base's conflicts (S88-08, S88-09, S88-11; ADR 0246 §7): the register, open first, each conflict
 * as its two sentences side by side with where they come from; curators dismiss or accept one with a reason,
 * and start an audit after reading what it would judge and cost. The card says what a conflict is not: a
 * verdict on which document is right.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Card, ErrorNote, buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import type { KnowledgeAuditEstimate, KnowledgeBase, KnowledgeConflict } from "@/lib/types";

/** The last audit, in one sentence. */
export function auditLine(audit: Record<string, unknown> | null | undefined): string {
  if (!audit) return "Never audited.";
  if (audit.status === "running") return "Auditing…";
  const pairs = Number(audit.pairs ?? 0);
  const left = Number(audit.left_out ?? 0);
  const found = Number(audit.conflicts ?? 0);
  const dropped = Number(audit.dropped ?? 0);
  const spent = Number(audit.spent_usd ?? 0);
  const head = audit.status === "over_budget" ? "Stopped at its budget: " : "";
  return (
    `${head}${pairs} pair${pairs === 1 ? "" : "s"} judged${left ? ` (${left} left out)` : ""}, ` +
    `${found} conflict${found === 1 ? "" : "s"}` +
    `${dropped ? `, ${dropped} verdict${dropped === 1 ? "" : "s"} dropped` : ""}` +
    `${spent > 0 ? ` · $${spent.toFixed(2)}` : ""}.`
  );
}

function Side({ side }: { side: KnowledgeConflict["a"] }) {
  return (
    <div className="space-y-1 rounded border border-line p-2">
      <p className="font-mono text-xs text-ink-muted">
        {side.filename}
        {side.section ? ` § ${side.section}` : ""}
        {side.document_id ? "" : " (left the base)"}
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
  const [reason, setReason] = useState("");
  return (
    <li data-testid={`conflict-${conflict.id}`} className="space-y-2 rounded border border-line p-3">
      <p className="flex flex-wrap items-baseline gap-2">
        <span className="font-medium">{conflict.subject || "Conflict"}</span>
        <span className="text-xs text-ink-muted">
          {conflict.verdict} · {conflict.state}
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
            aria-label="reason"
            className="min-w-48 flex-1 rounded border border-line px-2 py-1 text-sm"
            placeholder="Why (required)"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <button
            type="button"
            className={buttonClasses("secondary", "sm")}
            disabled={reason.trim().length < 3}
            onClick={() => void onDecide("dismissed", reason)}
          >
            Not a conflict
          </button>
          <button
            type="button"
            className={buttonClasses("secondary", "sm")}
            disabled={reason.trim().length < 3}
            onClick={() => void onDecide("accepted", reason)}
          >
            Both stand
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
      setError(cause instanceof Error ? cause.message : "Refused");
    }
  }
  const counts = page.data?.counts ?? {};
  return (
    <Card title="Conflicts">
      <div className="space-y-3 text-sm" data-testid="knowledge-conflicts">
        <p className="text-xs text-ink-muted">
          Passages of this base that a model found incompatible, each with its exact sentence. A conflict is not a
          verdict on which document is right: fix the source, or say why both stand.
        </p>
        {!base.indexed ? (
          <p data-testid="conflicts-not-indexed">Index this base to audit it.</p>
        ) : (
          <>
            <p data-testid="audit-line">{auditLine(base.audit)}</p>
            {canEdit && base.audit?.status !== "running" && (
              <div className="flex flex-wrap items-center gap-2">
                {!estimate ? (
                  <button
                    type="button"
                    className={buttonClasses("secondary", "sm")}
                    onClick={() => void act(async () => setEstimate(await api.estimateKnowledgeAudit(org, slug)))}
                  >
                    Audit…
                  </button>
                ) : (
                  <>
                    <span data-testid="audit-estimate">
                      {estimate.pairs} pairs, {estimate.calls} new judgements
                      {estimate.price_usd != null ? `, about $${estimate.price_usd.toFixed(2)}` : ", not priced"}
                      {estimate.left_out ? `; ${estimate.left_out} pairs left out` : ""}.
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
                      Start the audit
                    </button>
                  </>
                )}
              </div>
            )}
            {canEdit && (
              <label className="flex items-center gap-2 text-xs">
                <input
                  type="checkbox"
                  aria-label="audit after each sync"
                  checked={Boolean(base.audit_after_sync)}
                  onChange={(e) =>
                    void act(() => api.updateKnowledgeBase(org, slug, { audit_after_sync: e.target.checked }))
                  }
                />
                Audit again after each sync that changes the base (only the changed pairs are judged, under the
                same budget).
              </label>
            )}
            {page.data && (
              <p className="text-xs text-ink-muted" data-testid="conflict-counts">
                {counts.open ?? 0} open · {counts.dismissed ?? 0} dismissed · {counts.accepted ?? 0} accepted ·{" "}
                {counts.resolved ?? 0} resolved
                {page.data.precision != null ? ` · ${Math.round(page.data.precision * 100)} % confirmed` : ""}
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
