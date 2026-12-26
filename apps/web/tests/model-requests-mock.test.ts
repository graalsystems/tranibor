import { describe, expect, it } from "vitest";
import type { ModelCatalogue, ModelRequest, UsableModel } from "@/lib/types";
import { mockApi } from "@/mocks/data";

/** The demo's one store of requests (ADR 0384): asked in the Library, decided by the administrator, read back. */
const REQUESTS = "/orgs/acme/models/requests";
const post = <T>(path: string, body?: unknown) =>
  mockApi<T>(path, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) });
const list = async (query: string) => (await mockApi<{ items: ModelRequest[] }>(`${REQUESTS}?${query}`)).items;
const inLibrary = async (project: string, name: string) =>
  (
    await mockApi<{ items: UsableModel[] }>(`/orgs/acme/models/usable?usage=any&include=all&project=${project}&limit=200`)
  ).items.find((m) => m.model_name === name)!;
const picker = async (project: string) =>
  (await mockApi<{ items: UsableModel[] }>(`/orgs/acme/models/usable?project=${project}&limit=200`)).items.map(
    (m) => m.model_name,
  );
const entry = async (id: string) => (await mockApi<ModelCatalogue>("/orgs/acme/models")).entries.find((e) => e.id === id)!;
const LLAMA = "openrouter/meta/llama-free";

describe("the demo's round trip", () => {
  it("shows a member's request to the administrator, and the approved model to its project only", async () => {
    expect((await inLibrary("checkout-web", LLAMA)).availability).toBe("on_request");
    const before = await mockApi<ModelCatalogue>("/orgs/acme/models");
    const made = await post<ModelRequest>(REQUESTS, { entry_id: "mc-agg-1", project: "checkout-web", reason: "A try" });
    expect((await inLibrary("checkout-web", LLAMA)).pending_request_id).toBe(made.id);
    expect((await list("status=pending")).map((r) => r.id)).toContain(made.id);
    expect((await list("mine=true")).map((r) => r.requested_by)).not.toContain("marc@acme.dev");
    expect((await list("project=billing-api")).every((r) => r.project === "billing-api")).toBe(true);

    await post(`${REQUESTS}/${made.id}/approve`, { scope: "project" });
    expect(await inLibrary("checkout-web", LLAMA)).toMatchObject({ availability: "usable", granted: true });
    expect((await inLibrary("billing-api", LLAMA)).availability).not.toBe("usable");
    expect(await picker("checkout-web")).toContain(LLAMA);
    expect(await picker("billing-api")).not.toContain(LLAMA);
    expect((await list("status=approved")).map((r) => r.id)).toContain(made.id);
    expect((await entry("mc-agg-1")).granted_projects).toContain("checkout-web");
    // Each read is a copy: a page that compares it with what it holds sees the change.
    expect(before.entries.find((e) => e.id === "mc-agg-1")!.granted_projects ?? []).not.toContain("checkout-web");
  });

  it("keeps a request's data warning while the policy is off, as the API does", async () => {
    // The waiting request of the seed would be answered again: take it back first.
    await post(`${REQUESTS}/mr-1/withdraw`);
    const made = await post<ModelRequest>(REQUESTS, { entry_id: "mc-agg-1", project: "billing-api", reason: "A try" });
    expect(made.data_warning).toMatch(/not allowed for secret data/);
  });

  it("enables the entry when approved for the organisation", async () => {
    await post(`${REQUESTS}/mr-2/approve`, { scope: "organisation" });
    expect((await entry("mc-agg-3")).enabled).toBe(true);
    expect((await inLibrary("checkout-web", "openrouter/openai/sunset-model")).availability).toBe("usable");
    await expect(post(`${REQUESTS}/mr-2/withdraw`)).rejects.toMatchObject({ status: 409 });
  });

  it("admits no unpriced model by a grant, and shows a granted model's facts and sorted projects", async () => {
    await mockApi("/orgs/acme/models/mc-agg-2", {
      method: "PATCH",
      body: JSON.stringify({ granted_projects: ["checkout-web", "billing-api"] }),
    });
    expect((await entry("mc-agg-2")).granted_projects).toEqual(["billing-api", "checkout-web"]);
    expect((await inLibrary("billing-api", "openrouter/acme/bare-model")).availability).toBe("unavailable");
    expect(await picker("billing-api")).not.toContain("openrouter/acme/bare-model");
    expect(await inLibrary("checkout-web", LLAMA)).toMatchObject({ provider_name: "openrouter", free: true });
  });
});
