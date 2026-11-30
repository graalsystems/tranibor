// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { OrgPageHeader } from "@/components/org-page-header";
import { Badge, Button, Card, Empty, ReadState, buttonClasses } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { relative, usd } from "@/lib/format";

type Summary = Awaited<ReturnType<typeof assistantsApi.myConversations>>["items"][number];

/** The groups of the page, in the order people think of them: everything, then a project, then a ticket. */
export const GROUPS = [
  { kind: "organisation", title: "Everything", hint: "Questions about your whole organisation" },
  { kind: "project", title: "Projects", hint: "Discussions about one project" },
  { kind: "work_item", title: "Tickets", hint: "Discussions about one ticket" },
] as const;

/** What the person sees on a row: the proposals that wait for them, else nothing worth a badge. */
export function Waiting({ count }: { count: number }) {
  if (count < 1) return null;
  return <Badge tone="waiting">{count === 1 ? "Waiting for your OK" : `${count} waiting for your OK`}</Badge>;
}

/** My discussions with assistants, grouped by what they are about, the latest first. */
export function ConversationList() {
  const client = useQueryClient();
  const conversations = useQuery({ queryKey: ["my-conversations"], queryFn: () => assistantsApi.myConversations() });
  const remove = useMutation({
    mutationFn: (id: string) => assistantsApi.deleteConversation(id),
    onSuccess: () => client.invalidateQueries({ queryKey: ["my-conversations"] }),
  });
  const items = conversations.data?.items ?? [];
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title="Discussions"
        eyebrow="Assistants"
        description="Your discussions with assistants, by what they are about. Only you can see them."
        actions={
          <Link href="/assistants" className={buttonClasses("secondary")}>
            Assistants
          </Link>
        }
      />
      <ReadState lecture={conversations} quoi="your discussions" />
      {conversations.data && items.length === 0 && (
        <Empty title="No discussion yet">Ask a question from the home page, or discuss a project or a ticket.</Empty>
      )}
      {GROUPS.map((group) => {
        const rows = items.filter((c) => (c.scope_kind ?? "organisation") === group.kind);
        if (rows.length === 0) return null;
        return (
          <section key={group.kind} aria-label={group.title} className="space-y-3">
            <div>
              <h2 className="text-sm font-semibold">{group.title}</h2>
              <p className="text-xs text-ink-muted">{group.hint}</p>
            </div>
            {rows.map((c) => (
              <Row key={c.id} c={c} onDelete={() => remove.mutate(c.id)} busy={remove.isPending} />
            ))}
          </section>
        );
      })}
    </div>
  );
}

function Row({ c, onDelete, busy }: { c: Summary; onDelete: () => void; busy: boolean }) {
  return (
    <Card padding="sm">
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <Link href={`/conversations/${encodeURIComponent(c.id)}`} className="font-medium">
            {c.title ?? "Untitled discussion"}
          </Link>
          <p className="text-xs text-ink-muted">
            {c.scope_name ? `${c.scope_name} · ` : ""}
            {c.turns} {c.turns === 1 ? "exchange" : "exchanges"} · {usd(c.cost_usd)} · {relative(c.last_activity_at)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Waiting count={c.pending_proposals ?? 0} />
          {c.status === "failed" && <Badge tone="failed">Something went wrong</Badge>}
          <Button tone="danger" size="sm" onClick={onDelete} disabled={busy}>
            Delete
          </Button>
        </div>
      </div>
    </Card>
  );
}
