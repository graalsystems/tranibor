// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ReactNode } from "react";

/**
 * One MCP server in the library, compact (ADR 0065): a logo, the title, a line of description, what signing in
 * takes and how many tools it has when that is known, and ONE action. Everything else (licence, host,
 * projects, tools) is in the detail drawer the card opens: the title is a button stretched over the whole
 * card, so a click anywhere opens it, a keyboard reaches it by the title, and the action sits above.
 * The title and the description are a vendor's words: they keep their case.
 */
export function McpCard({
  id,
  title,
  description,
  logo,
  facts,
  action,
  onOpen,
}: {
  id: string;
  title: string;
  description: string;
  logo?: ReactNode;
  /** Authentication and tool count, already worded. */
  facts: string[];
  action: ReactNode;
  onOpen: () => void;
}) {
  return (
    <article
      className="raised relative flex w-full flex-col gap-3 rounded-md border border-line p-3 hover:border-primary-line"
      data-testid={`entry-${id}`}
    >
      <div className="flex items-start gap-3">
        {logo}
        <div className="min-w-0 flex-1 space-y-0.5">
          <h3 className="text-sm font-semibold text-ink" data-verbatim>
            <button
              type="button"
              aria-haspopup="dialog"
              onClick={onOpen}
              className="text-left after:absolute after:inset-0 after:content-[''] focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-primary-line"
              data-testid={`open-${id}`}
            >
              {title}
            </button>
          </h3>
          <p className="truncate text-xs text-ink-muted" data-verbatim>
            {description}
          </p>
        </div>
      </div>
      <div className="mt-auto flex items-center justify-between gap-2">
        <p className="min-w-0 truncate text-xs text-ink-muted">
          {facts.join(" · ")}
        </p>
        <div className="relative z-10 shrink-0">{action}</div>
      </div>
    </article>
  );
}
