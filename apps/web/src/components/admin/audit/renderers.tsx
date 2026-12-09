// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { CopyButton } from "@/components/ask/message-actions";
import { Disclosure } from "@/components/ui";
import { api } from "@/lib/api";
import { actionFamily, consumedKeys, changePairs, targetHref, type FamilyKey } from "@/lib/audit";
import { diffLines } from "@/lib/diff";
import { useMessages } from "@/lib/i18n";
import type { AuditEntryDetail } from "@/lib/types";

/**
 * How an entry's body is shown, by action family (ADR 0276). Every renderer ends with the keys it did not
 * headline and the raw payload: a specific view never hides a field, which is what makes the fallback safe.
 */
export interface AuditRenderer {
  family: FamilyKey | "other";
  matches: (action: string) => boolean;
  Body: (props: { entry: AuditEntryDetail; org: string | null }) => ReactNode;
}

type Payload = Record<string, unknown>;

const isScalar = (value: unknown): value is string | number | boolean | null =>
  value === null || ["string", "number", "boolean"].includes(typeof value);
const payloadOf = (entry: Pick<AuditEntryDetail, "payload">): Payload => entry.payload ?? {};
const pretty = (value: unknown) => JSON.stringify(value, null, 2) ?? "null";

/** One payload value: a scalar as text, a list of scalars as a list, anything else as JSON. */
export function Value({ value }: { value: unknown }) {
  if (value === undefined || value === null || value === "") return <span className="text-ink-muted">—</span>;
  if (isScalar(value)) return <span data-verbatim>{String(value)}</span>;
  if (Array.isArray(value) && value.every(isScalar)) {
    return (
      <ul className="flex flex-wrap gap-1">
        {value.map((item, index) => (
          <li key={index} className="rounded-sm bg-surface-muted px-1.5 py-0.5 text-xs" data-verbatim>
            {String(item)}
          </li>
        ))}
      </ul>
    );
  }
  return (
    <code className="text-xs break-all" data-verbatim>
      {JSON.stringify(value)}
    </code>
  );
}

/** A definition list of payload fields, the key as the API wrote it. */
export function KeyValueList({ items }: { items: [string, unknown][] }) {
  if (items.length === 0) return null;
  return (
    <dl className="grid grid-cols-[minmax(8rem,max-content)_1fr] gap-x-4 gap-y-1.5 text-sm">
      {items.map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="text-ink-muted">
            <code className="text-xs">{key}</code>
          </dt>
          <dd className="min-w-0">
            <Value value={value} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** What changed: scalars side by side, objects and lists as a line diff of their JSON. */
export function ChangeTable({ payload }: { payload: Payload }) {
  const { t } = useMessages();
  const pairs = changePairs(payload);
  if (pairs.length === 0) return null;
  return (
    <table className="w-full text-sm" aria-label={t("admin.audit.detail.changes")}>
      <thead>
        <tr className="text-left text-xs text-ink-muted">
          <th className="pr-4 font-medium">{t("admin.audit.detail.field")}</th>
          <th className="pr-4 font-medium">{t("admin.audit.detail.before")}</th>
          <th className="font-medium">{t("admin.audit.detail.after")}</th>
        </tr>
      </thead>
      <tbody>
        {pairs.map((pair) => (
          <tr key={pair.field} className="align-top">
            <th scope="row" className="pr-4 py-1 text-left font-normal">
              <code className="text-xs">{pair.field}</code>
            </th>
            {isScalar(pair.before) && isScalar(pair.after) ? (
              <>
                <td className="pr-4 py-1">
                  <Value value={pair.before} />
                </td>
                <td className="py-1">
                  <Value value={pair.after} />
                </td>
              </>
            ) : (
              <td colSpan={2} className="py-1">
                <pre className="overflow-x-auto font-mono text-xs" data-verbatim>
                  {diffLines(pretty(pair.before), pretty(pair.after)).map((line, index) => (
                    <div
                      key={index}
                      className={line.kind === "add" ? "bg-succeeded-soft" : line.kind === "del" ? "bg-failed-soft" : ""}
                    >
                      {line.kind === "add" ? "+ " : line.kind === "del" ? "− " : "  "}
                      {line.text}
                    </div>
                  ))}
                </pre>
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The whole payload as JSON, closed. */
export function RawJson({ payload }: { payload: Payload }) {
  const { t } = useMessages();
  return (
    <Disclosure title={t("admin.audit.detail.raw")}>
      <pre className="overflow-x-auto font-mono text-xs" data-verbatim>
        {pretty(payload)}
      </pre>
    </Disclosure>
  );
}

function Related({ href, label }: { href: string | null; label: string }) {
  if (!href) return null;
  return (
    <p className="text-sm">
      <Link href={href} className="text-accent hover:underline">
        {label}
      </Link>
    </p>
  );
}

/** The skeleton of every body: extras, the changes, the headline keys, the rest, the raw JSON. */
function Frame({
  entry,
  headline,
  children,
}: {
  entry: AuditEntryDetail;
  headline: string[];
  children?: ReactNode;
}) {
  const { t } = useMessages();
  const payload = payloadOf(entry);
  const consumed = consumedKeys(payload);
  const shown = headline.filter((key) => key in payload && !consumed.has(key));
  const rest = Object.keys(payload).filter((key) => !shown.includes(key) && !consumed.has(key));
  return (
    <div className="space-y-4">
      {children}
      <ChangeTable payload={payload} />
      <KeyValueList items={shown.map((key) => [key, payload[key]])} />
      {rest.length > 0 && (
        <section className="space-y-2">
          <h3 className="text-xs font-medium text-ink-muted">{t("admin.audit.detail.otherFields")}</h3>
          <KeyValueList items={rest.map((key) => [key, payload[key]])} />
        </section>
      )}
      <RawJson payload={payload} />
    </div>
  );
}

const text = (value: unknown): string | null => (typeof value === "string" && value ? value : null);

function ConnectorBody({ entry, org }: { entry: AuditEntryDetail; org: string | null }) {
  const { t } = useMessages();
  const name = text(payloadOf(entry).name) ?? text(payloadOf(entry).connector);
  const href = entry.org === org && org && name ? `/connectors/installed/${encodeURIComponent(name)}` : null;
  return (
    <Frame entry={entry} headline={["name", "connector", "operation", "config_changed", "policy", "arguments"]}>
      <Related href={href} label={t("admin.audit.detail.openConnector", { name: name ?? "" })} />
    </Frame>
  );
}

function MemberBody({ entry, org }: { entry: AuditEntryDetail; org: string | null }) {
  const { t } = useMessages();
  const href = entry.target_type === "user" ? targetHref(entry, org) : null;
  return (
    <Frame entry={entry} headline={["role", "reason", "canal", "channel", "group", "user_id", "email"]}>
      <Related href={href} label={t("admin.audit.detail.openMember")} />
    </Frame>
  );
}

function PluginBody({ entry }: { entry: AuditEntryDetail }) {
  const digest = text(payloadOf(entry).digest);
  return (
    <Frame
      entry={entry}
      headline={["name", "slug", "digest", "kept", "servers", "knowledge", "need", "connector", "enabled", "previous_lift"]}
    >
      {digest && (
        <p className="flex items-center gap-1 text-sm">
          <code className="text-xs" title={digest} data-verbatim>
            {digest.slice(0, 19)}
          </code>
          <CopyButton text={digest} />
        </p>
      )}
    </Frame>
  );
}

/** A run or a work item: their routes need the project's slug, which the entry's id does not give. */
function WorkBody({ entry, org }: { entry: AuditEntryDetail; org: string | null }) {
  const { t } = useMessages();
  const runId = entry.target_type === "run" ? entry.target_id : text(payloadOf(entry).run_id);
  const itemId = entry.target_type === "work_item" ? entry.target_id : text(payloadOf(entry).work_item_id);
  const mine = Boolean(org) && entry.org === org;
  const run = useQuery({
    queryKey: ["audit-run", runId],
    queryFn: () => api.run(runId ?? ""),
    enabled: mine && Boolean(runId),
    retry: false,
  });
  const item = useQuery({
    queryKey: ["audit-work-item", itemId],
    queryFn: () => api.workItem(itemId ?? ""),
    enabled: mine && Boolean(itemId),
    retry: false,
  });
  const runSlug = run.data?.project_slug;
  const itemSlug = item.data?.project_slug;
  return (
    <Frame entry={entry} headline={["reason", "transition", "state", "work_item_id", "run_id", "request_id", "decision"]}>
      {runId && runSlug && (
        <Related
          href={`/p/${encodeURIComponent(runSlug)}/runs/${encodeURIComponent(runId)}`}
          label={t("admin.audit.detail.openRun")}
        />
      )}
      {itemId && itemSlug && (
        <Related
          href={`/p/${encodeURIComponent(itemSlug)}/items/${encodeURIComponent(itemId)}`}
          label={t("admin.audit.detail.openItem")}
        />
      )}
    </Frame>
  );
}

function PolicyBody({ entry, org }: { entry: AuditEntryDetail; org: string | null }) {
  const { t } = useMessages();
  const href = entry.target_type === "egress_rule" ? targetHref(entry, org) : null;
  return (
    <Frame entry={entry} headline={["host", "ports", "port", "name", "tiers"]}>
      <Related href={href} label={t("admin.audit.detail.openRule")} />
    </Frame>
  );
}

function ProjectBody({ entry, org }: { entry: AuditEntryDetail; org: string | null }) {
  const { t } = useMessages();
  const slug = text(payloadOf(entry).slug);
  const name = text(payloadOf(entry).name);
  const workflow =
    entry.action.startsWith("workflow.") && entry.org === org && slug && name
      ? `/p/${encodeURIComponent(slug)}/workflows/${encodeURIComponent(name)}`
      : null;
  return (
    <Frame entry={entry} headline={["name", "slug", "version", "changes", "name_changed", "outpost", "epoch"]}>
      <Related href={workflow ?? targetHref(entry, org)} label={t("admin.audit.detail.openTarget")} />
    </Frame>
  );
}

const plain =
  (headline: string[]) =>
  function PlainBody({ entry }: { entry: AuditEntryDetail }) {
    return <Frame entry={entry} headline={headline} />;
  };

function make(
  family: AuditRenderer["family"],
  Body: AuditRenderer["Body"],
): AuditRenderer {
  return { family, matches: (action) => actionFamily(action) === family, Body };
}

/** The generic view: the changes, every field, the raw JSON. */
export const GENERIC: AuditRenderer = {
  family: "other",
  matches: () => true,
  Body: ({ entry }) => <Frame entry={entry} headline={[]} />,
};

/** First match wins; the last is the fallback. */
export const RENDERERS: readonly AuditRenderer[] = [
  make("connector", ConnectorBody),
  make("member", MemberBody),
  make("plugin", PluginBody),
  make("agent", plain(["slug", "channel", "version", "percent", "scope"])),
  make("work", WorkBody),
  make("credential", plain(["name", "type", "scopes", "project", "kind"])),
  make("policy", PolicyBody),
  make("knowledge", plain(["knowledge_base", "digest", "documents", "bytes", "added", "removed", "changed"])),
  make("project", ProjectBody),
  make("door", plain(["client", "token", "agent", "tool", "write", "issue", "via"])),
  GENERIC,
];

export function rendererFor(action: string): AuditRenderer {
  return RENDERERS.find((renderer) => renderer.matches(action)) ?? GENERIC;
}

