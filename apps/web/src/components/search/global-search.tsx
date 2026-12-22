// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The console's search (OR-1204-23, ADR 0266): a large dialog centred over the page, opened by the top bar's
 * field, Ctrl+K (Cmd+K) or "/" outside a field. It replaces the Ask side panel, which pushed the whole page
 * aside: the dialog overlays the page and moves nothing.
 *
 * One box: the console's pages that match (navigation, administration for its administrators), then what the
 * organisation holds (`GET /orgs/{org}/search`, every kind under the rule of its own list), and "Ask the
 * assistant" with the words typed. Arrows move, Enter opens, Ctrl+Enter asks, Escape closes. Asking opens a
 * NEW discussion about the page the search was opened on and hands the question to its page, which sends it as
 * its first turn (never in a URL). On the Ask pages, the shortcut puts the cursor in the page's own box.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FileText, MessageSquareText, Search } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from "react";
import { useCodeSessionsSetting } from "@/lib/code-sessions";
import { adminGroups, orgGroups } from "@/components/shell/navigation";
import { Input } from "@/components/ui";
import { focusOfPath } from "@/lib/ask-focus";
import { cn } from "@/lib/cn";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { canManageOutposts } from "@/lib/memberships";
import { askInNewDiscussion, hitHref, searchOrganisation, type SearchKind } from "@/lib/search-api";
import { useSession } from "@/lib/session";

// ───────────────────────────── state and keyboard ─────────────────────────────

export interface GlobalSearchApi {
  open: boolean;
  openSearch: () => void;
  closeSearch: () => void;
}

const GlobalSearchContext = createContext<GlobalSearchApi>({
  open: false,
  openSearch: () => undefined,
  closeSearch: () => undefined,
});

/** The search's state; outside a provider (a unit test of a page) it is inert. */
export function useGlobalSearch(): GlobalSearchApi {
  return useContext(GlobalSearchContext);
}

/** True when the keystroke lands where the person is writing: "/" must then be a character. */
export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  return target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement;
}

/** Ctrl+K, Cmd+K anywhere, and a bare "/" outside a field (never while composing a character). */
export function isSearchShortcut(
  event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "isComposing" | "target">,
): boolean {
  if (event.isComposing) return false;
  const withCommand = event.ctrlKey || event.metaKey;
  if (withCommand && !event.altKey && event.key.toLowerCase() === "k") return true;
  return event.key === "/" && !withCommand && !event.altKey && !isTyping(event.target);
}

/** Mounted once in the layout: the shortcut listens anywhere, and the dialog is drawn above the page. */
export function GlobalSearchProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const openSearch = useCallback(() => setOpen(true), []);
  const closeSearch = useCallback(() => setOpen(false), []);
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || !isSearchShortcut(event)) return;
      event.preventDefault();
      // On the Ask pages the box to write in is the page's own (a discussion's, or the home's, S63-90): the
      // shortcut puts the cursor there. The top bar's field still opens the search.
      const box = pathname.startsWith("/ask")
        ? document.querySelector<HTMLTextAreaElement>(
            '[data-testid="composer"] textarea, [data-testid="start-composer"] textarea',
          )
        : null;
      if (box) box.focus();
      else setOpen(true);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pathname]);
  const value = useMemo(() => ({ open, openSearch, closeSearch }), [open, openSearch, closeSearch]);
  return (
    <GlobalSearchContext.Provider value={value}>
      {children}
      {open && <GlobalSearchDialog onClose={closeSearch} />}
    </GlobalSearchContext.Provider>
  );
}

// ───────────────────────────── the dialog ─────────────────────────────

const KIND_LABELS: Record<SearchKind, MessageKey> = {
  project: "shell.search.kindProject",
  work_item: "shell.search.kindWorkItem",
  artifact: "shell.search.kindArtifact",
  agent: "shell.search.kindAgent",
  assistant: "shell.search.kindAssistant",
  workflow: "shell.search.kindWorkflow",
  skill: "shell.search.kindSkill",
  knowledge_base: "shell.search.kindKnowledgeBase",
  connector: "shell.search.kindConnector",
  member: "shell.search.kindMember",
};

/** One line of the list: a page to open, or the question to ask. */
type Option =
  | { id: string; type: "link"; href: string; title: string; detail?: string | null }
  | { id: string; type: "ask"; question: string };

interface Section {
  key: string;
  label: string | null;
  options: Option[];
  more?: boolean;
}

/** Every word of the query, in any case, somewhere in the text. */
export function matches(text: string, query: string): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const haystack = text.toLowerCase();
  return words.length > 0 && words.every((word) => haystack.includes(word));
}

/** How long the box waits after a keystroke before it asks the server. */
export const SEARCH_DEBOUNCE_MS = 150;

function useDebounced(value: string, ms: number): string {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}

export function GlobalSearchDialog({ onClose }: { onClose: () => void }) {
  const { t } = useMessages();
  const router = useRouter();
  const pathname = usePathname();
  const { org, me } = useSession();
  const titleId = useId();
  const listId = useId();
  const input = useRef<HTMLInputElement>(null);
  const restore = useRef<HTMLElement | null>(null);
  const [query, setQuery] = useState("");
  // The line the arrows moved to, for the list it was chosen in; a new list starts on its first result.
  const [moved, setMoved] = useState<{ list: string; index: number } | null>(null);
  const [asking, setAsking] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const typed = query.trim();
  const debounced = useDebounced(typed, SEARCH_DEBOUNCE_MS);
  const found = useQuery({
    queryKey: ["search", org, debounced],
    queryFn: () => searchOrganisation(org, debounced),
    enabled: !!org && debounced.length > 0,
    placeholderData: keepPreviousData,
  });

  // The focus goes to the box, and back to where it was once the dialog closes.
  useEffect(() => {
    restore.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    input.current?.focus();
    return () => restore.current?.focus();
  }, []);

  const codeSessions = useCodeSessionsSetting();
  const memberships = useMemo(() => me?.memberships ?? [], [me]);
  const admin = memberships.some((m) => m.org === org && !m.project_slug && m.role === "org_admin");
  const pages = useMemo(() => {
    const groups = [...orgGroups(t, { code: codeSessions.on }), ...(admin ? adminGroups([], { outposts: canManageOutposts(memberships, org) }, t) : [])];
    const byHref = new Map<string, { href: string; title: string; detail: string }>();
    for (const group of groups)
      for (const entry of group.entries)
        if (!byHref.has(entry.href)) byHref.set(entry.href, { href: entry.href, title: entry.label, detail: group.title });
    return [...byHref.values()];
  }, [t, admin, memberships, org, codeSessions.on]);

  const sections: Section[] = useMemo(() => {
    if (!typed) return [];
    const list: Section[] = [
      { key: "ask", label: null, options: [{ id: "ask", type: "ask", question: typed }] },
    ];
    const pageHits = pages.filter((p) => matches(`${p.title} ${p.detail}`, typed)).slice(0, 6);
    if (pageHits.length)
      list.push({
        key: "pages",
        label: t("shell.search.pages"),
        options: pageHits.map((p) => ({ id: `page:${p.href}`, type: "link", href: p.href, title: p.title, detail: p.detail })),
      });
    for (const group of found.data?.q === debounced ? (found.data?.groups ?? []) : []) {
      list.push({
        key: group.kind,
        label: t(KIND_LABELS[group.kind]),
        more: group.more,
        options: group.items.map((hit) => ({
          id: `${hit.kind}:${hit.project ?? ""}:${hit.key}`,
          type: "link",
          href: hitHref(hit, org),
          title: hit.title,
          // A layout has its name in the person's language; a sharer's name is shown as it is, "document" included.
          detail: hit.layout ? t(`ask.artifactLayout.${hit.layout}`) : hit.detail,
        })),
      });
    }
    return list;
  }, [typed, pages, found.data, debounced, t, org]);

  const options = useMemo(() => sections.flatMap((s) => s.options), [sections]);
  const list = options.map((o) => o.id).join("|");
  // The first thing found is where Enter goes; with nothing found, Enter asks the assistant.
  const active = moved?.list === list ? moved.index : options.length > 1 ? 1 : 0;
  const current = options[Math.min(active, Math.max(options.length - 1, 0))];
  const setActive = (index: number) => setMoved({ list, index });

  async function ask(question: string) {
    if (asking) return;
    setAsking(true);
    setFailure(null);
    try {
      const opened = await askInNewDiscussion(question, focusOfPath(pathname), org || undefined);
      onClose();
      router.push(`/ask/${encodeURIComponent(opened.id)}`);
    } catch (cause) {
      setFailure(cause instanceof Error ? cause.message : t("shell.search.askFailed"));
      setAsking(false);
    }
  }

  function choose(option: Option | undefined) {
    if (!option) return;
    if (option.type === "ask") {
      void ask(option.question);
      return;
    }
    onClose();
    router.push(option.href);
  }

  function onKeyDown(event: ReactKeyboardEvent) {
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    } else if (event.key === "ArrowDown" && options.length) {
      event.preventDefault();
      setActive((active + 1) % options.length);
    } else if (event.key === "ArrowUp" && options.length) {
      event.preventDefault();
      setActive((active - 1 + options.length) % options.length);
    } else if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if ((event.ctrlKey || event.metaKey) && typed) void ask(typed);
      else choose(current);
    } else if (event.key === "Tab") {
      // The box is the dialog's only stop: the focus stays inside while it is open.
      event.preventDefault();
    }
  }

  // The active line stays in sight while the arrows move.
  useEffect(() => {
    if (!current) return;
    document.getElementById(`${listId}-${current.id}`)?.scrollIntoView?.({ block: "nearest" });
  }, [current, listId]);

  const loading = debounced.length > 0 && (found.isFetching || debounced !== typed);
  const nothing = typed && !loading && options.length === 1;
  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-[10vh]"
      data-testid="global-search-backdrop"
    >
      {/* A click beside the dialog closes it; the keyboard closes it with Escape. */}
      <button
        type="button"
        aria-label={t("shell.search.close")}
        tabIndex={-1}
        className="absolute inset-0 bg-ink/30 backdrop-blur-[2px]"
        onClick={onClose}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="relative flex max-h-[75vh] w-full max-w-3xl flex-col overflow-hidden rounded-lg border border-line bg-surface shadow-2xl"
      >
        <h2 id={titleId} className="sr-only">
          {t("shell.search.title")}
        </h2>
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search aria-hidden className="size-5 shrink-0 text-ink-muted" strokeWidth={1.75} />
          <Input
            ref={input}
            role="combobox"
            aria-expanded={options.length > 0}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={current ? `${listId}-${current.id}` : undefined}
            aria-label={t("shell.search.label")}
            placeholder={t("shell.search.placeholder")}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onKeyDown}
            className="h-14 min-w-0 flex-1 rounded-none border-0 bg-transparent px-0 text-base text-ink placeholder:text-ink-muted hover:border-0 focus:border-0 focus:outline-none"
          />
          <kbd className="shrink-0 rounded border border-line px-1.5 text-[11px] leading-5 text-ink-muted">Esc</kbd>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-2">
          {!typed && <p className="px-3 py-6 text-center text-sm text-ink-muted">{t("shell.search.hint")}</p>}
          <div id={listId} role="listbox" aria-label={t("shell.search.results")} className="space-y-2">
            {sections.map((section) => (
              <div key={section.key}>
                {section.label && (
                  <p className="px-3 pb-1 pt-2 text-xs font-medium text-ink-muted" aria-hidden>
                    {section.label}
                  </p>
                )}
                <div role="group" aria-label={section.label ?? t("shell.search.askGroup")}>
                  {section.options.map((option) => {
                    const selected = option === current;
                    return (
                      <div
                        key={option.id}
                        id={`${listId}-${option.id}`}
                        role="option"
                        tabIndex={-1}
                        aria-selected={selected}
                        onMouseMove={() => setActive(options.indexOf(option))}
                        onClick={() => choose(option)}
                        onKeyDown={(event) => event.key === "Enter" && choose(option)}
                        className={cn(
                          "flex cursor-pointer items-center gap-3 rounded px-3 py-2 text-sm",
                          selected ? "bg-primary-subtle text-ink" : "text-ink",
                        )}
                      >
                        {option.type === "ask" ? (
                          <>
                            <MessageSquareText aria-hidden className="size-4 shrink-0 text-primary" strokeWidth={1.75} />
                            <span className="min-w-0 flex-1 truncate">
                              {t("shell.search.ask", { question: option.question })}
                            </span>
                            <kbd className="shrink-0 rounded border border-line px-1.5 text-[11px] leading-5 text-ink-muted">
                              {asking ? t("shell.search.asking") : t("shell.search.askShortcut")}
                            </kbd>
                          </>
                        ) : (
                          <>
                            <FileText aria-hidden className="size-4 shrink-0 text-ink-muted" strokeWidth={1.75} />
                            <span className="min-w-0 flex-1 truncate" data-verbatim>
                              {option.title}
                            </span>
                            {option.detail && (
                              <span className="max-w-[45%] shrink truncate text-xs text-ink-muted" data-verbatim>
                                {option.detail}
                              </span>
                            )}
                          </>
                        )}
                      </div>
                    );
                  })}
                </div>
                {section.more && <p className="px-3 pt-1 text-xs text-ink-muted">{t("shell.search.more")}</p>}
              </div>
            ))}
          </div>
          {loading && <p className="px-3 py-2 text-xs text-ink-muted">{t("shell.search.searching")}</p>}
          {nothing && <p className="px-3 py-2 text-xs text-ink-muted">{t("shell.search.nothing")}</p>}
          {found.error && <p className="px-3 py-2 text-xs text-danger-text">{t("shell.search.failed")}</p>}
          {failure && (
            <p role="alert" className="px-3 py-2 text-xs text-danger-text">
              {failure}
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-[11px] text-ink-muted">
          <span>{t("shell.search.keysMove")}</span>
          <span>{t("shell.search.keysOpen")}</span>
          <span>{t("shell.search.keysAsk")}</span>
          <span>{t("shell.search.keysClose")}</span>
        </div>
      </div>
    </div>
  );
}
