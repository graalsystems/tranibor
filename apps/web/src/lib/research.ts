// SPDX-License-Identifier: Apache-2.0
/**
 * Reading a research job's traces in a discussion (S63-78, ADR 0239): the report the API put on the notice the
 * run posted when it ended (the quoted text itself never reaches the page), the proposal the assistant made to start one, and how long a job has run. The report's text was written by
 * an agent from what it read: it is shown as data, with links only when their address is safe.
 */
import type { ConversationAction, ConversationMessage, ConversationReport } from "@/lib/assistants-api";

/** The research task's name in the assistant's manifest. */
export const RESEARCH_TASK = "research";

/** True for the notice a finished research posted: the API read its quoted report onto it as `report`. */
export function hasReport(message: ConversationMessage): message is ConversationMessage & { report: ConversationReport } {
  return message.role === "assistant" && !!message.report;
}

/** The work item and the artifact path a report link points at: `/api/v1/work-items/{id}/artifacts/{name}/content`. */
export function reportLinkOf(link: string): { id: string; href: string } | null {
  const match = /(\/api\/v1\/work-items\/([^/\s)]+)\/artifacts\/[^\s)]+\/content)$/.exec(link);
  return match ? { id: match[2] ?? "", href: match[1] ?? "" } : null;
}

/** A proposal of the assistant to start the research task: the person confirms it, nothing started before. */
export function isResearchProposal(action: ConversationAction): boolean {
  return action.kind === "launch" && (action.target as { task?: string } | null | undefined)?.task === RESEARCH_TASK;
}

/** `45 s`, `6 min`, `1 h 05`: how long a job has run, read at a glance. */
export function elapsedLabel(seconds: number): { unit: "s" | "min" | "h"; value: number; rest?: number } {
  if (seconds < 60) return { unit: "s", value: Math.max(0, Math.floor(seconds)) };
  if (seconds < 3600) return { unit: "min", value: Math.floor(seconds / 60) };
  return { unit: "h", value: Math.floor(seconds / 3600), rest: Math.floor((seconds % 3600) / 60) };
}
