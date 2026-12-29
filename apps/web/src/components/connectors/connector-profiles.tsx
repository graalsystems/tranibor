// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useIsOrgAdmin } from "@/components/data-class-field";
import { Badge, Button } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { OrgConnector } from "@/lib/types";

/**
 * The profiles a remote MCP server implements (ADR 0387): the administrator says which, the platform proves it on
 * the tools the last discovery listed. What it refuses, and why a claim stopped holding, is shown in its words.
 */
export function ConnectorProfiles({ org, instance }: { org: string; instance: OrgConnector }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const canEdit = useIsOrgAdmin();
  const declared = useQuery({ queryKey: ["plugin-profiles", org], queryFn: () => api.pluginProfiles(org) });
  const claims = instance.profiles ?? [];
  const [refusal, setRefusal] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const claimed = claims.map((c) => c.profile);
  const names = [...new Set([...(declared.data?.items.map((p) => p.profile) ?? []), ...claimed])].sort();
  if (names.length === 0) return <span className="text-ink-muted">{t("partsB.connectorProfiles.none")}</span>;

  const toggle = async (profile: string, on: boolean) => {
    setSaving(true);
    setRefusal([]);
    try {
      const implemented = on ? [...claimed, profile] : claimed.filter((p) => p !== profile);
      await api.updateOrgConnector(org, instance.name, { implements: implemented });
      await client.invalidateQueries({ queryKey: ["org-connectors", org] });
    } catch (cause) {
      const problem = cause instanceof ApiError ? cause.problem : undefined;
      const reasons = ((problem?.errors ?? []) as { msg?: string }[]).flatMap((e) => (e.msg ? [e.msg] : []));
      setRefusal(reasons.length ? reasons : [(cause as Error).message]);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-2" data-testid={`connector-profiles-${instance.name}`}>
      {names.map((profile) => {
        const claim = claims.find((c) => c.profile === profile);
        return (
          <div key={profile} className="space-y-1">
            <span className="inline-flex flex-wrap items-center gap-2">
              <code className="text-xs">{profile}</code>
              {claim && (
                <Badge tone={claim.problems.length ? "danger" : "ok"}>
                  {claim.problems.length
                    ? t("partsB.connectorProfiles.broken")
                    : t("partsB.connectorProfiles.kept")}
                </Badge>
              )}
              {canEdit && (
                <Button
                  size="sm"
                  disabled={saving}
                  aria-label={t(
                    claim ? "partsB.connectorProfiles.removeNamed" : "partsB.connectorProfiles.addNamed",
                    { profile },
                  )}
                  onClick={() => void toggle(profile, !claim)}
                >
                  {t(claim ? "partsB.connectorProfiles.remove" : "partsB.connectorProfiles.add")}
                </Button>
              )}
            </span>
            {claim && claim.problems.length > 0 && <Reasons reasons={claim.problems} />}
          </div>
        );
      })}
      {refusal.length > 0 && (
        <div role="alert" className="space-y-1">
          <p>{t("partsB.connectorProfiles.refused")}</p>
          <Reasons reasons={refusal} />
        </div>
      )}
    </div>
  );
}

function Reasons({ reasons }: { reasons: string[] }) {
  return (
    <ul className="list-disc pl-5 text-xs text-ink-muted" data-verbatim>
      {reasons.map((reason) => (
        <li key={reason}>{reason}</li>
      ))}
    </ul>
  );
}
