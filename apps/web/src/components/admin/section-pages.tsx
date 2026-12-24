// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";
import {
  BoutonDAction,
  Cellule,
  rowKeyOf,
  sectionBlockHref,
  useSectionRows,
} from "@/components/admin/section";
import { Card, Empty, ErrorNote } from "@/components/ui";
import { useAdminSections } from "@/lib/admin-sections";
import { actionsOf } from "@/lib/section-actions";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { AdminSection, AdminTable } from "@/lib/types";

/** The section `id` and its table block `index`, as the caller is served them (ADR 0032). */
function useTableBlock(
  id: string,
  index: string,
):
  | { state: "reading" | "error" | "missing"; error?: unknown }
  | { state: "found"; section: AdminSection; bloc: AdminTable; href: string } {
  const { org } = useSession();
  const sections = useAdminSections(org);
  if (sections.error) return { state: "error", error: sections.error };
  if (!sections.data) return { state: "reading" };
  const section = sections.data.find((candidate) => candidate.id === id);
  const position = Number(index);
  const bloc = Number.isInteger(position)
    ? section?.blocks[position]
    : undefined;
  if (!section || bloc?.kind !== "table") return { state: "missing" };
  return {
    state: "found",
    section,
    bloc,
    href: sectionBlockHref(section.id, position),
  };
}

function Back({ section, bloc }: { section: AdminSection; bloc: AdminTable }) {
  const { t } = useMessages();
  return (
    <p className="text-sm">
      <Link href={`/admin/x/${encodeURIComponent(section.id)}`}>
        {t("admin.sectionBlocks.backToList", {
          title: `${section.title} › ${bloc.title}`,
        })}
      </Link>
    </p>
  );
}

function NotFound({
  found,
}: {
  found: { state: "reading" | "error" | "missing"; error?: unknown };
}): ReactNode {
  const { t } = useMessages();
  if (found.state === "error")
    return <ErrorNote>{String(found.error)}</ErrorNote>;
  if (found.state === "reading")
    return <Empty>{t("admin.section.reading")}</Empty>;
  return <Empty title={t("admin.section.noSuchTitle")}>{t("admin.sectionBlocks.noBlock")}</Empty>;
}

/**
 * The creation page of a section's list (OR-1204A, ADR 0265 §4): the table's `create` action, its
 * parameters asked on a page of their own; once done, back to the list. A `reauth` creation comes back
 * here from the identity provider, filled in, and waits for a new confirmation (S42-04b).
 */
export function SectionCreatePage({ id, index }: { id: string; index: string }) {
  const { org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const found = useTableBlock(id, index);
  if (found.state !== "found") return <NotFound found={found} />;
  const { section, bloc } = found;
  const list = `/admin/x/${encodeURIComponent(section.id)}`;
  return (
    <div className="space-y-4" data-testid="admin-section-create">
      <Back section={section} bloc={bloc} />
      {bloc.create ? (
        <Card title={bloc.create.label}>
          {bloc.create.description && (
            <p className="mb-3 text-sm text-ink-muted">
              {bloc.create.description}
            </p>
          )}
          <BoutonDAction
            action={bloc.create}
            org={org}
            openAtFirst
            onCancel={() => router.push(list)}
            onDone={() => {
              void client.invalidateQueries({ queryKey: ["admin-table", org] });
              router.push(list);
            }}
          />
        </Card>
      ) : (
        <Empty>{t("admin.sectionBlocks.noCreate")}</Empty>
      )}
    </div>
  );
}

/**
 * A row of a section's list (OR-1204A, ADR 0265 §5): every field the list returned for it, the declared
 * columns first with their format, and its row actions. The row is read from the list (an extension serves
 * no route for one row); a row the list no longer holds (deleted, renamed) says so.
 */
export function SectionRowPage({
  id,
  index,
  rowKey,
}: {
  id: string;
  index: string;
  rowKey: string;
}) {
  const found = useTableBlock(id, index);
  if (found.state !== "found") return <NotFound found={found} />;
  return <RowView section={found.section} bloc={found.bloc} rowKey={rowKey} />;
}

function RowView({
  section,
  bloc,
  rowKey,
}: {
  section: AdminSection;
  bloc: AdminTable;
  rowKey: string;
}) {
  const { org } = useSession();
  const { t } = useMessages();
  const rows = useSectionRows(bloc, org);
  const row = rows.data?.find((candidate) => rowKeyOf(bloc, candidate) === rowKey);
  const declared = new Set(bloc.columns.map((colonne) => colonne.key));
  const others = row ? Object.keys(row).filter((key) => !declared.has(key)) : [];
  return (
    <div className="space-y-4" data-testid="admin-section-row">
      <Back section={section} bloc={bloc} />
      {rows.error && <ErrorNote>{String(rows.error)}</ErrorNote>}
      {!rows.data && !rows.error && <Empty>{t("admin.sectionBlocks.reading")}</Empty>}
      {rows.data && !row && <Empty>{t("admin.sectionBlocks.noRow")}</Empty>}
      {row && (
        <Card title={rowKey} verbatimTitle>
          <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm [&_dd]:wrap-anywhere">
            {bloc.columns.map((colonne) => (
              <div key={colonne.key} className="contents">
                <dt className="text-ink-muted">{colonne.label}</dt>
                <dd data-verbatim>
                  <Cellule valeur={row[colonne.key]} format={colonne.format} />
                </dd>
              </div>
            ))}
            {others.map((key) => (
              <div key={key} className="contents">
                <dt className="font-mono text-xs text-ink-muted">{key}</dt>
                <dd data-verbatim>
                  <Cellule valeur={row[key]} />
                </dd>
              </div>
            ))}
          </dl>
          {actionsOf(bloc.row_actions, row).length > 0 && (
            <div className="mt-4 flex flex-wrap items-start gap-2">
              {actionsOf(bloc.row_actions, row).map((action) => (
                <BoutonDAction
                  key={action.label}
                  action={action}
                  org={org}
                  itemKey={rowKey}
                  row={row}
                  onDone={() => void rows.refetch()}
                />
              ))}
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
