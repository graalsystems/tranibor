// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import {
  Button,
  Card,
  Empty,
  Input,
  LEGENDE,
  ReadState,
  Select,
} from "@/components/ui";
import { currentVersion, versionOf } from "@/lib/agent-versions";
import { api, type MemoryChoice } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { describe, effectiveBindings, labelOf, type Binding } from "@/lib/memories";
import type { Agent } from "@/lib/types";

/**
 * Ask the agent's memory from its page (OR-1204-08, owner review of 2026-12-04: "I don't see how I can query
 * the agent's memory"). The memories are the ones its current version binds (ADR 0075); a project's memory
 * is read in one project, an organisation's anywhere. The search is the memory API's own
 * (`/projects/{id}/memory/search`, `/orgs/{org}/memories/{slug}/search`): what a run of the agent recalls.
 */

/** What the project memory API takes for a binding: the shared one, the agent's own, or a named one. */
export function memoryChoice(binding: Binding, agent: string): MemoryChoice {
  if (binding.slug === "shared") return {};
  if (binding.slug === "own") return { memory: "own", agent };
  return { memory: binding.slug };
}

export function AgentMemorySearch({ org, agent }: { org: string; agent: Agent }) {
  const { t } = useMessages();
  const spec = versionOf(agent, currentVersion(agent))?.spec;
  const bindings = spec ? effectiveBindings(spec) : [];
  const [chosen, setChosen] = useState<string>("");
  const [project, setProject] = useState<string>("");
  const [text, setText] = useState("");
  const [submitted, setSubmitted] = useState("");
  const binding = bindings.find((b) => labelOf(b) === chosen) ?? bindings[0];
  const needsProject = binding?.scope === "project";
  const stores = useQuery({
    queryKey: ["memories", org, "global"],
    queryFn: () => api.memories(org, { scope: "global" }),
    retry: false,
    enabled: bindings.some((b) => b.scope === "global"),
  });
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
    enabled: needsProject,
  });
  const slugs = (projects.data?.items ?? []).map((p) => p.slug);
  const inProject = project && slugs.includes(project) ? project : (slugs[0] ?? "");
  const ready = binding != null && (!needsProject || inProject !== "");
  const results = useQuery({
    queryKey: ["agent-memory-search", org, agent.slug, binding ? labelOf(binding) : "", inProject, submitted],
    queryFn: () =>
      binding!.scope === "global"
        ? api.searchGlobalMemory(org, binding!.slug, submitted)
        : api.memorySearch(inProject, submitted, memoryChoice(binding!, agent.slug)),
    enabled: ready && submitted.length > 0,
    retry: false,
  });
  const openHref = !binding
    ? null
    : binding.scope === "global"
      ? `/memories/${encodeURIComponent(binding.slug)}`
      : inProject
        ? `/p/${encodeURIComponent(inProject)}/memory`
        : null;
  return (
    <div id="agent-memory" className="scroll-mt-4">
      <Card title={t("agents.memorySearch.title")} data-testid="agent-memory-search">
        {bindings.length === 0 ? (
          <p className="text-sm text-ink-muted" data-testid="agent-memory-none">
            {t("agents.memorySearch.none")}{" "}
            <Link href={`/agents/${encodeURIComponent(agent.slug)}?tab=definition`} className="underline">
              {t("agents.memorySearch.definition")}
            </Link>
          </p>
        ) : (
          <div className="space-y-3">
            <p className="text-sm text-ink-muted">{t("agents.memorySearch.lead")}</p>
            <form
              className="flex flex-wrap items-end gap-2"
              role="search"
              aria-label={t("agents.memorySearch.title")}
              onSubmit={(event) => {
                event.preventDefault();
                setSubmitted(text.trim());
              }}
            >
              <label className="flex min-w-0 flex-col gap-1">
                <span className="text-xs text-ink-muted">{t("agents.memorySearch.memory")}</span>
                <Select
                  value={binding ? labelOf(binding) : ""}
                  onChange={(e) => setChosen(e.target.value)}
                  aria-label={t("agents.memorySearch.memory")}
                >
                  {bindings.map((b) => (
                    <option key={labelOf(b)} value={labelOf(b)}>
                      {describe(b, stores.data)}
                    </option>
                  ))}
                </Select>
              </label>
              {needsProject && (
                <label className="flex min-w-0 flex-col gap-1">
                  <span className="text-xs text-ink-muted">{t("agents.trial.project")}</span>
                  <Select
                    value={inProject}
                    disabled={slugs.length === 0}
                    onChange={(e) => setProject(e.target.value)}
                    aria-label={t("agents.trial.project")}
                  >
                    {slugs.length === 0 && <option value="">—</option>}
                    {(projects.data?.items ?? []).map((p) => (
                      <option key={p.slug} value={p.slug}>
                        {p.name ? `${p.name} (${p.slug})` : p.slug}
                      </option>
                    ))}
                  </Select>
                </label>
              )}
              <label className="flex min-w-0 flex-1 basis-48 flex-col gap-1">
                <span className="text-xs text-ink-muted">{t("agents.memorySearch.query")}</span>
                <Input
                  type="search"
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder={t("agents.memorySearch.placeholder")}
                />
              </label>
              <Button type="submit" tone="primary" disabled={!ready || text.trim() === ""}>
                {t("agents.memorySearch.search")}
              </Button>
            </form>
            {openHref && (
              <p className="text-xs">
                <Link href={openHref} className="underline" data-testid="agent-memory-open">
                  {t("agents.memorySearch.open")}
                </Link>
              </p>
            )}
            <ReadState lecture={results} quoi={t("agents.memorySearch.reading")} />
            {(results.data ?? []).length > 0 && (
              <ul className="space-y-2" data-testid="agent-memory-results">
                {(results.data ?? []).map((memory) => (
                  <li key={memory.id} className="raised border border-line p-3">
                    <p className={LEGENDE}>{memory.kind}</p>
                    {memory.subject && <p className="font-mono text-xs">{memory.subject}</p>}
                    <p className="mt-1 text-sm">{memory.content}</p>
                    <p className="mt-1 text-xs text-ink-muted">
                      {t("project.memory.validFrom", { from: shortDate(memory.valid_from) })}
                      {memory.valid_to
                        ? t("project.memory.validTo", { to: shortDate(memory.valid_to) })
                        : t("project.memory.inForce")}
                    </p>
                  </li>
                ))}
              </ul>
            )}
            {submitted && results.data?.length === 0 && (
              <Empty>{t("project.memory.noResult", { query: submitted })}</Empty>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}
