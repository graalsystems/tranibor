/**
 * The console's relay between a page and its records (S97-09d, ADR 0314 §4): what it checks before the API is
 * asked, how a flood closes it, and the one answer per frame. The browsers' own part (a real frame, a real opaque
 * origin, three engines) is `e2e-pages/records-page.spec.ts`.
 */
import { render } from "@testing-library/react";
import type { ArtifactPageRecords } from "@tranibor/contracts/api";
import { useRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { checked, isChannelRequest, LIMITS, Relay, useRecordsChannel, type RecordsApi } from "@/lib/records-relay";

const DECLARED = new Set(["steps", "notes"]);
const ok = (data: unknown) => checked(data, [], DECLARED);
const code = (data: unknown, ports: MessagePort[] = []) => {
  const said = checked(data, ports, DECLARED);
  return said.ok ? "ok" : said.code;
};

describe("a message on the port", () => {
  it("is one of the four kinds, on a declared collection, with the keys of its kind", () => {
    expect(ok({ id: 1, kind: "list", collection: "steps" })).toMatchObject({ ok: true });
    expect(ok({ id: 2, kind: "list", collection: "steps", cursor: "abc", limit: 10 })).toMatchObject({ ok: true });
    expect(ok({ id: 3, kind: "get", collection: "steps", record: "s1" })).toMatchObject({ ok: true });
    expect(ok({ id: 4, kind: "put", collection: "notes", record: "n1", data: { text: "x" }, version: null })).toMatchObject({ ok: true });
    expect(ok({ id: 5, kind: "delete", collection: "steps", record: "s1", version: 2 })).toMatchObject({ ok: true });

    expect(code({ id: 6, kind: "subscribe", collection: "steps" })).toBe("unknown_kind");
    expect(code({ id: 6, kind: "fetch", collection: "steps", url: "https://example.org" })).toBe("unknown_kind");
    expect(code({ id: 7, kind: "list", collection: "salaries" })).toBe("undeclared_collection");
    expect(code({ id: 7, kind: "list", collection: "../grants" })).toBe("undeclared_collection");
    expect(code({ id: 8, kind: "list", collection: "steps", path: "/api/v1/me" })).toBe("malformed");
    expect(code({ id: 9, kind: "get", collection: "steps" })).toBe("malformed");
    expect(code({ id: 9, kind: "get", collection: "steps", record: "../../me" })).toBe("malformed");
    expect(code({ id: 10, kind: "delete", collection: "steps", record: "s1" })).toBe("malformed");
    expect(code({ id: 11, kind: "put", collection: "steps", record: "s1", data: ["not", "an", "object"] })).toBe("malformed");
    expect(code({ id: 12, kind: "list", collection: "steps", limit: 100_000 })).toBe("malformed");
  });

  it("is a plain object of JSON values with an id, transfers nothing, and is bounded", () => {
    expect(code("list steps")).toBe("malformed");
    expect(code({ kind: "list", collection: "steps" })).toBe("malformed");
    expect(code({ id: 1.5, kind: "list", collection: "steps" })).toBe("malformed");
    expect(code({ id: 1, kind: "put", collection: "steps", record: "s1", data: { when: new Date() } })).toBe("malformed");
    expect(code({ id: 1, kind: "put", collection: "steps", record: "s1", data: { n: Number.NaN } })).toBe("malformed");
    expect(code({ id: 1, kind: "list", collection: "steps" }, [new MessageChannel().port1])).toBe("ports");
    const big = "x".repeat(LIMITS.messageBytes);
    expect(code({ id: 1, kind: "put", collection: "steps", record: "s1", data: { label: big } })).toBe("too_large");
    let deep: unknown = 1;
    for (let i = 0; i < 20; i += 1) deep = { deep };
    expect(code({ id: 1, kind: "put", collection: "steps", record: "s1", data: { deep } })).toBe("malformed");
    const wide = Object.fromEntries(Array.from({ length: LIMITS.values + 1 }, (_, i) => [`p${i}`, 1]));
    expect(code({ id: 1, kind: "put", collection: "steps", record: "s1", data: wide })).toBe("malformed");
  });

  it("is a request for a channel only in the library's exact words", () => {
    expect(isChannelRequest({ tranibor: "records", ask: "channel", version: 1 })).toBe(true);
    expect(isChannelRequest({ tranibor: "records" })).toBe(false);
    expect(isChannelRequest({ page: true })).toBe(false);
    expect(isChannelRequest("channel")).toBe(false);
  });
});

/** An API that records what it was asked. */
function anApi(): RecordsApi & { asked: string[] } {
  const asked: string[] = [];
  const record = (id: string) => ({ id, collection: "steps", scope: "shared" as const, data: { label: id }, version: 1, matches: true, created_at: "", updated_at: "" });
  return {
    asked,
    list: vi.fn(async (_head: string, collection: string) => {
      asked.push(`list ${collection}`);
      return { collection, scope: "shared" as const, role: "viewer" as const, writes_shared: false, items: [record("s1")], meta: { next_cursor: null, has_more: false } };
    }),
    get: vi.fn(async (_head: string, collection: string, id: string) => (asked.push(`get ${collection}/${id}`), record(id))),
    put: vi.fn(async (_head: string, collection: string, id: string) => {
      asked.push(`put ${collection}/${id}`);
      throw new ApiError(403, { type: "about:blank", title: "Forbidden", status: 403, detail: "you read this artifact's shared records", code: "read_only" } as never);
    }),
    remove: vi.fn(async (_head: string, collection: string, id: string) => void asked.push(`delete ${collection}/${id}`)),
  };
}

/** A page's end of a relay, and what it heard. */
function aChannel(api: RecordsApi, onClosed?: (why: string) => void) {
  const channel = new MessageChannel();
  const relay = new Relay(channel.port1, { head: "h1", collections: ["steps", "notes"], api, onClosed });
  const heard: Record<string, unknown>[] = [];
  channel.port2.onmessage = (event) => heard.push(event.data as Record<string, unknown>);
  return { relay, page: channel.port2, heard };
}
const settle = (ms = LIMITS.settleMs * 4) => new Promise((done) => setTimeout(done, ms));

describe("the relay", () => {
  afterEach(() => vi.useRealTimers());

  it("relays the four messages as the reader and answers on the port, with the API's refusal", async () => {
    const api = anApi();
    const { page, heard } = aChannel(api);
    page.postMessage({ id: 1, kind: "list", collection: "steps" });
    page.postMessage({ id: 2, kind: "get", collection: "steps", record: "s1" });
    page.postMessage({ id: 3, kind: "put", collection: "steps", record: "s2", data: { label: "x" } });
    page.postMessage({ id: 4, kind: "delete", collection: "steps", record: "s1", version: 1 });
    await vi.waitFor(() => expect(heard).toHaveLength(4));
    expect(api.asked).toEqual(["list steps", "get steps/s1", "put steps/s2", "delete steps/s1"]);
    expect(heard[0]).toMatchObject({ id: 1, ok: true, value: { records: [{ id: "s1", version: 1 }], next_cursor: null, can_write: false } });
    expect(heard[1]).toMatchObject({ id: 2, ok: true, value: { id: "s1" } });
    expect(heard[2]).toEqual({ id: 3, ok: false, error: { code: "read_only", status: 403, message: "you read this artifact's shared records" } });
    expect(heard[3]).toEqual({ id: 4, ok: true, value: null });
  });

  it("refuses on the port what it does not relay, and closes the channel after too many", async () => {
    const api = anApi();
    const closed = vi.fn();
    const { page, heard, relay } = aChannel(api, closed);
    page.postMessage({ id: 1, kind: "list", collection: "salaries" });
    await vi.waitFor(() => expect(heard).toHaveLength(1));
    expect(heard[0]).toMatchObject({ id: 1, ok: false, error: { code: "undeclared_collection" } });
    for (let id = 2; id <= LIMITS.refusals; id += 1) page.postMessage({ id, kind: "subscribe", collection: "steps" });
    await vi.waitFor(() => expect(relay.closed).toBe("refused"));
    expect(closed).toHaveBeenCalledWith("refused");
    page.postMessage({ id: 99, kind: "list", collection: "steps" });
    await settle();
    expect(api.asked).toEqual([]);
    expect(heard.at(-1)).toEqual({ closed: "refused" });
  });

  it("closes on a flood before anything of it reaches the API, and hears nothing after", async () => {
    const api = anApi();
    const { page, heard, relay } = aChannel(api);
    for (let id = 1; id <= 200; id += 1) page.postMessage({ id, kind: "list", collection: "steps" });
    await vi.waitFor(() => expect(relay.closed).toBe("flood"));
    await settle();
    page.postMessage({ id: 201, kind: "list", collection: "steps" });
    await settle();
    expect(api.asked).toEqual([]);
    expect(heard).toEqual([{ closed: "flood" }]);
  });

  it("closes past its messages of a minute, however slowly they come", async () => {
    const api = anApi();
    let now = 0;
    const channel = new MessageChannel();
    const relay = new Relay(channel.port1, { head: "h1", collections: ["steps"], api, now: () => now });
    for (let id = 1; id <= LIMITS.perMinute + 1; id += 1) {
      now += 100;
      channel.port2.postMessage({ id, kind: "get", collection: "steps", record: "s1" });
      await settle(LIMITS.settleMs + 5);
    }
    await vi.waitFor(() => expect(relay.closed).toBe("flood"));
    expect(api.asked.length).toBe(LIMITS.perMinute);
  });
});

/** The console's frame as the browser builds it: a shell whose one frame is the page. */
function framed(): { outer: HTMLIFrameElement; page: Window } {
  const outer = document.createElement("iframe");
  document.body.append(outer);
  const inner = outer.contentDocument!.createElement("iframe");
  outer.contentDocument!.body.append(inner);
  return { outer, page: outer.contentWindow![0]! };
}

function Channel({ outer, records, head = "h1" }: { outer: HTMLIFrameElement; records: ArtifactPageRecords | null; head?: string | null }) {
  const frame = useRef<HTMLIFrameElement | null>(outer);
  useRecordsChannel({ frame, address: "https://pages.example.net/s/t", head, records });
  return null;
}

const OPEN: ArtifactPageRecords = { state: "open", collections: [{ name: "steps", scope: "shared" }], role: "viewer", writes_shared: false };
const REQUEST = { tranibor: "records", ask: "channel", version: 1 };
const from = (source: Window, data: unknown = REQUEST) => window.dispatchEvent(new MessageEvent("message", { data, source }));

describe("the request for a channel", () => {
  afterEach(() => document.body.replaceChildren());

  it("is answered for the page of the frame the console made, once, with a port", () => {
    const { outer, page } = framed();
    const answered = vi.spyOn(page, "postMessage").mockImplementation(() => undefined);
    render(<Channel outer={outer} records={OPEN} />);
    // Another window (the shell, the console itself) is not the page: nothing, and the page's request still counts.
    from(outer.contentWindow!);
    from(window);
    // Not the request: read as nothing.
    from(page, { page: true });
    expect(answered).not.toHaveBeenCalled();
    from(page);
    expect(answered).toHaveBeenCalledTimes(1);
    const [said, target, transfer] = answered.mock.calls[0]! as unknown as [Record<string, unknown>, string, MessagePort[]];
    expect(said).toEqual({ tranibor: "records", answer: "channel", version: 1, available: true, role: "viewer", writes_shared: false, collections: [{ name: "steps", scope: "shared" }] });
    expect(target).toBe("*");
    expect(transfer).toHaveLength(1);
    // Asked again: the console reads nothing more on `window`.
    from(page);
    expect(answered).toHaveBeenCalledTimes(1);
  });

  it("tells the page that records are not available when the revision declares none or it is no person's artifact", () => {
    const cases: [ArtifactPageRecords | null, string | null, string][] = [
      [{ ...OPEN, state: "none", collections: [] }, "h1", "none"],
      [{ ...OPEN, state: "off", collections: [] }, "h1", "off"],
      [{ ...OPEN, state: "owner_not_opened", collections: [] }, "h1", "owner_not_opened"],
      [OPEN, null, "not_here"],
      [null, "h1", "not_here"],
    ];
    for (const [records, head, reason] of cases) {
      const { outer, page } = framed();
      const answered = vi.spyOn(page, "postMessage").mockImplementation(() => undefined);
      const { unmount } = render(<Channel outer={outer} records={records} head={head} />);
      from(page);
      expect(answered).toHaveBeenCalledTimes(1);
      expect(answered.mock.calls[0]![0]).toEqual({ tranibor: "records", answer: "channel", version: 1, available: false, reason });
      expect((answered.mock.calls[0] as unknown[])[2]).toBeUndefined();
      unmount();
    }
  });
});
