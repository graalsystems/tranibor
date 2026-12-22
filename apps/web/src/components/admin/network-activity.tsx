// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import {
  Badge,
  Card,
  Empty,
  ReadState,
  Select,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Table,
} from "@/components/ui";
import type { Tone } from "@/components/ui";
import { api } from "@/lib/api";
import { egressNewHref } from "@/lib/egress";
import { relative, someOf } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { NetworkActivityRow } from "@/lib/types";

const LAYERS: Record<string, MessageKey> = {
  proxy: "admin.networkActivity.layer.proxy",
  runner: "admin.networkActivity.layer.runner",
  broker: "admin.networkActivity.layer.broker",
  platform: "admin.networkActivity.layer.platform",
};

const TONES: Record<string, Tone> = {
  allowed: "ok",
  denied: "danger",
  rate_limited: "waiting",
  unreachable: "neutral",
};
const WORDS: Record<string, MessageKey> = {
  allowed: "admin.networkActivity.decision.allowed",
  denied: "admin.networkActivity.decision.denied",
  rate_limited: "admin.networkActivity.decision.rateLimited",
  unreachable: "admin.networkActivity.decision.unreachable",
};

/**
 * Whether opening the host for the agents answers this refusal (ADR 0070, "Runners"): a run was told
 * the host is on no list. A denied host stays denied whatever is opened, and the broker's
 * `not_allowed` is the organisation's own bound, changed in the settings.
 */
function opensIt(row: NetworkActivityRow): boolean {
  return (
    row.decision === "denied" &&
    row.reason === "not_allowed" &&
    (row.layer === "proxy" || row.layer === "runner")
  );
}

/**
 * What reached the network and what was refused, per host (ADR 0070): the egress proxy, the runner,
 * the tool broker. Refusals first by default — that is what an administrator opens it for.
 */
export function NetworkActivityCard({ org }: { org: string }) {
  const { t } = useMessages();
  const [refusedOnly, setRefusedOnly] = useState(true);
  const [since, setSince] = useState("24h");
  const hours = since === "7d" ? 24 * 7 : 24;
  const activity = useQuery({
    queryKey: ["network-activity", org, since],
    queryFn: () =>
      api.networkActivity(org, {
        since: new Date(Date.now() - hours * 3_600_000).toISOString(),
      }),
    retry: false,
  });
  const rows = (activity.data?.rows ?? []).filter(
    (row) => !refusedOnly || row.decision !== "allowed",
  );
  return (
    <Card title={t("admin.networkActivity.title")}>
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={refusedOnly}
              onChange={(e) => setRefusedOnly(e.target.checked)}
            />
            {t("admin.networkActivity.refusedOnly")}
          </label>
          <label className="flex items-center gap-2">
            <span className="text-xs text-ink-muted">
              {t("admin.networkActivity.period")}
            </span>
            <Select
              aria-label={t("admin.networkActivity.period")}
              value={since}
              onChange={(e) => setSince(e.target.value)}
              className="w-auto"
            >
              <option value="24h">{t("admin.networkActivity.last24h")}</option>
              <option value="7d">{t("admin.networkActivity.last7d")}</option>
            </Select>
          </label>
        </div>
        <ReadState
          lecture={activity}
          quoi={t("admin.networkActivity.reading")}
        />
        {activity.data && rows.length === 0 && (
          <Empty>
            {refusedOnly
              ? t("admin.networkActivity.noneRefused")
              : t("admin.networkActivity.none")}
          </Empty>
        )}
        {rows.length > 0 && (
          <div className="overflow-x-auto">
            <Table>
              <THead>
                <TR>
                  <TH>{t("admin.networkActivity.host")}</TH>
                  <TH>{t("admin.networkActivity.where")}</TH>
                  <TH>{t("admin.networkActivity.decision")}</TH>
                  <TH>{t("admin.networkActivity.reason")}</TH>
                  <TH align="right">{t("admin.networkActivity.count")}</TH>
                  <TH align="right">{t("admin.networkActivity.runs")}</TH>
                  <TH>{t("admin.networkActivity.projects")}</TH>
                  <TH>{t("admin.networkActivity.lastSeen")}</TH>
                </TR>
              </THead>
              <TBody>
                {rows.map((row) => (
                  <TR
                    key={`${row.host}|${row.layer}|${row.decision}|${row.reason}`}
                  >
                    <TD className="text-xs">
                      <span className="font-mono">{row.host}</span>
                      {opensIt(row) && (
                        <>
                          {" "}
                          <Link
                            href={egressNewHref({
                              hosts: [row.host],
                              usedBy: ["runners"],
                              reason: `refused to the agents of ${someOf(row.projects)}`,
                            })}
                            className="whitespace-nowrap underline"
                          >
                            {t("admin.networkActivity.open")}
                          </Link>
                        </>
                      )}
                    </TD>
                    <TD>
                      {LAYERS[row.layer] ? t(LAYERS[row.layer]!) : row.layer}
                    </TD>
                    <TD>
                      <Badge tone={TONES[row.decision] ?? "neutral"}>
                        {WORDS[row.decision]
                          ? t(WORDS[row.decision]!)
                          : row.decision}
                      </Badge>
                    </TD>
                    <TD className="text-xs text-ink-muted">
                      {row.reason || "—"}
                    </TD>
                    <TD align="right">{row.count}</TD>
                    <TD align="right">{row.runs}</TD>
                    <TD
                      className="text-xs"
                      title={row.projects.join(", ") || undefined}
                    >
                      {someOf(row.projects) || "—"}
                    </TD>
                    <TD className="text-xs">{relative(row.last_at)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </div>
        )}
      </div>
    </Card>
  );
}
