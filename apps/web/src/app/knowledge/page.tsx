// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import {
  Button,
  Card,
  Empty,
  ErrorNote,
  Input,
  Select,
  buttonClasses,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { statusSummary, usedByLabel } from "@/lib/knowledge";
import type { KnowledgeBaseCreate } from "@/lib/types";

const FILTERS = [
  { id: "all", label: "shell.knowledge.filterAll" },
  { id: "org", label: "shell.knowledge.filterOrg" },
  { id: "projects", label: "shell.knowledge.filterProject" },
  { id: "groups", label: "shell.knowledge.filterGroup" },
] as const satisfies readonly { id: string; label: MessageKey }[];
type Filter = (typeof FILTERS)[number]["id"];

/** The `?scope=` of the address, when it names a filter. */
function filterFromUrl(): Filter {
  if (typeof window === "undefined") return "all";
  const wanted = new URLSearchParams(window.location.search).get("scope");
  return FILTERS.some((f) => f.id === wanted) ? (wanted as Filter) : "all";
}

/**
 * Knowledge bases (ADR 0051): a corpus a human curates — an architecture framework, a security
 * policy — converted to markdown and served to agents read-only. Not the memory, which holds what
 * agents learned from work.
 */
export default function KnowledgePage() {
  const { org } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const [filter, setFilter] = useState<Filter>(filterFromUrl);
  // The scope goes to the server, which pages by slug (ADR 0206): "More" asks for the next page.
  const bases = useInfiniteQuery({
    queryKey: ["knowledge", org, "pages", filter],
    queryFn: ({ pageParam }) =>
      api.knowledgeBasesPage(org, {
        scope: filter === "all" ? undefined : filter,
        cursor: pageParam,
        limit: 50,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
    placeholderData: keepPreviousData,
  });
  const shown = bases.data?.pages.flatMap((page) => page.items) ?? [];
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const projectNames = Object.fromEntries(
    (projects.data?.items ?? []).map((p) => [p.slug, p.name]),
  );
  function pick(next: Filter) {
    setFilter(next);
    const url = new URL(window.location.href);
    if (next === "all") url.searchParams.delete("scope");
    else url.searchParams.set("scope", next);
    window.history.replaceState(null, "", url);
  }
  const [form, setForm] = useState<{
    slug: string;
    name: string;
    scope: "org" | "projects" | "groups";
    members: string;
    chosen: string[];
    serving_mode: "files" | "index";
  }>({
    slug: "",
    name: "",
    scope: "org",
    members: "",
    chosen: [],
    serving_mode: "files",
  });
  const [error, setError] = useState<string | null>(null);
  async function create() {
    setError(null);
    const members = form.members
      .split(",")
      .map((m) => m.trim())
      .filter(Boolean);
    const body: KnowledgeBaseCreate = {
      slug: form.slug,
      name: form.name || form.slug,
      scope: form.scope,
      serving_mode: form.serving_mode,
      projects: form.scope === "projects" ? form.chosen : [],
      groups: form.scope === "groups" ? members : [],
    };
    try {
      await api.createKnowledgeBase(org, body);
      setForm({
        slug: "",
        name: "",
        scope: "org",
        members: "",
        chosen: [],
        serving_mode: "files",
      });
      await client.invalidateQueries({ queryKey: ["knowledge", org] });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("shell.knowledge.creationRefused"),
      );
    }
  }
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <OrgPageHeader
          title={t("shell.knowledge.title")}
          eyebrow={t("shell.knowledge.eyebrow")}
          description={
            <>
              {t("shell.knowledge.descBefore")}{" "}
              <em>{t("shell.knowledge.descFiles")}</em>
              {t("shell.knowledge.descMiddle")}{" "}
              <em>{t("shell.knowledge.descIndex")}</em>{" "}
              {t("shell.knowledge.descAfter")}
            </>
          }
        />
      </div>
      <Card title={t("shell.knowledge.bases")}>
        {bases.error ? (
          <ErrorNote>{String(bases.error)}</ErrorNote>
        ) : !bases.data ? (
          <p className="text-sm text-ink-muted">
            {t("shell.knowledge.reading")}
          </p>
        ) : shown.length === 0 && filter === "all" ? (
          <Empty title={t("shell.knowledge.none")}>
            {t("shell.knowledge.noneBody")}
          </Empty>
        ) : (
          <div className="space-y-3">
            <div
              role="group"
              aria-label={t("shell.knowledge.filterLabel")}
              className="flex flex-wrap gap-2"
            >
              {FILTERS.map((f) => (
                <button
                  key={f.id}
                  type="button"
                  aria-pressed={filter === f.id}
                  onClick={() => pick(f.id)}
                  className={buttonClasses(
                    filter === f.id ? "primary" : "ghost",
                    "sm",
                  )}
                >
                  {t(f.label)}
                </button>
              ))}
            </div>
            {shown.length === 0 && (
              <p className="text-sm text-ink-muted">
                {t("shell.knowledge.noneInScope")}
              </p>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-sm" data-testid="knowledge-bases">
                <thead className="text-left text-xs text-ink-muted">
                  <tr>
                    <th className="py-1 font-normal">
                      {t("shell.knowledge.base")}
                    </th>
                    <th className="py-1 font-normal">
                      {t("shell.knowledge.usedBy")}
                    </th>
                    <th className="py-1 font-normal">
                      {t("shell.knowledge.servedAs")}
                    </th>
                    <th className="py-1 font-normal">
                      {t("shell.knowledge.documents")}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((base) => (
                    <tr key={base.slug} className="border-t border-line">
                      <td className="py-2">
                        <Link
                          href={`/knowledge/${base.slug}`}
                          className="font-medium hover:underline"
                        >
                          {base.name}
                        </Link>
                        <p className="font-mono text-xs text-ink-muted">
                          {base.slug}
                          {base.status !== "active" && ` · ${base.status}`}
                        </p>
                      </td>
                      <td className="text-xs">
                        {base.scope === "projects" ? (
                          <UsedByProjects
                            base={base.slug}
                            projects={base.projects ?? []}
                            names={projectNames}
                          />
                        ) : (
                          usedByLabel(base)
                        )}
                      </td>
                      <td className="text-xs">{base.serving_mode}</td>
                      <td className="text-xs">
                        {statusSummary(base.documents_by_status)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {bases.hasNextPage && (
              <Button
                size="sm"
                onClick={() => void bases.fetchNextPage()}
                disabled={bases.isFetchingNextPage}
              >
                {t("shell.common.more")}
              </Button>
            )}
          </div>
        )}
      </Card>
      <Card title={t("shell.knowledge.create")}>
        <form
          className="grid gap-3 text-sm sm:grid-cols-2"
          onSubmit={(event) => {
            event.preventDefault();
            void create();
          }}
        >
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.knowledge.slug")}
            </span>
            <Input
              required
              pattern="^[a-z][a-z0-9-]{1,62}$"
              value={form.slug}
              onChange={(e) => setForm({ ...form, slug: e.target.value })}
              placeholder="architecture-framework"
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.knowledge.name")}
            </span>
            <Input
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder={t("shell.knowledge.namePlaceholder")}
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.knowledge.scope")}
            </span>
            <Select
              value={form.scope}
              onChange={(e) =>
                setForm({ ...form, scope: e.target.value as typeof form.scope })
              }
            >
              <option value="org">{t("shell.knowledge.scopeOrg")}</option>
              <option value="projects">
                {t("shell.knowledge.scopeProjects")}
              </option>
              <option value="groups">{t("shell.knowledge.scopeGroups")}</option>
            </Select>
          </label>
          {form.scope === "projects" && (
            <fieldset className="space-y-1">
              <legend className="text-xs text-ink-muted">
                {t("shell.knowledge.projectsServed")}
              </legend>
              {(projects.data?.items ?? []).map((p) => (
                <label key={p.slug} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.chosen.includes(p.slug)}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        chosen: e.target.checked
                          ? [...form.chosen, p.slug]
                          : form.chosen.filter((c) => c !== p.slug),
                      })
                    }
                  />
                  <span>
                    {p.name}{" "}
                    <span className="font-mono text-xs text-ink-muted">
                      {p.slug}
                    </span>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          {form.scope === "groups" && (
            <label className="space-y-1">
              <span className="text-xs text-ink-muted">
                {t("shell.knowledge.idpGroups")}
              </span>
              <Input
                required
                value={form.members}
                onChange={(e) => setForm({ ...form, members: e.target.value })}
              />
            </label>
          )}
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.knowledge.servedAs")}
            </span>
            <Select
              value={form.serving_mode}
              onChange={(e) =>
                setForm({
                  ...form,
                  serving_mode: e.target.value as typeof form.serving_mode,
                })
              }
            >
              <option value="files">{t("shell.knowledge.servedFiles")}</option>
              <option value="index">{t("shell.knowledge.servedIndex")}</option>
            </Select>
          </label>
          <p className="text-xs text-ink-muted sm:col-span-2">
            {t("shell.knowledge.projectOwn")}
          </p>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={form.scope === "projects" && form.chosen.length === 0}
              className={buttonClasses("primary")}
            >
              {t("shell.knowledge.createButton")}
            </button>
          </div>
          {error && (
            <div className="sm:col-span-2">
              <ErrorNote>{error}</ErrorNote>
            </div>
          )}
        </form>
      </Card>
    </div>
  );
}

/**
 * The projects a base serves, as links, three at most: past that the first two and how many more,
 * linking to the base's page where they are all named. A row never grows with the organisation.
 */
function UsedByProjects({
  base,
  projects,
  names,
}: {
  base: string;
  projects: string[];
  names: Record<string, string>;
}) {
  const shown = projects.length <= 3 ? projects : projects.slice(0, 2);
  const more = projects.length - shown.length;
  const { t } = useMessages();
  return (
    <span className="flex flex-wrap gap-x-2" data-testid={`used-by-${base}`}>
      {shown.map((p) => (
        <Link
          key={p}
          href={`/p/${encodeURIComponent(p)}/knowledge`}
          className="underline"
        >
          {names[p] ?? p}
        </Link>
      ))}
      {more > 0 && (
        <Link href={`/knowledge/${base}`} className="text-ink-muted underline">
          {t("shell.knowledge.andMore", { count: more })}
        </Link>
      )}
    </span>
  );
}
