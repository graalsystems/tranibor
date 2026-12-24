// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { MemoryExport } from "@/components/memory-export";
import { MemoryReimport } from "@/components/memory-reimport";
import { ProjectMemoryHealthNote } from "@/components/project-memories";
import {
  Button,
  Card,
  Drawer,
  Empty,
  ErrorNote,
  ReadState,
  Input,
  LEGENDE,
  Select,
} from "@/components/ui";
import {
  OrganisationMemoryStore,
  ProjectMemoryStore,
} from "@/components/memory-store";
import { api, type MemoryChoice } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { implicitMemory, reachLabel } from "@/lib/memories";
import { useSession } from "@/lib/session";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/**
 * A project's memories (S40-11, ADR 0075): its shared memory, what each agent learnt on its own in the
 * project, its named memories, and — read-only here — the organisation's that reach it. Owners create
 * named memories; the organisation's are decided in the registry.
 */
export default function MemoryPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { org, me } = useSession();
  const queryClient = useQueryClient();
  const { t } = useMessages();
  const memories = useQuery({
    queryKey: ["project-memories", slug],
    queryFn: () => api.projectMemories(slug),
  });
  const agents = useQuery({
    queryKey: ["agents", org],
    queryFn: () => api.agents(org),
  });
  // `shared`, `own:<agent>`, `memory:<slug>` (named) or `global:<slug>` (read-only here).
  const [chosen, setChosen] = useState("shared");
  const [agent, setAgent] = useState("");
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ slug: "", name: "", description: "" });

  // An org_admin, or this project's owner: they hold `project:write` and `memory:write` here, so they
  // create project memories and re-import the memory.
  const canWrite = (me?.memberships ?? []).some(
    (m) =>
      m.org === org &&
      ((!m.project_slug && m.role === "org_admin") ||
        (m.project_slug === slug && m.role === "project_owner")),
  );
  const named = (memories.data ?? []).filter(
    (m) => m.scope === "project" && !m.implicit,
  );
  const global = (memories.data ?? []).filter((m) => m.scope === "global");
  const isGlobal = chosen.startsWith("global:");
  const globalSlug = isGlobal ? chosen.slice("global:".length) : "";
  const which: MemoryChoice =
    chosen === "own"
      ? { memory: "own", agent }
      : chosen.startsWith("memory:")
        ? { memory: chosen.slice("memory:".length) }
        : {};
  const ready = chosen !== "own" || agent !== "";

  const results = useQuery({
    queryKey: ["memory", slug, chosen, agent, submitted, org],
    queryFn: () =>
      isGlobal
        ? api.searchGlobalMemory(org, globalSlug, submitted)
        : api.memorySearch(slug, submitted, which),
    enabled: submitted.length > 0 && ready,
  });
  // The review queue, oldest first, a page at a time (ADR 0206): "More" reads the next one.
  const pending = useInfiniteQuery({
    queryKey: ["memory-pending", slug, chosen, agent],
    queryFn: ({ pageParam }: { pageParam: string | undefined }) =>
      api.memoryPending(slug, which, { cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
    enabled: !isGlobal && ready,
  });
  const proposals = pending.data?.pages.flatMap((page) => page.items) ?? [];

  async function decide(id: string, action: "accept" | "reject") {
    setError(null);
    try {
      await api.memoryDecide(slug, id, action, which);
      queryClient.invalidateQueries({ queryKey: ["memory-pending", slug] });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("project.memory.decisionRefused"),
      );
    }
  }

  async function create() {
    setError(null);
    try {
      await api.createProjectMemory(slug, {
        slug: form.slug,
        display_name: form.name || form.slug,
        description: form.description || undefined,
      });
      await queryClient.invalidateQueries({
        queryKey: ["project-memories", slug],
      });
      await queryClient.invalidateQueries({ queryKey: ["memories", org] });
      setOpen(false);
      setForm({ slug: "", name: "", description: "" });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("project.memory.creationRefused"),
      );
    }
  }

  return (
    <div className="space-y-4">
      <ProjectMemoryHealthNote project={slug} />
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex min-w-0 flex-col gap-1">
          <span className="text-xs text-ink-muted">
            {t("project.memory.memory")}
          </span>
          <Select
            value={chosen}
            onChange={(e) => setChosen(e.target.value)}
            aria-label={t("project.memory.memory")}
          >
            <optgroup label={t("project.memory.thisProject")}>
              <option value="shared">{implicitMemory("shared").label}</option>
              <option value="own">{t("project.memory.agentOwn")}</option>
              {named.map((m) => (
                <option key={m.slug} value={`memory:${m.slug}`}>
                  {m.display_name}
                </option>
              ))}
            </optgroup>
            {global.length > 0 && (
              <optgroup label={t("project.memory.organisation")}>
                {global.map((m) => (
                  <option key={m.slug} value={`global:${m.slug}`}>
                    {m.display_name} — {reachLabel(m, { short: true })}
                  </option>
                ))}
              </optgroup>
            )}
          </Select>
        </label>
        {chosen === "own" && (
          <label className="flex min-w-0 flex-col gap-1">
            <span className="text-xs text-ink-muted">
              {t("project.memory.agent")}
            </span>
            <Select
              value={agent}
              onChange={(e) => setAgent(e.target.value)}
              aria-label={t("project.memory.agent")}
            >
              <option value="">—</option>
              {(agents.data ?? []).map((a) => (
                <option key={a.slug} value={a.slug}>
                  {a.display_name}
                </option>
              ))}
            </Select>
          </label>
        )}
        {canWrite && (
          <Button onClick={() => setOpen(true)}>
            {t("project.memory.new")}
          </Button>
        )}
        {canWrite && <MemoryReimport slug={slug} />}
        {ready && (
          <MemoryExport
            bundle={() =>
              isGlobal
                ? api.exportGlobalMemory(org, globalSlug)
                : api.exportMemory(slug, which)
            }
            filename={`${isGlobal ? globalSlug : `${slug}-${which.memory ?? "shared"}${which.agent ? `-${which.agent}` : ""}`}.okf.zip`}
          />
        )}
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
      {isGlobal ? (
        <OrganisationMemoryStore org={org} />
      ) : (
        <ProjectMemoryStore slug={slug} />
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={t("project.memory.search")}>
          <form
            className="mb-3 flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              setSubmitted(query);
            }}
          >
            <label className="flex min-w-0 flex-1 flex-col gap-1">
              <span className="text-xs text-ink-muted">
                {t("project.memory.searchLabel")}
              </span>
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t("project.memory.searchPlaceholder")}
                className="flex-1"
              />
            </label>
            <Button type="submit" tone="primary">
              {t("project.memory.search")}
            </Button>
          </form>
          <ul className="space-y-3">
            {(results.data ?? []).map((memory) => (
              <li key={memory.id} className="raised border border-line p-3">
                <p className={LEGENDE}>{memory.kind}</p>
                <p className="font-mono text-xs">{memory.subject}</p>
                <p className="mt-1 text-sm">{memory.content}</p>
                <p className="mt-1 text-xs text-ink-muted">
                  {t("project.memory.validFrom", {
                    from: shortDate(memory.valid_from),
                  })}
                  {memory.valid_to
                    ? t("project.memory.validTo", {
                        to: shortDate(memory.valid_to),
                      })
                    : t("project.memory.inForce")}
                  {t("project.memory.source", {
                    source: String(
                      (memory.provenance as Record<string, unknown>)?.source ??
                        "—",
                    ),
                  })}
                </p>
              </li>
            ))}
          </ul>
          <ReadState lecture={results} quoi={t("project.memory.read")} />
          {submitted && results.data?.length === 0 && (
            <Empty>{t("project.memory.noResult", { query: submitted })}</Empty>
          )}
        </Card>

        <Card title={t("project.memory.proposed")}>
          {isGlobal ? (
            <p className="text-sm text-ink-muted">
              {rich(t("project.memory.globalDecided"), {
                registry: (
                  <Link href={`/memories/${globalSlug}`} className="underline">
                    {t("project.memory.registry")}
                  </Link>
                ),
              })}
            </p>
          ) : !ready ? (
            <p className="text-sm text-ink-muted">
              {t("project.memory.chooseAgent")}
            </p>
          ) : (
            <>
              <ul className="space-y-3">
                {proposals
                  .filter((memory) => memory.id)
                  .map((memory) => (
                    <li
                      key={memory.id}
                      className="rounded border border-line border-l-2 border-l-warn bg-surface p-3"
                    >
                      <p className="font-mono text-xs">{memory.subject}</p>
                      <p className="mt-1 text-sm">{memory.content}</p>
                      <p className="mt-1 text-xs text-ink-muted">
                        {t("project.memory.proposedBy", {
                          run: memory.proposed_by ?? "—",
                        })}
                      </p>
                      <div className="mt-2 flex gap-2">
                        <Button
                          tone="primary"
                          onClick={() => decide(memory.id ?? "", "accept")}
                        >
                          {t("project.memory.accept")}
                        </Button>
                        <Button
                          tone="danger"
                          onClick={() => decide(memory.id ?? "", "reject")}
                        >
                          {t("project.memory.reject")}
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
                  {t("project.memory.more")}
                </Button>
              )}
              <ReadState
                lecture={pending}
                quoi={t("project.memory.readProposed")}
              />
              {pending.data && proposals.length === 0 && (
                <Empty>{t("project.memory.noPending")}</Empty>
              )}
            </>
          )}
        </Card>
      </div>
      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        title={t("project.memory.new")}
      >
        <form
          className="space-y-3 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            void create();
          }}
        >
          <p className="text-ink-muted">{t("project.memory.readOnly")}</p>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("project.memory.slug")}
            </span>
            <Input
              required
              pattern="^[a-z][a-z0-9-]{1,62}$"
              value={form.slug}
              onChange={(e) => setForm({ ...form, slug: e.target.value })}
              placeholder="decisions"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("project.memory.name")}
            </span>
            <Input
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="Decisions"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("project.memory.description")}
            </span>
            <Input
              value={form.description}
              onChange={(e) =>
                setForm({ ...form, description: e.target.value })
              }
            />
          </label>
          <Button type="submit" tone="primary">
            {t("project.memory.create")}
          </Button>
        </form>
      </Drawer>
    </div>
  );
}
