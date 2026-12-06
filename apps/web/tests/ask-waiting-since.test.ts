// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from "vitest";
import { since } from "@/components/ask/waiting";

const NOW = Date.parse("2026-12-05T12:00:00Z");
const ago = (minutes: number) => new Date(NOW - minutes * 60_000).toISOString();

describe("how long an item has waited (S63-57 follow-up)", () => {
  it("counts minutes under an hour, in the person's language, never 'in 0 hours'", () => {
    expect(since("en", ago(12), NOW)).toMatch(/^12 min\.? ago$/);
    expect(since("fr", ago(12), NOW).replace(/\s/g, " ")).toMatch(/^il y a 12 min\.?$/);
    expect(since("en", ago(59), NOW)).toMatch(/59 min/);
    for (const m of [0, 5, 30, 59]) expect(since("en", ago(m), NOW)).not.toMatch(/hour/);
  });

  it("says now under a minute, then hours, then days", () => {
    expect(since("en", ago(0.2), NOW)).toBe("now");
    expect(since("en", ago(60), NOW)).toBe("1 hour ago");
    expect(since("en", ago(5 * 60 + 40), NOW)).toBe("5 hours ago");
    expect(since("en", ago(24 * 60), NOW)).toBe("yesterday");
    expect(since("en", ago(3 * 24 * 60), NOW)).toBe("3 days ago");
  });
});
