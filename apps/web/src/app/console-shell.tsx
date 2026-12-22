// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { TopNav } from "./top-nav";
import { GlobalSearchProvider } from "@/components/search/global-search";
import { Sidebar } from "@/components/shell/sidebar";
import { StatusBar } from "@/components/shell/status-bar";
import { SignInFrame } from "@/components/sign-in-frame";
import { Container, Wordmark } from "@/components/ui";
import { isSignInPage } from "@/lib/api";

/**
 * The console's chrome around a page: the sidebar, the top bar and the status bar (S24-03).
 *
 * The pages a person reaches signed out (`isSignInPage`: `/login`, `/auth/owner`, `/pair`) have none of it:
 * a standalone page (`SignInFrame`), the same flow and look as the sign-in of a companion data console, so that
 * a company running both sees one way in. The choice is made on the path, in the client, so that it also holds
 * when the router moves between a sign-in page and the console without a full load.
 */
export function ConsoleShell({
  demo,
  skipToContent,
  children,
}: {
  demo: boolean;
  /** The skip link's text, translated by the root layout in the request's language. */
  skipToContent: string;
  children: ReactNode;
}) {
  const pathname = usePathname() ?? "";
  if (isSignInPage(pathname)) return <SignInFrame>{children}</SignInFrame>;
  return (
    <GlobalSearchProvider>
      {/* Nine tab stops separated the top of the page from its content (S23-05, WCAG 2.4.1). */}
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:bg-inverse focus:px-4 focus:py-3 focus:text-sm focus:text-inverse-ink"
      >
        {skipToContent}
      </a>
      {/* The shell of an operations console (S24-03): from 1280 px, the sidebar on the left (collapsible to a
          rail) and the page on the right; below that, a single column. */}
      <div className="min-h-screen xl:grid xl:grid-cols-[256px_minmax(0,1fr)] xl:rail:grid-cols-[52px_minmax(0,1fr)]">
        <Sidebar />
        <div className="flex min-h-screen min-w-0 flex-col">
          {/* 48 px, border included: its rule continues the brand's, in the sidebar. */}
          <header
            data-top-bar
            className="sticky top-0 z-20 h-12 border-b border-line bg-surface/95 backdrop-blur-sm"
          >
            <Container
              size="wide"
              className="flex h-full items-center gap-4 sm:gap-8"
            >
              {/* From 1280 px, the brand sits at the top of the sidebar. Below, a long name is cut before the bar widens. */}
              <Link href="/" className="inline-flex min-w-0 no-underline xl:hidden">
                <Wordmark />
              </Link>
              <TopNav demo={demo} />
            </Container>
          </header>
          {/* A side panel lies over the page, under the bar: the page never makes room for it (S91-36). */}
          <main
            id="content"
            tabIndex={-1}
            className="flex-1 focus:outline-none"
          >
            {/* A page that needs the whole window (the board's columns) says so with `data-full-width`. */}
            <Container
              size="wide"
              className="py-8 has-[[data-full-width]]:max-w-none"
            >
              {children}
            </Container>
          </main>
          <footer className="border-t border-line">
            <Container size="wide" className="flex min-h-9 items-center py-2">
              {/* The attribution line is in the bar and a theme cannot remove it (ADR 0048, ADR 0064). */}
              <StatusBar />
            </Container>
          </footer>
        </div>
      </div>
    </GlobalSearchProvider>
  );
}
