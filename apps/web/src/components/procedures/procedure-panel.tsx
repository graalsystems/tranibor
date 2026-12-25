// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import Link from "next/link";
import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { useDocsPageUrl } from "@/components/docs-link";
import { MarkdownView } from "@/components/markdown-view";
import { keepsSidePanel, SIDE_PANEL_KEEP, SidePanel } from "@/components/side-panel";
import { buttonClasses } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  allowedLinks,
  audienceLabel,
  labelOfValue,
  markSeen,
  wasSeen,
  type Procedure,
} from "@/lib/procedures";

/**
 * One panel open at a time on a page: opening one closes another (a form with a connector and a
 * source procedure would otherwise stack two). A tiny store, because the panels do not share a parent.
 */
let activeKey: string | null = null;
/** The open panel was asked for (its button) rather than opened by a first meeting: only then does it take the focus. */
let activeAsked = false;
/** The width the panel had as a fixed column (26rem). */
const WIDTH = 416;
const listeners = new Set<() => void>();
function setActive(key: string | null, asked = false) {
  activeKey = key;
  activeAsked = asked;
  for (const listener of listeners) listener();
}
function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/**
 * The setup procedure for what a form adds (ADR 0067): a "How to set this up" button, and a panel
 * beside the form with what to create at the vendor, which permissions to give, where to paste each
 * value, how to test it and what the usual failures mean — this platform's own URLs filled in by the
 * API. It opens by itself the first time a person meets a given procedure (the seen flag is per user
 * and per procedure, kept in the browser; nothing is stored on the server) and stays reachable from
 * the button. Where no procedure exists, or the API cannot be reached, it renders nothing (or its
 * `fallback`): a missing help never blocks the form.
 *
 * `target` may be a list of candidates, looked up in order: the first that has a procedure wins (a plugin
 * server's connector asks its plugin's procedure before the generic MCP one, ADR 0215).
 */
/** From this width up the form a procedure explains stays beside it; below, the panel lies over the page (S91-36). */
export const BESIDE_FROM = 1024;
/** The gap between the form's fields and the panel's edge. */
const BESIDE_GAP = 16;

/**
 * A procedure is a guide to the form it was opened from: read while the form is filled in (S91-37, product owner's
 * "do what you recommend", 2026-12-22). From `BESIDE_FROM` up, while the panel is open, that form (the launcher's own
 * `<form>`, nothing else of the page) keeps its fields clear of the panel with a right padding, and a press inside it
 * does not close the panel. Measured at 1280 px before: the panel covered the form's Type, client id and a field of its
 * second column. The page itself keeps its layout; below `BESIDE_FROM` the panel lies over it and a press elsewhere
 * closes it, as every panel does. With no form around the launcher, nothing changes.
 */
function useFormBesideGuide(launcher: { current: HTMLElement | null }, open: boolean) {
  useEffect(() => {
    const form = launcher.current?.closest("form");
    if (!open || !form) return;
    const before = form.style.paddingRight;
    const kept = form.hasAttribute(SIDE_PANEL_KEEP);
    let panel: HTMLElement | null = null;
    const place = () => {
      panel ??= document.querySelector<HTMLElement>('[data-testid="procedure-panel"]');
      if (!panel || window.innerWidth < BESIDE_FROM) {
        form.style.paddingRight = before;
        if (!kept) form.removeAttribute(SIDE_PANEL_KEEP);
        return;
      }
      form.setAttribute(SIDE_PANEL_KEEP, "");
      form.style.paddingRight = before;
      // `offsetWidth`, not the box: the panel slides in, and its box is shifted for 160 ms.
      const covered = form.getBoundingClientRect().right - (window.innerWidth - panel.offsetWidth) + BESIDE_GAP;
      if (covered > 0) form.style.paddingRight = `${Math.round(covered)}px`;
    };
    place();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    if (panel) observer?.observe(panel);
    window.addEventListener("resize", place);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", place);
      form.style.paddingRight = before;
      if (!kept) form.removeAttribute(SIDE_PANEL_KEEP);
    };
  }, [launcher, open]);
}

export function ProcedurePanel({
  target,
  cardHost,
  preset,
  procedure,
  project,
  label,
  autoOpen = true,
  inline = false,
  fallback = null,
}: {
  /**
   * What the form adds: `connector:documents/sharepoint`, `source:web`, `agent:remote.a2a`; or candidates
   * in order, the first with a procedure winning. Not needed with `procedure`.
   */
  target?: string | readonly string[];
  /** The host of an agent card: selects a preset (`a2a.atlassian.com`) before the generic procedure. */
  cardHost?: string;
  /** A catalogue preset (`atlassian-rovo`). */
  preset?: string;
  /** A procedure the caller already knows by id (a catalogue entry names its own): skips the lookup. */
  procedure?: string;
  /** The id of the project being set up: a URL that names one is then this project's. */
  project?: string;
  label?: string;
  autoOpen?: boolean;
  /** Draw the procedure in the page's flow under the button, not as a panel beside it: for a modal drawer. */
  inline?: boolean;
  /** What stands in its place while there is no procedure to open (none found, not loaded yet, refused). */
  fallback?: ReactNode;
}) {
  const { t } = useMessages();
  const key = useId();
  const detail = useProcedure({ target, cardHost, preset, procedure, project });
  const open = useSyncExternalStore(
    subscribe,
    () => activeKey === key,
    () => false,
  );
  const loadedId = detail.data?.id;
  const asked = useSyncExternalStore(
    subscribe,
    () => activeAsked,
    () => false,
  );
  useEffect(() => {
    if (!autoOpen || !loadedId || wasSeen(loadedId)) return;
    markSeen(loadedId);
    setActive(key);
  }, [autoOpen, loadedId, key]);
  useEffect(() => () => setActiveIfMine(key), [key]);
  const launcher = useRef<HTMLButtonElement>(null);
  useFormBesideGuide(launcher, open && !inline && !!detail.data);
  if (!detail.data) return <>{fallback}</>;
  return (
    <>
      {/* It opens and closes the panel by itself: a press on it is not a press outside the panel. */}
      <button
        type="button"
        aria-expanded={open}
        data-testid="procedure-open"
        ref={launcher}
        {...keepsSidePanel}
        onClick={() => setActive(open ? null : key, true)}
        className={buttonClasses("secondary", "sm")}
      >
        {label ?? t("workflow.procedure.howTo")}
      </button>
      {open &&
        (inline ? (
          <InlinePanel procedure={detail.data} onClose={closeActive} />
        ) : (
          // The console's side panel (S91-36): over the page, which never reflows; a press elsewhere, Escape or
          // its button closes it. Opened by a first meeting, it leaves the focus in the form. From 1024 px up the form
          // it explains stays beside it (S91-37, `useFormBesideGuide`).
          <SidePanel
            open
            onClose={closeActive}
            title={detail.data.title}
            takeFocus={asked}
            defaultWidth={WIDTH}
            testId="procedure-panel"
            closeTestId="procedure-close"
            // A procedure is read, never filled in: nothing in it can be lost.
            dirty={false}
          >
            <div className="p-4 text-sm">
              <ProcedureBody procedure={detail.data} />
            </div>
          </SidePanel>
        ))}
    </>
  );
}

/**
 * The procedure a form is filled with: what the panel shows, and what a form says under its fields. Both ask
 * here, so a page reads it once.
 */
export function useProcedure({
  target,
  cardHost,
  preset,
  procedure,
  project,
}: {
  target?: string | readonly string[];
  cardHost?: string;
  preset?: string;
  procedure?: string;
  project?: string;
}) {
  const targets = (
    typeof target === "string" ? [target] : [...(target ?? [])]
  ).filter(Boolean);
  const found = useQuery({
    queryKey: ["procedure-for", ...targets, cardHost ?? "", preset ?? ""],
    queryFn: () => firstProcedure(targets, cardHost, preset),
    enabled: !procedure && targets.length > 0,
    staleTime: Infinity,
    retry: false,
  });
  const id = procedure ?? found.data?.id;
  return useQuery({
    queryKey: ["procedure", id, ...(project ? [project] : [])],
    queryFn: () =>
      project ? api.getProcedure(id!, project) : api.getProcedure(id!),
    enabled: Boolean(id),
    staleTime: Infinity,
    retry: false,
  });
}

/**
 * The first candidate `GET /procedures?for=` has a procedure for: it answers an empty list when it has none,
 * which moves on to the next. An error stops the lookup, and the panel stays away.
 */
async function firstProcedure(
  targets: readonly string[],
  cardHost: string | undefined,
  preset: string | undefined,
): Promise<{ id: string } | null> {
  for (const candidate of targets) {
    const [found] = await api.listProcedures({
      for: candidate,
      card_host: cardHost,
      preset,
    });
    if (found) return found;
  }
  return null;
}

function closeActive() {
  setActive(null);
}

function setActiveIfMine(key: string) {
  if (activeKey === key) setActive(null);
}

/** The procedure drawn in the page's flow, under its button: for a form inside a modal drawer. */
function InlinePanel({
  procedure,
  onClose,
}: {
  procedure: Procedure;
  onClose: () => void;
}) {
  const { t } = useMessages();
  const titleId = useId();
  return (
    <aside
      aria-labelledby={titleId}
      data-testid="procedure-panel"
      className="mt-3 min-w-0 basis-full rounded-md border border-line p-4 text-sm"
    >
      <div className="space-y-3">
        <div className="flex items-start justify-between gap-3">
          <h2 id={titleId} className="text-base font-semibold text-ink">
            {procedure.title}
          </h2>
          <button
            type="button"
            onClick={onClose}
            data-testid="procedure-close"
            className={buttonClasses("ghost", "sm")}
          >
            {t("workflow.procedure.close")}
          </button>
        </div>
        <ProcedureBody procedure={procedure} />
      </div>
    </aside>
  );
}

/** What a procedure says, under its title: who it is for, its page, the values to copy, its steps. */
function ProcedureBody({ procedure }: { procedure: Procedure }) {
  const { t } = useMessages();
  const ref = useRef<HTMLDivElement>(null);
  // Another procedure in the same panel starts at its top: the panel's scroller is the body's parent.
  useEffect(() => {
    ref.current?.parentElement?.parentElement?.scrollTo?.({ top: 0 });
  }, [procedure.id]);
  const docs = useDocsPageUrl(procedure.docs_page);
  const links = allowedLinks(procedure);
  const values = Object.entries(procedure.values);
  const fields = Object.entries(procedure.fields);
  return (
    <div ref={ref} className="space-y-6 break-words">
      <div className="space-y-1">
        <p className="text-xs text-ink-muted">
          {audienceLabel(procedure.audience)} ·{" "}
          {t("workflow.procedure.versionReviewed", {
            version: procedure.version,
            reviewed: procedure.reviewed,
          })}
        </p>
        {docs && (
          <a
            href={docs}
            target="_blank"
            rel="noreferrer"
            data-testid="procedure-docs"
            className="inline-flex items-center gap-1 underline"
          >
            {t("workflow.procedure.readOnSite")}
            <ExternalLink
              aria-hidden
              className="size-3"
              strokeWidth={1.75}
            />
            <span className="sr-only">
              , {t("partsA.docsLink.newTab")}
            </span>
          </a>
        )}
      </div>
      {values.length > 0 && (
        <div className="space-y-2" data-testid="procedure-values">
          <h3 className="font-semibold text-ink">
            {t("workflow.procedure.values")}
          </h3>
          {values.map(([name, value]) => (
            <CopyBox key={name} name={name} value={value} />
          ))}
        </div>
      )}
      {procedure.sections.map((section) => (
        <section
          key={section.key}
          data-testid={`procedure-section-${section.key}`}
          className="space-y-3 border-t border-line pt-4"
        >
          <h3 className="text-base font-semibold text-ink">
            {section.title}
          </h3>
          <MarkdownView text={section.markdown} links={links} prose />
        </section>
      ))}
      {fields.length > 0 && (
        <section data-testid="procedure-fields" className="space-y-1">
          <h3 className="font-semibold text-ink">
            {t("workflow.procedure.fields")}
          </h3>
          <dl className="space-y-1">
            {fields.map(([name, text]) => (
              <div key={name}>
                <dt>
                  <code className="font-mono text-[0.92em]">{name}</code>
                </dt>
                <dd className="text-ink-muted">{text}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      {procedure.egress.length > 0 && (
        <section data-testid="procedure-egress" className="space-y-1">
          <h3 className="font-semibold text-ink">
            {t("workflow.procedure.network")}
          </h3>
          <p className="text-ink-muted">
            {t("workflow.procedure.mustReach")}
          </p>
          <ul className="list-disc pl-5">
            {procedure.egress.map((host) => (
              <li key={host}>
                <code className="font-mono text-[0.92em]">{host}</code>
              </li>
            ))}
          </ul>
        </section>
      )}
      {procedure.link && (
        <p>
          <Link href={procedure.link} className="underline">
            {t("workflow.procedure.fullPage")}
          </Link>
        </p>
      )}
      {procedure.vendor_docs.length > 0 && (
        <section data-testid="procedure-vendor-docs" className="space-y-1">
          <h3 className="font-semibold text-ink">
            {t("workflow.procedure.vendorDocs")}
          </h3>
          <ul className="list-disc pl-5">
            {procedure.vendor_docs.map((doc) => (
              <li key={doc.url}>
                <a
                  href={doc.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="underline"
                >
                  {doc.title}
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** A value to copy exactly: this platform's callback or webhook address, not a placeholder. */
function CopyBox({ name, value }: { name: string; value: string }) {
  const { t } = useMessages();
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }
  return (
    <div className="space-y-1" data-testid={`procedure-value-${name}`}>
      <p className="text-xs text-ink-muted">{labelOfValue(name)}</p>
      <div className="flex items-center gap-2">
        <code className="min-w-0 flex-1 overflow-x-auto border border-line px-2 py-1 font-mono text-xs">
          {value}
        </code>
        <button
          type="button"
          onClick={() => void copy()}
          aria-label={t("workflow.procedure.copyLabel", {
            what: labelOfValue(name),
          })}
          className={buttonClasses("secondary", "sm")}
        >
          {copied
            ? t("workflow.procedure.copied")
            : t("workflow.procedure.copy")}
        </button>
      </div>
    </div>
  );
}
