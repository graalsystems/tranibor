// SPDX-License-Identifier: Apache-2.0
"use client";

/** The latest update of an app (S112-44): where it stands, each customer, and continue, stop or go back. */
import type { AppRollout, AppRolloutStart, AppRolloutStep } from "@tranibor/contracts/api";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { DataTable, type DataColumn } from "@/components/data-table";
import { Card } from "@/components/ui";
import { orgAppApi } from "@/lib/apps/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { byAttention, STACKED, StepState, Why } from "./reasons";

export const isOpen = (rollout: AppRollout) => ["planned", "running", "waiting"].includes(rollout.status);

const COUNTS = ["done", "failed", "running", "planned", "skipped", "unchanged"] as const;

export function Run({
  org,
  rollout,
  fleet,
  onStart,
  onChanged,
}: {
  org: string;
  rollout: AppRollout;
  /** The edition moves several customers at once; undefined until it is read. */
  fleet: boolean | undefined;
  onStart: (body: AppRolloutStart) => Promise<unknown>;
  onChanged: () => void;
}) {
  const { t } = useMessages();
  const { id, status, to_version: version, counts } = rollout;
  const open = isOpen(rollout);
  const control = (action: "continue" | "stop") => () => orgAppApi.controlRollout(org, id!, { action });
  /** Who was moved, by the version they came from. */
  const moved = new Map<string, string[]>();
  for (const step of rollout.steps)
    if (step.status === "done")
      moved.set(step.from_version, [...(moved.get(step.from_version) ?? []), step.installation]);

  const columns: DataColumn<AppRolloutStep>[] = [
    {
      key: "customer",
      header: t("appsRollouts.col.customer"),
      cell: (step) => (
        <span className="font-medium" data-verbatim>
          {step.customer}
        </span>
      ),
    },
    { key: "state", header: t("appsRollouts.col.state"), cell: (step) => <StepState step={step} /> },
    { key: "why", header: t("appsRollouts.col.why"), cell: (step) => <Why step={step} /> },
  ];

  const stop = (
    <ConfirmedGesture question={t("appsRollouts.stopAsk")} confirmer={t("appsRollouts.stop")} action={control("stop")} onDone={onChanged}>
      {t("appsRollouts.stop")}
    </ConfirmedGesture>
  );
  const goOn = (
    <ConfirmedGesture
      ton="primary"
      tonDuBouton="primary"
      question={
        counts.planned === 1
          ? t("appsRollouts.continueAskOne", { version })
          : t("appsRollouts.continueAsk", { n: counts.planned, version })
      }
      confirmer={t("appsRollouts.continue")}
      action={control("continue")}
      onDone={onChanged}
    >
      {t("appsRollouts.continue")}
    </ConfirmedGesture>
  );

  return (
    <Card data-testid="rollout-run" title={t("appsRollouts.run.title", { version })}>
      <div className="space-y-3 text-sm">
        {status === "waiting" ? (
          <div role="alert" className="space-y-2 rounded border-2 border-warn bg-surface-muted p-3">
            <p className="text-base font-semibold">{t("appsRollouts.run.waiting")}</p>
            <p>
              {t("appsRollouts.run.waitingHelp")}{" "}
              {counts.planned === 1
                ? t("appsRollouts.run.waitingLeftOne")
                : t("appsRollouts.run.waitingLeft", { n: counts.planned })}
            </p>
            <div className="flex flex-wrap items-start gap-2">
              {goOn}
              {stop}
            </div>
            <p className="text-xs text-ink-muted">{t("appsRollouts.run.back")}</p>
          </div>
        ) : (
          <p role="status" className="font-medium">
            {t(`appsRollouts.run.${status}`)}
          </p>
        )}
        <p className="flex flex-wrap gap-x-3 text-ink-muted">
          {COUNTS.filter((each) => counts[each] > 0).map((each) => (
            <span key={each}>{t(`appsRollouts.count.${each}`, { n: counts[each] })}</span>
          ))}
          {rollout.started_at && <span>{t("appsRollouts.run.started", { when: relative(rollout.started_at) })}</span>}
        </p>
        {open && status !== "waiting" && stop}
        {!open &&
          [...moved].map(([from, slugs]) => {
            // The run's count, not the rows shown; the slugs are the run's own steps.
            const n = moved.size === 1 ? counts.done : slugs.length;
            if (n > 1 && !fleet) return null;
            const words = t("appsRollouts.goBack", { version: from });
            return (
              <div key={from}>
                <ConfirmedGesture
                  question={
                    n === 1
                      ? t("appsRollouts.goBackAskOne", { version: from })
                      : t("appsRollouts.goBackAsk", { n, version: from })
                  }
                  confirmer={words}
                  action={() => onStart({ app: rollout.app, version: from, installations: slugs })}
                >
                  {words}
                </ConfirmedGesture>
              </div>
            );
          })}
        <div className={STACKED}>
          <DataTable
            caption={t("appsRollouts.run.title", { version })}
            rows={byAttention(rollout.steps)}
            rowKey={(step) => step.installation}
            rowTestId={() => "rollout-step"}
            columns={columns}
          />
        </div>
      </div>
    </Card>
  );
}
