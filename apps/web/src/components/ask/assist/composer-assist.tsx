// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * What completes the text being written (ADR 0361 §4 and §5, ADR 0362), in the composer's `assist` slot: `@` names
 * an object (`at.ts`), `/` lists gestures and skills (`slash.ts`), both in one list (`suggest-list.tsx`).
 */
import { useQuery } from "@tanstack/react-query";
import { createContext, useContext, useState, type Ref } from "react";
import { api } from "@/lib/api";
import { aboutOf, EVERYTHING, type Focus } from "@/lib/ask-focus";
import { useMessages } from "@/lib/i18n";
import { useSessionIfAny } from "@/lib/use-recents";
import type { ComposerAssistHandle, ComposerBox } from "../composer";
import { useAtSource } from "./at";
import { useSlashSource } from "./slash";
import { SuggestList } from "./suggest-list";

/** The organisation searched: a discussion's own, where the server reads its mentions; else the person's current one. */
export const MentionOrg = createContext<string | undefined>(undefined);

/** What the discussion, or the home's chosen scope, is about: its project comes first. */
export const MentionAbout = createContext<Focus>(EVERYTHING);

/** The project of `focus`, as the routes take it: a work item's is read from the work item. */
function useProject(focus: Focus): string | null {
  const ticket = focus.kind === "work_item" ? focus.ref : null;
  const item = useQuery({ queryKey: ["work-item", ticket], queryFn: () => api.workItem(ticket!), enabled: !!ticket, retry: false });
  if (focus.kind === "project") return aboutOf(focus).ref ?? null;
  return ticket ? (item.data?.project_slug ?? null) : null;
}

export function ComposerAssist({ ref, ...box }: ComposerBox & { ref: Ref<ComposerAssistHandle> }) {
  const { t } = useMessages();
  const session = useSessionIfAny();
  const org = useContext(MentionOrg) ?? session?.org;
  const project = useProject(useContext(MentionAbout));
  const [refused, setRefused] = useState<number | null>(null);
  const slash = useSlashSource(box, org, project, setRefused);
  const at = useAtSource(box, org, project, setRefused);
  const source = slash ?? at;
  const start = source?.start ?? null;
  // Escape closes this sign's list; another `@` or `/`, or this one rewritten, opens again. A list hidden while a
  // name with spaces is being looked up does not forget it.
  const [dismissed, setDismissed] = useState<number | null>(null);
  if (dismissed !== null && ((start !== null && start !== dismissed) || !/[@/]/.test(box.text[dismissed] ?? ""))) setDismissed(null);
  const open = box.focused && start !== dismissed ? source : null;

  return (
    <SuggestList
      ref={ref}
      source={open}
      status={open && refused === start ? t("ask.mention.full") : null}
      onClose={() => {
        setDismissed(start);
        source?.close?.();
      }}
      text={box.text}
      caret={box.caret}
      describe={box.describe}
    />
  );
}
