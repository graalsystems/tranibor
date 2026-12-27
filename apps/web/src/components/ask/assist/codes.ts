// SPDX-License-Identifier: Apache-2.0
/** The words of an object's `codes` (ADR 0362 §8): what the platform calls its state or its kind, said in the reader's language. */
import type { MentionKind } from "@tranibor/contracts/api";
import { libelleDeCode, toSentenceCase } from "@/lib/format";
import type { MessageKey, useMessages } from "@/lib/i18n";

const WORDS: Partial<Record<MentionKind, Record<string, MessageKey>>> = {
  project: { archived: "ask.mention.archived" },
  run: {
    queued: "ask.source.status.queued",
    running: "ask.source.status.running",
    succeeded: "ask.source.status.succeeded",
    failed: "ask.source.status.failed",
    cancelled: "ask.source.status.cancelled",
    timed_out: "ask.source.status.timed_out",
  },
  finding: {
    low: "project.notices.severity.low",
    medium: "project.notices.severity.medium",
    high: "project.notices.severity.high",
    critical: "project.notices.severity.critical",
    pending: "project.findings.pending",
    created: "project.findings.created",
    duplicate: "project.findings.duplicate",
    dismissed: "ask.mention.dismissed",
  },
  decision: {
    approval: "lib.decider.kind.approval",
    question: "ask.mention.question",
    scope_change: "lib.decider.kind.scopeChange",
    task: "lib.decider.kind.task",
    capability: "ask.mention.capability",
  },
};

/** A code this console does not know yet is still said, without its underscores. */
export function codesInWords(kind: MentionKind, codes: readonly string[], t: ReturnType<typeof useMessages>["t"]): string[] {
  return codes.map((code) => {
    const key = WORDS[kind]?.[code];
    return toSentenceCase(key ? t(key) : libelleDeCode(code));
  });
}
