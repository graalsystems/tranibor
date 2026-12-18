// SPDX-License-Identifier: Apache-2.0
/**
 * The console's relay between a page and its records (S97-09d, ADR 0314 §4, which amends ADR 0301 §9): the one
 * thing the console hears from a page a model wrote.
 *
 * **One request, from the frame it made, once.** The page's library (`/libs/records-<version>.js`) posts one request
 * for a channel to the console's window. The console answers it only when `event.source` is the window of the page
 * framed by the shell of the frame it made (`frame.contentWindow[0]`: the shell is the platform's document and holds
 * one frame), and only once per frame: the answer goes to that window and nowhere else, then the listener is gone. A
 * request from any other window (the shell, the console itself, another tab) is not one, and does not use up the
 * page's. A page that asks again, or that navigated and asks from its new document, is not answered: the console
 * reads nothing else the page posts on `window`. Its new document has no port either, since a port lives in the
 * document it was transferred to. A new frame (another run of the page) is a new browsing context, and gets one
 * channel of its own.
 *
 * **Four messages on the port, checked before anything is asked.** `list`, `get`, `put`, `delete`, nothing else
 * (no `subscribe`: ADR 0314 as accepted on 2026-12-17). A message is a plain object of known keys for its kind, on a
 * collection the revision in the frame declares (`records.collections`, from the API), with an id a record may have,
 * of JSON values only, without transferred ports, and at most `LIMITS.messageBytes` as JSON. Anything else is refused
 * on the port and never reaches the API; `LIMITS.refusals` of them close the channel.
 *
 * **A flood closes the channel.** A message waits `LIMITS.settleMs` before it is relayed, and the console relays one
 * at a time: more than `LIMITS.waiting` messages waiting, or more than `LIMITS.perMinute` in a minute, close the
 * channel and drop all that waited, so a burst reaches nothing. The API has its own limit on writes (60 a minute).
 *
 * **As the reader.** What is relayed is asked of the API with `artifactRecordsApi`, with the reader's own session,
 * which the page never sees; the API checks the reader's rights and the record again. The answer goes back on the
 * port, with the API's refusal code when there is one.
 */
import type { ArtifactPageRecords } from "@tranibor/contracts/api";
import { useEffect, useRef, type RefObject } from "react";
import { ApiError } from "./api";
import { artifactRecordsApi } from "./artifact-records";

/** The value of the `tranibor` key that marks the library's request and the console's answer. */
export const PROTOCOL = "records";
export const PROTOCOL_VERSION = 1;
/** The only messages relayed. */
export const KINDS = ["list", "get", "put", "delete"] as const;
export type Kind = (typeof KINDS)[number];

export const LIMITS = {
  /** Messages waiting or in flight on one channel; one more closes it. */
  waiting: 8,
  /** Messages in a rolling minute on one channel; one more closes it. */
  perMinute: 120,
  /** How long a message waits before it is relayed: a burst is all there before the first one goes. */
  settleMs: 25,
  /** A message as JSON, in bytes: a record is 16 KiB at most (ADR 0314 §2), plus what names it. */
  messageBytes: 20 * 1024,
  /** Refused messages before the channel is closed. */
  refusals: 10,
  /** Values in one message (a record has 50 properties at most): past it, the message is not read further. */
  values: 2_000,
} as const;

/** A collection's name and a record's id, as the API names them (`tranibor_core.artifact_records`). */
const COLLECTION = /^[a-z][a-z0-9_-]{0,63}$/;
const RECORD = /^[A-Za-z0-9_-]{1,64}$/;
const MAX_ID = 2 ** 31 - 1;

/** Why a page is told that records are not available (S97-09d; the API's `records.state` when it is not `open`). */
export type Unavailable = Exclude<ArtifactPageRecords["state"], "open"> | "not_here";

/** A message the relay asks the API for. */
export type Relayed =
  | { id: number; kind: "list"; collection: string; cursor?: string; limit?: number }
  | { id: number; kind: "get"; collection: string; record: string }
  | { id: number; kind: "put"; collection: string; record: string; data: Record<string, unknown>; version?: number | null }
  | { id: number; kind: "delete"; collection: string; record: string; version: number };

/** Why a message is refused before anything is asked. */
export type Refusal = "malformed" | "unknown_kind" | "undeclared_collection" | "too_large" | "ports";
export type Checked = { ok: true; message: Relayed } | { ok: false; id: number | null; code: Refusal; reason: string };

const KEYS: Record<Kind, { required: readonly string[]; optional: readonly string[] }> = {
  list: { required: ["id", "kind", "collection"], optional: ["cursor", "limit"] },
  get: { required: ["id", "kind", "collection", "record"], optional: [] },
  put: { required: ["id", "kind", "collection", "record", "data"], optional: ["version"] },
  delete: { required: ["id", "kind", "collection", "record", "version"], optional: [] },
};

/** An object as JSON makes one: not an array, a date, a map, a file or a class's instance. */
function isPlain(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const prototype: unknown = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}

/** Whether `value` is made of JSON values only, within `LIMITS.values` of them. */
function isJson(value: unknown): boolean {
  let left = LIMITS.values;
  const walk = (each: unknown, depth: number): boolean => {
    if ((left -= 1) < 0 || depth > 8) return false;
    if (each === null || typeof each === "string" || typeof each === "boolean") return true;
    if (typeof each === "number") return Number.isFinite(each);
    if (Array.isArray(each)) return each.every((item) => walk(item, depth + 1));
    return isPlain(each) && Object.values(each).every((item) => walk(item, depth + 1));
  };
  return walk(value, 0);
}

const isCount = (value: unknown, min: number, max: number): value is number =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= min && value <= max;

/** The library's request for a channel: nothing else posted on `window` is read, and this only once. */
export function isChannelRequest(data: unknown): boolean {
  return isPlain(data) && data.tranibor === PROTOCOL && data.ask === "channel";
}

/** Checks one message of the port against the collections the revision in the frame declares. */
export function checked(data: unknown, ports: readonly MessagePort[], declared: ReadonlySet<string>): Checked {
  const refuse = (code: Refusal, reason: string, id: number | null = null): Checked => ({ ok: false, id, code, reason });
  if (!isPlain(data)) return refuse("malformed", "a message is an object");
  const id = isCount(data.id, 1, MAX_ID) ? data.id : null;
  if (ports.length > 0) return refuse("ports", "a message transfers nothing", id);
  if (id === null) return refuse("malformed", "a message has an `id`, a whole number from 1");
  if (!isJson(data)) return refuse("malformed", "a message holds JSON values only", id);
  if (new TextEncoder().encode(JSON.stringify(data)).length > LIMITS.messageBytes) {
    return refuse("too_large", `a message is at most ${LIMITS.messageBytes / 1024} KiB as JSON`, id);
  }
  const kind = data.kind;
  if (typeof kind !== "string" || !(KINDS as readonly string[]).includes(kind)) {
    return refuse("unknown_kind", `a message is one of ${KINDS.join(", ")}`, id);
  }
  const keys = KEYS[kind as Kind];
  const known = new Set([...keys.required, ...keys.optional]);
  if (Object.keys(data).some((key) => !known.has(key)) || keys.required.some((key) => !(key in data))) {
    return refuse("malformed", `\`${kind}\` takes ${[...known].join(", ")}`, id);
  }
  const collection = data.collection;
  if (typeof collection !== "string" || !COLLECTION.test(collection) || !declared.has(collection)) {
    return refuse("undeclared_collection", "the page declares no such collection", id);
  }
  if (kind !== "list" && (typeof data.record !== "string" || !RECORD.test(data.record))) {
    return refuse("malformed", "a record's id is 1 to 64 letters, digits, `-` and `_`", id);
  }
  const record = data.record as string;
  switch (kind) {
    case "list": {
      if (data.cursor !== undefined && (typeof data.cursor !== "string" || data.cursor.length > 512)) {
        return refuse("malformed", "a cursor is the text a listing gave", id);
      }
      if (data.limit !== undefined && !isCount(data.limit, 1, 100)) return refuse("malformed", "a listing's limit is 1 to 100", id);
      return { ok: true, message: { id, kind, collection, cursor: data.cursor as string | undefined, limit: data.limit as number | undefined } };
    }
    case "get":
      return { ok: true, message: { id, kind, collection, record } };
    case "put": {
      if (!isPlain(data.data)) return refuse("malformed", "a record is an object", id);
      if (data.version !== undefined && data.version !== null && !isCount(data.version, 0, MAX_ID)) {
        return refuse("malformed", "a version is the whole number a read gave", id);
      }
      return { ok: true, message: { id, kind, collection, record, data: data.data, version: data.version as number | null | undefined } };
    }
    default: {
      if (!isCount(data.version, 1, MAX_ID)) return refuse("malformed", "a deletion names the version it read", id);
      return { ok: true, message: { id, kind: "delete", collection, record, version: data.version } };
    }
  }
}

/** What the relay asks the API with: `artifactRecordsApi`, or a fake in a test. */
export type RecordsApi = Pick<typeof artifactRecordsApi, "list" | "get" | "put" | "remove">;

/** A record as the page reads it. */
const shown = (record: { id: string; scope: string; data: Record<string, unknown>; version: number; matches: boolean; updated_at: string }) => ({
  id: record.id,
  scope: record.scope,
  data: record.data,
  version: record.version,
  matches: record.matches,
  updated_at: record.updated_at,
});

/** The answer to one message, as the API gave it. */
async function relayed(api: RecordsApi, head: string, message: Relayed): Promise<unknown> {
  switch (message.kind) {
    case "list": {
      const listed = await api.list(head, message.collection, { cursor: message.cursor, limit: message.limit });
      return { records: listed.items.map(shown), next_cursor: listed.meta.next_cursor ?? null, can_write: listed.writes_shared || listed.scope === "private" };
    }
    case "get":
      return shown(await api.get(head, message.collection, message.record));
    case "put":
      return shown(await api.put(head, message.collection, message.record, { data: message.data, version: message.version ?? null }));
    case "delete":
      await api.remove(head, message.collection, message.record, message.version);
      return null;
  }
}

/** A refusal of the API, for the page: its code and its sentence, never more of the problem. */
function failure(error: unknown): Record<string, unknown> {
  if (error instanceof ApiError) {
    const problem = error.problem as { code?: unknown; current_version?: unknown; retry_after?: unknown };
    return {
      code: typeof problem.code === "string" ? problem.code : "failed",
      status: error.status,
      message: error.message,
      ...(problem.current_version !== undefined ? { current_version: problem.current_version } : {}),
      ...(typeof problem.retry_after === "number" ? { retry_after: problem.retry_after } : {}),
    };
  }
  return { code: "failed", message: "the records could not be reached" };
}

export interface RelayOptions {
  head: string;
  collections: readonly string[];
  api?: RecordsApi;
  /** When the channel is closed by the relay, with the reason the page was told. */
  onClosed?: (why: string) => void;
  now?: () => number;
}

/** The console's end of one page's channel. */
export class Relay {
  private readonly declared: ReadonlySet<string>;
  private readonly api: RecordsApi;
  private readonly now: () => number;
  private waiting: Relayed[] = [];
  private busy = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private heard: number[] = [];
  private refused = 0;
  /** Why the channel was closed; null while it is open. */
  closed: string | null = null;

  constructor(
    private readonly port: MessagePort,
    private readonly options: RelayOptions,
  ) {
    this.declared = new Set(options.collections);
    this.api = options.api ?? artifactRecordsApi;
    this.now = options.now ?? Date.now;
    port.onmessage = (event: MessageEvent) => this.hear(event.data, event.ports);
    port.onmessageerror = () => this.hear(undefined, []);
  }

  private hear(data: unknown, ports: readonly MessagePort[]): void {
    if (this.closed !== null) return;
    const now = this.now();
    this.heard = this.heard.filter((at) => now - at < 60_000);
    this.heard.push(now);
    if (this.heard.length > LIMITS.perMinute || this.waiting.length + (this.busy ? 1 : 0) >= LIMITS.waiting) {
      this.close("flood");
      return;
    }
    const message = checked(data, ports, this.declared);
    if (!message.ok) {
      this.answer({ id: message.id, ok: false, error: { code: message.code, message: message.reason } });
      if ((this.refused += 1) >= LIMITS.refusals) this.close("refused");
      return;
    }
    this.waiting.push(message.message);
    if (this.timer === null && !this.busy) this.timer = setTimeout(() => void this.drain(), LIMITS.settleMs);
  }

  private async drain(): Promise<void> {
    this.timer = null;
    while (this.closed === null && this.waiting.length > 0) {
      const message = this.waiting.shift()!;
      this.busy = true;
      try {
        this.answer({ id: message.id, ok: true, value: await relayed(this.api, this.options.head, message) });
      } catch (error) {
        this.answer({ id: message.id, ok: false, error: failure(error) });
      } finally {
        this.busy = false;
      }
    }
  }

  private answer(said: Record<string, unknown>): void {
    if (this.closed === null) this.port.postMessage(said);
  }

  /** Ends the channel: what waited is dropped, the page is told why, and its port hears nothing more. */
  close(why: string): void {
    if (this.closed !== null) return;
    this.port.postMessage({ closed: why });
    this.closed = why;
    this.waiting = [];
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    this.port.onmessage = null;
    this.port.close();
    if (why !== "gone") this.options.onClosed?.(why);
  }
}

/** The page framed by the shell of `frame`: the shell holds one frame, the page's. */
function pageOf(frame: HTMLIFrameElement | null): Window | null {
  const shell = frame?.contentWindow;
  return shell && shell.length > 0 ? shell[0]! : null;
}

/** The windows already answered: one channel per frame, whatever the page does next. */
const answered = new WeakSet<object>();

/**
 * Answers the one request for a channel of the page framed in `frame`, while `address` is the frame's (S97-09d).
 * `records` is what the API said of the revision when it gave the address; `head` the artifact's id, absent for a
 * work item's output, which reaches no records.
 */
export function useRecordsChannel({
  frame,
  address,
  head,
  records,
  onClosed,
}: {
  frame: RefObject<HTMLIFrameElement | null>;
  address: string | null;
  head: string | null;
  records: ArtifactPageRecords | null | undefined;
  onClosed?: (why: string) => void;
}): void {
  // Read when the request comes: a new render does not offer a frame a second channel.
  const said = useRef({ head, records, onClosed });
  useEffect(() => {
    said.current = { head, records, onClosed };
  });
  useEffect(() => {
    if (address === null) return;
    let relay: Relay | null = null;
    const listener = (event: MessageEvent) => {
      const page = pageOf(frame.current);
      if (page === null || event.source !== page || answered.has(page) || !isChannelRequest(event.data)) return;
      answered.add(page);
      window.removeEventListener("message", listener);
      const { head: id, records: what, onClosed: closed } = said.current;
      const base = { tranibor: PROTOCOL, answer: "channel", version: PROTOCOL_VERSION };
      if (id === null || !what || what.state !== "open") {
        const reason: Unavailable = id === null || !what || what.state === "open" ? "not_here" : what.state;
        page.postMessage({ ...base, available: false, reason }, "*");
        return;
      }
      const collections = what.collections ?? [];
      const channel = new MessageChannel();
      relay = new Relay(channel.port1, { head: id, collections: collections.map((each) => each.name), onClosed: closed });
      // An opaque origin cannot be named: the answer goes to the window that asked, which is the page's.
      page.postMessage({ ...base, available: true, role: what.role, writes_shared: what.writes_shared, collections }, "*", [channel.port2]);
    };
    window.addEventListener("message", listener);
    return () => {
      window.removeEventListener("message", listener);
      relay?.close("gone");
    };
  }, [address, frame]);
}
