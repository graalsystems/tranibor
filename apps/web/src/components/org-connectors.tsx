// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueries, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Badge, Card, ErrorNote } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { notArchived } from "@/lib/archived-projects";
import { toSentenceCase } from "@/lib/format";
import { translate, useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { isProjectKind, kindLabel, PROJECT_KINDS } from "@/lib/connector-kinds";
import type { ConnectorDto, OrgConnector, ProjectDto } from "@/lib/types";

/**
 * The organisation's connectors fall into two families (review of 7 Oct: "it mixes
 * agents, MCPs and API connectors"): the business systems, which DECLARE their
 * operations, and the MCP servers, whose tools are DISCOVERED. A supplier's agent served
 * over MCP is, for Tranibor, an MCP server.
 */
export function groupConnectors(instances: OrgConnector[]): {
  metier: OrgConnector[];
  mcp: OrgConnector[];
} {
  return {
    metier: instances.filter((instance) => instance.kind !== "mcp"),
    mcp: instances.filter((instance) => instance.kind === "mcp"),
  };
}

export type DeliveryRow = {
  slug: string;
  name: string;
  tools: { kind: string; type: string; status: string }[] | null;
  refusal: string | null;
};

const english: Translate = (key, values) => translate("en", key, values);

/** One row per project: its configured delivery tools, in the order of the requirements, or why they are not seen. */
export function deliveryRows(
  projects: Pick<ProjectDto, "slug" | "name">[],
  lectures: { data?: ConnectorDto[]; error?: unknown }[],
  t: Translate = english,
): DeliveryRow[] {
  return projects.map((project, index) => {
    const lecture = lectures[index] ?? {};
    if (lecture.error) {
      const interdit =
        lecture.error instanceof ApiError && lecture.error.status === 403;
      return {
        slug: project.slug,
        name: project.name,
        tools: null,
        refusal: interdit
          ? t("partsB.orgConnectors.noAccess")
          : t("partsB.orgConnectors.couldNotRead"),
      };
    }
    if (!lecture.data)
      return {
        slug: project.slug,
        name: project.name,
        tools: null,
        refusal: null,
      };
    const tools = lecture.data
      .filter((connector) => isProjectKind(connector.kind))
      .sort(
        (a, b) =>
          PROJECT_KINDS.indexOf(a.kind as never) -
          PROJECT_KINDS.indexOf(b.kind as never),
      )
      .map((connector) => ({
        kind: connector.kind,
        type: connector.type,
        status: connector.status ?? "unknown",
      }));
    return {
      slug: project.slug,
      name: project.name,
      tools: tools,
      refusal: null,
    };
  });
}

/** Each project's delivery tools, read-only: they are set in the project's settings. */
export function DeliveryTools({
  org,
  framed = true,
}: {
  org: string;
  /** In a card of its own, or bare inside a section that already says what it is. */
  framed?: boolean;
}) {
  const { t } = useMessages();
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const list = (projects.data?.items ?? []).filter(notArchived);
  const lectures = useQueries({
    queries: list.map((project) => ({
      queryKey: ["connectors", project.slug],
      queryFn: () => api.connectors(project.slug),
      retry: false,
    })),
  });
  const rows = deliveryRows(list, lectures, t);
  const body = (
      <div className="space-y-3 text-sm" id="delivery">
        <p className="max-w-3xl text-ink-muted">
          {t("partsB.orgConnectors.lead")}
        </p>
        {projects.error ? (
          <ErrorNote>{String(projects.error)}</ErrorNote>
        ) : !projects.data ? (
          <p className="text-ink-muted">
            {t("partsB.orgConnectors.readingProjects")}
          </p>
        ) : rows.length === 0 ? (
          <p className="text-ink-muted">
            {t("partsB.orgConnectors.noProject")}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full" data-testid="delivery-tools">
              <thead className="text-left text-xs text-ink-muted">
                <tr>
                  <th className="py-1 font-normal">
                    {t("partsB.orgConnectors.col.project")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("partsB.orgConnectors.col.tools")}
                  </th>
                  <th className="py-1 font-normal">
                    <span className="sr-only">
                      {t("partsB.orgConnectors.col.actions")}
                    </span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={row.slug}
                    className="border-t border-line"
                    data-testid={`delivery-${row.slug}`}
                  >
                    <td className="py-2 font-medium">{row.name}</td>
                    <td className="py-2">
                      {row.refusal ? (
                        <span className="text-xs text-ink-muted">
                          {row.refusal}
                        </span>
                      ) : !row.tools ? (
                        <span className="text-xs text-ink-muted">
                          {t("partsB.orgConnectors.reading")}
                        </span>
                      ) : row.tools.length === 0 ? (
                        <span className="text-xs text-ink-muted">
                          {t("partsB.orgConnectors.defaultsOnly")}
                        </span>
                      ) : (
                        <span className="flex flex-wrap gap-2">
                          {row.tools.map((tool) => (
                            <span
                              key={tool.kind}
                              title={t("partsB.orgConnectors.status", {
                                status: tool.status,
                              })}
                            >
                              <Badge
                                tone={
                                  tool.status === "error" ? "danger" : "neutral"
                                }
                              >
                                {toSentenceCase(kindLabel(tool.kind))}:{" "}
                                {tool.type}
                              </Badge>
                            </span>
                          ))}
                        </span>
                      )}
                    </td>
                    <td className="py-2 text-right">
                      <Link
                        href={`/p/${row.slug}/settings`}
                        className="text-xs underline"
                      >
                        {t("partsB.orgConnectors.settings")}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {projects.data?.meta?.has_more && (
          <p className="text-xs text-ink-muted">
            {t("partsB.orgConnectors.more")}
          </p>
        )}
      </div>
  );
  return framed ? (
    <Card title={t("partsB.orgConnectors.title")}>{body}</Card>
  ) : (
    body
  );
}
