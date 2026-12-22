// SPDX-License-Identifier: Apache-2.0
"use client";

import { useStoredChoice } from "@/lib/stored-choice";

/**
 * The board's "Show empty columns" choice: off by default and on the server, remembered per viewer
 * when the browser lets us store it, and still applied to the current page when it does not.
 */
export function useShowEmptyColumns(): [boolean, (value: boolean) => void] {
  return useStoredChoice("board.show-empty-columns", false);
}
