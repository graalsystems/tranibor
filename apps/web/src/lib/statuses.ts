// SPDX-License-Identifier: Apache-2.0
/**
 * The API's status codes in the reader's words (OR-1224-run-statuses): `running` reads "running" in English
 * and in French what the French catalogue says. One table for every page: each used to print the code, or keep
 * words of its own. The words are lowercase, for the middle of a sentence; a badge puts the capital.
 */
import { libelleDeCode } from "./format";
import type { MessageKey } from "./i18n";
import type { Translate } from "./next-step";
import type { ProjectDto, Run } from "./types";

/** A run's statuses, whole: the compiler refuses this table when the contract gains one. */
const OF_A_RUN: Record<Run["status"], MessageKey> = {
  queued: "lib.status.queued",
  running: "workflow.status.running",
  succeeded: "workflow.status.succeeded",
  failed: "workflow.status.failed",
  cancelled: "lib.status.cancelled",
  timed_out: "lib.status.timedOut",
};

/**
 * What else runs or is attempted, beside the run itself: a request to a person, a governed action, a session, a
 * conversation's turn, a provisioning step, an evaluation, a build, a distillation, a remote agent's task. All
 * are feminine in French, as the run is, so one word serves them.
 */
const WORK: Record<string, MessageKey> = {
  ...OF_A_RUN,
  pending: "lib.status.waiting",
  waiting: "lib.status.waiting",
  open: "lib.status.open",
  closed: "lib.status.closed",
  expired: "lib.status.expired",
  revoked: "lib.status.revoked",
  completed: "lib.status.completed",
  stopped: "lib.status.stopped",
  answered: "lib.status.answered",
  scope_change: "lib.status.scopeChange",
  passed: "workflow.status.succeeded",
  not_run: "lib.status.notRun",
  building: "lib.status.building",
  ready: "lib.status.ready",
  // A remote agent's task, as A2A names its states.
  submitted: "lib.status.submitted",
  working: "workflow.status.running",
  input_required: "lib.status.inputRequired",
  auth_required: "lib.status.authRequired",
  canceled: "lib.status.cancelled",
  // A governed action and its effects.
  pending_approval: "workflow.status.pendingApproval",
  approved: "workflow.status.approved",
  awaiting_evidence: "workflow.status.awaitingEvidence",
  rejected: "workflow.status.rejected",
  in_doubt: "workflow.status.inDoubt",
  done: "workflow.status.done",
  started: "workflow.status.started",
  compensated: "workflow.status.compensated",
  compensation_failed: "workflow.status.compensationFailed",
  left_as_is: "workflow.status.leftAsIs",
};

const OF_A_PROJECT: Record<ProjectDto["status"], MessageKey> = {
  draft: "lib.status.project.draft",
  provisioning: "lib.status.project.provisioning",
  active: "lib.status.project.active",
  suspended: "lib.status.project.suspended",
  archived: "lib.status.project.archived",
};

/** The three ways a work item's interpreter dies, as Temporal names them. */
const OF_AN_INTERPRETER: Record<string, MessageKey> = {
  failed: "lib.status.interpreter.failed",
  terminated: "lib.status.interpreter.terminated",
  timed_out: "lib.status.timedOut",
};

/** A code the table does not know is said from the code itself, never hidden. */
function word(
  table: Record<string, MessageKey>,
  code: string,
  t: Translate,
): string {
  const known = code.toLowerCase().replace(/-/g, "_");
  return Object.hasOwn(table, known) ? t(table[known]!) : libelleDeCode(known);
}

/** The status of a run, of an attempt of a step, or of anything else that is executed. */
export function runStatusWord(status: string, t: Translate): string {
  return word(WORK, status, t);
}

export function projectStatusWord(status: string, t: Translate): string {
  return word(OF_A_PROJECT, status, t);
}

export function interpreterStatusWord(status: string, t: Translate): string {
  return word(OF_AN_INTERPRETER, status, t);
}
