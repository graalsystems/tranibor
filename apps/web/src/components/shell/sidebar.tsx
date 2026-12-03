// SPDX-License-Identifier: Apache-2.0
"use client";

import { PanelLeftClose, PanelLeftOpen, Plus } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useSyncExternalStore } from "react";
import { AboutEntry } from "@/components/edition";
import { Wordmark } from "@/components/ui";
import { useInboxCount } from "@/lib/a-decider";
import {
  appliquerLaBarre,
  chooseSidebar,
  SIDEBAR_KEY,
  readSidebar,
  type Barre,
} from "@/lib/preferences";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { personName } from "@/components/account/account-menu";
import { NavigationList } from "./navigation";

/** A fold made in THIS tab: `storage` only warns the others. */
const LOCAL_EVENT = "tranibor:sidebar";

function abonner(rappel: () => void): () => void {
  const surStockage = (event: StorageEvent) => {
    if (event.key !== SIDEBAR_KEY) return;
    appliquerLaBarre(readSidebar());
    rappel();
  };
  window.addEventListener("storage", surStockage);
  window.addEventListener(LOCAL_EVENT, rappel);
  return () => {
    window.removeEventListener("storage", surStockage);
    window.removeEventListener(LOCAL_EVENT, rappel);
  };
}

/** What is displayed: the attribute the header script set before the paint. */
function barreAffichee(): Barre {
  return document.documentElement.dataset.sidebar === "rail" ? "rail" : "full";
}

/** The bar, full or folded, and what toggles it; the choice is kept (`tranibor.sidebar`). */
export function useBarre(): [Barre, () => void] {
  const barre = useSyncExternalStore(
    abonner,
    barreAffichee,
    (): Barre => "full",
  );
  const basculer = useCallback(() => {
    chooseSidebar(barreAffichee() === "rail" ? "full" : "rail");
    window.dispatchEvent(new Event(LOCAL_EVENT));
  }, []);
  return [barre, basculer];
}

/**
 * The sidebar of an operations console (ADR 0043): from 1280 px, the navigation
 * leaves the header for a column on the left, darker than the page, arranged in groups. It folds
 * into an icon rail, and the fold is kept. Below 1280 px, the header keeps its "menu" button
 * (S23-01) and this bar is not displayed.
 *
 * The rail is drawn by CSS (`rail:`), on the attribute the header script sets: a folded
 * bar is folded from the first paint, JavaScript blocked included. React uses it only for
 * the icons' tooltips and for the button.
 */
export function Sidebar() {
  const pathname = usePathname();
  const { org, orgs, me } = useSession();
  const aDecider = useInboxCount(org, pathname);
  const [barre, basculer] = useBarre();
  const { t } = useMessages();
  const who: string = me ? (personName(me) ?? "") : "";
  const org_name = orgs.find((o) => o.slug === org)?.name ?? org;
  return (
    <aside
      aria-label={t("shell.sidebar.label")}
      className="sidebar-surface hidden xl:sticky xl:top-0 xl:flex xl:h-dvh xl:flex-col xl:p-2.5 xl:rail:p-1"
    >
      {/* The panel (ADR 0259): radius from the theme (`--radius-panel`), inset in the darker column, the tiles inside. */}
      <div
        data-sidebar-panel
        className="flex min-h-0 flex-1 flex-col rounded-panel border border-line bg-raised"
      >
        <div className="flex h-14 shrink-0 items-center gap-2 px-3 rail:justify-center rail:px-0">
          <Link href="/" className="flex min-w-0 flex-1 no-underline rail:flex-none">
            {/* Folded, the glyph alone: the name does not fit in 52 px (it stays for a screen reader). */}
            <Wordmark tile className="max-w-full rail:[&>span:last-child]:sr-only" />
          </Link>
          <Link
            href="/agents/new"
            className="grid size-7 shrink-0 place-items-center rounded-lg border border-line bg-surface-muted text-ink-muted no-underline hover:text-ink rail:hidden"
          >
            <Plus aria-hidden className="size-4" strokeWidth={1.75} />
            {/* The name comes from the text, not from an aria-label that a label query would also match. */}
            <span className="sr-only">{t("shell.sidebar.createAgent")}</span>
          </Link>
        </div>
        <nav
          aria-label={t("shell.sidebar.mainNavigation")}
          className="flex-1 overflow-y-auto px-2 pb-3"
        >
          <NavigationList
            pathname={pathname}
            aDecider={aDecider}
            variante="barre"
            rail={barre === "rail"}
          />
        </nav>
        <div className="shrink-0 space-y-0.5 border-t border-line p-2">
          {/* Version, licence, edition, publisher: what is deployed (S42-12). The rail keeps the icon. */}
          <AboutEntry
            rail
            className="flex h-7 w-full items-center gap-2.5 rounded px-2 text-[13px] text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:min-h-11 rail:justify-center rail:px-0"
          />
          {/* Both states are rendered, the CSS shows the right one: correct from the first paint. */}
          <button
            type="button"
            onClick={basculer}
            title={barre === "rail" ? t("shell.sidebar.expand") : undefined}
            className="flex h-7 w-full items-center gap-2.5 rounded px-2 text-[13px] text-ink-muted hover:bg-surface-muted hover:text-ink pointer-coarse:min-h-11 rail:justify-center rail:px-0"
          >
            <PanelLeftClose
              aria-hidden
              className="size-4 shrink-0 rail:hidden"
              strokeWidth={1.75}
            />
            <PanelLeftOpen
              aria-hidden
              className="hidden size-4 shrink-0 rail:block"
              strokeWidth={1.75}
            />
            <span className="rail:hidden">{t("shell.sidebar.collapse")}</span>
            <span className="sr-only hidden rail:inline">
              {t("shell.sidebar.expand")}
            </span>
          </button>
          {who && (
            <div
              data-sidebar-person
              className="flex items-center gap-2.5 px-1 pt-2 rail:justify-center rail:px-0"
            >
              <span
                aria-hidden
                className="grid size-7 shrink-0 place-items-center rounded-pill border border-line bg-surface-muted text-xs font-semibold text-ink"
              >
                {who.charAt(0).toUpperCase()}
              </span>
              <span className="min-w-0 leading-tight rail:sr-only">
                <span
                  data-verbatim
                  className="block truncate text-[13px] font-medium text-ink"
                >
                  {who}
                </span>
                <span
                  data-verbatim
                  className="block truncate text-xs text-ink-muted"
                >
                  {org_name}
                </span>
              </span>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
