// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  CircleHelp,
  Eye,
  MessageSquareQuote,
  Sigma,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/cn";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { Provenance as Genre } from "@/lib/provenance";

const ICONES: Record<Genre, LucideIcon> = {
  declared: MessageSquareQuote,
  observed: Eye,
  inferred: Sigma,
  unknown: CircleHelp,
};

/** What each provenance means, for the tooltip and for a screen reader. */
export const SENS: Record<Genre, MessageKey> = {
  declared: "partsB.provenance.meaning.declared",
  observed: "partsB.provenance.meaning.observed",
  inferred: "partsB.provenance.meaning.inferred",
  unknown: "partsB.provenance.meaning.unknown",
};

/** Each provenance's word. */
const WORDS: Record<Genre, MessageKey> = {
  declared: "partsB.provenance.word.declared",
  observed: "partsB.provenance.word.observed",
  inferred: "partsB.provenance.word.inferred",
  unknown: "partsB.provenance.word.unknown",
};

/** A signal's provenance label (ADR 0045): a word, an icon, and what it means. */
export function Provenance({
  de,
  className,
}: {
  de: Genre;
  className?: string;
}) {
  const { t } = useMessages();
  const Icone = ICONES[de];
  return (
    <span
      data-provenance={de}
      title={t(SENS[de])}
      className={cn(
        "inline-flex shrink-0 items-center gap-1 text-[11px] font-medium",
        de === "declared" ? "text-waiting-ink" : "text-ink-muted",
        className,
      )}
    >
      <Icone aria-hidden className="size-3" strokeWidth={2} />
      {t(WORDS[de])}
      <span className="sr-only"> — {t(SENS[de])}</span>
    </span>
  );
}
