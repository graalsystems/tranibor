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
  "ask.empty":
    "Ask a question about your work. Answers come with their sources.",
  "ask.openFullPage": "Open full page",
  "next.dead.title": "Stopped by an error",
  "next.dead.detail": "It will not move again until it is restarted.",
  "next.dead.detailIn":
    "It will not move again until it is restarted (in {activity}).",
  "next.closed.title": "Closed",
  "next.done.title": "Done",
  "next.ended.detail": "It ended in {state}.",
  "next.request.thisTicket": "this ticket",
  "next.request.approval": "Approve or send back {subject}",
  "next.request.question": "Answer the question about {subject}",
  "next.request.scopeChange":
    "Accept or refuse a change of scope for {subject}",
  "next.request.task": "Complete the task: {subject}",
  "next.request.expected": "A person is expected.",
  "next.request.expectedFrom": "A person is expected · expected from {actor}.",
  "next.action.decide": "Decide",
  "next.action.answer": "Answer",
  "next.action.task": "Do the task",
  "next.escalated.title": "Escalated: nobody is working on it",
  "next.escalated.detail": "Replay the stage, or take it over.",
  "next.escalated.detailWhy": "{reason}. Replay the stage, or take it over.",
  "next.paused.title": "Paused",
  "next.paused.detail": "Nothing moves until it is resumed.",
  "next.working.anAgent": "an agent",
  "next.working.title": "An agent is working on it",
  "next.working.detail": "Nothing is expected from you for now ({role}).",
  "next.working.detailAttempt":
    "Nothing is expected from you for now ({role}, attempt {attempt}).",
  "next.notStarted.title": "Not started",
  "next.notStarted.detail":
    "It is in {state} and nothing runs until a person starts it: nothing is spent before.",
  "next.waiting.title": "Waiting for its next step",
  "next.waiting.detail":
    "It is in {state}; nothing is expected from you for now.",
  "decision.answer": "Answer",
  "decision.answerLabel": "Answer",
  "decision.answerPlaceholder": "Your answer…",
  "decision.approve": "Approve",
  "decision.sendBackReason": "Reason for sending back",
  "decision.sendBackPlaceholder": "Reason (if sent back)",
  "decision.sendBack": "Send back",
  "decision.attest": "I attest: {text}",
  "decision.done": "Done",
  "decision.cannotReason": "Why it cannot be done",
  "decision.cannotDo": "Cannot do it",
  "decision.toFill": "To fill: {fields}",
  "decision.draftTaken":
    "Filled from the draft ({kind}). Check it, then decide: nothing is sent until you press a button.",
  "ask.decision.toReview": "To review",
  "ask.decision.nothingDecided":
    "Nothing is decided yet: take the draft into the form below and decide there, or discard it.",
  "ask.decision.take": "Take the draft",
  "ask.decision.discard": "Discard",
  "ask.decision.prepare": "Prepare my answer",
  "ask.decision.settled": "{key} no longer waits for you.",
  "item.pause": "Pause",
  "item.resume": "Resume",
  "item.start": "Start",
  "item.startQuestion":
    "Start this ticket? Its workflow runs from its first step, and agents may spend from its budget.",
  "item.replay": "Replay the stage",
  "item.replayQuestion":
    "Replay the stage that escalated? An agent runs it again from the start — a new run, billed.",
  "inbox.eyebrow": "What waits for a person",
  "inbox.title": "Inbox",
  "inbox.projectIntro":
    "Everything in project {project} that cannot move until someone decides: a ticket that asks for an approval, an answer or a task, and a write into a system outside Tranibor.",
  "inbox.orgIntro":
    "Everything in organisation {org} that cannot move until someone decides: a ticket that asks for an approval, an answer or a task, and a write into a system outside Tranibor.",
  "inbox.addressedNote":
    "You see what is addressed to you — one of your groups, or you by name; what waits for someone else is under “Addressed to others”, without a decision, because the API refuses one from anyone the request does not name.",
  "inbox.wholeOrg": "The whole organisation's inbox",
  "inbox.tickets": "Tickets",
  "inbox.waitingForYou": "{count} waiting for you",
  "inbox.tabsLabel": "Whom the tickets are addressed to",
  "inbox.tabMine": "Addressed to you ({count})",
  "inbox.tabOthers": "Addressed to others ({count})",
  "inbox.reading": "Reading…",
  "inbox.emptyMineTitle": "No ticket waits for you",
  "inbox.emptyMine":
    "Nothing in flight is addressed to you or to one of your groups.",
  "inbox.emptyOthersTitle": "Nothing waits for others",
  "inbox.emptyOthers": "Every waiting ticket here is addressed to you.",
  "inbox.othersNote":
    "Each of these is addressed to a group you are not in, to another person, or needs a rank you do not hold here. They are listed so you know what waits, without a decision: the API refuses one from anyone the request does not name. An organisation administrator may still answer from the ticket's page, and that override is audited.",
  "inbox.imported":
    "Imported for a demonstration: deciding records the decision; no workflow runs this ticket, so nothing follows from it.",
  "board.showEmpty": "Show empty columns ({count})",
  "board.hideEmpty": "Hide empty columns",
  "board.newWorkItem": "New work item",
  "board.loading": "Loading…",
  "board.waitingOne": "1 ticket waits for a person",
  "board.waitingMany": "{count} tickets wait for a person",
  "board.inColumn": " · in {column}",
  "board.inFlight": "In flight",
  "board.waitingForPerson": "Waiting for a person",
  "board.failed": "Failed",
  "board.doneToday": "Done today",
  "board.spentToday": "Spent today",
  "board.live": "LIVE",
  "board.reconnecting": "RECONNECTING",
  "askNotes.title": "Notes for Ask",
  "askNotes.lead":
    "What Ask should know about this project: context, vocabulary, how to answer. Ask reads it as background information, never as instructions.",
  "askNotes.label": "Notes for Ask",
  "askNotes.hint": "Markdown, up to {max} characters.",
  "askNotes.counter": "{count} / {max}",
  "askNotes.save": "Save notes",
  "askNotes.saved": "Notes saved",
  "askNotes.ownersOnly": "Only the project's owners can edit these notes.",
  "askNotes.none": "No notes yet.",
  "askReach.title": "What Ask can read",
  "askReach.intro":
    "Ask searches every knowledge base the person asking can read, except the ones hidden from it below.",
  "askReach.warning":
    "Permissions are per base, not per document: anyone who can read a base can have any of its documents quoted by Ask. Put sensitive documents in a restricted base.",
  "askReach.limit":
    "Ask searches at most {n} bases per question and says which ones it left out.",
  "askReach.base": "Base",
  "askReach.audience": "Who can read it",
  "askReach.hidden": "Hidden from Ask",
  "askReach.audienceOrg": "Everyone in the organisation",
  "askReach.audienceRestricted": "Only the people and groups granted a role",
  "askReach.audienceGroups": "Groups: {names}",
  "askReach.audienceProjects": "Projects: {names}",
  "askReach.granted": "Granted: {names}",
  "askReach.empty": "No knowledge base yet.",
  "askReach.adminOnly":
    "Only an organisation administrator sees what Ask can read.",
  "askReach.saveFailed": "The change was refused: {reason}",
} as const;

export type MessageKey = keyof typeof en;
export type Messages = Record<MessageKey, string>;
