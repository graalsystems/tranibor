// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { use } from "react";
import {
  ApprovalReason,
  ApprovalRule,
  ArgumentChange,
  ChangeConfirmation,
  RejectionReason,
} from "@/components/actions/approval-record";
import { DecisionDAction } from "@/components/actions/decision";
import { ImportedBadge } from "@/components/imported-badge";
import { InDoubt } from "@/components/actions/in-doubt";
import {
  SettleInDoubt,
  Settled,
  settlementOf,
} from "@/components/actions/settle";
import { WaitsForItsDate } from "@/components/actions/send-at";
import { Sent } from "@/components/actions/sent";
import { NOTHING_UNDOES_IT, Status, propose } from "@/components/actions/status";
import { MarkdownView } from "@/components/markdown-view";
import { Card, Empty, ErrorNote, Heading } from "@/components/ui";
import { api } from "@/lib/api";
import { dayAndTime, relative, shortDate } from "@/lib/format";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/** What an effect does, by name: the operation it calls rather than `connector.call`. */
function effectName(spec: { effect?: unknown; with?: unknown }): string {
  const call = (spec.with ?? {}) as { connector?: unknown; operation?: unknown };
  return spec.effect === "connector.call" && call.connector && call.operation
    ? `${String(call.connector)} / ${String(call.operation)}`
    : String(spec.effect);
}

/**
 * A governed action: why a person decides it, what it will do, who decided on it (with a rejection's reason and
 * an approver's changed arguments), and the log of its effects key by key.
 */
export default function ActionPage({
  params,
}: {
  params: Promise<{ slug: string; id: string }>;
}) {
  const { slug, id } = use(params);
  const { t } = useMessages();
  const action = useQuery({
    queryKey: ["action", slug, id],
    queryFn: () => api.projectAction(slug, id),
  });
  if (action.error) return <ErrorNote>{String(action.error)}</ErrorNote>;
  if (!action.data) return <Empty>{t("project.action.reading")}</Empty>;
  const a = action.data;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-3">
        <Link
          href={`/p/${slug}/actions`}
          className="text-sm text-ink-muted hover:underline"
        >
          {t("project.action.actions")}
        </Link>
        <span aria-hidden className="text-ink-muted">
          /
        </span>
        <Heading as="h2" size="lg" data-verbatim>
          {a.title}
        </Heading>
        <Status statut={a.status} />
        <ImportedBadge imported={a.imported} />
      </div>
      {a.imported ? (
        <p className="text-sm text-ink-muted" data-testid="imported-action">
          {t("project.action.imported")}
        </p>
      ) : null}
      <p className="text-sm text-ink-muted">
        {rich(t("project.action.proposedBy"), {
          kind: <span data-verbatim>{a.kind}</span>,
          who: propose(a.proposed_by, t),
        })}
        {a.created_at ? ` · ${relative(a.created_at)}` : ""}
      </p>
      {a.justification ? (
        <div data-testid="justification" data-verbatim>
          <MarkdownView text={a.justification} />
        </div>
      ) : null}
      <ApprovalReason action={a} />
      <InDoubt action={a} />
      {(a.status === "in_doubt" || settlementOf(a)) && (
        <Card title={t("project.action.found")}>
          <SettleInDoubt projet={slug} action={a} />
          <Settled action={a} />
        </Card>
      )}
      <Card title={t("project.action.decision")}>
        <RejectionReason action={a} />
        <WaitsForItsDate projet={slug} action={a} />
        {a.status === "pending_approval" ? (
          <DecisionDAction projet={slug} action={a} />
        ) : (a.decisions ?? []).length === 0 ? (
          <p className="text-sm text-ink-muted">
            {t("project.action.noDecision")}
          </p>
        ) : null}
        {(a.decisions ?? []).length > 0 && (
          <ul className="mt-2 space-y-1 text-sm" data-testid="decisions">
            {(a.decisions ?? []).map((d, index) => (
              <li key={index}>
                {rich(t("project.action.decisionBy"), {
                  decision: <strong>{String(d.decision)}</strong>,
                  by: String(d.by),
                })}
                {d.at ? ` · ${shortDate(String(d.at))}` : ""}
                {d.reason ? ` — ${String(d.reason)}` : ""}
                {d.send_at ? ` · ${t("workflow.action.askedFor", { date: dayAndTime(String(d.send_at)) })}` : ""}
                {typeof d.auth_age_seconds === "number" ? (
                  <span className="text-xs text-ink-muted">
                    {" "}
                    {t("project.action.signedIn", {
                      minutes: Math.round(d.auth_age_seconds / 60),
                    })}
                  </span>
                ) : null}
                <ArgumentChange decision={d} index={index} />
              </li>
            ))}
          </ul>
        )}
        <ChangeConfirmation action={a} />
        {a.approval?.approvers ? <ApprovalRule action={a} /> : null}
      </Card>
      <Card title={t("project.action.effects")}>
        <ol className="space-y-2 text-sm">
          {(a.effects ?? []).map((spec, position) => {
            const recorded = (a.journal ?? []).find(
              (e) => e.position === position,
            );
            const leftAsItIs =
              recorded?.status === "compensation_failed" && recorded.error === NOTHING_UNDOES_IT;
            return (
              <li
                key={position}
                className="border-t border-line pt-2"
                data-testid={`effect-${position}`}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <code>{effectName(spec)}</code>
                  {recorded ? (
                    <Status statut={leftAsItIs ? "left_as_is" : recorded.status} />
                  ) : (
                    <span className="text-xs text-ink-muted">
                      {t("project.action.notStarted")}
                    </span>
                  )}
                  {recorded && (
                    <span className="text-xs text-ink-muted">
                      {t("project.action.key", {
                        key: recorded.key,
                        attempts: recorded.attempts ?? "",
                      })}
                    </span>
                  )}
                </div>
                <Sent action={a} position={position} />
                {spec.compensate ? (
                  <p className="text-xs text-ink-muted">
                    {t("project.action.undoneBy", {
                      effect: String(
                        (spec.compensate as { effect?: string }).effect,
                      ),
                    })}
                  </p>
                ) : null}
                {leftAsItIs ? (
                  <p className="text-xs text-ink-muted">{t("project.action.nothingUndoesIt")}</p>
                ) : recorded?.error ? (
                  <p className="text-xs text-danger-text">{recorded.error}</p>
                ) : null}
              </li>
            );
          })}
        </ol>
        {a.error && <ErrorNote>{a.error}</ErrorNote>}
      </Card>
    </div>
  );
}
