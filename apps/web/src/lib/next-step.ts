// SPDX-License-Identifier: Apache-2.0
/**
 * What a ticket waits for, in one sentence (S55-05). Its page showed a title, a badge and a journey map,
 * and left the reader to work out from them whether anything was expected of them. This says it first:
 * who is expected — you, a group, an agent, nobody —, by when, and the one gesture that moves it on.
 *
 * A pure function of the ticket and its journey: what the banner says is tested here, not in a page.
 */
import { translate, type MessageKey } from "@/lib/i18n";
import type { JourneyStep, WorkItemDto, WorkItemJourney } from "@/lib/types";

/** A translator, `useMessages().t` in a page (ADR 0241); English when none is given. */
export type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

export type NextStepTone = "info" | "warn" | "danger" | "ok" | "neutral";

export type NextStepAction =
  /** A decision waits on this page: the banner leads to it. */
  | { kind: "decide"; label: string }
  /** The ticket stopped on an escalation: replaying the stage moves it on. */
  | { kind: "replay" }
  /** The ticket is paused. */
  | { kind: "resume" }
  /** The ticket was filed without being started: starting it is a person's gesture (ADR 0201 §7). */
  | { kind: "start" }
  /** A person stopped the ticket before a terminal state: starting it again goes on from there. */
  | { kind: "restart" };

export interface NextStep {
  tone: NextStepTone;
  /** Who is expected, as a reader says it: "Your decision", "An agent is working". */
  title: string;
  /** What, and since or until when. */
  detail?: string;
  /** The deadline of a waiting decision, if any. */
  dueAt?: string | null;
  action?: NextStepAction;
}

const RUNNING = new Set(["queued", "running", "approved"]);

/** The step a person is expected on, with its group and its deadline. */
function waitingHuman(
  journey: WorkItemJourney | undefined,
): JourneyStep | undefined {
  return journey?.steps.find(
    (s) => s.kind === "human" && !s.ended_at && s.status === "waiting",
  );
}

/** The agent step running now, if any. */
function runningAgent(
  journey: WorkItemJourney | undefined,
): JourneyStep | undefined {
  return journey?.steps.find(
    (s) => s.kind === "agent" && !s.ended_at && RUNNING.has(s.status),
  );
}

const REQUEST_TITLE: Record<string, MessageKey> = {
  approval: "next.request.approval",
  question: "next.request.question",
  scope_change: "next.request.scopeChange",
  task: "next.request.task",
};

const ACTION_LABEL: Record<string, MessageKey> = {
  approval: "next.action.decide",
  question: "next.action.answer",
  scope_change: "next.action.decide",
  task: "next.action.task",
};

export function nextStep(
  item: WorkItemDto,
  journey?: WorkItemJourney,
  t: Translate = english,
): NextStep {
  const state = item.state_display ?? item.state;
  const dead =
    !!item.failure ||
    (!!item.workflow_status &&
      ["FAILED", "TERMINATED", "TIMED_OUT"].includes(item.workflow_status));
  if (dead) {
    return {
      tone: "danger",
      title: t("next.dead.title"),
      detail: item.failure?.activity
        ? t("next.dead.detailIn", { activity: item.failure.activity })
        : t("next.dead.detail"),
      // A demonstration's row has no interpreter to start (ADR 0216).
      ...(item.imported ? {} : { action: { kind: "restart" as const } }),
    };
  }
  if (item.platform_wait) {
    return {
      tone: "warn",
      title: t("next.platform.title"),
      detail: t("next.platform.detail", { service: item.platform_wait.service }),
    };
  }
  if (item.closed_at || journey?.closed) {
    // A terminal state always has an outcome (`success` by default): a closed ticket without one was
    // stopped by a person on the way, in a state that still waited on something. It showed a green
    // "Done" with no gesture, a decision it no longer offered, and Pause and Stop that did nothing
    // (LEARNING-72, 2026-12-18): the reader could neither approve it nor start it again.
    if (!item.state_outcome && item.closed_at) {
      return {
        tone: "neutral",
        title: t("next.stopped.title"),
        detail: t("next.stopped.detail", { state }),
        action: { kind: "restart" },
      };
    }
    const declined =
      item.state_outcome === "declined" || item.state_outcome === "cancelled";
    return {
      tone: declined ? "neutral" : "ok",
      title: declined ? t("next.closed.title") : t("next.done.title"),
      detail: t("next.ended.detail", { state }),
    };
  }
  const paused: NextStep = {
    tone: "neutral",
    title: t("next.paused.title"),
    detail: t("next.paused.detail"),
    action: { kind: "resume" },
  };
  // Before what it asks: an answer given now would move nothing until it is resumed.
  if (item.paused && item.pending_request) return paused;
  if (item.pending_request) {
    const request = item.pending_request;
    const payload = request.payload ?? {};
    const subject =
      typeof payload.title === "string" && payload.title
        ? payload.title
        : t("next.request.thisTicket");
    const human = waitingHuman(journey);
    return {
      tone: "warn",
      title: t(REQUEST_TITLE[request.kind] ?? "next.request.approval", {
        subject,
      }),
      detail: human?.actor
        ? t("next.request.expectedFrom", { actor: human.actor })
        : t("next.request.expected"),
      dueAt: request.due_at ?? human?.due_at ?? null,
      action: {
        kind: "decide",
        label: t(ACTION_LABEL[request.kind] ?? "next.action.decide"),
      },
    };
  }
  const last = journey?.moves.at(-1);
  if (
    journey &&
    !journey.closed &&
    last &&
    ["escalate", "default"].includes(last.kind)
  ) {
    return {
      tone: "danger",
      title: t("next.escalated.title"),
      detail: last.reason
        ? t("next.escalated.detailWhy", { reason: last.reason })
        : t("next.escalated.detail"),
      action: { kind: "replay" },
    };
  }
  if (item.paused) return paused;
  const agent = runningAgent(journey);
  const run = item.current_run;
  if (agent || run) {
    const role =
      agent?.role ??
      agent?.actor ??
      run?.stage_role ??
      t("next.working.anAgent");
    const attempt = agent?.attempt ?? run?.attempt;
    return {
      tone: "info",
      title: t("next.working.title"),
      detail:
        attempt && attempt > 1
          ? t("next.working.detailAttempt", { role, attempt })
          : t("next.working.detail", { role }),
    };
  }
  // Filed but never started: no interpreter, no move, no run. A workflow that takes files is filed
  // first and started once they are there, and a tracker item can wait for its label; the page must
  // offer the start, or the work item stays in its first state with no way on from the console.
  if (
    !item.imported &&
    !item.temporal_wf_id &&
    journey &&
    journey.moves.length === 0 &&
    journey.steps.length === 0
  ) {
    return {
      tone: "warn",
      title: t("next.notStarted.title"),
      detail: t("next.notStarted.detail", { state }),
      action: { kind: "start" },
    };
  }
  // Filed but never started: no interpreter, no move, no run. A workflow that takes files is filed
  // first and started once they are there, and a tracker item can wait for its label; the page must
  // offer the start, or the work item stays in its first state with no way on from the console.
  if (!item.imported && !item.temporal_wf_id && journey && journey.moves.length === 0 && journey.steps.length === 0) {
    return {
      tone: "warn",
      title: "Not started",
      detail: `It is in ${item.state_display ?? item.state} and nothing runs until a person starts it: nothing is spent before.`,
      action: { kind: "start" },
    };
  }
  return {
    tone: "info",
    title: t("next.waiting.title"),
    detail: t("next.waiting.detail", { state }),
  };
}
