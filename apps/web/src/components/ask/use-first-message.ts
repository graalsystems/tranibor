// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useRef } from "react";
import { takeHandOver, type FirstMessage } from "@/lib/ask-handoff";

/**
 * Sends the first message the Ask home handed over for discussion `id` (S63-90), once the thread is `ready`
 * (the discussion is read and no turn runs). Taken in a timer the cleanup clears: React's StrictMode mounts,
 * unmounts and mounts again, and the turn must start on the mount that stays, not on the one torn down.
 */
export function useFirstMessage(id: string, ready: boolean, send: (message: FirstMessage) => void): void {
  const latest = useRef(send);
  useEffect(() => {
    latest.current = send;
  });
  useEffect(() => {
    if (!ready) return;
    const timer = setTimeout(() => {
      const message = takeHandOver(id);
      if (message) latest.current(message);
    }, 0);
    return () => clearTimeout(timer);
  }, [id, ready]);
}
