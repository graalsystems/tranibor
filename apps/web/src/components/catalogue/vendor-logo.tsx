// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { API_BASE } from "@/lib/api";

/** Up to two initials of a name: "Microsoft Learn" → "ML", "tl;dv" → "TD", "Context7" → "CO". */
export function initialsOf(name: string): string {
  const [first = "", second = ""] = name.match(/[A-Za-z0-9]+/g) ?? [];
  if (!first) return "?";
  if (!second) return first.slice(0, 2).toUpperCase();
  return (first.charAt(0) + second.charAt(0)).toUpperCase();
}

/** A stable hue for a name, so an entry without a logo keeps its colour from page to page. At 40% saturation
 * and 28% lightness, white initials keep a contrast of at least 6:1 on every hue (WCAG AA for small text). */
export function hueOf(name: string): number {
  let hash = 0;
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) % 360;
  return hash;
}

/**
 * The vendor's logo (ADR 0065), served by the API from the image: the browser never fetches a
 * vendor's site. On a white tile in both themes, since a logo is drawn for a light background. An
 * entry without one, or a logo that does not load (the demo answers none), shows its initials.
 */
export function VendorLogo({ name, src, size = 40 }: { name: string; src?: string | null; size?: number }) {
  // Remembered per source: a new logo gets its own chance to load.
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const failed = failedSrc !== null && failedSrc === src;
  const box = { width: size, height: size };
  if (src && !failed) {
    return (
      <span
        className="inline-flex shrink-0 items-center justify-center overflow-hidden rounded-md border border-line bg-white"
        style={box}
        data-testid="vendor-logo"
      >
        {/* A logo is decorative: the title next to it names the entry. */}
        {/* eslint-disable-next-line @next/next/no-img-element -- an API image, not a static asset */}
        <img
          src={`${API_BASE}${src}`}
          alt=""
          width={Math.round(size * 0.75)}
          height={Math.round(size * 0.75)}
          loading="lazy"
          decoding="async"
          onError={() => setFailedSrc(src)}
        />
      </span>
    );
  }
  return (
    <span
      aria-hidden
      className="inline-flex shrink-0 items-center justify-center rounded-md text-xs font-semibold text-white"
      style={{ ...box, backgroundColor: `hsl(${hueOf(name)} 40% 28%)` }}
      data-testid="vendor-initials"
    >
      {initialsOf(name)}
    </span>
  );
}
