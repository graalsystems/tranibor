// SPDX-License-Identifier: Apache-2.0
/** What a discussion is about, in words an end user reads, and what to start it with (ADR 0230 §1, §5, §6). */
import type { MyAssistant } from "./assistants-api";

export type ScopeKind = "organisation" | "project" | "work_item";

/** Three or four questions per scope: no jargon, each a thing a person would type. */
export const SUGGESTED_PROMPTS: Record<ScopeKind, string[]> = {
  organisation: [
    "What needs my attention today?",
    "Which decisions are waiting for me?",
    "What changed across my projects this week?",
  ],
  project: [
    "What changed in this project this week?",
    "What is waiting for a decision?",
    "Which tickets are stuck, and why?",
    "Summarise where this project stands.",
  ],
  work_item: [
    "Why is this ticket waiting?",
    "Summarise this ticket and what happened so far.",
    "What should happen next?",
    "Turn this into a request for the team.",
  ],
};

/** "About this project", "About this ticket", "About everything". */
export const SCOPE_CHIP: Record<ScopeKind, string> = {
  organisation: "Everything",
  project: "This project",
  work_item: "This ticket",
};

/** The assistant that answers: the organisation's choice for the scope, else the first one that is ready. */
export function assistantFor(items: MyAssistant[], kind: ScopeKind): MyAssistant | undefined {
  const ready = items.filter((a) => a.status === "ready");
  return ready.find((a) => a.default_for?.includes(kind)) ?? ready[0];
}
