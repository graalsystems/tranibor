// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { ProjectOperation } from "@/lib/types";

const PAGE_SIZE = 50;
const POLITIQUES = ["allowed", "approval", "forbidden"];
const TON = { allowed: "ok", approval: "warn", forbidden: "danger" } as const;

/** What a project can choose: the organisation's policy, or stricter (ADR 0034). */
export function allowedChoices(organisationPolicy: string): string[] {
  return POLITIQUES.slice(Math.max(0, POLITIQUES.indexOf(organisationPolicy)));
}

/**
 * The operations the organisation opens to this project, and what it tightens of them. Nothing widens
 * there: the choice offers only the organisation's policy or stricter.
 */
export function ProjectOperations({ slug }: { slug: string }) {
  const { t } = useMessages();
  const operations = useInfiniteQuery({
    queryKey: ["project-operations", slug],
    queryFn: ({ pageParam }) =>
      api.projectOperations(slug, { cursor: pageParam, limit: PAGE_SIZE }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const rows = operations.data?.pages.flatMap((page) => page.items) ?? [];
  if (operations.error)
    return <ErrorNote>{String(operations.error)}</ErrorNote>;
  if (rows.length === 0) return null;
  return (
    <Card title={t("partsB.projectOperations.title")} className="lg:col-span-2">
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-testid="project-operations">
          <thead className="text-left text-xs text-ink-muted">
            <tr>
              <th className="py-1 font-normal">
                {t("partsB.projectOperations.col.connector")}
              </th>
              <th className="py-1 font-normal">
                {t("partsB.projectOperations.col.operation")}
              </th>
              <th className="py-1 font-normal">
                {t("partsB.projectOperations.col.organisation")}
              </th>
              <th className="py-1 font-normal">
                {t("partsB.projectOperations.col.project")}
              </th>
              <th className="py-1 font-normal">
                {t("partsB.projectOperations.col.effective")}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((o) => (
              <Row
                key={`${o.connector}/${o.operation}`}
                slug={slug}
                operation={o}
              />
            ))}
          </tbody>
        </table>
      </div>
      {operations.hasNextPage && (
        <div className="mt-3 flex justify-center">
          <Button
            size="sm"
            onClick={() => void operations.fetchNextPage()}
            disabled={operations.isFetchingNextPage}
          >
            {t("partsB.projectOperations.more")}
          </Button>
        </div>
      )}
    </Card>
  );
}

function Row({
  slug,
  operation,
}: {
  slug: string;
  operation: ProjectOperation;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [erreur, setErreur] = useState<string | null>(null);
  async function agir(gesture: () => Promise<unknown>) {
    setErreur(null);
    try {
      await gesture();
      await client.invalidateQueries({
        queryKey: ["project-operations", slug],
      });
    } catch (cause) {
      setErreur(
        cause instanceof Error
          ? cause.message
          : t("partsB.projectOperations.refused"),
      );
    }
  }
  const id = `resserrer-${operation.connector}-${operation.operation}`;
  return (
    <tr className="border-t border-line">
      <td className="py-2 text-xs">{operation.connector}</td>
      <td>
        <code>{operation.operation}</code>{" "}
        <span className="text-xs text-ink-muted">{operation.access}</span>
        {erreur && <ErrorNote>{erreur}</ErrorNote>}
      </td>
      <td>
        <Badge
          tone={TON[operation.org_policy as keyof typeof TON] ?? "neutral"}
        >
          {operation.org_policy}
        </Badge>
      </td>
      <td className="whitespace-nowrap">
        <label className="sr-only" htmlFor={id}>
          {t("partsB.projectOperations.policyFor", {
            operation: operation.operation,
          })}
        </label>
        <Select
          id={id}
          className="w-auto"
          value={operation.project_policy ?? ""}
          onChange={(event) =>
            void agir(() =>
              event.target.value
                ? api.tightenProjectOperation(
                    slug,
                    operation.connector,
                    operation.operation,
                    event.target.value,
                  )
                : api.relaxProjectOperation(
                    slug,
                    operation.connector,
                    operation.operation,
                  ),
            )
          }
        >
          <option value="">{t("partsB.projectOperations.asOrg")}</option>
          {allowedChoices(operation.org_policy).map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </Select>
        {operation.project_policy && (
          <span className="ml-2">
            <Button
              size="sm"
              onClick={() =>
                void agir(() =>
                  api.relaxProjectOperation(
                    slug,
                    operation.connector,
                    operation.operation,
                  ),
                )
              }
            >
              {t("partsB.projectOperations.reset")}
            </Button>
          </span>
        )}
      </td>
      <td>
        <Badge
          tone={
            TON[operation.effective_policy as keyof typeof TON] ?? "neutral"
          }
        >
          {operation.effective_policy}
        </Badge>
      </td>
    </tr>
  );
}
