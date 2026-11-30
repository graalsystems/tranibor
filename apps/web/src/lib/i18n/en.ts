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
} as const;

export type MessageKey = keyof typeof en;
export type Messages = Record<MessageKey, string>;
