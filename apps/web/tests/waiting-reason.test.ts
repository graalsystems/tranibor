// SPDX-License-Identifier: Apache-2.0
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
    for (const key of ["ask.waiting.budget", "ask.waiting.unreachable", "ask.waiting.cloneFailed", "ask.waiting.invalidResult", "ask.waiting.technical"] as const) {
      expect(en[key]).toBeTruthy();
      expect(fr[key]).toBeTruthy();
      expect(fr[key]).not.toBe(en[key]);
    }
  });
});
