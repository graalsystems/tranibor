// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * Why a queued run waits, in its executor's words ("waiting for a slot (3 of 3 runner slots taken ...)"),
 * beside its "Queued" badge (finding #3299). Nothing for a run that is not queued or that says nothing.
 */
export function QueuedReason({
  status,
  reason,
  className = "",
}: {
  status: string;
  reason?: string | null;
  className?: string;
}) {
  if (status !== "queued" || !reason) return null;
  return (
    <span
      className={`block text-xs text-ink-muted ${className}`}
      data-testid="queued-reason"
      data-verbatim
    >
      {reason}
    </span>
  );
}
