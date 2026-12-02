// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { Alert, Badge, Card } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { remoteReasonText, shortDigest } from "@/lib/remote-run";
import type { A2aRuntime, AgentSpec } from "@/lib/types";

/** The `a2a` runtime of a version, if it has one. */
export function a2aOf(spec: AgentSpec | undefined): A2aRuntime | undefined {
  return spec?.runtime?.kind === "a2a"
    ? (spec.runtime as A2aRuntime)
    : undefined;
}

/** What a remote agent's current version says: where it is, which card was pinned, how it is paid. */
export function RemoteDefinition({
  spec,
  version,
}: {
  spec: AgentSpec;
  version: number;
}) {
  const { t } = useMessages();
  const runtime = a2aOf(spec);
  if (!runtime) return null;
  const pinned = runtime.pinned_card;
  const cost = runtime.declared_cost;
  const declared = [
    cost?.per_task_usd != null
      ? t("agents.remote.perTask", { usd: cost.per_task_usd })
      : null,
    cost?.per_minute_usd != null
      ? t("agents.remote.perMinute", { usd: cost.per_minute_usd })
      : null,
  ].filter(Boolean);
  return (
    <Card
      title={`Version ${version}`}
      action={<Badge tone="accent">{t("agents.page.remote")}</Badge>}
      data-testid="remote-definition"
    >
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-xs">
        <dt className="text-ink-muted">{t("agents.remote.endpoint")}</dt>
        <dd className="break-all font-mono" data-testid="remote-endpoint">
          {pinned?.url ?? runtime.card_url}
        </dd>
        <dt className="text-ink-muted">{t("agents.remote.card")}</dt>
        <dd className="break-all font-mono">{runtime.card_url}</dd>
        <dt className="text-ink-muted">{t("agents.remote.pinnedDigest")}</dt>
        <dd
          className="font-mono"
          title={pinned?.digest}
          data-testid="remote-digest"
        >
          {shortDigest(pinned?.digest)} · A2A {pinned?.protocol_version ?? "?"}
        </dd>
        <dt className="text-ink-muted">{t("agents.remote.skill")}</dt>
        <dd className="font-mono">{runtime.skill ?? t("agents.remote.any")}</dd>
        <dt className="text-ink-muted">{t("agents.remote.credential")}</dt>
        <dd className="font-mono">
          {runtime.credential ?? t("agents.summary.none")}
        </dd>
        <dt className="text-ink-muted">{t("agents.remote.timeLimit")}</dt>
        <dd>{runtime.timeout_minutes ?? 30} min</dd>
        <dt className="text-ink-muted">{t("agents.remote.declaredCost")}</dt>
        <dd data-testid="remote-cost">
          {declared.length > 0
            ? declared.join(" + ")
            : t("agents.remote.nothingDeclared")}
        </dd>
      </dl>
      {spec.instructions && (
        <pre
          aria-label={t("agents.definition.instructions")}
          className="mt-3 whitespace-pre-wrap break-words rounded bg-surface-muted p-3 text-xs"
        >
          {spec.instructions}
        </pre>
      )}
    </Card>
  );
}

/** Shown on the agent's overview when its latest run stopped on a card that moved (ADR 0062 §4). */
export function CardChangedWarning({ slug }: { slug: string }) {
  const { t } = useMessages();
  return (
    <div data-testid="card-changed">
      <Alert tone="warn" title={t("agents.remote.cardChanged")}>
        {remoteReasonText("remote_card_changed")}{" "}
        <Link href={`/agents/${slug}?tab=definition`} className="underline">
          {t("agents.remote.readAgain")}
        </Link>
        .
      </Alert>
    </div>
  );
}
