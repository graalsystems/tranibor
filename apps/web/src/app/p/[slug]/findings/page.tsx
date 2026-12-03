// SPDX-License-Identifier: Apache-2.0
"use client";

import { ImportedBadge } from "@/components/imported-badge";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import {
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  Select,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { api } from "@/lib/api";
import { findingTypeLabel } from "@/lib/finding-type";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

const SEVERITY_TONE: Record<string, string> = {
  critical: "text-danger font-semibold",
  high: "text-danger",
  medium: "text-warn",
  low: "text-ink-muted",
};

export default function FindingsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const queryClient = useQueryClient();
  const { t } = useMessages();
  const [status, setStatus] = useState<string>("");
  const findings = useQuery({
    queryKey: ["findings", slug, status],
    queryFn: () => api.findings(slug, status ? { status } : undefined),
  });
  const [error, setError] = useState<string | null>(null);

  async function act(id: string, action: string) {
    setError(null);
    try {
      await api.findingAction(id, action);
      queryClient.invalidateQueries({ queryKey: ["findings", slug] });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("project.findings.refused"),
      );
    }
  }

  return (
    <Card
      title={t("project.findings.title")}
      action={
        <label className="flex items-center gap-2">
          <span className="text-xs text-ink-muted">
            {t("project.findings.filter")}
          </span>
          <Select
            value={status}
            onChange={(event) => setStatus(event.target.value)}
            className="w-auto"
          >
            <option value="">{t("project.findings.all")}</option>
            <option value="pending">{t("project.findings.pending")}</option>
            <option value="created">{t("project.findings.created")}</option>
            <option value="duplicate">
              {t("project.findings.duplicates")}
            </option>
            <option value="dismissed">{t("project.findings.dismissed")}</option>
          </Select>
        </label>
      }
    >
      {error && <ErrorNote>{error}</ErrorNote>}
      <Table>
        <THead>
          <TR>
            <TH>{t("project.findings.severity")}</TH>
            <TH>{t("project.findings.type")}</TH>
            <TH>{t("project.findings.titleColumn")}</TH>
            <TH>{t("project.findings.evidence")}</TH>
            <TH>{t("project.findings.origin")}</TH>
            <TH>{t("project.findings.status")}</TH>
            <TH>{t("project.findings.actions")}</TH>
          </TR>
        </THead>
        <TBody>
          {(findings.data?.items ?? []).map((finding) => (
            <TR key={finding.id}>
              <TD className={SEVERITY_TONE[finding.severity] ?? ""}>
                {finding.severity}
              </TD>
              <TD title={finding.type_title ? finding.type : undefined}>
                {findingTypeLabel(finding)}
              </TD>
              <TD>
                {finding.title}
                <ImportedBadge imported={finding.imported} className="ml-2" />
                {(finding.occurrences ?? 1) > 1 && (
                  <span className="ml-2 rounded bg-surface-muted px-1 text-xs">
                    ×{finding.occurrences}
                  </span>
                )}
              </TD>
              <TD
                className="max-w-72 truncate font-mono text-xs text-ink-muted"
                title={finding.evidence}
              >
                {finding.evidence}
              </TD>
              <TD className="font-mono text-xs">
                {finding.origin_work_item_key ?? "—"}
              </TD>
              <TD>
                {finding.status}
                {finding.created_work_item_key && (
                  <span className="ml-1 font-mono text-xs text-ink-muted">
                    → {finding.created_work_item_key}
                  </span>
                )}
                <span className="ml-2 text-xs text-ink-muted">
                  {relative(finding.created_at)}
                </span>
              </TD>
              <TD className="whitespace-nowrap">
                <div className="flex gap-1">
                  {finding.status === "pending" && (
                    <Button
                      size="sm"
                      onClick={() => act(finding.id, "create_ticket")}
                    >
                      {t("project.findings.createTicket")}
                    </Button>
                  )}
                  {finding.status === "created" && (
                    <Button
                      size="sm"
                      onClick={() => act(finding.id, "agent_ready")}
                    >
                      {t("project.findings.agentReady")}
                    </Button>
                  )}
                  <Button
                    size="sm"
                    onClick={() => act(finding.id, "mark_duplicate")}
                  >
                    {t("project.findings.duplicate")}
                  </Button>
                  <Button
                    size="sm"
                    tone="danger"
                    onClick={() => act(finding.id, "dismiss")}
                  >
                    {t("project.findings.dismiss")}
                  </Button>
                </div>
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
      <ReadState lecture={findings} quoi={t("project.findings.read")} />
      {findings.data?.items.length === 0 && (
        <Empty>{t("project.findings.none")}</Empty>
      )}
    </Card>
  );
}
