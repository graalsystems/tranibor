// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import {
  Button,
  Card,
  Drawer,
  Empty,
  ErrorNote,
  Input,
  Select,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { MemoryAbReportCard } from "@/components/memory-ab-report";
import { OrganisationMemoryStore } from "@/components/memory-store";
import { ProjectMemoriesCard } from "@/components/project-memories";
import { api } from "@/lib/api";
import { reachLabel } from "@/lib/memories";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { MemoryStoreCreate } from "@/lib/types";

/**
 * The organisation's global memories (S40-11, ADR 0075): facts learned from work that every project of
 * their reach may read. An organisation administrator curates them; what agents write to one is a
 * proposal waiting for an administrator. A project's own memories are in the project; the card below lists
 * them, with whether their memory answers (#2776).
 */
export default function MemoriesPage() {
  const { org, me } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  // One page at a time (ADR 0206): "More" asks for the next by its cursor, nothing is cut in the browser.
  const memories = useInfiniteQuery({
    queryKey: ["memories", org, "global", "pages"],
    queryFn: ({ pageParam }) =>
      api.memoriesPage(org, { scope: "global", cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const rows = memories.data?.pages.flatMap((page) => page.items) ?? [];
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const admin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<{
    slug: string;
    name: string;
    description: string;
    reach: "org" | "projects";
    chosen: string[];
  }>({
    slug: "",
    name: "",
    description: "",
    reach: "org",
    chosen: [],
  });
  const [error, setError] = useState<string | null>(null);

  async function create() {
    setError(null);
    const body: MemoryStoreCreate = {
      slug: form.slug,
      display_name: form.name || form.slug,
      description: form.description || undefined,
      reach: form.reach,
      projects: form.reach === "projects" ? form.chosen : [],
    };
    try {
      await api.createGlobalMemory(org, body);
      await client.invalidateQueries({ queryKey: ["memories", org] });
      setOpen(false);
      setForm({
        slug: "",
        name: "",
        description: "",
        reach: "org",
        chosen: [],
      });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("shell.memories.creationRefused"),
      );
    }
  }

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <OrgPageHeader
          title={t("shell.memories.title")}
          eyebrow={t("shell.memories.eyebrow")}
          description={t("shell.memories.description")}
        />
        <OrganisationMemoryStore org={org} />
      </div>
      <Card
        title={t("shell.memories.orgMemories")}
        action={
          admin ? (
            <Button tone="primary" onClick={() => setOpen(true)}>
              {t("shell.memories.newMemory")}
            </Button>
          ) : undefined
        }
      >
        {memories.error ? (
          <ErrorNote>{String(memories.error)}</ErrorNote>
        ) : !memories.data ? (
          <p className="text-sm text-ink-muted">
            {t("shell.memories.reading")}
          </p>
        ) : rows.length === 0 ? (
          <Empty title={t("shell.memories.none")}>
            {admin
              ? t("shell.memories.noneAdmin")
              : t("shell.memories.noneOther")}
          </Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="memories">
              <thead className="text-left text-xs text-ink-muted">
                <tr>
                  <th className="py-1 font-normal">
                    {t("shell.memories.memory")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("shell.memories.reach")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("shell.memories.status")}
                  </th>
                  <th className="py-1 font-normal">
                    {t("shell.memories.usedBy")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((memory) => (
                  <tr
                    key={memory.slug}
                    className={`border-t border-line ${memory.status === "archived" ? "opacity-60" : ""}`}
                  >
                    <td className="py-2">
                      <Link
                        href={`/memories/${memory.slug}`}
                        className="font-medium hover:underline"
                      >
                        {memory.display_name}
                      </Link>
                      <p className="font-mono text-xs text-ink-muted">
                        {memory.slug}
                      </p>
                    </td>
                    <td className="text-xs">
                      {reachLabel(memory, { short: true })}
                    </td>
                    <td className="text-xs">{memory.status ?? "active"}</td>
                    <td className="text-xs">
                      {(memory.used_by ?? []).length === 0 ? (
                        <span className="text-ink-muted">
                          {t("shell.memories.noAgent")}
                        </span>
                      ) : (
                        <span className="flex flex-wrap gap-x-2">
                          {(memory.used_by ?? []).map((u) => (
                            <Link
                              key={u.agent}
                              href={`/agents/${u.agent}`}
                              className="underline"
                            >
                              {u.agent} v{u.version}
                            </Link>
                          ))}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {memories.hasNextPage && (
          <div className="mt-3">
            <Button
              size="sm"
              onClick={() => void memories.fetchNextPage()}
              disabled={memories.isFetchingNextPage}
            >
              {t("shell.common.more")}
            </Button>
          </div>
        )}
      </Card>
      <ProjectMemoriesCard org={org} />
      <MemoryAbReportCard org={org} />
      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        title={t("shell.memories.newOrgMemory")}
      >
        <form
          className="space-y-3 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            void create();
          }}
        >
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.memories.slug")}
            </span>
            <Input
              required
              pattern="^[a-z][a-z0-9-]{1,62}$"
              value={form.slug}
              onChange={(e) => setForm({ ...form, slug: e.target.value })}
              placeholder="security-lessons"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.memories.name")}
            </span>
            <Input
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder={t("shell.memories.namePlaceholder")}
            />
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.memories.descriptionLabel")}
            </span>
            <Input
              value={form.description}
              onChange={(e) =>
                setForm({ ...form, description: e.target.value })
              }
            />
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.memories.reach")}
            </span>
            <Select
              value={form.reach}
              onChange={(e) =>
                setForm({ ...form, reach: e.target.value as typeof form.reach })
              }
            >
              <option value="org">{t("shell.memories.everyProject")}</option>
              <option value="projects">
                {t("shell.memories.someProjects")}
              </option>
            </Select>
          </label>
          {form.reach === "projects" && (
            <fieldset className="space-y-1">
              <legend className="text-xs text-ink-muted">
                {t("shell.memories.projectsReading")}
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
                          : form.chosen.filter((s) => s !== p.slug),
                      })
                    }
                  />
                  {p.name ?? p.slug}
                </label>
              ))}
            </fieldset>
          )}
          <Button type="submit" tone="primary">
            {t("shell.memories.create")}
          </Button>
          {error && <ErrorNote>{error}</ErrorNote>}
        </form>
      </Drawer>
    </div>
  );
}
