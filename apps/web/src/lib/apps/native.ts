// SPDX-License-Identifier: Apache-2.0
/**
 * The phone application around this page (S112-54, ADR 0394): `phone()` is its bridge, or `null` in a
 * browser. The application puts `traniborPhone` in the pages of its instance's origin only, and listens to
 * the main frame only: a partner's page, in its frame, has neither.
 *
 * One JSON message a request, `{id, type, …}`, and one answer with the same `id`: `{id, ok: true, …}`, or
 * `{id, ok: false, status, code}` (status 0: no answer from the server).
 */
import { ApiError } from "@/lib/api";

/** What the application asks of the phone to notify; `push`: a distributor hands them over as they come. */
export type PhoneNotifications = {
  permission: "granted" | "denied" | "ask";
  push: boolean;
  every_minutes: number;
};

export type PhoneHello = {
  build: "store" | "direct";
  version: string;
  /** Whether this build can read messages and missed calls (its own screen, opened by `settings`). */
  messages_and_calls: boolean;
  notifications: PhoneNotifications;
};

export type Phone = {
  hello: () => Promise<PhoneHello>;
  askPermission: () => Promise<{ notifications: PhoneNotifications }>;
  /** `messages`: the screen of what leaves the phone, where the build has one. */
  settings: (screen: "messages" | "notifications") => Promise<void>;
  outboxNow: () => Promise<void>;
  /** The application signs in itself and keeps the session: this page gets no credential. */
  signIn: (org: string, app: string, email: string, code: string) => Promise<void>;
  /** A file of a card, which a web view cannot save by itself. */
  saveFile: (name: string, type: string, bytes: Blob) => Promise<void>;
};

type Injected = { postMessage: (message: string) => void; onmessage: ((event: { data: unknown }) => void) | null };
type Answer = { id?: number; ok?: boolean; status?: number; code?: string };

/** How long a gesture that asks the person nothing may take. */
const ANSWER_WITHIN_MS = 60_000;

const waiting = new Map<number, (answer: Answer) => void>();
let last = 0;

function ask<T>(bridge: Injected, type: string, said: Record<string, unknown> = {}, within?: number): Promise<T> {
  bridge.onmessage = (event) => {
    const answer = JSON.parse(String(event.data)) as Answer;
    waiting.get(answer.id ?? -1)?.(answer);
  };
  const id = ++last;
  return new Promise<T>((done, failed) => {
    const timer = within
      ? setTimeout(() => {
          waiting.delete(id);
          failed(new TypeError("the phone did not answer"));
        }, within)
      : undefined;
    waiting.set(id, (answer) => {
      waiting.delete(id);
      clearTimeout(timer);
      if (answer.ok) done(answer as T);
      else if (answer.status) failed(new ApiError(answer.status, { code: answer.code } as ApiError["problem"]));
      else failed(new TypeError("no network"));
    });
    bridge.postMessage(JSON.stringify({ ...said, id, type }));
  });
}

async function base64(bytes: Blob): Promise<string> {
  const read = await new Promise<string>((done, failed) => {
    const reader = new FileReader();
    reader.onload = () => done(String(reader.result));
    reader.onerror = () => failed(reader.error);
    reader.readAsDataURL(bytes);
  });
  return read.slice(read.indexOf(",") + 1);
}

/** Whether `mine` is behind `offered`, both `MAJOR.MINOR.PATCH`; false when either is not one. */
export function olderThan(mine: string, offered: string): boolean {
  const numbers = (version: string) => /^(\d+)\.(\d+)\.(\d+)/.exec(version)?.slice(1).map(Number);
  const a = numbers(mine);
  const b = numbers(offered);
  if (!a || !b) return false;
  const first = a.findIndex((n, i) => n !== b[i]);
  return first >= 0 && a[first]! < b[first]!;
}

export function phone(): Phone | null {
  const bridge = (globalThis as { traniborPhone?: Injected }).traniborPhone;
  if (!bridge) return null;
  return {
    hello: () => ask<PhoneHello>(bridge, "hello", {}, ANSWER_WITHIN_MS),
    // The system's question stays on the screen as long as the person reads it.
    askPermission: () => ask(bridge, "ask-permission", { permission: "notifications" }),
    settings: (screen) => ask(bridge, "settings", { screen }, ANSWER_WITHIN_MS),
    outboxNow: () => ask(bridge, "outbox-now", {}, ANSWER_WITHIN_MS),
    signIn: (org, app, email, code) => ask(bridge, "sign-in", { org, app, email, code }, ANSWER_WITHIN_MS),
    saveFile: async (name, type, bytes) =>
      ask(bridge, "file", { name, media_type: type, content: await base64(bytes) }, ANSWER_WITHIN_MS),
  };
}
