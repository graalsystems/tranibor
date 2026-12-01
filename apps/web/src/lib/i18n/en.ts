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
  "askReach.title": "What Ask can read",
  "askReach.intro": "Ask searches every knowledge base the person asking can read, except the ones hidden from it below.",
  "askReach.warning": "Permissions are per base, not per document: anyone who can read a base can have any of its documents quoted by Ask. Put sensitive documents in a restricted base.",
  "askReach.limit": "Ask searches at most {n} bases per question and says which ones it left out.",
  "askReach.base": "Base",
  "askReach.audience": "Who can read it",
  "askReach.hidden": "Hidden from Ask",
  "askReach.audienceOrg": "Everyone in the organisation",
  "askReach.audienceRestricted": "Only the people and groups granted a role",
  "askReach.audienceGroups": "Groups: {names}",
  "askReach.audienceProjects": "Projects: {names}",
  "askReach.granted": "Granted: {names}",
  "askReach.empty": "No knowledge base yet.",
  "askReach.adminOnly": "Only an organisation administrator sees what Ask can read.",
  "askReach.saveFailed": "The change was refused: {reason}",
} as const;

export type MessageKey = keyof typeof en;
export type Messages = Record<MessageKey, string>;
