// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { SourceName } from "@/components/source-name";
import { Card, ErrorNote } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { AskConnector } from "@/lib/types";

/**
 * The connectors an automation reads in its member's name (ADR 0356 §2): those opened to Ask, with the reads a
 * schedule never makes and the switch that keeps a connector off schedules. Opening and closing stay on
 * `/admin/ask`.
 */
export function PersonReadsCard({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const list = useQuery({ queryKey: ["ask-connectors", org], queryFn: () => api.askConnectors(org), retry: false });
  const [stopping, setStopping] = useState<AskConnector | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const opened = (list.data?.items ?? []).filter((c) => c.offered);
  const canChange = list.data?.can_change ?? false;
  const forbidden = list.error instanceof ApiError && list.error.status === 403;

  async function refresh() {
    await client.invalidateQueries({ queryKey: ["ask-connectors", org] });
    // What a schedule cannot read is told per automation.
    await client.invalidateQueries({ queryKey: ["org-automations", org] });
  }

  async function allow(name: string) {
    setFailed(false);
    setBusy(name);
    try {
      await api.setAskConnectorScheduledReads(org, name, true);
      await refresh();
    } catch {
      setFailed(true);
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card title={t("admin.automationsPage.personTitle")}>
      <div className="space-y-3 text-sm" data-testid="person-reads">
        {forbidden ? (
          <p className="text-ink-muted">{t("admin.automationsPage.personForbidden")}</p>
        ) : (
          <>
            <p className="text-ink-muted">{t("admin.automationsPage.personIntro")}</p>
            <p>
              <Link className="underline" href="/admin/ask">
                {t("admin.automationsPage.personManage")}
              </Link>
            </p>
          </>
        )}
        {list.error && !forbidden ? <ErrorNote>{t("admin.automationsPage.personError")}</ErrorNote> : null}
        {!list.data && !list.error ? (
          <p role="status" className="text-ink-muted">
            {t("admin.automationsPage.personReading")}
          </p>
        ) : null}
        {list.data && !canChange && opened.length > 0 ? (
          <p className="text-ink-muted">{t("admin.automationsPage.cannotChange")}</p>
        ) : null}
        {failed ? <ErrorNote>{t("admin.automationsPage.switchFailed")}</ErrorNote> : null}
        {list.data && opened.length === 0 ? (
          <p className="text-ink-muted">{t("admin.automationsPage.personEmpty")}</p>
        ) : null}
        {opened.length > 0 ? (
          <ul>
            {opened.map((connector) => {
              const allowed = connector.scheduled_reads !== false;
              const reads = connector.read_operations;
              const refused = connector.forbidden_reads ?? 0;
              const groups = connector.user_groups ?? [];
              return (
                <li
                  key={connector.name}
                  className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 border-t border-line py-3"
                  data-testid={`person-reads-${connector.name}`}
                >
                  <div className="min-w-0 space-y-0.5 break-words">
                    <p className="font-medium">
                      <SourceName title={connector.title} url={connector.website_url} />
                    </p>
                    <p className="text-xs text-ink-muted">
                      {reads === 1
                        ? t("admin.automationsPage.readsOne")
                        : t("admin.automationsPage.reads", { n: reads })}
                      {" · "}
                      {groups.length > 0
                        ? t("admin.automationsPage.groups", { names: groups.join(", ") })
                        : t("admin.automationsPage.everyone")}
                    </p>
                    {refused > 0 ? (
                      <p className="text-xs text-waiting-ink">
                        {refused === 1
                          ? t("admin.automationsPage.forbiddenOne")
                          : t("admin.automationsPage.forbidden", { n: refused })}
                      </p>
                    ) : null}
                  </div>
                  <label className="flex min-h-11 items-center gap-2 text-xs">
                    <input
                      type="checkbox"
                      role="switch"
                      className="size-4 shrink-0"
                      aria-label={t("admin.automationsPage.scheduledReadsOf", { name: connector.title })}
                      checked={allowed}
                      disabled={!canChange || busy === connector.name}
                      onChange={() => {
                        if (allowed) setStopping(connector);
                        else void allow(connector.name);
                      }}
                    />
                    <span aria-hidden>{t("admin.automationsPage.scheduledReads")}</span>
                  </label>
                </li>
              );
            })}
          </ul>
        ) : null}
      </div>
      <ConfirmDialog
        open={stopping !== null}
        title={t("admin.automationsPage.offTitle", { name: stopping?.title ?? "" })}
        confirm={t("admin.automationsPage.offConfirm")}
        cancel={t("admin.automationsPage.cancel")}
        failed={t("admin.automationsPage.switchFailed")}
        action={async () => {
          if (stopping) await api.setAskConnectorScheduledReads(org, stopping.name, false);
        }}
        onClose={() => setStopping(null)}
        onDone={() => void refresh()}
      >
        <p>{t("admin.automationsPage.offBody")}</p>
      </ConfirmDialog>
    </Card>
  );
}
