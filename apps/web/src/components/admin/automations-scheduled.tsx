// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import type { Automations } from "@/components/admin/automations";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Badge, Button, Card, ErrorNote, Textarea, type Tone } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { nextCursor } from "@/lib/paging";
import { describeSchedule, runDate } from "@/lib/schedule";
import type { OrgAutomation } from "@/lib/types";

const STATE_TONE: Record<OrgAutomation["state"], Tone> = {
  on: "ok",
  off: "neutral",
  stopped: "warn",
  suspended: "danger",
};

const ownerName = (automation: OrgAutomation) => automation.owner.display_name || automation.owner.email;

/**
 * The scheduled automations of every member (ADR 0356 §4): who, when, which operations, in what state, and the
 * gestures that suspend and resume one. Never the artifact's name, request, script, values or figures: the API
 * sends none, they are its owner's.
 */
export function ScheduledAutomationsCard({ org, automations }: { org: string; automations: Automations }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const pages = useInfiniteQuery({
    queryKey: ["org-automations", org],
    queryFn: ({ pageParam }) => api.orgAutomations(org, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    retry: false,
  });
  const [suspending, setSuspending] = useState<OrgAutomation | null>(null);
  const [reason, setReason] = useState("");
  const rows = pages.data?.pages.flatMap((page) => page.items) ?? [];
  const forbidden = pages.error instanceof ApiError && pages.error.status === 403;
  const refresh = () => client.invalidateQueries({ queryKey: ["org-automations", org] });

  return (
    <Card title={t("admin.automationsPage.listTitle")}>
      <div className="space-y-3 text-sm" data-testid="org-scheduled-automations">
        {forbidden ? (
          <p className="text-ink-muted">{t("admin.automationsPage.listForbidden")}</p>
        ) : (
          <p className="text-ink-muted">{t("admin.automationsPage.listIntro")}</p>
        )}
        {pages.error && !forbidden ? (
          <div className="space-y-2">
            <ErrorNote>{t("admin.automationsPage.listError")}</ErrorNote>
            <Button size="sm" onClick={() => void (pages.data ? pages.fetchNextPage() : pages.refetch())}>
              {t("admin.automationsPage.retry")}
            </Button>
          </div>
        ) : null}
        {!pages.data && !pages.error ? (
          <p role="status" className="text-ink-muted">
            {t("admin.automationsPage.listReading")}
          </p>
        ) : null}
        {pages.data && rows.length === 0 ? (
          <p className="text-ink-muted">{t("admin.automationsPage.listEmpty")}</p>
        ) : null}
        {rows.length > 0 && !forbidden ? (
          <ul className="space-y-3">
            {rows.map((automation) => (
              <AutomationRow
                key={automation.id}
                org={org}
                automation={automation}
                automations={automations}
                onSuspend={() => {
                  setReason("");
                  setSuspending(automation);
                }}
                onResumed={refresh}
              />
            ))}
          </ul>
        ) : null}
        {pages.hasNextPage ? (
          <Button size="sm" disabled={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>
            {t("admin.automationsPage.more")}
          </Button>
        ) : null}
      </div>
      <ConfirmDialog
        open={suspending !== null}
        title={t("admin.automationsPage.suspendTitle", { owner: suspending ? ownerName(suspending) : "" })}
        confirm={t("admin.automationsPage.suspendConfirm")}
        cancel={t("admin.automationsPage.cancel")}
        failed={t("admin.automationsPage.suspendFailed")}
        blocked={!reason.trim()}
        action={async () => {
          if (suspending) await api.suspendOrgAutomation(org, suspending.id, reason.trim());
        }}
        onClose={() => setSuspending(null)}
        onDone={() => void refresh()}
      >
        <p className="mb-2">{t("admin.automationsPage.suspendBody")}</p>
        <label className="block space-y-1">
          <span className="text-xs">{t("admin.automationsPage.suspendReason")}</span>
          <Textarea
            value={reason}
            required
            maxLength={500}
            rows={3}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
      </ConfirmDialog>
    </Card>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

function AutomationRow({
  org,
  automation,
  automations,
  onSuspend,
  onResumed,
}: {
  org: string;
  automation: OrgAutomation;
  automations: Automations;
  onSuspend: () => void;
  onResumed: () => Promise<unknown>;
}) {
  const { t, locale } = useMessages();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const owner = ownerName(automation);
  const { suspended } = automation;
  const refused = automation.refused_reads ?? [];
  const agreement = t(`admin.automationsPage.agreement.${automation.agreement}`);
  const ends = automation.agreement_ends_at;

  async function resume() {
    setFailed(false);
    setBusy(true);
    try {
      await api.resumeOrgAutomation(org, automation.id);
      await onResumed();
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="space-y-3 rounded-md border border-line p-3" data-testid={`org-automation-${automation.id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h3 className="min-w-0 break-all font-medium" data-verbatim>
            {owner}
          </h3>
          {owner !== automation.owner.email && (
            <span className="min-w-0 break-all text-xs text-ink-muted" data-verbatim>
              {automation.owner.email}
            </span>
          )}
          <Badge tone={STATE_TONE[automation.state]}>{t(`admin.automationsPage.state.${automation.state}`)}</Badge>
        </div>
        {automation.state === "suspended" ? (
          <Button
            size="sm"
            disabled={busy}
            aria-label={t("admin.automationsPage.resumeOf", { owner })}
            onClick={() => void resume()}
          >
            {t("admin.automationsPage.resume")}
          </Button>
        ) : (
          <Button
            size="sm"
            tone="danger"
            aria-label={t("admin.automationsPage.suspendOf", { owner })}
            onClick={onSuspend}
          >
            {t("admin.automationsPage.suspend")}
          </Button>
        )}
      </div>
      {suspended ? (
        <p className="break-words" data-testid="org-automation-suspension">
          {suspended.by
            ? t("admin.automationsPage.suspendedOnBy", {
                date: shortDate(suspended.at),
                by: suspended.by,
                reason: suspended.reason,
              })
            : t("admin.automationsPage.suspendedOn", { date: shortDate(suspended.at), reason: suspended.reason })}
        </p>
      ) : null}
      {failed ? <ErrorNote>{t("admin.automationsPage.resumeFailed")}</ErrorNote> : null}
      <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Fact label={t("admin.automationsPage.when")}>
          {describeSchedule(automation.cron, automation.timezone, locale).sentence}
        </Fact>
        <Fact label={t("admin.automationsPage.agreement")}>
          {ends && (automation.agreement === "active" || automation.agreement === "expired")
            ? t(
                automation.agreement === "active"
                  ? "admin.automationsPage.agreementEnds"
                  : "admin.automationsPage.agreementEnded",
                { state: agreement, date: shortDate(ends) },
              )
            : agreement}
        </Fact>
        <Fact label={t("admin.automationsPage.nextRun")}>
          {automations === "off"
            ? t("admin.automationsPage.nothingRuns")
            : automation.next_run_at
              ? runDate(automation.next_run_at, automation.timezone, locale)
              : t("admin.automationsPage.noNextRun")}
        </Fact>
        <Fact label={t("admin.automationsPage.lastRun")}>
          {automation.last_run_state && automation.last_run_at ? (
            <span className={automation.last_run_state === "failed" ? "text-failed-ink" : undefined}>
              {t("admin.automationsPage.lastRunValue", {
                state: t(`admin.automationsPage.outcome.${automation.last_run_state}`),
                date: runDate(automation.last_run_at, automation.timezone, locale),
              })}
            </span>
          ) : (
            t("admin.automationsPage.neverRun")
          )}
        </Fact>
      </dl>
      <Uses automation={automation} />
      {refused.length > 0 ? (
        <div
          className="space-y-1 rounded border border-waiting-line bg-waiting-soft p-2 text-xs text-waiting-ink"
          data-testid="org-automation-refused"
        >
          <p className="font-medium">{t("admin.automationsPage.refused")}</p>
          <ul className="list-inside list-disc">
            {refused.map((read) => (
              <li key={`${read.connector}__${read.operation}`} className="break-words">
                <span className="break-all" data-verbatim>
                  {read.connector} · {read.operation}
                </span>
                {": "}
                {t(`admin.automationsPage.refusedCode.${read.code}`)}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </li>
  );
}

/** What it reads and writes, one line per connector; the operations open on demand. */
function Uses({ automation }: { automation: OrgAutomation }) {
  const { t } = useMessages();
  const connectors = [...new Set([...automation.reads, ...automation.writes].map((use) => use.connector))].sort();
  return (
    <div className="space-y-1">
      <p className="text-xs text-ink-muted">{t("admin.automationsPage.uses")}</p>
      {connectors.length === 0 ? <p>{t("admin.automationsPage.noTools")}</p> : null}
      {connectors.map((connector) => {
        const lines = automation.reads
          .filter((use) => use.connector === connector)
          .map((use) => ({
            title: t(
              use.identity === "person" ? "admin.automationsPage.readsBy" : "admin.automationsPage.readsByConnector",
              { n: use.operations.length },
            ),
            operations: use.operations,
          }));
        const writes = automation.writes.filter((use) => use.connector === connector).flatMap((use) => use.operations);
        if (writes.length > 0)
          lines.push({ title: t("admin.automationsPage.writesBy", { n: writes.length }), operations: writes });
        return (
          <div key={connector} className="flex flex-wrap items-baseline gap-x-3">
            <span className="font-medium" data-verbatim>
              {connector}
            </span>
            {lines.map((line) => (
              <details key={line.title} className="min-w-0 text-xs">
                <summary className="cursor-pointer py-1 pointer-coarse:min-h-11">{line.title}</summary>
                <ul className="pl-4 font-mono">
                  {line.operations.map((operation) => (
                    <li key={operation} className="break-all" data-verbatim>
                      {operation}
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </div>
        );
      })}
    </div>
  );
}
