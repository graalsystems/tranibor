// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApprovalCondition, ConditionEditor } from "@/components/connectors/approval-condition";
import { Badge, Button, Card, ErrorNote, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { ProjectOperation } from "@/lib/types";

const PAGE_SIZE = 50;
const POLITIQUES = ["allowed", "after_person", "approval", "forbidden"];
const TON = { allowed: "ok", after_person: "warn", approval: "warn", forbidden: "danger" } as const;
/** The policies under which a call may still go without an approval: a condition decides something there. */
const CONDITIONED = ["allowed", "after_person"];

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
        <Conditions slug={slug} operation={operation} act={agir} />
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
                    keptRule(operation, event.target.value),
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

/**
 * What a new policy keeps of the project's rule. The PUT replaces the rule whole, so a policy chosen alone
 * cleared its argument constraint (ADR 0128) and its approval condition (ADR 0250) (#2993). The constraint
 * stays; the condition stays only beside `allowed` and `after_person`, as `approval` or `forbidden` already ask a person or
 * refuse every call and the API refuses a condition that would never decide anything (ADR 0250 §6).
 */
function keptRule(
  operation: Pick<ProjectOperation, "project_arguments" | "project_approval_when">,
  policy: string,
): { arguments: Record<string, unknown> | null; approval_when: Record<string, unknown> | null } {
  return {
    arguments: operation.project_arguments ?? null,
    approval_when: CONDITIONED.includes(policy) ? (operation.project_approval_when ?? null) : null,
  };
}

/**
 * The approval conditions over this operation's arguments (ADR 0250): the organisation's and this project's,
 * either of which asks a person when a call matches it. Folded, as the schema is long; the summary says that
 * the operation's approval depends on the call. On an operation this project leaves allowed, the project's
 * condition is written here: the rule is put again with its policy and its constraint, which a PUT would
 * otherwise clear; cleared on a rule that holds nothing else, the rule goes.
 */
function Conditions({
  slug,
  operation,
  act,
}: {
  slug: string;
  operation: ProjectOperation;
  act: (gesture: () => Promise<unknown>) => Promise<void>;
}) {
  const { t } = useMessages();
  const levels = [
    ["organisation", operation.org_approval_when],
    ["project", operation.project_approval_when],
  ].filter((entry): entry is [string, Record<string, unknown>] => Boolean(entry[1]));
  const writable = CONDITIONED.includes(operation.effective_policy);
  if (levels.length === 0 && !writable) return null;
  // A project's `allowed` holds nothing by itself: a project only tightens (ADR 0034), and setting a condition
  // writes the rule with that policy. Cleared, such a rule would stay behind as an `allowed` line with a Reset.
  const holdsNothingElse =
    (!operation.project_policy ||
      operation.project_policy === "allowed" ||
      (operation.project_policy === "after_person" && operation.org_policy === "after_person")) &&
    !operation.project_arguments;
  const save = (condition: Record<string, unknown> | null) =>
    act(() =>
      condition === null && holdsNothingElse
        ? api.relaxProjectOperation(slug, operation.connector, operation.operation)
        : api.tightenProjectOperation(
            slug,
            operation.connector,
            operation.operation,
            operation.project_policy ?? operation.org_policy,
            { arguments: operation.project_arguments ?? null, approval_when: condition },
          ),
    );
  return (
    <details
      className="mt-1"
      data-testid={`conditions-${operation.connector}-${operation.operation}`}
    >
      <summary className="cursor-pointer text-xs">
        {levels.length > 0 ? (
          <Badge tone="waiting">{t("admin.connectors.condition.badge")}</Badge>
        ) : (
          <span className="text-ink-muted underline">
            {t("partsB.projectOperations.addCondition")}
          </span>
        )}
      </summary>
      <div className="mt-1 space-y-2">
        {levels.map(([level, condition]) => (
          <ApprovalCondition key={level} level={level} condition={condition} />
        ))}
        {writable && (
          <ConditionEditor
            id={`project-condition-${operation.connector}-${operation.operation}`}
            name={operation.operation}
            current={operation.project_approval_when}
            onSave={save}
          />
        )}
      </div>
    </details>
  );
}
