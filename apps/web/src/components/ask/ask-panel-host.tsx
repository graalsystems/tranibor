// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { SidePanel } from "@/components/side-panel";
import { Alert, Button, buttonClasses } from "@/components/ui";
import { assistantsApi } from "@/lib/assistants-api";
import { openDiscussion } from "@/lib/ask-api";
import { EVERYTHING, focusOfConversation, isAbout, type Focus } from "@/lib/ask-focus";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useAskPanel } from "./ask-panel";
import { FocusChip, useFocusChoices, type FocusChoice } from "./ask-focus-chip";
import { AskThread } from "./ask-thread";

/** "Continuing yesterday's discussion": how long ago the discussion that came back was last active. */
export function continuingKey(lastActivity: string, now: Date = new Date()): MessageKey {
  const day = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  const days = Math.round((day(now) - day(new Date(lastActivity))) / 86_400_000);
  if (days <= 0) return "ask.continuingToday";
  if (days === 1) return "ask.continuingYesterday";
  return "ask.continuingEarlier";
}

/**
 * The Ask panel (S63-56), mounted once in the layout: a non-modal side panel (S63-53) hosting the thread
 * (S63-54). It opens the latest open discussion about the page (`POST /me/conversations {about, reuse}`),
 * sends turns with `detach` (a turn outlives the panel), and keeps the discussion while the person navigates.
 * The question is posted as a turn, never put in a URL, so a reload cannot send it twice.
 */
export function AskPanelHost() {
  const { t } = useMessages();
  const pathname = usePathname();
  const client = useQueryClient();
  const { org } = useSession();
  const { open, discussion, focusTick, closePanel, setDiscussion } = useAskPanel();
  const id = discussion?.id ?? null;
  const { choices, route } = useFocusChoices(pathname, open);
  const conversation = useQuery({
    queryKey: ["conversation", id],
    queryFn: () => assistantsApi.conversation(id as string),
    enabled: open && !!id,
  });
  const [failure, setFailure] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  // One opening at a time, and only the latest answer counts (StrictMode runs effects twice).
  const startToken = useRef(0);
  const body = useRef<HTMLDivElement>(null);

  const start = useCallback(
    async (focus: Focus, options: { reuse: boolean; note: string | null; chosen: boolean }) => {
      const token = ++startToken.current;
      setStarting(true);
      setFailure(null);
      try {
        const opened = await openDiscussion(focus, { org: org || undefined, reuse: options.reuse });
        if (token !== startToken.current) return;
        client.setQueryData(["conversation", opened.id], opened);
        void client.invalidateQueries({ queryKey: ["discussions-about"] });
        const messages = opened.messages?.length ?? 0;
        setDiscussion({
          id: opened.id,
          reused: options.reuse && messages > 0 ? { lastActivity: opened.last_activity_at, messages } : null,
          note: options.note,
          chosen: options.chosen,
        });
      } catch (cause) {
        if (token === startToken.current) setFailure(cause instanceof Error ? cause.message : t("ask.panelOpenFailed"));
      } finally {
        if (token === startToken.current) setStarting(false);
      }
    },
    [client, org, setDiscussion, t],
  );

  // Opened with no discussion: the latest open one about this page, or a new one.
  useEffect(() => {
    if (!open || id || startToken.current > 0 && starting) return;
    void start(route.focus, { reuse: true, note: null, chosen: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, id]);

  // Closing an empty discussion forgets it: the next opening is about the page it is opened on.
  const wasOpen = useRef(open);
  useEffect(() => {
    if (wasOpen.current && !open && discussion && !discussion.chosen && (conversation.data?.messages?.length ?? 0) === 0) {
      startToken.current++;
      setDiscussion(null);
    }
    wasOpen.current = open;
  }, [open, discussion, conversation.data, setDiscussion]);

  // Reopened on another page: a discussion the person did not choose is about the page it was opened on, so the
  // new page's discussion is opened (the latest open one about it, `reuse`), not the previous one shown again.
  const reopened = useRef(open);
  useEffect(() => {
    const justOpened = open && !reopened.current;
    reopened.current = open;
    if (!justOpened || !discussion || discussion.chosen || !conversation.data) return;
    if (isAbout(conversation.data, route.focus, route.aliases)) return;
    startToken.current++;
    setDiscussion(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // The cursor goes into the box when the panel opens, and whenever a shortcut asks for it.
  const ready = !!conversation.data;
  useEffect(() => {
    if (!open || !ready) return;
    body.current?.querySelector<HTMLTextAreaElement>('[data-testid="composer"] textarea')?.focus();
  }, [open, ready, focusTick, id]);

  if (pathname.startsWith("/ask") || pathname.startsWith("/login")) return null;

  function changeFocus(choice: FocusChoice) {
    if (conversation.data && isAbout(conversation.data, choice.focus, choice.aliases)) return;
    void start(choice.focus, { reuse: true, note: t("ask.focusChanged", { focus: choice.label }), chosen: true });
  }

  function newDiscussion() {
    const matched = choices.find((c) => isAbout(conversation.data, c.focus, c.aliases));
    const focus = matched?.focus ?? (conversation.data ? focusOfConversation(conversation.data) : route.focus);
    void start(focus ?? EVERYTHING, { reuse: false, note: null, chosen: true });
  }

  const reused = discussion?.reused;
  const stillContinuing = !!reused && (conversation.data?.messages?.length ?? 0) <= reused.messages;
  return (
    <SidePanel open={open} onClose={closePanel} label={t("ask.title")}>
      <div ref={body} className="space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <FocusChip conversation={conversation.data} choices={choices} onChange={changeFocus} disabled={starting} />
          {id && (
            <Link href={`/ask/${encodeURIComponent(id)}`} onClick={closePanel} className={buttonClasses("ghost", "sm")}>
              {t("ask.openFullPage")}
            </Link>
          )}
        </div>
        {stillContinuing && reused && (
          <Alert>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>{t(continuingKey(reused.lastActivity))}</span>
              <Button size="sm" onClick={newDiscussion} disabled={starting}>
                {t("ask.newDiscussion")}
              </Button>
            </div>
          </Alert>
        )}
        {discussion?.note && <Alert>{discussion.note}</Alert>}
        {failure && (
          <Alert tone="danger">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>{t("ask.panelOpenFailed")}</span>
              <Button size="sm" onClick={() => void start(route.focus, { reuse: true, note: null, chosen: false })}>
                {t("ask.retry")}
              </Button>
            </div>
          </Alert>
        )}
        {id ? (
          <AskThread key={id} id={id} conversation={conversation.data} detach />
        ) : (
          !failure && <p className="text-sm text-ink-muted">{t("ask.panelOpening")}</p>
        )}
      </div>
    </SidePanel>
  );
}
