// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * Who writes, and with which account (S42-06g, ADR 0107 story 1): on a tracker connector's card, on a
 * work item, on a run. The bookkeeping goes through the project's tracker connector; an agent's own
 * actions go through its MCP tools, called by the broker with each connector's credential — never
 * from the agent's pod.
 */
import Link from "next/link";
import { Card } from "@/components/ui";
import { Provenance } from "@/components/provenance";
import { orgConnectorHref, projectConnectionsHref } from "@/lib/connector-link";
import { useMessages } from "@/lib/i18n";
import type { ConnectorDto, Run, RunChain } from "@/lib/types";
import {
  filedBy,
  initiatorInWords,
  toolAccount,
  trackerAccount,
  trackerName,
} from "@/lib/who-writes";

/** The line a tracker connector's card carries: the account its writes go out under. */
export function WritesAs({
  type,
  config,
}: {
  type: string;
  config?: Record<string, unknown>;
}) {
  const { t } = useMessages();
  const account = trackerAccount(type, config);
  if (!account) return null;
  return (
    <p className="text-xs text-ink-muted" data-testid="writes-as">
      {t("partsB.whoWrites.writesAs")}{" "}
      <span className="text-ink">{account}</span>
    </p>
  );
}

/** A work item's tracker: where it lives, who filed it, who started it, who writes to it and how. */
export function TrackerCard({
  slug,
  tracker,
  initiatedBy,
  reporter,
  url,
  fields,
}: {
  slug: string;
  tracker?: ConnectorDto;
  initiatedBy?: string | null;
  /** Who filed it, as the tracker names them (#1179). */
  reporter?: string | null;
  url?: string | null;
  /** The work item's fields: `fields.tracker` says who filed it (S51-04). */
  fields?: Record<string, unknown> | null;
}) {
  const { t } = useMessages();
  const account = tracker ? trackerAccount(tracker.type, tracker.config) : null;
  const startedBy = initiatorInWords(initiatedBy);
  const filed = filedBy(fields);
  return (
    <Card
      title={t("partsB.whoWrites.tracker")}
      action={<Provenance de="observed" />}
    >
      <div className="space-y-2 text-sm" data-testid="tracker-card">
        {url && (
          <p>
            <a href={url} target="_blank" rel="noreferrer">
              {tracker
                ? t("partsB.whoWrites.openIn", {
                    tracker: trackerName(tracker.type),
                  })
                : t("partsB.whoWrites.openInTracker")}
            </a>
          </p>
        )}
        {reporter && (
          <p className="text-ink-muted">
            {t("partsB.whoWrites.filedBy")}{" "}
            <span
              className="text-ink"
              data-verbatim
              data-testid="tracker-reporter"
            >
              {reporter}
            </span>
          </p>
        )}
        {startedBy && (
          <p className="text-ink-muted">
            {t("partsB.whoWrites.startedBy")}{" "}
            <span className="text-ink" data-verbatim>
              {startedBy}
            </span>
          </p>
        )}
        {filed?.reporter && (
          <p className="text-ink-muted" data-testid="filed-by">
            {t("partsB.whoWrites.filedBy")}{" "}
            <span className="text-ink" data-verbatim>
              {filed.reporter}
            </span>
          </p>
        )}
        {filed?.creator && filed.creator !== filed.reporter && (
          <p className="text-ink-muted" data-testid="created-by">
            {t("partsB.whoWrites.createdBy")}{" "}
            <span className="text-ink" data-verbatim>
              {filed.creator}
            </span>
          </p>
        )}
        {account && tracker ? (
          <p className="text-ink-muted">
            {t("partsB.whoWrites.writesToBefore", {
              tracker: trackerName(tracker.type),
            })}{" "}
            <span className="text-ink">{account}</span>
            {t("partsB.whoWrites.writesToMiddle")}{" "}
            <Link href={projectConnectionsHref(slug)}>
              {t("partsB.whoWrites.trackerConnector")}
            </Link>
            {t("partsB.whoWrites.writesToAfter")}
          </p>
        ) : (
          <p className="text-ink-muted">{t("partsB.whoWrites.internal")}</p>
        )}
      </div>
    </Card>
  );
}

/** A run's identity: its agent version, who started it, the chain, and the tools its agent may call. */
export function RunIdentity({ run, chain }: { run: Run; chain?: RunChain }) {
  const { t } = useMessages();
  const startedBy = initiatorInWords(chain?.initiated_by ?? run.initiated_by);
  const tools = run.tool_connectors ?? [];
  return (
    <Card
      title={t("partsB.whoWrites.identity")}
      action={<Provenance de="observed" />}
    >
      <div className="space-y-3 text-sm" data-testid="run-identity">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          <dt className="text-ink-muted">{t("partsB.whoWrites.agent")}</dt>
          <dd>
            {run.agent_slug
              ? `${run.agent_slug} v${run.agent_version ?? "?"}`
              : t("partsB.whoWrites.noAgent")}
          </dd>
          <dt className="text-ink-muted">{t("partsB.whoWrites.startedBy")}</dt>
          <dd data-verbatim>
            {startedBy ?? t("partsB.whoWrites.notRecorded")}
          </dd>
          {chain && chain.runs.length > 1 && (
            <>
              <dt className="text-ink-muted">{t("partsB.whoWrites.chain")}</dt>
              <dd className="font-mono text-xs" data-testid="run-chain">
                {chain.runs
                  .map((step) => step.stage ?? step.run_id)
                  .join(" → ")}
              </dd>
            </>
          )}
        </dl>
        <div>
          <p className="font-medium">{t("partsB.whoWrites.tools")}</p>
          {tools.length === 0 ? (
            <p className="text-ink-muted">{t("partsB.whoWrites.noTools")}</p>
          ) : (
            <>
              <ul className="mt-1 space-y-1">
                {tools.map((tool) => (
                  <li
                    key={tool.name}
                    data-testid={`tool-connector-${tool.name}`}
                  >
                    <Link href={orgConnectorHref(tool.name)}>{tool.name}</Link>{" "}
                    <span className="text-xs text-ink-muted">
                      {tool.type} · {t("partsB.whoWrites.as")}{" "}
                      <span className="text-ink">{toolAccount(tool)}</span>
                    </span>
                  </li>
                ))}
              </ul>
              <p className="mt-1 text-xs text-ink-muted">
                {t("partsB.whoWrites.broker")}
              </p>
            </>
          )}
        </div>
      </div>
    </Card>
  );
}
