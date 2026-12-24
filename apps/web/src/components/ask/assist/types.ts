// SPDX-License-Identifier: Apache-2.0
/** What a source (`@`, `/`) gives the list of suggestions to draw and to answer the keys with. */
import type { LucideIcon } from "lucide-react";

export interface AssistOption {
  id: string;
  title: string;
  detail?: string | null;
  group: string;
  icon?: LucideIcon;
  /** Written by people: shown as it is, never re-cased. */
  verbatim?: boolean;
  pick: () => void;
  /** A page it leads to, which `pick` does not know how to reach: the list goes there. */
  href?: string;
  /** Present: what it holds can be listed. */
  open?: () => void;
}

export interface AssistChip {
  id: string;
  label: string;
  kept: boolean;
  pick: () => void;
}

export interface Suggestions {
  /** Where the sign is: what Escape closes, until another sign. */
  start: number;
  label: string;
  chips?: AssistChip[];
  options: AssistOption[];
  status?: string | null;
  /** Where one is, inside an object, and the way back. */
  head?: { title: string; back: () => void } | null;
  /** The keys, said once; hidden under a finger. */
  foot?: string;
  /** A line under the list with one gesture. */
  note?: { text: string; action: string; run: () => void } | null;
  /** Enter waits: the answer to the words written is not there yet. */
  holds?: boolean;
  /** Whether an option answers the words written: until their answer comes, Tab takes no other. */
  fits?: (option: AssistOption) => boolean;
  /** False: Enter on this option is the box's, the words are taken for a sentence. */
  takes?: (option: AssistOption) => boolean;
  /** Where the words begin: the left arrow there, or Backspace on none, goes back. */
  from?: number;
  close?: () => void;
}
