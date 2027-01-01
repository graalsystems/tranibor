// SPDX-License-Identifier: Apache-2.0
/**
 * A partner's own page of an app (ADR 0391 point 6, S112-41): what it loads from `/libs/app-<version>.js` to ask
 * the shell that framed it. `pnpm page:kit` builds it into one script.
 *
 * The page reaches no network: its policy says `connect-src 'none'`. It asks the shell, once, for a channel; the
 * shell answers the page it framed with one end of a `MessageChannel`, and hears five messages on it: `block`,
 * `file`, `decide`, `start` and `open`. It never decides: `decide` and `start` open a sheet of the platform,
 * outside the frame, where the person reads what will be sent and presses.
 *
 *     const app = await App.ready;          // { available, language, mode, colour, screen, features }
 *     const block = await App.block("to-send", { cursor });      // the block of this screen, with its cards
 *     const file = await App.file(card.item, card.documents[0].id);                              // a Blob
 *     const { card: after } = await App.decide("to-send", card.item, "send", { message: "..." });
 *     const made = await App.start("dictate", { client: "..." });             // { item, done, screen }
 *     await App.open("reminders");
 *     const words = await App.format(card.amount);              // in the customer's language and currency
 *     App.onChange(() => draw());                               // what you read may have changed
 *
 * A refusal is an `App.AppError` with a `code` and a sentence: `cancelled` (the person did not press), `busy`,
 * `paused`, `not_offered`, `changed_since`, `already_decided`, `unsent` (nobody knows whether it left)...
 * Where no shell answers within four seconds, `ready` says `available: false` and every call is refused with
 * `unavailable`.
 */
/* global __APP_VERSION__ */
/** Written in by `pnpm page:kit`: the version a page names in its address. */
const VERSION = __APP_VERSION__;
const PROTOCOL = "app";
/** How long the shell has to answer before the page is told that there is none. */
const WAIT_MS = 4000;
/** Messages in flight at once: the shell closes a channel on which more than eight wait. */
const AT_ONCE = 4;

const SAID = {
  unavailable: "No app shell offered a channel to this page.",
  flood: "The page sent too many messages: the shell closed the channel.",
  refused:
    "The page sent too many messages the shell refused: it closed the channel.",
  gone: "The channel to the app was closed.",
};

class AppError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "AppError";
    this.code = code;
  }
}

let port = null;
let info = null;
/** What `format` needs, which the page is not told apart. */
let locale = { currency: "EUR", time_zone: "UTC" };
let next = 0;
let lost = "unavailable";
const waiting = [];
const pending = new Map();
const listeners = new Set();

const refusal = (code) => new AppError(code, SAID[code] || SAID.unavailable);

function end(why) {
  port = null;
  lost = why;
  for (const [, one] of pending) one.reject(refusal(why));
  pending.clear();
  for (const one of waiting.splice(0)) one.reject(refusal(why));
}

function flush() {
  while (port && waiting.length > 0 && pending.size < AT_ONCE) {
    const one = waiting.shift();
    const id = (next += 1);
    pending.set(id, one);
    try {
      port.postMessage({ id, ...one.message });
    } catch {
      pending.delete(id);
      one.reject(new AppError("malformed", "This cannot be sent to the app."));
    }
  }
}

function hear(event) {
  const said = event.data;
  if (!said || typeof said !== "object") return;
  if (said.closed) return end(said.closed);
  if (said.changed) {
    for (const listener of listeners) {
      try {
        listener();
      } catch (error) {
        console.error(error);
      }
    }
    return;
  }
  const one = pending.get(said.id);
  if (!one) return;
  pending.delete(said.id);
  if (said.ok) one.resolve(said.value);
  else {
    const error = said.error || {};
    one.reject(
      new AppError(error.code || "failed", error.message || "This was refused."),
    );
  }
  flush();
}

const ready = new Promise((resolve) => {
  let timer = null;
  const none = () => resolve(Object.freeze({ available: false }));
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
    if (!said.available || !event.ports || !event.ports[0]) return none();
    port = event.ports[0];
    port.onmessage = hear;
    locale = { currency: said.currency, time_zone: said.time_zone };
    info = Object.freeze({
      available: true,
      language: said.language,
      mode: said.mode,
      colour: said.colour,
      screen: said.screen,
      features: Object.freeze([...(said.features || [])]),
    });
    resolve(info);
    flush();
  };
  // A page at the top of its own window has no shell to ask.
  if (window.top === window) return none();
  addEventListener("message", answered);
  timer = setTimeout(() => {
    removeEventListener("message", answered);
    none();
  }, WAIT_MS);
  try {
    window.top.postMessage(
      { tranibor: PROTOCOL, ask: "channel", version: 1 },
      "*",
    );
  } catch {
    clearTimeout(timer);
    none();
  }
});

async function send(message) {
  await ready;
  if (!port) throw refusal(lost);
  return new Promise((resolve, reject) => {
    waiting.push({ message, resolve, reject });
    flush();
  });
}

/** A value of a card (`{ value, format }`) as the customer reads it. */
function formatted(said, language) {
  const raw = said && said.value;
  if (raw === null || raw === undefined || raw === "") return "—";
  const text = String(raw);
  const intl = language === "fr" ? "fr-FR" : "en-GB";
  try {
    if (said.format === "money" || said.format === "number") {
      const number = Number(raw);
      if (!Number.isFinite(number)) return text;
      const options =
        said.format === "money"
          ? { style: "currency", currency: locale.currency }
          : {};
      return new Intl.NumberFormat(intl, options).format(number);
    }
    if (said.format === "date" || said.format === "datetime") {
      const written = /^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}))?/.exec(text);
      if (!written) return text;
      const timed = said.format === "datetime" && written[2];
      // With an offset it is a moment, shown where the customer is; else the day and the time written.
      const moment = timed && /(?:Z|[+-]\d{2}:?\d{2})$/.test(text);
      const day = new Intl.DateTimeFormat(intl, {
        timeZone: moment ? locale.time_zone : "UTC",
        day: "numeric",
        month: "long",
        year: "numeric",
        ...(moment ? { hour: "2-digit", minute: "2-digit" } : {}),
      }).format(new Date(moment ? text : `${written[1]}T12:00:00Z`));
      return timed && !moment ? `${day}, ${written[2]}` : day;
    }
  } catch {
    return text;
  }
  return text;
}

globalThis.App = Object.freeze({
  version: VERSION,
  ready,
  AppError,
  block: (block, page) => {
    const message = { kind: "block", block };
    if (page && page.cursor) message.cursor = page.cursor;
    return send(message);
  },
  file: (item, file) => send({ kind: "file", item, file }),
  decide: (block, item, choice, values) =>
    send({ kind: "decide", block, item, choice, values: values || {} }),
  start: (block, values) =>
    send({ kind: "start", block, values: values || {} }),
  open: (screen) => send({ kind: "open", screen }),
  format: async (value) => formatted(value, (await ready).language),
  onChange: (listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
});
