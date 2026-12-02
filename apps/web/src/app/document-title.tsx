// SPDX-License-Identifier: Apache-2.0
"use client";

import { usePathname } from "next/navigation";
import { useServedTheme } from "@/components/served-theme";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";

const SINGULIERS: Record<string, MessageKey> = {
  items: "shell.title.ticket",
  runs: "shell.title.run",
  actions: "shell.title.action",
};

/** A translator, `useMessages().t` in a component (ADR 0241); English when none is given. */
type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

/**
 * A page's title, from its path, from the most specific to the broadest:
 * `/p/billing-api/items/w1` -> "ticket w1 · billing-api · tranibor". The path's own segments are shown
 * as written; only the words the console adds are translated.
 */
export function titleFromPath(
  pathname: string,
  productName = "Tranibor",
  t: Translate = english,
): string {
  const segments = pathname.split("/").filter(Boolean).map(decodeURIComponent);
  if (segments[0] === "p") segments.shift();
  const parties: string[] = [];
  for (let i = 0; i < segments.length; i++) {
    const segment = segments[i]!;
    const next = segments[i + 1];
    const singular = SINGULIERS[segment];
    if (singular && next) {
      parties.push(`${t(singular)} ${next}`);
      i++;
    } else {
      parties.push(segment === "x" ? t("shell.title.section") : segment);
    }
  }
  // The suffix is the product's name; the default stays lower-case so that titles do not change.
  const suffix = productName === "Tranibor" ? "tranibor" : productName;
  return [
    ...parties.reverse(),
    ...(parties.length ? [] : [t("shell.title.projects")]),
    suffix,
  ].join(" · ");
}

/**
 * Every page has its own title (S23-05): every tab carried the same title, the browser's history
 * told no page apart, and a screen reader announced the same title on every navigation
 * (WCAG 2.4.2). React 19 hoists this `<title>` into the `<head>`.
 */
export function DocumentTitle() {
  const { t } = useMessages();
  return (
    <title>
      {titleFromPath(usePathname(), useServedTheme().product_name, t)}
    </title>
  );
}
