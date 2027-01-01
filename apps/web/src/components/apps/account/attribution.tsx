// SPDX-License-Identifier: Apache-2.0
"use client";

/** The line at the foot of the account screen (S112-67): what the server says the app runs on, or nothing. */
import { Words } from "../shell/parts";

export function Attribution({ line }: { line: string | null | undefined }) {
  return line ? (
    <p className="text-center text-sm text-ink-muted">
      <Words>{line}</Words>
    </p>
  ) : null;
}
