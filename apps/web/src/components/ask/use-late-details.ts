// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import type { ConversationMessage } from "@/lib/assistants-api";

/** How often an answer without its details is read again, and how long after the answer that stops. */
export const DETAILS_POLL_MS = 3000;
export const DETAILS_WAIT_MS = 90_000;

/**
 * Reads the conversation again until its last answer has its details (S63-144). The server writes what a turn
 * cost once the gateway has counted it, some ten seconds after the answer: the read at the end of the turn comes
 * too early, and the details button stayed away until the page was loaded again. An answer older than
 * `DETAILS_WAIT_MS` left no record: it is not asked for again.
 */
export function useLateDetails(id: string, answer: ConversationMessage | undefined): void {
  const client = useQueryClient();
  const at = answer && !answer.usage && answer.at ? Date.parse(answer.at) : Number.NaN;
  useEffect(() => {
    if (Number.isNaN(at)) return;
    const late = () => Date.now() - at > DETAILS_WAIT_MS;
    if (late()) return;
    const timer = setInterval(() => {
      if (late()) clearInterval(timer);
      else void client.invalidateQueries({ queryKey: ["conversation", id] });
    }, DETAILS_POLL_MS);
    return () => clearInterval(timer);
  }, [at, client, id]);
}
