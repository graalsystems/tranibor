// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The list of suggestions over the box, whatever its source: a combobox the text field drives (arrows, Enter, Tab,
 * Escape), its row of kinds, and where it opens. Nothing here sends.
 */
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useImperativeHandle, useLayoutEffect, useRef, useState, type KeyboardEvent, type Ref, type RefObject } from "react";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { ComposerAssistHandle, ComposerBox } from "../composer";
import type { AssistOption, Suggestions } from "./types";

/** The room the list wants under the box before it opens there rather than above. */
const ROOM_PX = 320;

/** The router, asked for only where an entry leads to a page: a box without one needs none. */
function Navigator({ goRef }: { goRef: RefObject<((href: string) => void) | null> }) {
  const router = useRouter();
  useEffect(() => {
    goRef.current = (href) => router.push(href);
  }, [goRef, router]);
  return null;
}

export function SuggestList({
  ref,
  source,
  status,
  onClose,
  text,
  caret,
  describe,
}: { ref: Ref<ComposerAssistHandle>; source: Suggestions | null; status?: string | null; onClose: () => void } & Pick<ComposerBox, "text" | "caret" | "describe">) {
  const { t } = useMessages();
  const id = useId();
  const open = !!source;
  const options = source?.options ?? [];
  const chips = source?.chips ?? [];
  const ids = [...chips, ...options].map((o) => o.id);
  const list = `${source?.head?.title ?? ""}|${ids.join("|")}`;
  const [moved, setMoved] = useState<{ list: string; id: string; keys: boolean } | null>(null);
  const chosen = moved?.list === list ? moved : null;
  const activeKey = chosen?.id ?? options[0]?.id;
  const option = options.find((o) => o.id === activeKey);
  const chip = chips.findIndex((c) => c.id === activeKey);
  const go = (to: string | undefined) => to !== undefined && setMoved({ list, id: to, keys: true });
  const goTo = useRef<((href: string) => void) | null>(null);
  function choose(o: AssistOption) {
    o.pick();
    if (o.href) goTo.current?.(o.href);
  }
  const row = () => (chips.find((c) => c.kept) ?? chips[0])?.id;

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): boolean {
    if (!source) return false;
    const { key } = event;
    if (key === "Escape") {
      event.stopPropagation();
      onClose();
      return true;
    }
    if (event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return false;
    const field = event.currentTarget;
    const collapsed = field.selectionStart === field.selectionEnd;
    const index = option ? options.indexOf(option) : -1;
    if (source.head && collapsed && ((key === "ArrowLeft" && caret === source.from) || (key === "Backspace" && caret === source.from && /^(\s|$)/.test(text.slice(caret))))) {
      source.head.back();
      return true;
    }
    if (key === "ArrowDown" || key === "ArrowUp") {
      const down = key === "ArrowDown";
      // The row of kinds is one step above the first result.
      if (chip >= 0) go(options[down ? 0 : options.length - 1]?.id);
      else if (index < 0) go(row());
      else if (!down && index === 0 && chips.length) go(row());
      else go(options[(index + (down ? 1 : options.length - 1)) % options.length]?.id);
      return ids.length > 0;
    }
    if (key === "ArrowLeft" || key === "ArrowRight") {
      if (chip >= 0) go(chips[(chip + (key === "ArrowRight" ? 1 : chips.length - 1)) % chips.length]!.id);
      else if (key === "ArrowRight" && collapsed && caret === text.length && option?.open) option.open();
      else return false;
      return true;
    }
    if (key !== "Enter" && key !== "Tab") return false;
    if (chip >= 0) chips[chip]!.pick();
    else {
      if (key === "Enter") {
        if (option && !chosen?.keys && source.takes && !source.takes(option)) return false;
        if (source.holds) return true;
      }
      if (!option) return false;
      if (!chosen?.keys && source.fits && !source.fits(option)) return true;
      if (key === "Tab" && option.open) option.open();
      else choose(option);
    }
    return true;
  }
  useImperativeHandle(ref, () => ({ onKeyDown }));

  const expanded = ids.length > 0;
  const current = ids.includes(activeKey ?? "") ? activeKey : undefined;
  const activeId = current ? `${id}-${current}` : undefined;
  useLayoutEffect(() => describe(expanded ? { id, active: activeId } : null), [describe, expanded, id, activeId]);
  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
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
      {options.some((o) => o.href) && <Navigator goRef={goTo} />}
      <p className="sr-only" aria-live="polite">
        {[source?.head?.title, options.length ? t("ask.assist.count", { n: options.length }) : "", status || source?.status].filter(Boolean).join(". ")}
      </p>
      {source && (
        <div
          data-testid="composer-assist"
          data-side={below ? "below" : "above"}
          // A press here must not take the focus from the text (mouse or finger).
          onMouseDown={(event) => event.preventDefault()}
          role="presentation"
          className={cn("absolute inset-x-0 z-20 max-h-[min(19rem,42vh)] overflow-y-auto rounded-md border border-line-strong bg-raised p-1 shadow-raised", below ? "top-full mt-1" : "bottom-full mb-1")}
        >
          {source.head && (
            <div className="flex items-center gap-1 text-xs font-medium text-ink">
              <button
                type="button"
                tabIndex={-1}
                aria-label={t("ask.mention.back")}
                onClick={source.head.back}
                className="inline-flex size-8 shrink-0 items-center justify-center rounded text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:size-11"
              >
                <ChevronLeft aria-hidden className="size-4" />
              </button>
              <p className="min-w-0 truncate" data-verbatim>
                {source.head.title}
              </p>
            </div>
          )}
          <div id={id} role="listbox" aria-label={source.label}>
            {chips.length > 0 && (
              <div role="group" aria-label={t("ask.mention.kinds")} className="sticky -top-1 z-10 -mx-1 -mt-1 flex gap-1 overflow-x-auto bg-raised p-2">
                {chips.map((c) => (
                  <div
                    key={c.id}
                    id={`${id}-${c.id}`}
                    role="option"
                    tabIndex={-1}
                    aria-selected={c.id === current}
                    aria-checked={c.kept}
                    onClick={c.pick}
                    onKeyDown={(event) => event.key === "Enter" && c.pick()}
                    className={cn(
                      "flex h-7 shrink-0 cursor-pointer items-center rounded-pill border px-2.5 text-xs whitespace-nowrap pointer-coarse:h-11",
                      c.kept ? "border-primary-line bg-primary-subtle font-medium text-primary-text" : "border-line text-ink-muted",
                      c.id === current && "outline-2 outline-primary",
                    )}
                  >
                    {c.label}
                  </div>
                ))}
              </div>
            )}
            {[...new Set(options.map((o) => o.group))].map((group) => (
              <div key={group} role="group" aria-label={group}>
                <p className="px-2 pt-1.5 pb-0.5 text-xs font-medium text-ink-muted" aria-hidden>
                  {group}
                </p>
                {options
                  .filter((o) => o.group === group)
                  .map((o) => (
                    <div
                      key={o.id}
                      id={`${id}-${o.id}`}
                      role="option"
                      tabIndex={-1}
                      aria-selected={o.id === current}
                      onMouseMove={() => (chosen?.id !== o.id || chosen.keys) && setMoved({ list, id: o.id, keys: false })}
                      onClick={() => choose(o)}
                      onKeyDown={(event) => event.key === "Enter" && choose(o)}
                      className={cn("flex cursor-pointer items-center gap-2 scroll-mt-12 scroll-mb-8 rounded px-2 py-1.5 text-sm text-ink pointer-coarse:min-h-11 pointer-coarse:scroll-mt-16", o.id === current && "bg-primary-subtle")}
                    >
                      {o.icon && <o.icon aria-hidden className="size-4 shrink-0 text-ink-muted" strokeWidth={1.75} />}
                      <span className="max-w-[70%] shrink-0 truncate" data-verbatim={o.verbatim || undefined}>
                        {o.title}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-right text-xs text-ink-muted" data-verbatim={o.verbatim || undefined}>
                        {o.detail}
                      </span>
                      {o.open && (
                        <>
                          <span className="sr-only">{t("ask.mention.opens")}</span>
                          {/* The pointer's way in: the keys are Tab and the right arrow. */}
                          <span
                            aria-hidden
                            data-testid="look-inside"
                            onClick={(event) => {
                              event.stopPropagation();
                              o.open!();
                            }}
                            className="-my-1 inline-flex size-7 shrink-0 items-center justify-center rounded text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:size-11"
                          >
                            <ChevronRight className="size-4" />
                          </span>
                        </>
                      )}
                    </div>
                  ))}
              </div>
            ))}
          </div>
          {(status || source.status) && (
            // Heard through the line above, which is there before its words are.
            <p aria-hidden data-testid="assist-status" className="px-2 py-1.5 text-xs text-ink-muted">
              {status || source.status}
            </p>
          )}
          {source.note && (
            <p className="flex flex-wrap items-center gap-x-2 px-2 py-1 text-xs text-ink-muted">
              <span>{source.note.text}</span>
              <button type="button" tabIndex={-1} onClick={source.note.run} className="font-medium text-primary-text underline underline-offset-2 pointer-coarse:min-h-11">
                {source.note.action}
              </button>
            </p>
          )}
          {source.foot && <p className="sticky -bottom-1 -mx-1 -mb-1 border-t border-line bg-raised px-3 py-1 text-xs text-ink-muted pointer-coarse:hidden">{source.foot}</p>}
        </div>
      )}
    </div>
  );
}
