// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Badge, Button, Card } from "@/components/ui";
import { api } from "@/lib/api";
import { readStarters, type AgentTemplate } from "@/lib/agent-templates";

/** A catalogue entry as a template: its name and what it does. Its skills stay with the catalogue's install. */
export function fromCatalogue(entry: { slug: string; display_name: string; summary: string; description?: string | null }): AgentTemplate {
  return {
    kind: "catalogue",
    id: entry.slug,
    display_name: entry.display_name,
    description: entry.description?.trim() || entry.summary,
    spec: {},
  };
}

/**
 * "Start from a template" (S91-29): the catalogue's agents and the starters the console ships. A pick opens
 * the builder pre-filled, where an installation would have taken the entry as it is.
 */
export function TemplateGallery({ org, onPick }: { org: string; onPick: (template: AgentTemplate) => void }) {
  const catalogue = useQuery({
    queryKey: ["agent-catalogue", org, "internal", "templates"],
    queryFn: () => api.agentCataloguePage(org, { kind: "internal", limit: 50 }),
    enabled: !!org,
    retry: false,
  });
  const fromTheCatalogue = (catalogue.data?.items ?? []).map(fromCatalogue);
  const starters = useQuery({ queryKey: ["agent-starters"], queryFn: readStarters, retry: false, staleTime: Infinity });
  const trades = [...new Set((starters.data ?? []).map((s) => s.trade))];
  return (
    <Card title="Start from a template" className="max-w-3xl" data-testid="template-gallery">
      <div className="space-y-4">
        {trades.map((trade) => (
          <Group key={trade} title={trade} templates={(starters.data ?? []).filter((s) => s.trade === trade)} onPick={onPick} />
        ))}
        {fromTheCatalogue.length > 0 && <Group title="From the catalogue" templates={fromTheCatalogue} onPick={onPick} />}
      </div>
    </Card>
  );
}

function Group({ title, templates, onPick }: { title: string; templates: AgentTemplate[]; onPick: (t: AgentTemplate) => void }) {
  return (
    <section aria-label={title}>
      <h3 className="mb-2 text-xs text-ink-muted">{title}</h3>
      <ul className="grid gap-2 sm:grid-cols-2">
        {templates.map((t) => (
          <li key={`${t.kind}-${t.id}`} className="flex flex-col justify-between gap-2 rounded border border-line p-3" data-testid={`template-${t.kind}-${t.id}`}>
            <div>
              <p className="flex items-center gap-2 text-sm font-medium">
                {t.display_name}
                {t.kind === "catalogue" && <Badge tone="neutral">catalogue</Badge>}
              </p>
              <p className="text-xs text-ink-muted">{t.description}</p>
            </div>
            <div>
              <Button size="sm" onClick={() => onPick(t)} aria-label={`Use this template: ${t.display_name}`}>
                Use this template
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
