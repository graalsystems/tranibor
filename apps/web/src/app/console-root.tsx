// SPDX-License-Identifier: Apache-2.0
"use client";

/** The console's tree around every page: its theme, its language, its session, its frame. */
import type { ComponentProps, ReactNode } from "react";
import { OrganisationTheme, ServedThemeProvider } from "@/components/served-theme";
import { LocaleProvider } from "@/lib/i18n/locale-provider";
import { ConsoleShell } from "./console-shell";
import { Providers } from "./providers";
import { DocumentTitle } from "./document-title";

export default function ConsoleRoot({
  theme,
  hostOrg,
  locale,
  demo,
  embedded,
  skipToContent,
  children,
}: {
  theme: ComponentProps<typeof ServedThemeProvider>["initial"];
  hostOrg: ComponentProps<typeof ServedThemeProvider>["hostOrg"];
  locale: ComponentProps<typeof LocaleProvider>["initial"];
  demo: boolean;
  embedded: boolean;
  skipToContent: string;
  children: ReactNode;
}) {
  return (
    <ServedThemeProvider initial={theme} hostOrg={hostOrg}>
      <LocaleProvider initial={locale}>
        <Providers>
          <OrganisationTheme />
          <DocumentTitle />
          {embedded ? (
            <main id="content" className="min-h-screen">
              {children}
            </main>
          ) : (
            // The console's chrome, or, on a sign-in page, a standalone page without it (`ConsoleShell`).
            <ConsoleShell demo={demo} skipToContent={skipToContent}>
              {children}
            </ConsoleShell>
          )}
        </Providers>
      </LocaleProvider>
    </ServedThemeProvider>
  );
}
