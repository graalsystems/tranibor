// SPDX-License-Identifier: Apache-2.0
/**
 * A gesture on several rows of a list (ADR 0265 §3): it runs on each, and one row's refusal does not stop
 * the others. The answer counts what was done and keeps each refusal with the server's reason.
 */
export interface BulkOutcome {
  done: number;
  refused: { key: string; reason: string }[];
}

export async function onEach<T>(
  rows: readonly T[],
  key: (row: T) => string,
  gesture: (row: T) => Promise<unknown>,
): Promise<BulkOutcome> {
  const settled = await Promise.allSettled(rows.map(gesture));
  const refused = settled.flatMap((result, index) => {
    const row = rows[index];
    if (result.status === "fulfilled" || row === undefined) return [];
    const reason = result.reason instanceof Error ? result.reason.message : String(result.reason);
    return [{ key: key(row), reason }];
  });
  return { done: rows.length - refused.length, refused };
}
