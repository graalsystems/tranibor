// SPDX-License-Identifier: Apache-2.0
"use client";

import { ExternalLink, Info } from "lucide-react";
import { Fragment, useId, useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";

/**
 * An (i) next to a title or a control, holding what a card explains beyond its first sentence (S91-34): the
 * card reads at a glance and the rest is one hover, one focus or one tap away, never gone.
 *
 * It opens on hover, on keyboard focus and on a click (a touch screen has no hover), and Escape closes it. The
 * button is described by the text (`aria-describedby`), so a screen reader reads it on focus; the bubble stays
 * open while the focus is inside it, so a link it holds is reached with Tab. Its children are phrasing content:
 * it may sit inside a sentence.
 */
export function InfoTip({
  label,
  children,
  id,
  align = "start",
  className,
}: {
  /** The button's accessible name, e.g. "About Access tokens". */
  label: string;
  children: ReactNode;
  /** The bubble's id, for a control that is also described by it (`aria-describedby`). */
  id?: string;
  /** Which edge of the (i) the bubble lines up with: "end" near a card's right edge. */
  align?: "start" | "end";
  className?: string;
}) {
  const own = useId();
  const tip = id ?? own;
  const [pinned, setPinned] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  return (
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions -- Escape, leaving and blur only fold the bubble; the button is the control
    <span
      data-info-tip
      className={cn("group/tip relative inline-flex align-middle", className)}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        setPinned(false);
        setDismissed(true);
      }}
      onMouseLeave={() => setDismissed(false)}
      onBlur={(event) => {
        if (event.currentTarget.contains(event.relatedTarget as Node | null)) return;
        setPinned(false);
        setDismissed(false);
      }}
    >
      <button
        type="button"
        aria-describedby={tip}
        aria-expanded={pinned}
        onClick={() => {
          setPinned((open) => !open);
          setDismissed(false);
        }}
        className="inline-flex size-5 shrink-0 items-center justify-center rounded-pill text-ink-muted transition-colors hover:text-ink focus-visible:text-ink pointer-coarse:size-8"
      >
        <Info aria-hidden className="size-3.5" strokeWidth={1.75} />
        {/* Its name is its text, not an aria-label: a form's control keeps the only label that names it. */}
        <span className="sr-only">{label}</span>
      </button>
      <span
        id={tip}
        data-testid="info-tip-bubble"
        className={cn(
          "absolute top-full z-30 w-72 max-w-[80vw] pt-1",
          align === "end" ? "right-0" : "left-0",
          dismissed
            ? "hidden"
            : pinned
              ? "block"
              : "hidden group-focus-within/tip:block group-hover/tip:block",
        )}
      >
        <span className="block rounded-md border border-line bg-surface p-2.5 text-left text-xs font-normal leading-relaxed text-ink shadow-lg">
          {children}
        </span>
      </span>
    </span>
  );
}

/** An `https:` address in a sentence, up to a space or a closing bracket; a final `.`, `,`, `;` or `:` is the sentence's. */
const HTTPS = /https:\/\/[^\s<>"'()[\]{}]+/g;
const TRAILING = /[.,;:!?]+$/;

/** Names reserved for examples (RFC 2606, RFC 6761): `https://grafana.example.com` in a help is a shape, not a page. */
function exampleHost(host: string): boolean {
  return /(^|\.)example\.(com|net|org)$/i.test(host) || /\.(example|test|invalid|localhost)$/i.test(host);
}

/** The `https:` addresses of a text, as they are linked: nothing else (`http:`, `javascript:`, `data:`) ever is. */
export function httpsLinks(text: string): string[] {
  const found: string[] = [];
  for (const match of text.matchAll(HTTPS)) {
    const url = safeHttps(match[0].replace(TRAILING, ""));
    if (url) found.push(url);
  }
  return found;
}

function safeHttps(candidate: string): string | null {
  try {
    const url = new URL(candidate);
    return url.protocol === "https:" && !url.username && !url.password && !exampleHost(url.hostname)
      ? url.href
      : null;
  } catch {
    return null;
  }
}

/** An external link: a new tab that cannot reach back to the console (`noopener noreferrer`). */
export function ExternalAnchor({
  href,
  children,
  className,
  id,
}: {
  href: string;
  children: ReactNode;
  className?: string;
  id?: string;
}) {
  return (
    <a
      id={id}
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={cn("inline-flex items-center gap-0.5 break-all", className)}
    >
      {children}
      <ExternalLink aria-hidden className="size-3 shrink-0" strokeWidth={1.75} />
    </a>
  );
}

/**
 * A text written by someone else (a plugin's help for a field, say) with its `https:` addresses as links: the
 * rest stays text, whatever it holds, so a `javascript:` or an `http:` address is never a link.
 */
export function LinkedText({ text }: { text: string }) {
  const parts: ReactNode[] = [];
  let at = 0;
  for (const match of text.matchAll(HTTPS)) {
    const raw = match[0].replace(TRAILING, "");
    const url = safeHttps(raw);
    if (!url) continue;
    const start = match.index ?? 0;
    parts.push(text.slice(at, start));
    parts.push(
      <ExternalAnchor key={start} href={url}>
        {raw}
      </ExternalAnchor>,
    );
    at = start + raw.length;
  }
  parts.push(text.slice(at));
  return (
    <>
      {parts.map((part, index) => (
        <Fragment key={index}>{part}</Fragment>
      ))}
    </>
  );
}

/**
 * The page a plugin's help points to for its value: the `https:` address that ends the text ("… API section.
 * https://vendor.example/settings"). An address followed by more words, an example ("e.g. https://…", "for example",
 * "such as"), a reserved example name, or an address that is the whole help (the value itself, an OAuth endpoint) is
 * part of the explanation, not where the value is found.
 */
export function whereToFind(text: string): string | undefined {
  let last: RegExpExecArray | undefined;
  for (const match of text.matchAll(HTTPS)) last = match as RegExpExecArray;
  if (!last) return undefined;
  const raw = last[0].replace(TRAILING, "");
  const start = last.index ?? 0;
  if (!/^[\s.,;:!?)\]]*$/.test(text.slice(start + raw.length))) return undefined;
  const before = text.slice(0, start);
  // A help that is only an address gives the value itself (an OAuth endpoint), not where to find it.
  if (!/[A-Za-z]/.test(before)) return undefined;
  if (/(\be\.g\.|\bfor (example|instance)|\bsuch as)[\s,:(]*$/i.test(before)) return undefined;
  return safeHttps(raw) ?? undefined;
}

/**
 * A plugin's help for one field, the same wherever a field is drawn (S91-34): its description behind an (i) next to
 * the field's name, its `https:` addresses as links there, and beside it the page where the value is found (the address
 * that ends the description, "Where to find it") and the field's own documentation (`x-link`) when it is another page.
 * `extra` is the console's own word on the field (what follows while it is not set, say), in the same bubble.
 */
export function FieldHelp({
  label,
  description,
  extra,
  link,
  id,
  linkId,
}: {
  /** The field's name, for the (i)'s accessible name ("About …"). */
  label: string;
  description?: string | null;
  extra?: ReactNode;
  /** The field's explicit documentation link (`x-link`), already checked to be `https:`. */
  link?: { href: string; label: string };
  /** The bubble's id, for the control it describes. */
  id?: string;
  linkId?: string;
}) {
  const { t } = useMessages();
  const text = description?.trim() ? description : undefined;
  const found = text ? whereToFind(text) : undefined;
  // The page where the value is found, then the field's documentation when it is another page.
  const links = [
    ...(found ? [{ href: found, label: t("shell.fieldHelp.whereToFind") }] : []),
    ...(link && link.href !== found ? [link] : []),
  ];
  return (
    <>
      {(text || extra) && (
        <InfoTip id={id} label={t("shell.infoTip.about", { title: label })}>
          {text && (
            <span className="block" data-verbatim>
              <LinkedText text={text} />
            </span>
          )}
          {extra && <span className={text ? "mt-1.5 block" : "block"}>{extra}</span>}
        </InfoTip>
      )}
      {links.map((where, at) => (
        <ExternalAnchor key={where.href} href={where.href} className="text-xs font-normal" id={at === 0 ? linkId : undefined}>
          {where.label}
        </ExternalAnchor>
      ))}
    </>
  );
}
