// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/**
 * A tooltip for a small control (S63-91): shown on hover and on keyboard focus, with no script. The control
 * keeps its own accessible name (`aria-label`); the tip only repeats it for the eye, so it is hidden from
 * assistive technology rather than announced twice. It never shrinks in a row: a control it wraps (the Send
 * button) keeps its size however many chips sit beside it (S63-92).
 */
export function Tip({
  label,
  children,
  side = "top",
  align = "center",
}: {
  label: string;
  children: ReactNode;
  side?: "top" | "bottom";
  align?: "start" | "center" | "end";
}) {
  return (
    <span className="group/tip relative inline-flex shrink-0">
      {children}
      <span
        aria-hidden
        className={cn(
          "pointer-events-none absolute z-30 w-max max-w-64 rounded bg-inverse px-2 py-1 text-[11px] leading-snug font-medium text-inverse-ink opacity-0 shadow-raised transition-opacity duration-150",
          "group-hover/tip:opacity-100 group-has-[:focus-visible]/tip:opacity-100",
          side === "top" ? "bottom-full mb-1.5" : "top-full mt-1.5",
          align === "center" ? "left-1/2 -translate-x-1/2" : align === "start" ? "left-0" : "right-0",
        )}
      >
        {label}
      </span>
    </span>
  );
}
