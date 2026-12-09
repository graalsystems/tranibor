// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { CopyableValue } from "@/components/admin/copyable-value";
import {
  useExcludedBy,
  useFormRead,
  useSectionRows,
} from "@/components/admin/section";
import { Badge, Card } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { formStatus, instanceStatus, keptBlocks } from "@/lib/identity";
import type { AdminForm, AdminSection, AdminTable } from "@/lib/types";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 space-y-1">
      <dt className="text-xs font-medium text-ink-muted">{label}</dt>
      <dd className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
        {children}
      </dd>
    </div>
  );
}

function FormFact({
  bloc,
  blocks,
  org,
}: {
  bloc: AdminForm;
  blocks: AdminSection["blocks"];
  org: string;
}) {
  const { t } = useMessages();
  const excludedBy = useExcludedBy(bloc, blocks, org);
  const read = useFormRead(bloc, org);
  const status = formStatus(
    bloc.schema as {
      properties?: Record<string, unknown>;
      required?: string[];
    },
    read.data,
  );
  return (
    <Fact label={bloc.title}>
      {status && (
        <Badge tone={status === "configured" ? "ok" : "neutral"}>
          {status === "configured"
            ? t("admin.identity.status.configured")
            : excludedBy.length > 0
              ? t("admin.identity.status.excluded")
              : t("admin.identity.status.notSetUp")}
        </Badge>
      )}
    </Fact>
  );
}

function TableFact({ bloc, org }: { bloc: AdminTable; org: string }) {
  const rows = useSectionRows(bloc, org);
  return (
    <Fact label={bloc.title}>
      {rows.data && <span className="font-medium">{rows.data.length}</span>}
    </Fact>
  );
}

/**
 * Identity at a glance: the instance's sign-in (platform administrators) and one fact per form or table
 * block the identity sections declare. It reads what the page below reads, under the same query keys.
 */
export function IdentityOverview({
  sections,
  org,
}: {
  sections: AdminSection[];
  org: string;
}) {
  const { t } = useMessages();
  const identity = useQuery({
    queryKey: ["platform-identity"],
    queryFn: () => api.platformIdentity(),
    retry: false,
  });
  const instance = identity.data ? instanceStatus(identity.data.items) : null;
  const blocks = sections.flatMap((section) =>
    keptBlocks(section).map(({ bloc, index }) => ({
      bloc,
      blocks: section.blocks,
      key: `${section.id}-${index}`,
    })),
  );
  const facts = blocks.filter(
    ({ bloc }) => bloc.kind === "form" || bloc.kind === "table",
  );
  if (!instance && facts.length === 0) return null;
  return (
    <Card title={t("admin.identity.overview.title")}>
      <dl className="grid gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
        {instance && (
          <>
            <Fact label={t("admin.identity.overview.instance")}>
              {instance.issuerHost ? (
                <>
                  <Badge tone="ok">
                    {t("admin.instanceIdentity.group.oidc")}
                  </Badge>
                  <CopyableValue
                    value={instance.issuerHost}
                    label={t("admin.identity.overview.instance")}
                  />
                </>
              ) : (
                <Badge tone="warn">
                  {t("admin.identity.overview.devIssuer")}
                </Badge>
              )}
            </Fact>
            {instance.secret && (
              <Fact label={t("admin.identity.overview.secret")}>
                <Badge tone={instance.secret === "set" ? "ok" : "danger"}>
                  {instance.secret === "set"
                    ? t("admin.instanceIdentity.value.set")
                    : t("admin.instanceIdentity.missing")}
                </Badge>
              </Fact>
            )}
            <Fact label={t("admin.identity.overview.devLogin")}>
              <Badge tone={instance.devLogin ? "warn" : "neutral"}>
                {instance.devLogin
                  ? t("admin.instanceIdentity.value.enabled")
                  : t("admin.instanceIdentity.value.disabled")}
              </Badge>
            </Fact>
            <Fact label={t("admin.identity.overview.mcp")}>
              <Badge tone={instance.mcpOAuth ? "ok" : "neutral"}>
                {instance.mcpOAuth
                  ? t("admin.instanceIdentity.value.enabled")
                  : t("admin.instanceIdentity.value.disabled")}
              </Badge>
            </Fact>
          </>
        )}
        {facts.map(({ bloc, blocks: siblings, key }) =>
          bloc.kind === "form" ? (
            <FormFact key={key} bloc={bloc} blocks={siblings} org={org} />
          ) : bloc.kind === "table" ? (
            <TableFact key={key} bloc={bloc} org={org} />
          ) : null,
        )}
      </dl>
    </Card>
  );
}
