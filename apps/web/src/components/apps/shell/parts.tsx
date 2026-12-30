// SPDX-License-Identifier: Apache-2.0
"use client";

/** What the pages of the shell share: a thumb's button and field, a centred page, a logo, a waiting line. */
import type { ReactNode } from "react";
import { buttonClasses, type ButtonVariant } from "@/components/ui-base";
import { describeBrowser } from "@/lib/user-agent";

export const TOUCH_BUTTON = (variant: ButtonVariant = "accent", className = "") =>
  buttonClasses(variant, "lg", `min-h-11 text-base whitespace-normal text-center ${className}`);

/**
 * What a session is called in the list of the account screen: the browser and the system, joined by no
 * word, so that it reads in any language (the console's `browserLabel` says "on").
 */
export function deviceName(userAgent: string): string | undefined {
  const { browser, os } = describeBrowser(userAgent);
  const known = [browser, os].filter((part) => !/unknown/i.test(part));
  return known.join(" · ").slice(0, 80) || undefined;
}

export const TOUCH_FIELD = "min-h-11 text-base";

/** A partner's text: its own direction, and it breaks anywhere rather than widen the page. */
export function Words({ children }: { children: ReactNode }) {
  return <bdi className="min-w-0 [overflow-wrap:anywhere]">{children}</bdi>;
}

export function Logo({ src }: { src: string | null | undefined }) {
  // A data address the server checked, or a file the platform serves (the organisation theme's logo): nothing
  // for a framework to optimise.
  const ours = src?.startsWith("data:image/") || src?.startsWith("/api/v1/");
  // eslint-disable-next-line @next/next/no-img-element
  return src && ours ? <img src={src} alt="" className="h-8 max-w-24 shrink-0 object-contain" /> : null;
}

/** A page with no frame: joining, signing in, and what is said instead of an app. */
export function Page({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col justify-center gap-4 px-5 pt-[max(1.5rem,env(safe-area-inset-top))] pb-[max(1.5rem,env(safe-area-inset-bottom))] text-base">
      {children}
    </main>
  );
}

export const TITLE = "min-w-0 text-2xl text-ink [overflow-wrap:anywhere]";
