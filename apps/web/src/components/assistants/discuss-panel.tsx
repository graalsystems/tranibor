// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Waiting } from "@/components/assistants/conversation-list";
import { Button, Card, ErrorNote, Textarea } from "@/components/ui";
import { AttachmentsField } from "@/components/workflows/attachments-field";
import { api } from "@/lib/api";
import type { AttachmentRule } from "@/lib/attachments";
import { assistantsApi, type DiscussionScope } from "@/lib/assistants-api";
import { assistantFor, SCOPE_CHIP, SUGGESTED_PROMPTS, type ScopeKind } from "@/lib/discussion";
import { relative } from "@/lib/format";

/**
 * "Discuss this": ask the assistant about a project or a ticket, and find the discussions you already
 * had about it (ADR 0230 §6). The subject is shown as a chip the person may widen to Everything before the
 * first message; once a discussion has started it stays about what it was opened for. Personal: only
 * the viewer's own discussions are listed (§7).
 */
export function DiscussPanel({
  scope,
  subject,
  files,
}: {
  scope: DiscussionScope;
  subject?: string;
  /** Only a ticket whose workflow takes files from a person, and that is still open (ADR 0201, ADR 0230 §8). */
  files?: { itemId: string; rule: AttachmentRule; onChanged: () => void };
}) {
  const router = useRouter();
  const [wide, setWide] = useState(false);
  const [text, setText] = useState("");
  const kind: ScopeKind = wide ? "organisation" : scope.kind;
  const mine = useQuery({ queryKey: ["my-assistants"], queryFn: assistantsApi.myAssistants });
  // Everything has no list of its own here: the Discussions page is it.
  const narrow = scope.kind === "organisation" ? null : { kind: scope.kind, ref: scope.ref };
  const past = useQuery({
    queryKey: ["my-conversations", narrow?.kind, narrow?.ref],
    queryFn: () => assistantsApi.myConversations(narrow ?? undefined),
    enabled: narrow !== null,
  });
  const assistant = assistantFor(mine.data?.items ?? [], kind);
  const start = useMutation({
    mutationFn: async (ask: string) => {
      if (!assistant) throw new Error("No assistant is available to you yet.");
      const conversation = await assistantsApi.openConversation(
        assistant.org,
        assistant.slug,
        undefined,
        wide ? { kind: "organisation" } : scope,
      );
      // The first message is sent by the conversation page, so the answer streams where it will be read.
      router.push(`/conversations/${encodeURIComponent(conversation.id)}?ask=${encodeURIComponent(ask)}`);
    },
  });
  const ask = (value: string) => {
    const trimmed = value.trim();
    if (trimmed) start.mutate(trimmed);
  };
  const title = scope.kind === "project" ? "Discussions" : scope.kind === "work_item" ? "Discussion" : "Ask the assistant";
  return (
    <Card eyebrow="Assistant" title={title}>
      <div className="space-y-3">
        {narrow && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-ink-muted">About:</span>
          <Button size="sm" tone={wide ? "default" : "primary"} aria-pressed={!wide} onClick={() => setWide(false)}>
            {SCOPE_CHIP[scope.kind]}
          </Button>
          <Button size="sm" tone={wide ? "primary" : "default"} aria-pressed={wide} onClick={() => setWide(true)}>
            {SCOPE_CHIP.organisation}
          </Button>
          <span className="text-xs text-ink-muted" data-verbatim>
            {subject}
          </span>
        </div>
        )}
        {mine.data && !assistant ? (
          <p className="text-sm text-ink-muted">No assistant is available to you yet. Ask an administrator to set one up.</p>
        ) : (
          <>
            <ul className="flex flex-wrap gap-2" aria-label="Suggested questions">
              {SUGGESTED_PROMPTS[kind].map((prompt) => (
                <li key={prompt}>
                  <Button size="sm" tone="default" disabled={start.isPending || !assistant} onClick={() => ask(prompt)}>
                    {prompt}
                  </Button>
                </li>
              ))}
            </ul>
            <form
              className="space-y-2"
              onSubmit={(event) => {
                event.preventDefault();
                ask(text);
              }}
            >
              <Textarea aria-label="Ask the assistant" placeholder="Ask something…" value={text} onChange={(e) => setText(e.target.value)} />
              <Button type="submit" tone="primary" disabled={start.isPending || !assistant || !text.trim()}>
                Ask
              </Button>
            </form>
          </>
        )}
        {files && scope.kind === "work_item" && !wide && <TicketFiles {...files} />}
        {start.error && <ErrorNote>{start.error instanceof Error ? start.error.message : "Could not start"}</ErrorNote>}
        {(past.data?.items ?? []).length > 0 && (
          <div className="space-y-1 border-t border-line pt-3">
            <h3 className="text-xs font-semibold uppercase text-ink-muted">Your discussions about this</h3>
            <ul className="space-y-1 text-sm">
              {(past.data?.items ?? []).map((c) => (
                <li key={c.id} className="flex items-center justify-between gap-3">
                  <Link href={`/conversations/${encodeURIComponent(c.id)}`}>{c.title ?? "Untitled discussion"}</Link>
                  <span className="flex items-center gap-2 text-xs text-ink-muted">
                    <Waiting count={c.pending_proposals ?? 0} />
                    {relative(c.last_activity_at)}
                  </span>
                </li>
              ))}
            </ul>
            <Link href="/conversations" className="text-xs">
              All my discussions
            </Link>
          </div>
        )}
      </div>
    </Card>
  );
}

/** Files dropped beside the discussion go to the work item itself, where its workflow reads them (ADR 0201). */
function TicketFiles({ itemId, rule, onChanged }: { itemId: string; rule: AttachmentRule; onChanged: () => void }) {
  const [chosen, setChosen] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(0);
  async function add() {
    setBusy(true);
    setError(null);
    try {
      await api.attachWorkItemFiles(itemId, chosen);
      setSent(chosen.length);
      setChosen([]);
      onChanged();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "request refused");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-2 border-t border-line pt-3">
      <AttachmentsField rule={rule} files={chosen} onChange={setChosen} disabled={busy} label="Add files to this ticket" />
      {chosen.length > 0 && (
        <Button size="sm" tone="primary" disabled={busy} onClick={() => void add()}>
          Add to the ticket
        </Button>
      )}
      {sent > 0 && chosen.length === 0 && !error && (
        <p className="text-xs text-ink-muted">{sent === 1 ? "1 file" : `${sent} files`} added to the ticket.</p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
