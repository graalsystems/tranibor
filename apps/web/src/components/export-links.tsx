// SPDX-License-Identifier: Apache-2.0
"use client";

import { Download } from "lucide-react";
import type { ExportFormat } from "@/lib/artifacts";
import { cn } from "@/lib/cn";

/**
 * The files a Markdown revision is exported to, one download link each (ADR 0295 §4): an Office file is laid out
 * by the API when the link is followed, never stored. The same row of links wherever a revision is exported: the
 * preview of an artifact Ask wrote (S95-03) and the tab of a work item's Markdown output (S95-13). Whoever shows
 * it says where each format is served and how it is named; the link is a plain one, so the browser saves the
 * API's answer as served.
 */
export function ExportLinks<F extends ExportFormat>({
  name,
  formats,
  href,
  label,
  text = (format) => format.toUpperCase(),
  className,
}: {
  /** The file's name before its format: the link's `download` is `name.format`. */
  name: string;
  formats: readonly F[];
  href: (format: F) => string;
  /** The accessible name of a format's link. */
  label: (format: F) => string;
  /** What a format's link reads; its extension in capitals by default. */
  text?: (format: F) => string;
  className?: string;
}) {
  return (
    <span className={cn("inline-flex flex-wrap items-center gap-x-3 gap-y-1", className)} data-testid="export-links">
      <Download size={14} aria-hidden />
      {formats.map((format) => (
        <a key={format} href={href(format)} download={`${name}.${format}`} aria-label={label(format)} className="text-accent-strong">
          {text(format)}
        </a>
      ))}
    </span>
  );
}
