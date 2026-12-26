// SPDX-License-Identifier: Apache-2.0
"use client";

import { ExternalLink } from "lucide-react";
import { safeHref } from "@/components/markdown-view";
import { webAddress } from "@/components/source-name";
import { useMessages } from "@/lib/i18n";

/**
 * An address an extension's route returned (ADR 0032, `format: "link"`), opened in a new tab. Only an
 * `http(s)` address or a path of this instance becomes a link: anything else stays the text it is.
 */
export function AddressLink({ value }: { value: string }) {
  const { t } = useMessages();
  const href = webAddress(value) ?? safeHref(value);
  if (!href) return <span data-verbatim>{value}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={value}
      className="inline-flex min-w-0 max-w-full items-center gap-1 underline underline-offset-2"
    >
      <span className="min-w-0 truncate" data-verbatim>
        {value}
      </span>
      <ExternalLink size={12} aria-hidden className="shrink-0 text-ink-muted" />
      <span className="sr-only">{t("ask.sourcesNewTab")}</span>
    </a>
  );
}
