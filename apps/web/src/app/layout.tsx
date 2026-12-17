// SPDX-License-Identifier: Apache-2.0
import type { Metadata, Viewport } from "next";
import { cookies, headers } from "next/headers";
import type { ReactNode } from "react";
import {
  OrganisationTheme,
  ServedThemeProvider,
  THEME_STYLE_ID,
} from "@/components/served-theme";
import {
  loadCatalogue,
  LOCALE_KEY,
  localeFromCookie,
  translate,
} from "@/lib/i18n/core";
import { LocaleProvider } from "@/lib/i18n/locale-provider";
import { SCRIPT_DES_PREFERENCES } from "@/lib/preferences";
import { themeCss } from "@/lib/served-theme";
import { servedLook } from "@/lib/served-theme-server";
import "./globals.css";
import { ConsoleShell } from "./console-shell";
import { Providers } from "./providers";
import { DocumentTitle } from "./document-title";

// A nonce per request (CSP, `src/proxy.ts`) requires a render per request.
export const dynamic = "force-dynamic";

// The title is set page by page (`DocumentTitle`): a title here would make a second one.
export const metadata: Metadata = {
  // iOS delivers Web Push only to a web app added to the Home Screen (ADR 0194 §7).
  manifest: "/manifest.webmanifest",
  description: "A ticket goes in, a controlled production release comes out.",
};

// Both themes exist: the browser draws its native controls (scrollbars,
// selectors) in the page's one, which `data-mode` sets (ADR 0043).
export const viewport: Viewport = { colorScheme: "dark light" };

export default async function RootLayout({
  children,
}: {
  children: ReactNode;
}) {
  const demo = process.env.NEXT_PUBLIC_API_MODE === "mock";
  // The theme script runs before React, so outside Next's `strict-dynamic`: it carries the request's
  // nonce (`src/proxy.ts`), without which the CSP would block it without a word.
  const requestHeaders = await headers();
  const nonce = requestHeaders.get("x-nonce") ?? undefined;
  // The embedded component (S63-12) is framed by a host application: no navigation, no footer.
  const embedded = requestHeaders.get("x-embed") === "1";
  // The look the API serves, read before anything is drawn (ADR 0064); the default on any failure.
  // On a host an organisation owns, that organisation's look and its name (ADR 0175).
  const { theme, hostOrg } = await servedLook();
  // The person's chosen language, kept in a cookie by `setLocale` (ADR 0241): the first render is in it.
  const locale = localeFromCookie((await cookies()).get(LOCALE_KEY)?.value);
  await loadCatalogue(locale);
  return (
    // The fonts are the design system's (`@graalsystems/fonts`, imported by `globals.css`): self-hosted, `font-src 'self'`.
    <html lang={locale} suppressHydrationWarning data-default-theme={theme.default_mode}>
      <head>
        {/* The served theme as CSS variables, in the page itself: styles may be inline (CSP), and the
            first paint is already themed. The organisation swap rewrites this element's text. */}
        <style
          id={THEME_STYLE_ID}
          suppressHydrationWarning
          dangerouslySetInnerHTML={{ __html: themeCss(theme) }}
        />
        {theme.favicon && <link rel="icon" href={theme.favicon} />}
        {/* The chosen theme, set BEFORE the first paint: no dark flash and then light. */}
        <script
          nonce={nonce}
          suppressHydrationWarning
          dangerouslySetInnerHTML={{ __html: SCRIPT_DES_PREFERENCES }}
        />
      </head>
      <body>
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
                <ConsoleShell
                  demo={demo}
                  skipToContent={translate(locale, "common.skipToContent")}
                >
                  {children}
                </ConsoleShell>
              )}
            </Providers>
          </LocaleProvider>
        </ServedThemeProvider>
      </body>
    </html>
  );
}
