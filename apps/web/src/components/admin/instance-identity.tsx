// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { CopyableValue } from "@/components/admin/copyable-value";
import { Badge, Card, LEGENDE, ReadState } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  groupInstanceRows,
  instanceValueKind,
  rowLabel,
  type InstanceRow,
} from "@/lib/identity";

function Value({ row }: { row: InstanceRow }) {
  const { t } = useMessages();
  switch (instanceValueKind(row)) {
    case "missing":
      return <Badge tone="danger">{t("admin.instanceIdentity.missing")}</Badge>;
    case "set":
      return <Badge tone="ok">{t("admin.instanceIdentity.value.set")}</Badge>;
    case "enabled":
      return (
        <Badge tone="ok">{t("admin.instanceIdentity.value.enabled")}</Badge>
      );
    case "disabled":
      return (
        <Badge tone="neutral">
          {t("admin.instanceIdentity.value.disabled")}
        </Badge>
      );
    case "unset":
      return (
        <span className="text-ink-muted">
          {row.value === "none"
            ? t("admin.instanceIdentity.value.none")
            : t("admin.instanceIdentity.value.notConfigured")}
        </span>
      );
    case "identifier":
      return <CopyableValue value={row.value} label={rowLabel(row, t)} />;
    default:
      return (
        <span className="text-sm [overflow-wrap:anywhere]" data-verbatim>
          {row.value}
        </span>
      );
  }
}

/**
 * How people sign in to this instance (S42-03): the deployment's sign-in configuration, read-only,
 * grouped by what it configures. A secret is never shown, only whether it is set. Hidden for a reader who
 * is not a platform administrator (the route answers 403).
 */
export function InstanceIdentityCard() {
  const { t } = useMessages();
  const identity = useQuery({
    queryKey: ["platform-identity"],
    queryFn: () => api.platformIdentity(),
    retry: false,
  });
  if (identity.error instanceof ApiError && identity.error.status === 403)
    return null;
  const groups = groupInstanceRows(identity.data?.items ?? []);
  return (
    <Card
      title={t("admin.instanceIdentity.title")}
      action={
        <Badge tone="neutral">{t("admin.instanceIdentity.readOnly")}</Badge>
      }
      data-testid="instance-identity"
    >
      <p className="mb-4 text-xs text-ink-muted">
        {t("admin.instanceIdentity.note")}
      </p>
      <ReadState
        lecture={identity}
        quoi={t("admin.instanceIdentity.reading")}
      />
      <div className="space-y-5">
        {groups.map(({ group, rows }) => (
          <section
            key={group}
            aria-label={t(`admin.instanceIdentity.group.${group}`)}
          >
            <h3 className={`mb-1 ${LEGENDE}`}>
              {t(`admin.instanceIdentity.group.${group}`)}
            </h3>
            <dl className="divide-y divide-line text-sm">
              {rows.map((row) => (
                <div
                  key={row.key}
                  className="grid gap-1 py-2 sm:grid-cols-[minmax(10rem,18rem)_minmax(0,1fr)] sm:gap-4"
                >
                  <dt className="text-ink-muted">{rowLabel(row, t)}</dt>
                  <dd className="flex min-w-0 flex-wrap items-center gap-2">
                    <Value row={row} />
                    {row.source !== "settings" && (
                      <span className="text-xs text-ink-muted">
                        {row.source === "derived"
                          ? t("admin.instanceIdentity.source.derived")
                          : t("admin.instanceIdentity.source.default")}
                      </span>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </Card>
  );
}
