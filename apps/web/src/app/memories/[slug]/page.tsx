// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import {
  Breadcrumbs,
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  Input,
  LEGENDE,
  Select,
} from "@/components/ui";
import { MemoryExport } from "@/components/memory-export";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { reachLabel } from "@/lib/memories";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** One global memory: search it, decide what agents proposed, change its reach, archive it, see who uses it. */
export default function MemoryPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { org, me } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const memory = useQuery({
    queryKey: ["memory-store", org, slug],
    queryFn: () => api.memory(org, slug),
  });
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const admin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const results = useQuery({
    queryKey: ["memory-search", org, slug, submitted],
    queryFn: () => api.searchGlobalMemory(org, slug, submitted),
    enabled: submitted.length > 0,
  });
  // The review queue, oldest first, a page at a time (ADR 0206): "More" reads the next one.
  const pending = useInfiniteQuery({
    queryKey: ["memory-pending-global", org, slug],
    queryFn: ({ pageParam }: { pageParam: string | undefined }) =>
      api.globalMemoryPending(org, slug, { cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
    enabled: admin,
  });
  const proposals = pending.data?.pages.flatMap((page) => page.items) ?? [];
  const [error, setError] = useState<string | null>(null);
  const [reach, setReach] = useState<"org" | "projects" | null>(null);
  const [chosen, setChosen] = useState<string[] | null>(null);

  const current = memory.data;
  const effectiveReach = reach ?? current?.reach ?? "org";
  const effectiveProjects = chosen ?? current?.projects ?? [];

  async function refresh() {
    await client.invalidateQueries({ queryKey: ["memory-store", org, slug] });
    await client.invalidateQueries({ queryKey: ["memories", org] });
  }

  async function decide(id: string, action: "accept" | "reject") {
    setError(null);
    try {
      await api.decideGlobalMemory(org, slug, id, action);
      await client.invalidateQueries({
        queryKey: ["memory-pending-global", org, slug],
      });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("shell.memory.decisionRefused"),
      );
    }
  }

  async function save(body: Parameters<typeof api.updateMemory>[2]) {
    setError(null);
    try {
      await api.updateMemory(org, slug, body);
      setReach(null);
      setChosen(null);
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("shell.memory.changeRefused"),
      );
    }
  }

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Breadcrumbs
          steps={[
            { href: "/memories", label: t("shell.memories.title") },
            {
              label: <span data-verbatim>{current?.display_name ?? slug}</span>,
            },
          ]}
        />
        <OrgPageHeader
          eyebrow={t("shell.memory.eyebrow")}
          title={<span data-verbatim>{current?.display_name ?? slug}</span>}
        />
        <p className="font-mono text-xs text-ink-muted">
          global:{slug}
          {current?.status === "archived" && t("shell.memory.archived")}
        </p>
        {current?.description && (
          <p className="max-w-3xl text-sm text-ink-muted">
            {current.description}
          </p>
        )}
        {memory.error && <ErrorNote>{String(memory.error)}</ErrorNote>}
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex justify-end">
        <MemoryExport
          bundle={() => api.exportGlobalMemory(org, slug)}
          filename={`${slug}.okf.zip`}
        />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={t("shell.memory.search")}>
          <form
            className="mb-3 flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              setSubmitted(query);
            }}
          >
            <label className="flex min-w-0 flex-1 flex-col gap-1">
              <span className="text-xs text-ink-muted">
                {t("shell.memory.searchLabel")}
              </span>
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("shell.memory.searchPlaceholder")}
                className="flex-1"
              />
            </label>
            <Button type="submit" tone="primary">
              {t("shell.memory.search")}
            </Button>
          </form>
          <ul className="space-y-3">
            {(results.data ?? []).map((m) => (
              <li key={m.id} className="raised border border-line p-3">
                <p className={LEGENDE}>{m.kind}</p>
                <p className="font-mono text-xs">{m.subject}</p>
                <p className="mt-1 text-sm">{m.content}</p>
                <p className="mt-1 text-xs text-ink-muted">
                  {t("shell.memory.validFrom", {
                    date: shortDate(m.valid_from),
                  })}
                </p>
              </li>
            ))}
          </ul>
          <ReadState lecture={results} quoi={t("shell.memory.read")} />
          {submitted && results.data?.length === 0 && (
            <Empty>{t("shell.memory.noFact", { query: submitted })}</Empty>
          )}
        </Card>
        <Card title={t("shell.memory.proposed")}>
          {!admin ? (
            <p className="text-sm text-ink-muted">
              {t("shell.memory.adminDecides")}
            </p>
          ) : (
            <>
              <ul className="space-y-3" data-testid="memory-proposals">
                {proposals
                  .filter((m) => m.id)
                  .map((m) => (
                    <li
                      key={m.id}
                      className="rounded border border-line border-l-2 border-l-warn bg-surface p-3"
                    >
                      <p className="font-mono text-xs">{m.subject}</p>
                      <p className="mt-1 text-sm">{m.content}</p>
                      <p className="mt-1 text-xs text-ink-muted">
                        {t("shell.memory.proposedBy", {
                          run: m.proposed_by ?? "—",
                        })}
                      </p>
                      <div className="mt-2 flex gap-2">
                        <Button
                          tone="primary"
                          onClick={() => decide(m.id ?? "", "accept")}
                        >
                          {t("shell.memory.accept")}
                        </Button>
                        <Button
                          tone="danger"
                          onClick={() => decide(m.id ?? "", "reject")}
                        >
                          {t("shell.memory.reject")}
                        </Button>
                      </div>
                    </li>
                  ))}
              </ul>
              {pending.hasNextPage && (
                <Button
                  size="sm"
                  onClick={() => void pending.fetchNextPage()}
                  disabled={pending.isFetchingNextPage}
                >
                  {t("shell.common.more")}
                </Button>
              )}
              <ReadState
                lecture={pending}
                quoi={t("shell.memory.readProposals")}
              />
              {pending.data && proposals.length === 0 && (
                <Empty>{t("shell.memory.nothingWaits")}</Empty>
              )}
            </>
          )}
        </Card>
      </div>
      <Card title={t("shell.memory.reachAndUse")}>
        <div className="space-y-3 text-sm">
          <p>
            {t("shell.memory.readByBefore")}{" "}
            <strong>{current ? reachLabel(current) : "…"}</strong>.
          </p>
          {admin && current && (
            <div className="space-y-2">
              <label className="block max-w-xs space-y-1">
                <span className="text-xs text-ink-muted">
                  {t("shell.memories.reach")}
                </span>
                <Select
                  value={effectiveReach}
                  onChange={(e) =>
                    setReach(e.target.value as "org" | "projects")
                  }
                >
                  <option value="org">
                    {t("shell.memories.everyProject")}
                  </option>
                  <option value="projects">
                    {t("shell.memories.someProjects")}
                  </option>
                </Select>
              </label>
              {effectiveReach === "projects" && (
                <fieldset className="space-y-1">
                  <legend className="text-xs text-ink-muted">
                    {t("shell.memories.projectsReading")}
                  </legend>
                  {(projects.data?.items ?? []).map((p) => (
                    <label key={p.slug} className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={effectiveProjects.includes(p.slug)}
                        onChange={(e) =>
                          setChosen(
                            e.target.checked
                              ? [...effectiveProjects, p.slug]
                              : effectiveProjects.filter((s) => s !== p.slug),
                          )
                        }
                      />
                      {p.name ?? p.slug}
                    </label>
                  ))}
                </fieldset>
              )}
              <div className="flex gap-2">
                <Button
                  tone="primary"
                  onClick={() =>
                    save({
                      reach: effectiveReach,
                      projects:
                        effectiveReach === "projects" ? effectiveProjects : [],
                    })
                  }
                >
                  {t("shell.memory.saveReach")}
                </Button>
                <Button
                  onClick={() =>
                    save({
                      status:
                        current.status === "archived" ? "active" : "archived",
                    })
                  }
                >
                  {current.status === "archived"
                    ? t("shell.memory.restore")
                    : t("shell.memory.archive")}
                </Button>
              </div>
            </div>
          )}
          <div>
            <p className="text-xs text-ink-muted">
              {t("shell.memories.usedBy")}
            </p>
            {(current?.used_by ?? []).length === 0 ? (
              <p>{t("shell.memory.noAgentBinds")}</p>
            ) : (
              <ul className="flex flex-wrap gap-x-3">
                {(current?.used_by ?? []).map((u) => (
                  <li key={u.agent}>
                    <Link href={`/agents/${u.agent}`} className="underline">
                      {u.agent} v{u.version}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </Card>
    </div>
  );
}
