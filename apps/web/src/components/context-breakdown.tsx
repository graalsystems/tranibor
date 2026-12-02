// SPDX-License-Identifier: Apache-2.0
"use client";

import { Provenance } from "@/components/provenance";
import {
  Card,
  Empty,
  Label,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { contextView, percent } from "@/lib/context-breakdown";
import { tokens } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { RunContext } from "@/lib/types";
import { HUE_CLASSES } from "@/lib/workflow-hue";
import { cn } from "@/lib/cn";

/**
 * What fills the run's context (ADR 0141 §6), as Claude Code's `/context` says it for a session: the
 * last model call's sections against the model's window, and the free space. The total is the model's
 * count; the split is the platform's estimate, scaled to it — the card says so.
 */
export function RunContextCard({
  context,
}: {
  context: RunContext | undefined;
}) {
  const { t } = useMessages();
  if (!context) return null;
  if (!context.measurable) {
    return (
      <Card
        title={t("partsA.contextBreakdown.title")}
        action={<Provenance de="observed" />}
      >
        <p
          className="text-sm text-ink-muted"
          data-testid="context-not-measurable"
        >
          {context.backend
            ? t("partsA.contextBreakdown.notMeasurableNamed", {
                backend: context.backend,
              })
            : t("partsA.contextBreakdown.notMeasurable")}
        </p>
      </Card>
    );
  }
  if (!context.latest) {
    return (
      <Card
        title={t("partsA.contextBreakdown.title")}
        action={<Provenance de="observed" />}
      >
        <Empty>{t("partsA.contextBreakdown.noCall")}</Empty>
      </Card>
    );
  }
  const view = contextView(context.latest);
  return (
    <Card
      title={t("partsA.contextBreakdown.title")}
      action={<Provenance de="observed" />}
    >
      <div className="space-y-3" data-testid="run-context">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p className="text-sm">
            <span className="text-lg">{tokens(view.total)}</span>{" "}
            {t("partsA.contextBreakdown.tokens")}
            {view.window !== null
              ? ` ${t("partsA.contextBreakdown.ofWindow", { window: tokens(view.window) })}`
              : ""}{" "}
            · {t("partsA.contextBreakdown.call", { call: context.latest.call })}{" "}
            ·{" "}
            <span className="font-mono text-xs" data-verbatim>
              {context.latest.model}
            </span>
          </p>
          <p className="text-xs text-ink-muted" data-testid="context-free">
            {view.free === null
              ? t("partsA.contextBreakdown.freeUnknownLong")
              : t("partsA.contextBreakdown.free", { free: tokens(view.free) })}
          </p>
        </div>
        <div
          className="flex h-3 w-full overflow-hidden rounded-sm border border-line bg-surface-sunken"
          role="img"
          aria-label={`${t("partsA.contextBreakdown.bar", {
            sections: view.rows
              .map((row) => `${row.label} ${percent(row.share)}`)
              .join(", "),
          })}, ${
            view.freeShare === null
              ? t("partsA.contextBreakdown.freeUnknown")
              : t("partsA.contextBreakdown.freeShare", {
                  share: percent(view.freeShare),
                })
          }`}
          data-testid="context-bar"
        >
          {view.rows.map((row) => (
            <div
              key={row.key}
              className={HUE_CLASSES[row.hue].solid}
              style={{ width: `${row.share * 100}%` }}
              data-section={row.key}
              title={`${row.label}: ${tokens(row.tokens)}`}
            />
          ))}
        </div>
        <Table>
          <THead>
            <tr>
              <TH>{t("partsA.contextBreakdown.section")}</TH>
              <TH align="right">{t("partsA.contextBreakdown.tokensHeader")}</TH>
              <TH align="right">
                {view.window !== null
                  ? t("partsA.contextBreakdown.ofTheWindow")
                  : t("partsA.contextBreakdown.ofTheTotal")}
              </TH>
            </tr>
          </THead>
          <TBody>
            {view.rows.map((row) => (
              <TR key={row.key} data-testid={`context-row-${row.key}`}>
                <TD>
                  <span className="flex items-center gap-2">
                    <span
                      aria-hidden
                      className={cn(
                        "inline-block size-2.5 rounded-xs",
                        HUE_CLASSES[row.hue].solid,
                      )}
                    />
                    {row.label}
                  </span>
                </TD>
                <TD align="right">{row.tokens.toLocaleString("en")}</TD>
                <TD align="right">{percent(row.share)}</TD>
              </TR>
            ))}
            <TR data-testid="context-row-free">
              <TD>
                <span className="flex items-center gap-2">
                  <span
                    aria-hidden
                    className="inline-block size-2.5 rounded-xs border border-line bg-surface-sunken"
                  />
                  {t("partsA.contextBreakdown.freeSpace")}
                </span>
              </TD>
              <TD align="right">
                {view.free === null
                  ? t("partsA.contextBreakdown.unknown")
                  : view.free.toLocaleString("en")}
              </TD>
              <TD align="right">
                {view.freeShare === null ? "—" : percent(view.freeShare)}
              </TD>
            </TR>
          </TBody>
        </Table>
        <Label data-testid="context-note">
          {t("partsA.contextBreakdown.note", {
            count: view.total.toLocaleString("en"),
          })}
          {context.series.length > 1
            ? ` ${t("partsA.contextBreakdown.callsKept", { count: context.series.length })}`
            : ""}
        </Label>
      </div>
    </Card>
  );
}
