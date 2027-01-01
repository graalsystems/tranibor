// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A `text` block: Markdown the validator did not check. React elements only, so HTML in it is shown as
 * written; an image becomes the link it names, and nothing is fetched from an address in the text.
 */
import { markdownBlocks, type MarkdownContext } from "@/components/markdown-blocks";
import { cn } from "@/lib/cn";
import { ANYWHERE } from "./parts";

const LINKED = new Set(["http:", "https:", "mailto:", "tel:"]);

function linkable(url: string): boolean {
  try {
    return LINKED.has(new URL(url).protocol);
  } catch {
    return false;
  }
}

const CONTEXT: MarkdownContext = {
  link: (url, label, key) =>
    linkable(url) ? (
      <a key={key} href={url} target="_blank" rel="noopener noreferrer" className="underline">
        {label}
      </a>
    ) : null,
  idPrefix: "",
  sourceLabel: String,
  prose: false,
};

export function AppText({ text }: { text: string }) {
  return (
    <div dir="auto" className={cn("space-y-3 text-base text-ink", ANYWHERE)}>
      {markdownBlocks(text.replace(/!(?=\[)/g, ""), CONTEXT)}
    </div>
  );
}
