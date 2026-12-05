// SPDX-License-Identifier: Apache-2.0

/**
 * The question asked on the home, handed to the discussion it opened (S63-57). It travels in this tab's
 * session storage under the id of the discussion just created, never in the address: a link (`?q=…`) would
 * let anyone who sends the person a URL put words in their mouth, sent with their rights as their own
 * first message. Only this origin's code writes here, and a question is taken once.
 */
const PREFIX = "tranibor.ask.first:";

/** Keep `question` for the discussion `id`; false when the storage refuses it (private mode, quota). */
export function handFirstQuestion(id: string, question: string): boolean {
  try {
    window.sessionStorage.setItem(PREFIX + id, question);
    return true;
  } catch {
    return false;
  }
}

/** The question kept for the discussion `id`, removed as it is read; null when there is none. */
export function takeFirstQuestion(id: string): string | null {
  try {
    const question = window.sessionStorage.getItem(PREFIX + id);
    window.sessionStorage.removeItem(PREFIX + id);
    return question?.trim() || null;
  } catch {
    return null;
  }
}
