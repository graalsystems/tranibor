// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { rendererFor } from "@/components/admin/audit/renderers";
import { OutcomeBadge } from "@/components/admin/audit/outcome-badge";
import { CopyButton } from "@/components/ask/message-actions";
import { Badge, Breadcrumbs, Card, Empty, ErrorNote, ReadState, StateBadge } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { actionLabel, correlatedIds, shortId, targetHref } from "@/lib/audit";
import { fullDate, relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { AuditEntryDetail } from "@/lib/types";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

function Hash({ value }: { value: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <code className="text-xs" title={value} data-verbatim>
        {value.slice(0, 12)}
      </code>
      <CopyButton text={value} />
    </span>
  );
}

function Check({ ok, yes, no }: { ok: boolean; yes: string; no: string }) {
  return <Badge tone={ok ? "succeeded" : "failed"}>{ok ? yes : no}</Badge>;
}

function Integrity({ entry }: { entry: AuditEntryDetail }) {
  const { t } = useMessages();
  const integrity = entry.integrity;
  if (!integrity) return <span className="text-ink-muted">{t("admin.audit.integrity.none")}</span>;
  return (
    <div className="space-y-1.5">
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span data-verbatim>#{integrity.seq}</span>
        <Hash value={integrity.hash} />
        <span className="text-xs text-ink-muted">{t("admin.audit.integrity.previous")}</span>
        <Hash value={integrity.prev_hash} />
      </p>
      <p className="flex flex-wrap gap-2">
        <Check ok={integrity.content_matches} yes={t("admin.audit.integrity.contentOk")} no={t("admin.audit.integrity.contentBad")} />
        <Check ok={integrity.links_to_previous} yes={t("admin.audit.integrity.linkOk")} no={t("admin.audit.integrity.linkBad")} />
      </p>
      <p className="text-xs text-ink-muted">{t("admin.audit.integrity.note")}</p>
    </div>
  );
}

function Actor({ entry, org }: { entry: AuditEntryDetail; org: string | null }) {
  const name = entry.actor_name || entry.actor_email || entry.actor_id;
  const member = entry.actor_kind === "user" && entry.actor_id && entry.org === org && org;
  const label = <span data-verbatim>{name ?? "—"}</span>;
  return (
    <span className="flex flex-wrap items-center gap-2">
      <StateBadge state={entry.actor_kind} display={entry.actor_kind} kind="work" />
      {member ? (
        <Link href={`/admin/members/${encodeURIComponent(entry.actor_id ?? "")}`} className="text-accent hover:underline">
          {label}
        </Link>
      ) : (
        label
      )}
      {entry.actor_email && entry.actor_name && <span className="text-ink-muted">{entry.actor_email}</span>}
    </span>
  );
}

/**
 * One audit entry (ADR 0276): the facts every entry has, then a body that depends on the action. The API answers
 * 404 for an entry that does not exist and for one of an organisation this person does not read, so the page
 * says both the same way.
 */
export function AuditEntryView({ id, org }: { id: string; org: string | null }) {
  const read = useQuery({ queryKey: ["audit", "entry", id], queryFn: () => api.auditEntry(id), retry: false });
  return <AuditEntryResult id={id} org={org} read={read} />;
}

/** What the read shows: the entry, or the way it failed. Apart from the query so that each state can be drawn alone. */
export function AuditEntryResult({
  id,
  org,
  read,
}: {
  id: string;
  org: string | null;
  read: Parameters<typeof ReadState>[0]["lecture"] & { data?: AuditEntryDetail; error: unknown };
}) {
  const { t } = useMessages();
  const trail = (
    <Breadcrumbs steps={[{ label: t("admin.audit.title"), href: "/admin/audit" }, { label: shortId(id) }]} />
  );
  if (read.error instanceof ApiError && read.error.status === 404) {
    return (
      <div className="space-y-4">
        {trail}
        <Empty title={t("admin.audit.detail.notFoundTitle")}>{t("admin.audit.detail.notFound")}</Empty>
      </div>
    );
  }
  if (read.error) {
    return (
      <div className="space-y-4">
        {trail}
        <ErrorNote>{String(read.error)}</ErrorNote>
      </div>
    );
  }
  const entry = read.data;
  if (!entry) {
    return (
      <div className="space-y-4">
        {trail}
        <ReadState lecture={read} quoi={t("admin.audit.detail.what")} />
      </div>
    );
  }
  const { Body } = rendererFor(entry.action);
  const href = targetHref(entry, org);
  const related = correlatedIds(entry);
  return (
    <div className="space-y-4">
      {trail}
      <Card title={actionLabel(t, entry.action)} verbatimTitle>
        <dl className="grid grid-cols-[minmax(8rem,max-content)_1fr] gap-x-4 gap-y-2 text-sm">
          <Row label={t("admin.audit.trace")}>
            <span className="inline-flex items-center gap-1">
              <code className="text-xs" data-verbatim>
                {entry.id}
              </code>
              <CopyButton text={entry.id} />
            </span>
          </Row>
          <Row label={t("admin.calls.when")}>
            <span title={entry.ts}>
              {fullDate(entry.ts)} <span className="text-ink-muted">({relative(entry.ts)})</span>
            </span>
          </Row>
          <Row label={t("admin.audit.actor")}>
            <Actor entry={entry} org={org} />
          </Row>
          <Row label={t("admin.audit.action")}>
            <code className="text-xs" data-verbatim>
              {entry.action}
            </code>
          </Row>
          <Row label={t("admin.audit.target")}>
            {entry.target_type || entry.target_id ? (
              <span className="inline-flex flex-wrap items-center gap-1">
                <span data-verbatim>{entry.target_type}</span>
                {entry.target_id && (
                  <>
                    <code className="text-xs" title={entry.target_id} data-verbatim>
                      {entry.target_id}
                    </code>
                    <CopyButton text={entry.target_id} />
                  </>
                )}
                {href && (
                  <Link href={href} className="text-accent hover:underline">
                    {t("admin.audit.detail.openTarget")}
                  </Link>
                )}
              </span>
            ) : (
              "—"
            )}
          </Row>
          <Row label={t("admin.audit.organisation")}>
            <span data-verbatim>{entry.org ?? t("admin.audit.platform")}</span>
          </Row>
          <Row label={t("admin.audit.outcome")}>
            <OutcomeBadge entry={entry} />
          </Row>
          {related.length > 0 && (
            <Row label={t("admin.audit.detail.correlated")}>
              <ul className="flex flex-wrap gap-x-4 gap-y-1">
                {related.map((item) => (
                  <li key={item.key} className="flex items-center gap-1">
                    <code className="text-xs text-ink-muted">{item.key}</code>
                    <span data-verbatim>{item.value}</span>
                    <CopyButton text={item.value} />
                  </li>
                ))}
              </ul>
            </Row>
          )}
          <Row label={t("admin.audit.integrity.title")}>
            <Integrity entry={entry} />
          </Row>
        </dl>
      </Card>
      <Card title={t("admin.audit.detail.body")}>
        <Body entry={entry} org={org} />
      </Card>
    </div>
  );
}
