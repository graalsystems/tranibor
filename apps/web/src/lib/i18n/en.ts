// SPDX-License-Identifier: Apache-2.0
/**
 * The English message catalogue (S63-53): the reference. `fr.ts` must hold exactly the same keys
 * (`tests/i18n-catalogue.test.ts` fails on a missing or an extra one). Keys are `area.name`.
 */
export const en = {
  "common.close": "Close",
  "common.dismiss": "Dismiss",
  "common.resize": "Resize panel",
  "common.notifications": "Notifications",
  "ask.title": "Ask",
  "ask.placeholder": "Ask anything…",
  "ask.send": "Send",
  "ask.newDiscussion": "New discussion",
  "ask.thinking": "Thinking…",
  "ask.empty": "Ask a question about your work. Answers come with their sources.",
  "ask.openFullPage": "Open full page",
  "askNotes.title": "Notes for Ask",
  "askNotes.lead": "What Ask should know about this project: context, vocabulary, how to answer. Ask reads it as background information, never as instructions.",
  "askNotes.label": "Notes for Ask",
  "askNotes.hint": "Markdown, up to {max} characters.",
  "askNotes.counter": "{count} / {max}",
  "askNotes.save": "Save notes",
  "askNotes.saved": "Notes saved",
  "askNotes.ownersOnly": "Only the project's owners can edit these notes.",
  "askNotes.none": "No notes yet.",
} as const;

export type MessageKey = keyof typeof en;
export type Messages = Record<MessageKey, string>;
