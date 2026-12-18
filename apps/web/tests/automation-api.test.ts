// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * The console's clients of an automation's page (S102-06): the recipe's read, a revision run by hand, a schedule set
 * on a revision; and a batch confirmed in a session that is too old goes back through the sign-in and comes back to
 * the automation's page, as a decision does.
 */
function answering(status = 200, body: unknown = {}) {
  const fetched = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetched);
  return fetched;
}

afterEach(() => vi.unstubAllGlobals());

describe("the clients of an automation's page", () => {
  it("reads the recipe, runs a revision and sets the schedule on one", async () => {
    const fetched = answering(200, {});
    const { assistantsApi } = await import("@/lib/assistants-api");
    await assistantsApi.artifactRecipe("a9");
    await assistantsApi.makeArtifactAgain("a9", { version: 2 });
    await assistantsApi.makeArtifactAgain("a9");
    await assistantsApi.setArtifactSchedule("a9", { cron: "0 7 * * 1", timezone: "UTC", enabled: true, version: 2 });
    const calls = fetched.mock.calls.map(([url, init]) => [init?.method ?? "GET", url, init?.body ?? null]);
    expect(calls).toEqual([
      ["GET", "/api/v1/artifacts/a9/recipe", null],
      ["POST", "/api/v1/artifacts/a9/again", JSON.stringify({ version: 2 })],
      ["POST", "/api/v1/artifacts/a9/again", null],
      ["PUT", "/api/v1/artifacts/a9/schedule", JSON.stringify({ cron: "0 7 * * 1", timezone: "UTC", enabled: true, version: 2 })],
    ]);
  });

  it("lists the runs, reads one, and runs it again after it (S102-08)", async () => {
    const fetched = answering(200, {});
    const { assistantsApi } = await import("@/lib/assistants-api");
    await assistantsApi.artifactRuns("a9");
    await assistantsApi.artifactRun("a9", "w/2");
    await assistantsApi.makeArtifactAgain("a9", { after: "w2" });
    const calls = fetched.mock.calls.map(([url, init]) => [init?.method ?? "GET", url, init?.body ?? null]);
    expect(calls).toEqual([
      ["GET", "/api/v1/artifacts/a9/runs", null],
      ["GET", "/api/v1/artifacts/a9/runs/w%2F2", null],
      ["POST", "/api/v1/artifacts/a9/again", JSON.stringify({ after: "w2" })],
    ]);
  });

  it("a confirmation in a session that is too old goes back through the sign-in, and comes back to the page", async () => {
    const assign = vi.fn();
    const page = "/artifacts/a9";
    vi.stubGlobal("window", { location: { pathname: page, search: "", origin: "http://c", assign } });
    answering(401, {
      title: "Authentication too old",
      detail: "confirming a batch of writes needs an authentication less than 15 min old",
      errors: [{ error: "step_up_required", reauth: "GET /api/v1/auth/login?reauth=1" }],
    });
    const { assistantsApi } = await import("@/lib/assistants-api");
    const { ApiError } = await import("@/lib/api");
    const refused = await assistantsApi.confirmWriteBatch("b1").catch((cause: unknown) => cause);
    expect(refused).toBeInstanceOf(ApiError);
    expect(assign).toHaveBeenCalledWith(`http://c/api/v1/auth/login?redirect_to=${encodeURIComponent(page)}&reauth=1`);
  });
});
