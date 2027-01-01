// SPDX-License-Identifier: Apache-2.0
"use client";

/** A stranger's long text, on a card and in "Send all" (S112-31). */
import { useId, useLayoutEffect, useRef, useState } from "react";
import { useAppMessages } from "@/lib/apps/i18n";
import { cn } from "@/lib/cn";
import { ANYWHERE, LINK } from "./parts";

/** Three lines, then "Read all". */
export function Clamped({ text }: { text: string }) {
  const { t } = useAppMessages();
  const [open, setOpen] = useState(false);
  const [cut, setCut] = useState(false);
  const paragraph = useRef<HTMLParagraphElement>(null);
  const id = useId();
  useLayoutEffect(() => {
    const p = paragraph.current;
    if (!p || open) return;
    // Measured where there is a layout; guessed from the length where there is none.
    setCut(
      p.clientHeight > 0
        ? p.scrollHeight > p.clientHeight + 1
        : text.length > 150 || text.split("\n").length > 3,
    );
  }, [text, open]);
  return (
    <div className="min-w-0">
      <p
        id={id}
        ref={paragraph}
        dir="auto"
        className={cn("text-base whitespace-pre-wrap text-ink", ANYWHERE, !open && "line-clamp-3")}
      >
        {text}
      </p>
      {(cut || open) && (
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
          className={cn(LINK, "text-sm")}
        >
          {t(open ? "appsBlocks.readLess" : "appsBlocks.readAll")}
        </button>
      )}
    </div>
  );
}
