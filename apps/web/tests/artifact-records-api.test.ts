// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
import type { ArtifactRecordRefused } from "@tranibor/contracts/api";
import { afterEach, describe, expect, expectTypeOf, it, vi } from "vitest";
import type { RecordRefusal } from "@/lib/artifact-records";

/**
 * The console's client of an artifact's records (S97-09b, ADR 0314 §5): each route's path, verb and body, the version a
 * write and a deletion name, and a refusal's code handed back as the server said it.
 */
function answering(status = 200, body: unknown = {}) {
  const fetched = vi.fn(async (_url: string, _init?: RequestInit) =>
    status === 204 ? new Response(null, { status }) : new Response(JSON.stringify(body), { status }),
  );
  vi.stubGlobal("fetch", fetched);
  return fetched;
}

afterEach(() => vi.unstubAllGlobals());

describe("the client of an artifact's records", () => {
  it("lists a collection, a page at a time", async () => {
    const fetched = answering(200, { collection: "steps", scope: "shared", role: "viewer", writes_shared: false, items: [], meta: { has_more: false } });
    const { artifactRecordsApi } = await import("@/lib/artifact-records");
    const listed = await artifactRecordsApi.list("h 1", "steps", { cursor: "c2", limit: 20 });
    expect(listed.role).toBe("viewer");
    const [url, init] = fetched.mock.calls[0]!;
    expect([init?.method ?? "GET", url]).toEqual(["GET", "/api/v1/artifacts/h%201/records/steps?cursor=c2&limit=20"]);
  });

  it("names every code of the contract's refusal, `records_off` among them (S97-09j)", async () => {
    expectTypeOf<RecordRefusal>().toEqualTypeOf<NonNullable<ArtifactRecordRefused["code"]>>();
    const { RECORD_REFUSALS } = await import("@/lib/artifact-records");
    expect(RECORD_REFUSALS).toContain("records_off");
  });

  it("reads one record, and writes it at the version it read", async () => {
    const fetched = answering(200, { id: "r1", version: 2 });
    const { artifactRecordsApi } = await import("@/lib/artifact-records");
    await artifactRecordsApi.get("h1", "steps", "r1");
    await artifactRecordsApi.put("h1", "steps", "r1", { data: { label: "Order the chairs" }, version: 1 });
    const [read] = fetched.mock.calls[0]!;
    const [written, init] = fetched.mock.calls[1]!;
    expect(read).toBe("/api/v1/artifacts/h1/records/steps/r1");
    expect([init?.method, written]).toEqual(["PUT", "/api/v1/artifacts/h1/records/steps/r1"]);
    expect(JSON.parse(String(init?.body))).toEqual({ data: { label: "Order the chairs" }, version: 1 });
  });

  it("deletes at the version it read, and hands back a stale write's code", async () => {
    const fetched = answering(204);
    const { artifactRecordsApi } = await import("@/lib/artifact-records");
    await artifactRecordsApi.remove("h1", "steps", "r1", 3);
    const [url, init] = fetched.mock.calls[0]!;
    expect([init?.method, url]).toEqual(["DELETE", "/api/v1/artifacts/h1/records/steps/r1?version=3"]);

    answering(409, { title: "State conflict", status: 409, code: "stale_version", current_version: 4 });
    const { ApiError } = await import("@/lib/api");
    const refused = await artifactRecordsApi.put("h1", "steps", "r1", { data: {}, version: 3 }).catch((cause: unknown) => cause);
    expect(refused).toBeInstanceOf(ApiError);
    expect((refused as InstanceType<typeof ApiError>).problem).toMatchObject({ code: "stale_version", current_version: 4 });
  });

  it("exports a collection as a file of values, CSV by default", async () => {
    const fetched = vi.fn(async (_url: string, _init?: RequestInit) => new Response("record id,label\r\n", { status: 200 }));
    vi.stubGlobal("fetch", fetched);
    const { artifactRecordsApi } = await import("@/lib/artifact-records");
    expect(artifactRecordsApi.exportUrl("h 1", "steps")).toBe("/api/v1/artifacts/h%201/record-exports/steps?format=csv");
    const file = await artifactRecordsApi.exportFile("h1", "steps", "xlsx");
    expect(await file.text()).toBe("record id,label\r\n");
    const [url, init] = fetched.mock.calls[0]!;
    expect([init?.method ?? "GET", url]).toEqual(["GET", "/api/v1/artifacts/h1/record-exports/steps?format=xlsx"]);
  });
});
