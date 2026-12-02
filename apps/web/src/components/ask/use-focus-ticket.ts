// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useWorkflowDefinition } from "@/components/workflows/use-workflow";
import { api } from "@/lib/api";
import type { Conversation } from "@/lib/assistants-api";
import { attachmentRule } from "@/lib/attachments";
import type { TicketTarget } from "./use-composer-files";

/**
 * The ticket a discussion is about, as a place to also put files (ADR 0237 §7): only when the discussion is about
 * a ticket, that ticket is still open, and its workflow declares `metadata.attachments`. Otherwise null and the
 * composer does not offer the option.
 */
export function useFocusTicket(conversation: Pick<Conversation, "scope_kind" | "scope_ref"> | undefined): TicketTarget | null {
  const id = conversation?.scope_kind === "work_item" ? (conversation.scope_ref ?? null) : null;
  const item = useQuery({ queryKey: ["item", id], queryFn: () => api.workItem(id ?? ""), enabled: id !== null });
  const workflow = useWorkflowDefinition(item.data?.project_slug ?? "", item.data?.workflow_name);
  const rule = attachmentRule(workflow.data?.json?.metadata);
  if (id === null || !item.data || item.data.closed_at || rule === null) return null;
  return { id, label: item.data.tracker_key, rule };
}
