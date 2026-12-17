// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useId, type ReactNode } from "react";
import {
  DEFAULT_FOOTER_TEXT,
  EditionFooterLine,
  FooterText,
} from "@/components/edition";
import { useServedTheme } from "@/components/served-theme";
import { Heading, Wordmark } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";

/**
 * The frame of the pages a person reaches signed out (`/login`, `/auth/owner`, `/pair`): no console shell, the
 * same layout as the sign-in of the publisher's data console. A soft colour wash with a grain on the whole window
 * (`.aurora`, `.grain`), a narrow centred column with the deployment's brand (its logo and name, from the
 * served theme) and the product's line, then the page's own card (`SignInCard`); a footer bar at the bottom
 * with the theme's own footer sentence, the version when the API says it, and the attribution line, which a
 * theme cannot remove (ADR 0048, ADR 0064).
 */
export function SignInFrame({ children }: { children: ReactNode }) {
  const { t } = useMessages();
  return (
    <div
      data-testid="sign-in-frame"
      className="aurora grain flex min-h-dvh flex-col"
    >
      <main
        id="content"
        className="flex flex-1 items-center justify-center px-4 py-12 sm:py-16"
      >
        <div className="w-full max-w-[22.5rem] space-y-8">
          <div className="space-y-4">
            {/* The served theme's logo and name, larger than in the console's bar. */}
            <Wordmark className="gap-2.5 [&_img]:h-7 [&_img]:max-w-40 [&>span:last-child]:text-lg [&>svg]:size-7" />
            <p className="font-(family-name:--tranibor-font-title) text-2xl leading-snug font-light tracking-tight text-ink">
              {t("shell.login.tagline")}
            </p>
          </div>
          {children}
        </div>
      </main>
      <footer className="border-t border-line bg-surface/70 backdrop-blur-sm">
        <SignInFooter />
      </footer>
    </div>
  );
}

/** The footer bar: what the console's status bar shows signed out, and the version from `GET /edition` (public). */
function SignInFooter() {
  const themeText = useServedTheme().footer?.text;
  const { t } = useMessages();
  const edition = useQuery({
    queryKey: ["edition"],
    queryFn: () => api.edition(),
    staleTime: Infinity,
    retry: false,
  });
  const version = edition.data?.version;
  return (
    <div className="mx-auto flex min-h-9 w-full max-w-[1400px] flex-wrap items-center gap-x-5 gap-y-1 px-4 py-2 text-xs text-ink-muted sm:px-6">
      {/* The default sentence is the product's line, already above the card: only a theme's own is repeated here. */}
      {themeText !== undefined && themeText !== DEFAULT_FOOTER_TEXT && (
        <FooterText />
      )}
      <span className="ml-auto inline-flex flex-wrap items-center gap-x-4 gap-y-1">
        {version && (
          <span
            data-testid="sign-in-version"
            className="whitespace-nowrap"
            title={t("statusbar.versionTitle", { version })}
          >
            v{version}
          </span>
        )}
        <EditionFooterLine />
      </span>
    </div>
  );
}

/**
 * A sign-in page's card: its title (the page's `h1`) and one line under it, then what the page asks. Raised
 * on the wash, with the design system's offset shadow tinted by the accent (`.card-offset`).
 */
export function SignInCard({
  title,
  subtitle,
  children,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      data-testid="sign-in-card"
      className="raised card-offset space-y-5 rounded-md border border-line p-6"
    >
      <div className="space-y-1.5">
        <Heading id={id} as="h1" size="xl" className="font-light">
          {title}
        </Heading>
        {subtitle && <p className="text-sm text-ink-muted">{subtitle}</p>}
      </div>
      {children}
    </section>
  );
}
