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

  it("knows the runner's own reasons", () => {
    expect(plainWaiting("agent backend unreachable").key).toBe("ask.waiting.unreachable");
    expect(plainWaiting("could not clone the repository").key).toBe("ask.waiting.cloneFailed");
    expect(plainWaiting("invalid result after repair attempts").key).toBe("ask.waiting.invalidResult");
  });

  it("calls any other machine text a technical error", () => {
    for (const what of [
      "Traceback (most recent call last): File \"x.py\", line 1",
      "RuntimeError: boom",
      "{\"error\": \"bad\"}",
      "upstream said -32000 on call",
    ])
      expect(plainWaiting(what).key, what).toBe("ask.waiting.technical");
  });

  it("leaves a line written for a person as it is, a budget question included", () => {
    for (const what of ["Ship 1.2?", "Is the budget for Q3 approved?", "Valider la mise en production ?"]) // lang: fr-ok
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
