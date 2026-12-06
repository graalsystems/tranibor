// SPDX-License-Identifier: Apache-2.0
import { Bot, BookOpen, FolderKanban, Library, MessagesSquare, type LucideIcon } from "lucide-react";
import type { RecentKind } from "@/lib/recents";

/**
 * The glyph of each kind: the SAME as its navigation row (`NAV` in `navigation.tsx`; `navigation.test.tsx`
 * checks they agree). Kept here, not read from `NAV`, so that the navigation can render the list without a cycle.
 */
export const KIND_ICONS: Record<RecentKind, LucideIcon> = {
  project: FolderKanban,
  agent: Bot,
  skill: BookOpen,
  knowledge: Library,
  assistant: MessagesSquare,
};
