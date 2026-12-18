// SPDX-License-Identifier: Apache-2.0
/**
 * The records of a page (S97-09d, ADR 0314 §4): what a page loads from `/libs/records-<version>.js` to reach the
 * records its manifest declares, through the console that framed it. `pnpm page:kit` builds it into one script.
 *
 * The page reaches no network: its policy says `connect-src 'none'`. It asks the console, once, for a channel; the
 * console answers the page it framed with one end of a `MessageChannel`, and relays four messages on it to the API,
 * as the person who reads the page: `list`, `get`, `put` and `delete`, on a collection the page declares.
 *
 *     const status = await Records.ready;              // { available, role, collections } or { available: false, reason, message }
 *     if (Records.can("write", "steps")) ...           // whether this reader writes that collection
 *     const { records, next_cursor } = await Records.list("steps");
 *     const one = await Records.get("steps", "s1");
 *     const kept = await Records.put("steps", "s1", { label: "Book the room" }, one.version);  // no version: create
 *     await Records.delete("steps", "s1", kept.version);
 *
 * Where records are not available (the organisation did not turn them on, the owner has not opened this version yet,
 * the page declares none, or no console answered), `ready` says so with a sentence, and every call is refused with
 * it: `error.code` is `unavailable`. A refusal of the platform carries its own `code` (`read_only`, `stale_version`
 * with `current_version`, `record_invalid`...) and its sentence.
 */
/* global __RECORDS_VERSION__ */
/** Written in by `pnpm page:kit`: the version a page names in its address. */
const VERSION = __RECORDS_VERSION__;
const PROTOCOL = "records";
/** How long the console has to answer before the page is told that records are not available here. */
const WAIT_MS = 4000;

const SAID = {
  none: "this page declares no records",
  off: "this organisation has not turned records on",
  owner_not_opened: "the owner of this page has not opened this version yet",
  not_here: "no console offered a channel to this page's records",
  gone: "the channel to the records was closed",
  flood: "the page sent too many messages: the console closed the channel",
  refused:
    "the page sent too many messages the console refused: it closed the channel",
};
const sentence = (reason) =>
  `Records are not available here: ${SAID[reason] || reason}.`;

class RecordsError extends Error {
  constructor(code, message, extra) {
    super(message);
    this.name = "RecordsError";
    this.code = code;
    Object.assign(this, extra || {});
  }
}

let port = null;
let status = null;
let next = 0;
const pending = new Map();

function unavailable(reason) {
  status = Object.freeze({
    available: false,
    reason,
    message: sentence(reason),
  });
  for (const [, waiting] of pending)
    waiting.reject(new RecordsError("unavailable", status.message));
  pending.clear();
  return status;
}

function hear(event) {
  const said = event.data;
  if (!said || typeof said !== "object") return;
  if (said.closed) {
    port = null;
    unavailable(said.closed);
    return;
  }
  const waiting = pending.get(said.id);
  if (!waiting) return;
  pending.delete(said.id);
  if (said.ok) waiting.resolve(said.value);
  else {
    const error = said.error || {};
    const { code, message, ...extra } = error;
    waiting.reject(
      new RecordsError(
        code || "failed",
        message || "the records refused this",
        extra,
      ),
    );
  }
}

const ready = new Promise((resolve) => {
  let timer = null;
  const answered = (event) => {
    const said = event.data;
    if (
      event.source !== window.top ||
      !said ||
      said.tranibor !== PROTOCOL ||
      said.answer !== "channel"
    )
      return;
    removeEventListener("message", answered);
    clearTimeout(timer);
    if (said.available && event.ports && event.ports[0]) {
      port = event.ports[0];
      port.onmessage = hear;
      const collections = Object.freeze(
        (said.collections || []).map((each) =>
          Object.freeze({ name: each.name, scope: each.scope }),
        ),
      );
      status = Object.freeze({
        available: true,
        role: said.role,
        writes_shared: said.writes_shared === true,
        collections,
      });
      resolve(status);
    } else resolve(unavailable(said.reason || "not_here"));
  };
  addEventListener("message", answered);
  timer = setTimeout(() => {
    removeEventListener("message", answered);
    resolve(unavailable("not_here"));
  }, WAIT_MS);
  try {
    window.top.postMessage(
      { tranibor: PROTOCOL, ask: "channel", version: 1 },
      "*",
    );
  } catch {
    clearTimeout(timer);
    resolve(unavailable("not_here"));
  }
});
ready.then((said) => {
  if (!said.available) console.warn(`Tranibor records: ${said.message}`);
});

async function send(message) {
  await ready;
  if (!port)
    throw new RecordsError(
      "unavailable",
      (status && status.message) || sentence("not_here"),
    );
  const id = (next += 1);
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    port.postMessage({ id, ...message });
  });
}

function can(what, collection) {
  if (what !== "write" || !status || !status.available) return false;
  if (collection === undefined) return status.writes_shared;
  const declared = status.collections.find((each) => each.name === collection);
  return (
    declared !== undefined &&
    (declared.scope === "private" || status.writes_shared)
  );
}

globalThis.Records = Object.freeze({
  version: VERSION,
  ready,
  RecordsError,
  status: () => status,
  available: () => status !== null && status.available,
  collections: () => (status && status.available ? status.collections : []),
  can,
  list: (collection, page = {}) => {
    const message = { kind: "list", collection };
    if (page.cursor !== undefined && page.cursor !== null)
      message.cursor = page.cursor;
    if (page.limit !== undefined) message.limit = page.limit;
    return send(message);
  },
  get: (collection, record) => send({ kind: "get", collection, record }),
  put: (collection, record, data, version) =>
    send({ kind: "put", collection, record, data, version: version ?? null }),
  delete: (collection, record, version) =>
    send({ kind: "delete", collection, record, version }),
});
