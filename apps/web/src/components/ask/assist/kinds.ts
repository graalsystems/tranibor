// SPDX-License-Identifier: Apache-2.0
/** The icon and the word of each kind a message may name (ADR 0362 §8). */
import type { MentionKind } from "@tranibor/contracts/api";
import { Bot, File, FileCode, FileText, FolderKanban, Gavel, Library, type LucideIcon, MessageSquare, Play, Plug, Puzzle, Sparkles, Ticket, TriangleAlert, User, Users, Wand, Workflow, Zap } from "lucide-react";
import type { MessageKey } from "@/lib/i18n";

export const KINDS: Record<MentionKind, [LucideIcon, MessageKey]> = {
  project: [FolderKanban, "shell.search.kindProject"],
  work_item: [Ticket, "shell.search.kindWorkItem"],
  run: [Play, "ask.kind.run"],
  workflow: [Workflow, "shell.search.kindWorkflow"],
  artifact: [FileText, "shell.search.kindArtifact"],
  knowledge_base: [Library, "shell.search.kindKnowledgeBase"],
  document: [File, "ask.kind.document"],
  agent: [Bot, "shell.search.kindAgent"],
  assistant: [Sparkles, "shell.search.kindAssistant"],
  skill: [Wand, "shell.search.kindSkill"],
  connector: [Plug, "shell.search.kindConnector"],
  member: [User, "shell.search.kindMember"],
  group: [Users, "ask.kind.group"],
  discussion: [MessageSquare, "ask.kind.discussion"],
  automation: [Zap, "ask.kind.automation"],
  decision: [Gavel, "ask.kind.decision"],
  finding: [TriangleAlert, "ask.kind.finding"],
  plugin: [Puzzle, "ask.kind.plugin"],
  file: [FileCode, "ask.kind.file"],
};
