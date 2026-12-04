// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import { plainWaiting, redacted } from "@/lib/waiting-reason";

/** S63-91: what a waiting request says, never a machine's raw reason. */
describe("plainWaiting", () => {
  it("words the gateway's budget refusal as a sentence, keeping the original as its detail", () => {
    const what = "the gateway refused the run's key: {'code': -32603, 'message': 'Internal error: Budget has been exceeded!'}";
    expect(plainWaiting(what)).toEqual({ key: "ask.waiting.budget", detail: what });
    expect(plainWaiting("the gateway refused the run's key: its budget is spent").key).toBe("ask.waiting.budget");
  });

  it("knows the runner's own reasons, alone or in the executor's exit line", () => {
    expect(plainWaiting("agent backend unreachable").key).toBe("ask.waiting.unreachable");
    expect(plainWaiting("could not clone the repository").key).toBe("ask.waiting.cloneFailed");
    expect(plainWaiting("invalid result after repair attempts").key).toBe("ask.waiting.invalidResult");
    expect(plainWaiting("runner exited with 30 (Error: agent backend unreachable)").key).toBe("ask.waiting.unreachable");
    expect(plainWaiting("runner exited with 70 (Error: the gateway refused the run's key: its budget is spent)").key).toBe(
      "ask.waiting.budget",
    );
    expect(plainWaiting("Budget has been exceeded! Current cost: 0.51, Max budget: 0.5").key).toBe("ask.waiting.budget");
  });

  it("words the orchestrator's own refusal of a stage before it starts", () => {
    // `stage_refusals._refuse_on_budget` (with `Reservation.describe()`) and `_stage_cap`, sent as `what` through the
    // human request `RefusalsMixin._refused` builds with `question = detail`.
    const budget = "the stage `implement` did not start: 0.02 $ left (bound by ticket; stage 0.50 $, ticket 0.02 $)";
    expect(plainWaiting(budget)).toEqual({ key: "ask.waiting.budget", detail: budget });
    expect(plainWaiting("the stage `review` did not start: 0.00 $ left (bound by org_month; stage 1.00 $, org_month 0.00 $)").key).toBe(
      "ask.waiting.budget",
    );
    const cap = "the stage `implement` did not start: the work item already ran 5 agent stages, the policy's max_stages_per_ticket is 5";
    expect(plainWaiting(cap)).toEqual({ key: "ask.waiting.stageCap", detail: cap });
  });

  it("words a stage that spent past the ticket's budget, its summary kept as the detail", () => {
    // `interpreter_parts/stages.py`: the stage's summary with the interpreter's suffix becomes the request's question.
    const what = "Implemented the parser, tests pending (work item budget exceeded)";
    expect(plainWaiting(what)).toEqual({ key: "ask.waiting.budget", detail: what });
    expect(plainWaiting(" (work item budget exceeded)").key).toBe("ask.waiting.budget");
  });

  it("matches the sentences the orchestrator writes today", () => {
    // A drift guard: the patterns above quote the orchestrator's own words; if it rewords them, this fails here.
    const repo = join(import.meta.dirname, "../../..");
    const refusals = readFileSync(join(repo, "apps/orchestrator/src/tranibor_orchestrator/activities/stage_refusals.py"), "utf8");
    expect(refusals).toContain('f"the stage `{plan.role}` did not start: {reservation.describe()}"');
    expect(refusals).toContain('f"the stage `{plan.role}` did not start: the work item already ran {ran} agent stages, "');
    const budgets = readFileSync(join(repo, "apps/api/src/tranibor_api/services/budgets.py"), "utf8");
    expect(budgets).toContain('return f"{self.usd:.2f} $ left (bound by {self.bound_by}; {parts})"');
    const stages = readFileSync(join(repo, "apps/orchestrator/src/tranibor_orchestrator/workflows/interpreter_parts/stages.py"), "utf8");
    expect(stages).toContain('f"{result.summary} (work item budget exceeded)"');
  });

  it("leaves alone a person's question about a stage or a budget", () => {
    for (const what of [
      "Should the stage `deploy` run before the review?",
      "The stage `implement` did not start on Friday: retry now?",
      "Is 0.02 $ left on the ticket enough, or do we raise it?",
      "The work item budget exceeded its estimate (work item budget exceeded?) - continue?",
    ])
      expect(plainWaiting(what), what).toEqual({ key: null, detail: null });
  });

  it("calls any other machine text a technical error", () => {
    for (const what of [
      "Traceback (most recent call last): File \"x.py\", line 1",
      "RuntimeError: boom",
      "{\"error\": \"bad\"}",
      "upstream said -32000 on call",
      "runner exited with 137 (OOMKilled)",
      "runner never started: ImagePullBackOff - pull access denied",
      "stopped by the runner: max_cost",
    ])
      expect(plainWaiting(what).key, what).toBe("ask.waiting.technical");
  });

  it("leaves a line written for a person as it is, a budget question included", () => {
    for (const what of ["Ship 1.2?", "Is the budget for Q3 approved?", "Valider la mise en production ?"]) // lang: fr-ok
      expect(plainWaiting(what), what).toEqual({ key: null, detail: null });
  });

  it("leaves alone a question that names an exception, a status code or an exceeded budget", () => {
    // A software-delivery agent's question naturally names these: the question is what waits for the person, and
    // calling it a failed step (or a spent budget) would hide it behind "Details".
    for (const what of [
      "Should I fix the TypeError in parser.py by guarding the None, or change the caller?",
      "The deploy returns status code 502 on /health: roll back or wait?",
      "Approve the budget increase? The budget has been exceeded by 10 % on REC-14.",
      "The proxy answers HTTP/1.1 503 since the upgrade: should I pin the old image?",
      "Is the agent backend unreachable from the staging network, or only from CI?",
    ])
      expect(plainWaiting(what), what).toEqual({ key: null, detail: null });
  });

  it("cuts anything shaped like a key out of the detail", () => {
    expect(redacted("Key=run-1 (sk-proj-A1b2C3d4A1b2) and Bearer abcdefghijkl")).toBe("Key=run-1 (sk-…) and Bearer …");
  });

  it("has every sentence in English and in French", () => {
    for (const key of ["ask.waiting.budget", "ask.waiting.stageCap", "ask.waiting.unreachable", "ask.waiting.cloneFailed", "ask.waiting.invalidResult", "ask.waiting.technical"] as const) {
      expect(en[key]).toBeTruthy();
      expect(fr[key]).toBeTruthy();
      expect(fr[key]).not.toBe(en[key]);
    }
  });
});
