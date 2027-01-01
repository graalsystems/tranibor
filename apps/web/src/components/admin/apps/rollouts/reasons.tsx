// SPDX-License-Identifier: Apache-2.0
"use client";

/** A step of an update (S112-44): its state in words, why a customer is not moved, and where to repair it. */
import Link from "next/link";
import type { AppRollout, AppRolloutStep } from "@tranibor/contracts/api";
import { Badge, type Tone } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { customerHref, projectHref } from "../common";

const TONES: Record<AppRolloutStep["status"], Tone> = {
  planned: "neutral",
  running: "running",
  done: "ok",
  unchanged: "neutral",
  failed: "danger",
  skipped: "warn",
};

/** On a phone each row of the tables is a card, its cells one under the other: nothing is cut off. */
export const STACKED =
  "max-md:[&_thead]:sr-only max-md:[&_tr]:block max-md:[&_tr]:py-2 max-md:[&_td]:block max-md:[&_td]:py-0.5 max-md:[&_td:empty]:hidden";

/** `check`: the answer of a `dry_run`, said in what would happen and not in what did. */
export function StepState({ step, check }: { step: AppRolloutStep; check?: boolean }) {
  const { t } = useMessages();
  return (
    <Badge tone={check && step.status === "planned" ? "ok" : TONES[step.status]}>
      {t(`appsRollouts.${check ? "check" : "step"}.${step.status}`)}
    </Badge>
  );
}

/** What needs a person comes first, what went well last. */
const ORDER: AppRolloutStep["status"][] = ["failed", "skipped", "running", "planned", "done", "unchanged"];
export const byAttention = (steps: AppRollout["steps"]) =>
  [...steps].sort(
    (a, b) =>
      ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || (b.missing?.length ?? 0) - (a.missing?.length ?? 0),
  );

export function Why({ step }: { step: AppRolloutStep }) {
  const { t } = useMessages();
  const blocked = step.blocked_by ?? [];
  const missing = step.missing ?? [];
  const changes = step.changes ?? [];
  const code = step.code ?? (blocked.length > 0 ? "workflow_edited" : null);
  const customer = (
    <Link href={customerHref(step.installation)} className="underline">
      {t("appsRollouts.fix")}
    </Link>
  );
  return (
    <div className="max-w-xl space-y-1 whitespace-normal [overflow-wrap:anywhere]">
      {code && <p>{t(`appsRollouts.why.${code}`)}</p>}
      {(code === "error" || (!code && step.status === "failed")) && step.detail && <p data-verbatim>{step.detail}</p>}
      {blocked.map((edited) => {
        // A workflow by its name; `schedule:<name>` and `trigger:<name>` are in the project's settings.
        const [kind, name] = edited.includes(":") ? edited.split(":", 2) : ["workflow", edited];
        const [page, key] =
          kind === "workflow"
            ? [`/workflows/${encodeURIComponent(name!)}`, "appsRollouts.openWorkflow" as const]
            : kind === "trigger"
              ? ["/settings/connections", "appsRollouts.openTrigger" as const]
              : ["/settings", "appsRollouts.openSchedule" as const];
        return (
          <p key={edited}>
            <Link href={`${projectHref(step.project)}${page}`} className="underline">
              {t(key, { name: name! })}
            </Link>
          </p>
        );
      })}
      {missing.length > 0 && (
        <>
          <p>{t("appsRollouts.missing")}</p>
          <ul className="list-disc pl-4">
            {missing.map((item, index) => (
              <li key={index}>
                {t(`appsAdmin.missing.${item.code}`, { name: item.name ?? "", operation: item.operation ?? "" })}
              </li>
            ))}
          </ul>
        </>
      )}
      {(missing.length > 0 || code === "setting_invalid") && <p>{customer}</p>}
      {changes.length > 0 && (
        <details>
          <summary className="cursor-pointer text-ink-muted">
            {changes.length === 1 ? t("appsRollouts.changesOne") : t("appsRollouts.changes", { n: changes.length })}
          </summary>
          <ul className="list-disc pl-4" data-verbatim>
            {changes.map((change, index) => (
              <li key={index}>{change}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
