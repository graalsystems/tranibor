// SPDX-License-Identifier: Apache-2.0
"use client";

import { ChevronDown, ChevronUp, KeyRound, Laptop, LogOut, MonitorSmartphone, Plug, UserRound, AppWindow } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { ThemePicker } from "@/components/theme-picker";
import { cn } from "@/lib/cn";
import { LANGUAGE_NAMES, LOCALES, setLocale, useMessages } from "@/lib/i18n";
import { MY_RUNNERS_PATH } from "@/lib/my-runners";
import { usePersonalRunnersServed } from "@/lib/my-runners-query";
import type { MeDto } from "@/lib/types";

/** The name a person is shown under: their name, else their address. */
export function personName(me: Pick<MeDto, "display_name" | "email">): string {
  return me.display_name?.trim() || me.email || "";
}

/**
 * The language choice (ADR 0241): English or French, each named in its own language. The choice is stored
 * (`setLocale`) and every mounted component re-renders in it. A radio group per instance (`useId`), like
 * the theme's: the header's menu and the narrow panel each carry one.
 */
export function LanguagePicker({ className }: { className?: string }) {
  const { t, locale } = useMessages();
  const group = useId();
  return (
    <fieldset className={cn("flex items-center gap-1", className)}>
      <legend className="sr-only">{t("shell.language.label")}</legend>
      {LOCALES.map((value) => (
        <label
          key={value}
          lang={value}
          className={cn(
            "inline-flex cursor-pointer items-center rounded px-2 py-1 text-[11px] pointer-coarse:min-h-11",
            "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus",
            locale === value
              ? "bg-primary-subtle text-primary-text"
              : "text-ink-muted hover:text-ink",
          )}
        >
          <input
            type="radio"
            name={group}
            value={value}
            checked={locale === value}
            onChange={() => setLocale(value)}
            className="sr-only"
          />
          {/* Each language is named in its own language, whatever the current one. */}
          {LANGUAGE_NAMES[value]}
        </label>
      ))}
    </fieldset>
  );
}

const ITEM =
  "flex min-h-9 w-full items-center gap-2 rounded px-2 text-left text-[13px] text-ink no-underline hover:bg-surface-muted pointer-coarse:min-h-11";

/**
 * What concerns the signed-in person, and only them: their account, their access tokens, connecting their own
 * assistant (S91-39), their preferences (theme, language) and signing out — under their name, in the header. The administration keeps what one
 * administers for the organisation.
 *
 * My runner (S89-90) is linked only where the deployment serves personal runners, which `GET /me/runners`
 * alone says (a list, or 404): it is asked when the panel opens, and the link is there once it answered a
 * list. A 404 or an error shows no link and no message.
 *
 * A disclosure button and a panel of links (not an ARIA `menu`: the panel also holds the theme's
 * and the language's radio groups). It closes on Escape (the focus goes back to the button), on a click outside, and
 * when the page changes.
 */
export function AccountMenu({
  me,
  onSignOut,
  placement = "header",
  organisation,
}: {
  me: MeDto;
  onSignOut: () => void;
  /**
   * `header`: the name in the top bar, the panel below it. `sidebar`: the person's block at the
   * bottom of the sidebar (avatar, name, organisation; the avatar alone in the rail), the panel above it
   * (owner review of 2026-12-04: the block at the bottom left did nothing on a click).
   */
  placement?: "header" | "sidebar";
  /** The organisation's name, under the person's in the sidebar's block. */
  organisation?: string;
}) {
  const pathname = usePathname();
  const { t } = useMessages();
  const [open, setOpen] = useState(false);
  const runnersServed = usePersonalRunnersServed(open);
  const panelId = useId();
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  // Changing page closes the panel, adjusted during the render like the main menu's.
  const [seenPath, setSeenPath] = useState(pathname);
  if (pathname !== seenPath) {
    setSeenPath(pathname);
    setOpen(false);
  }

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    }
    function onPointer(event: PointerEvent) {
      if (root.current && !root.current.contains(event.target as Node))
        setOpen(false);
    }
    window.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  const name = personName(me);
  return (
    <div ref={root} className="relative">
      {placement === "sidebar" ? (
        <button
          ref={button}
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          // The name says what the block shows, in its order, then what it opens (WCAG 2.5.3, label in
          // name): "Account of Ada" over "Ada / Acme" left the organisation out, and axe refused it on
          // every page. It differs from the header's "Account of …", so each button has its own name.
          aria-label={
            organisation
              ? t("shell.account.blockLabel", { name, organisation })
              : t("shell.account.blockLabelAlone", { name })
          }
          title={me.email}
          onClick={() => setOpen((value) => !value)}
          data-sidebar-person
          className="flex w-full items-center gap-2.5 rounded px-1 py-1 text-left hover:bg-surface-muted aria-expanded:bg-surface-muted pointer-coarse:min-h-11 rail:justify-center rail:px-0"
        >
          {/* The initial is drawn, not written (`::before`): as a text node it is visible text glued to the
              name ("AAda"), and a name that does not hold the visible text fails WCAG 2.5.3. */}
          <span
            aria-hidden
            data-initial={name.charAt(0).toUpperCase()}
            className="grid size-7 shrink-0 place-items-center rounded-pill border border-line bg-surface-muted text-xs font-semibold text-ink before:content-[attr(data-initial)]"
          />
          <span className="min-w-0 flex-1 leading-tight rail:sr-only">
            <span
              data-verbatim
              className="block truncate text-[13px] font-medium text-ink"
            >
              {name}
            </span>
            {/* Two blocks read as two words, not "AdaAcme". */}
            {organisation && " "}
            {organisation && (
              <span
                data-verbatim
                className="block truncate text-xs text-ink-muted"
              >
                {organisation}
              </span>
            )}
          </span>
          <ChevronUp
            aria-hidden
            className="size-3.5 shrink-0 text-ink-muted rail:hidden"
            strokeWidth={1.75}
          />
        </button>
      ) : (
        <button
          ref={button}
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          aria-label={t("shell.account.label", { name })}
          title={me.email}
          onClick={() => setOpen((value) => !value)}
          className="inline-flex h-7 items-center gap-1 rounded px-2 text-ink hover:bg-surface-muted aria-expanded:bg-surface-muted pointer-coarse:min-h-11"
        >
          <span data-verbatim>{name}</span>
          <ChevronDown
            aria-hidden
            className="size-3.5 text-ink-muted"
            strokeWidth={1.75}
          />
        </button>
      )}
      {open && (
        <div
          id={panelId}
          className={cn(
            "raised absolute z-30 w-64 whitespace-normal rounded-md border border-line p-1.5 text-left",
            placement === "sidebar"
              ? "bottom-full left-0 mb-1"
              : "right-0 top-full mt-1",
          )}
        >
          <div className="border-b border-line px-2 pb-2 pt-1">
            <p
              className="truncate text-[13px] font-medium text-ink"
              data-verbatim
            >
              {name}
            </p>
            {name !== me.email && (
              <p className="truncate text-xs text-ink-muted" data-verbatim>
                {me.email}
              </p>
            )}
          </div>
          <ul className="space-y-0.5 py-1.5">
            <li>
              <Link
                href="/account"
                className={ITEM}
                onClick={() => setOpen(false)}
              >
                <UserRound
                  aria-hidden
                  className="size-4 text-ink-muted"
                  strokeWidth={1.75}
                />
                {t("shell.account.myAccount")}
              </Link>
            </li>
            <li>
              <Link
                href="/account#sessions"
                className={ITEM}
                onClick={() => setOpen(false)}
              >
                <MonitorSmartphone
                  aria-hidden
                  className="size-4 text-ink-muted"
                  strokeWidth={1.75}
                />
                {t("shell.account.mySessions")}
              </Link>
            </li>
            <li>
              <Link
                href="/account#tokens"
                className={ITEM}
                onClick={() => setOpen(false)}
              >
                <KeyRound
                  aria-hidden
                  className="size-4 text-ink-muted"
                  strokeWidth={1.75}
                />
                {t("shell.account.myTokens")}
              </Link>
            </li>
            <li>
              <Link
                href="/integrations"
                className={ITEM}
                onClick={() => setOpen(false)}
              >
                <Plug
                  aria-hidden
                  className="size-4 text-ink-muted"
                  strokeWidth={1.75}
                />
                {t("shell.nav.connectAssistant")}
              </Link>
            </li>
            <li>
              <Link href="/me/apps" className={ITEM} onClick={() => setOpen(false)}>
                <AppWindow aria-hidden className="size-4 text-ink-muted" strokeWidth={1.75} />
                {t("myApps.title")}
              </Link>
            </li>
            {runnersServed && (
              <li>
                <Link
                  href={MY_RUNNERS_PATH}
                  className={ITEM}
                  onClick={() => setOpen(false)}
                >
                  <Laptop
                    aria-hidden
                    className="size-4 text-ink-muted"
                    strokeWidth={1.75}
                  />
                  {t("shell.myRunners.title")}
                </Link>
              </li>
            )}
          </ul>
          <div className="border-t border-line px-2 py-2">
            <p className="mb-1 text-xs text-ink-muted">
              {t("shell.account.theme")}
            </p>
            <ThemePicker />
          </div>
          <div className="border-t border-line px-2 py-2">
            <p className="mb-1 text-xs text-ink-muted">
              {t("shell.language.label")}
            </p>
            <LanguagePicker />
          </div>
          <div className="border-t border-line pt-1.5">
            <button type="button" onClick={onSignOut} className={ITEM}>
              <LogOut
                aria-hidden
                className="size-4 text-ink-muted"
                strokeWidth={1.75}
              />
              {t("shell.account.signOut")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
