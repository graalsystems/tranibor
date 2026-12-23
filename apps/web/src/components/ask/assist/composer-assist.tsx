// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * What completes the text being written (ADR 0361 §4 and §5), in the composer's `assist` slot: `@` names an object
 * found by the console's search, `/` at the start of an empty message lists six gestures. Neither sends anything.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import { createContext, useContext, useEffect, useId, useImperativeHandle, useLayoutEffect, useRef, useState, type Ref } from "react";
import { SEARCH_DEBOUNCE_MS, useDebounced } from "@/components/search/global-search";
import { cn } from "@/lib/cn";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { MENTION_KINDS, mentionOf, tokenOf } from "@/lib/mentions";
import { searchOrganisation } from "@/lib/search-api";
import { useSessionIfAny } from "@/lib/use-recents";
import type { ComposerAssistHandle, ComposerBox } from "../composer";

/** The organisation searched: a discussion's own, where the server reads its mentions; else the person's current one. */
export const MentionOrg = createContext<string | undefined>(undefined);

/** `research` turns its switch on; the others write their sentence, for the person to complete and send. */
const GESTURES = ["research", "ticket", "document", "summary", "blocked", "waiting"] as const;

const KIND_LABELS: Record<string, MessageKey> = {
  project: "shell.search.kindProject",
  work_item: "shell.search.kindWorkItem",
  artifact: "shell.search.kindArtifact",
  knowledge_base: "shell.search.kindKnowledgeBase",
};

/** Lower case, accents off: "/resume" finds "/résumé". */
const plain = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** The room the list wants under the box before it opens there rather than above. */
const ROOM_PX = 320;

interface Option {
  id: string;
  title: string;
  detail?: string | null;
  group: string;
  pick: () => void;
}

export function ComposerAssist({ ref, text, caret, replaceRange, addMention, research, focused, named, describe }: ComposerBox & { ref: Ref<ComposerAssistHandle> }) {
  const { t } = useMessages();
  const session = useSessionIfAny();
  const org = useContext(MentionOrg) ?? session?.org;
  const id = useId();
  const slash = /^\/(\p{L}*)$/u.exec(text);
  // After a space or at the start: an e-mail address is not a mention.
  const typed = !slash && org ? /(?<!\S)@([^\s@]*)$/u.exec(text.slice(0, caret)) : null;
  // A token already written whole is done: a draft or an edited question ending with one opens nothing.
  const at = typed && !named.some((m) => tokenOf(m) === typed[0]) ? typed : null;
  const start = slash ? 0 : (at?.index ?? null);
  // Escape closes this one; the next `@` or `/` opens again.
  const [dismissed, setDismissed] = useState<number | null>(null);
  if (dismissed !== null && dismissed !== start) setDismissed(null);
  const [refused, setRefused] = useState<number | null>(null);
  const words = at?.[1] ?? "";
  const q = useDebounced(words, SEARCH_DEBOUNCE_MS);
  const found = useQuery({
    queryKey: ["search", org, q],
    queryFn: ({ signal }) => searchOrganisation(org!, q, 5, signal),
    enabled: !!at && !!q,
    placeholderData: keepPreviousData,
  });
  const loading = !!words && (words !== q || found.isFetching);

  const options: Option[] = [];
  if (slash) {
    for (const gesture of GESTURES) {
      const name = t(`ask.slash.${gesture}`);
      if (!plain(name).startsWith(plain(slash[1]!)) || (gesture === "research" && !research)) continue;
      const sentence = t(`ask.slash.${gesture}.text`);
      options.push({
        id: gesture,
        title: `/${name}`,
        detail: sentence,
        group: t("ask.slash.group"),
        pick() {
          replaceRange(0, text.length, gesture === "research" ? "" : sentence);
          if (gesture === "research") research!.onChange(true);
        },
      });
    }
  } else if (at && words) {
    for (const group of found.data?.groups ?? []) {
      if (!MENTION_KINDS.includes(group.kind)) continue;
      for (const hit of group.items)
        options.push({
          id: `${hit.kind}:${hit.key}`,
          title: hit.title,
          detail: hit.layout ? t(`ask.artifactLayout.${hit.layout}`) : hit.detail,
          group: t(KIND_LABELS[hit.kind]!),
          pick() {
            const mention = mentionOf(hit);
            if (!addMention(mention)) return setRefused(start);
            replaceRange(at.index, caret, tokenOf(mention) + (text[caret] === " " ? "" : " "));
          },
        });
    }
  }
  const open = start !== null && dismissed !== start && focused && (!!at || options.length > 0);
  const shown = open ? options : [];
  const status = !open
    ? null
    : refused === start
      ? t("ask.mention.full")
      : !at
        ? null
        : !words
          ? t("ask.mention.type")
          : found.error
            ? t("shell.search.failed")
            : loading
              ? t("shell.search.searching")
              : options.length
                ? null
                : t("shell.search.nothing");

  const list = shown.map((o) => o.id).join("|");
  const [moved, setMoved] = useState<{ list: string; index: number } | null>(null);
  const active = moved?.list === list ? moved.index : 0;
  const current = shown[active];

  useImperativeHandle(ref, () => ({
    onKeyDown(event) {
      if (!open) return false;
      if (event.key === "Escape") {
        event.stopPropagation();
        setDismissed(start);
        return true;
      }
      if (event.shiftKey) return false;
      // Enter neither sends nor picks a former result while the list waits for a name or is being filled.
      if (event.key === "Enter" && at && (loading || !words)) return true;
      if (!shown.length) return false;
      const step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? shown.length - 1 : 0;
      if (step) setMoved({ list, index: (active + step) % shown.length });
      else if (event.key === "Enter" || event.key === "Tab") current?.pick();
      else return false;
      return true;
    },
  }));

  const expanded = shown.length > 0;
  const activeId = current ? `${id}-${current.id}` : undefined;
  useLayoutEffect(() => describe(expanded ? { id, active: activeId } : null), [describe, expanded, id, activeId]);
  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView?.({ block: "nearest" });
  }, [activeId]);

  // Above the box, unless there is room under it (the home's box, in the middle of its page).
  const anchor = useRef<HTMLDivElement>(null);
  const [below, setBelow] = useState(false);
  useLayoutEffect(() => {
    const box = anchor.current?.parentElement?.getBoundingClientRect();
    if (open && box) setBelow(window.innerHeight - box.bottom >= ROOM_PX);
  }, [open, list]);

  return (
    <div ref={anchor}>
      <p className="sr-only" aria-live="polite">
        {expanded ? t("ask.assist.count", { n: shown.length }) : ""}
      </p>
      {open && (
        <div
          data-testid="composer-assist"
          data-side={below ? "below" : "above"}
          // A press here must not take the focus from the text (mouse or finger).
          onMouseDown={(event) => event.preventDefault()}
          role="presentation"
          className={cn("absolute inset-x-0 z-20 max-h-[min(19rem,42vh)] overflow-y-auto rounded-md border border-line-strong bg-raised p-1 shadow-raised", below ? "top-full mt-1" : "bottom-full mb-1")}
        >
          <div id={id} role="listbox" aria-label={t(slash ? "ask.slash.group" : "ask.mention.list")}>
            {[...new Set(shown.map((o) => o.group))].map((group) => (
              <div key={group} role="group" aria-label={group}>
                <p className="px-2 pt-1.5 pb-0.5 text-xs font-medium text-ink-muted" aria-hidden>
                  {group}
                </p>
                {shown
                  .filter((o) => o.group === group)
                  .map((option) => (
                    <div
                      key={option.id}
                      id={`${id}-${option.id}`}
                      role="option"
                      tabIndex={-1}
                      aria-selected={option === current}
                      onMouseMove={() => setMoved({ list, index: shown.indexOf(option) })}
                      onClick={option.pick}
                      onKeyDown={(event) => event.key === "Enter" && option.pick()}
                      className={cn("flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm text-ink pointer-coarse:min-h-11", option === current && "bg-primary-subtle")}
                    >
                      {!slash && <FileText aria-hidden className="size-4 shrink-0 text-ink-muted" strokeWidth={1.75} />}
                      <span className="max-w-[70%] shrink-0 truncate" data-verbatim={!slash || undefined}>
                        {option.title}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-right text-xs text-ink-muted" data-verbatim={!slash || undefined}>
                        {option.detail}
                      </span>
                    </div>
                  ))}
              </div>
            ))}
          </div>
          {status && (
            <p role="status" className="px-2 py-1.5 text-xs text-ink-muted">
              {status}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
