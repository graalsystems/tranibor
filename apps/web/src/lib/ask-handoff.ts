// SPDX-License-Identifier: Apache-2.0
/**
 * The first message of a discussion started on the Ask home (S63-90), handed to the discussion's page in memory.
 * The question never travels in a URL (S63-56): a reload or a shared link cannot send it again, and it is
 * sent once, by whoever takes it first.
 */

import type { Mention } from "./mentions";

export interface FirstMessage {
  text: string;
  /** The ids of the discussion's files the message is about, already uploaded and read. */
  files: string[];
  /** Those of `files` that are images (S63-93): shown with the message while its first answer is on its way. */
  images?: string[];
  /** The objects the text names with `@` (ADR 0361 §4). */
  mentions?: Mention[];
  /** Research was on when the person sent: the discussion starts a research job with the text, not a turn. */
  research?: boolean;
}

const waiting = new Map<string, FirstMessage>();

/** The home opened discussion `id` and leaves it `message` to send. */
export function handOver(id: string, message: FirstMessage): void {
  waiting.set(id, message);
}

/** The message left for discussion `id`, removed as it is taken: null when there is none, or it was taken. */
export function takeHandOver(id: string): FirstMessage | null {
  const message = waiting.get(id) ?? null;
  waiting.delete(id);
  return message;
}
