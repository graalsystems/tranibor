// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
import { describe, expect, it } from "vitest";
import { mockApi, mockLedger, mockModelSpend } from "@/mocks/data";
import { usageApi } from "@/mocks/usage";
import type { PlatformUsage, UsageMonth, UsageReport } from "@/lib/types";

/** The demo's usage keeps the promises the API makes (ADR 0383): a screen drawn on figures that disagree is wrong. */
const at = (now: string) => usageApi("/platform/usage?months=12", { slug: "acme", name: "Acme" }, () => 10, new Date(now)) as PlatformUsage;
// Mid-month, the first two days of a month (the last one is still closing), and a January that crosses a year.
const INSTANTS = ["2026-12-24T19:00:00Z", "2027-01-01T06:00:00Z", "2027-03-02T23:00:00Z", "2027-03-03T00:00:00Z"];

const recorded = (month: UsageMonth) => month.figures !== null && month.figures !== undefined;

describe("the demo's usage", () => {
  it.each(INSTANTS)("agrees with itself on %s", (now) => {
    for (const { months } of at(now).organisations) {
      expect(months).toHaveLength(12);
      expect(months.map((month) => month.start)).toEqual(months.map((month) => month.start).sort());
      expect(months.at(-1)!.month).toBe(now.slice(0, 7));
      expect(months.filter(recorded).length).toBeGreaterThan(0);
      for (const [i, month] of months.entries()) {
        if (i) expect(month.start).toBe(months[i - 1]!.end);
        expect(recorded(month)).toBe(month.state !== "unknown");
        const figures = month.figures;
        if (!figures) continue;
        const people = figures.active_people!;
        const doors = Object.values(figures.active_by_door!);
        expect(Math.max(...doors)).toBeLessThanOrEqual(people);
        expect(doors.reduce((a, b) => a + b, 0)).toBeGreaterThanOrEqual(people);
        const { minimum, shown, other, other_withheld } = figures.departments!;
        const named = shown!.reduce((sum, line) => sum + line.people, 0);
        expect(Math.min(...shown!.map((line) => line.people), Infinity)).toBeGreaterThanOrEqual(minimum!);
        if (other_withheld) {
          expect(other).toBeNull();
          expect(people - named).toBeGreaterThan(0);
          expect(people - named).toBeLessThan(minimum!);
        } else expect(named + other!).toBe(people);
        const end = Math.min(Date.parse(`${month.end}T00:00:00Z`), Date.parse(now));
        const hours = (end - Date.parse(`${month.start}T00:00:00Z`)) / 3_600_000;
        expect(figures.agent_hours!).toBeLessThanOrEqual(figures.peak_agents! * hours);
        expect(Date.parse(figures.peak_agents_at!)).toBeLessThan(end);
        expect(Date.parse(month.recorded_from!)).toBeLessThanOrEqual(end);
      }
    }
  });

  it("closes a month two days after its end", () => {
    const last = (now: string) => at(now).organisations[0]!.months.at(-2)!;
    expect(last("2027-03-02T23:00:00Z")).toMatchObject({ state: "closing", closed_at: null });
    expect(last("2027-03-03T00:00:00Z")).toMatchObject({ state: "closed", closed_at: "2027-03-03T00:00:00.000Z" });
  });

  it("shows a partial month, an organisation created since and a withheld count", () => {
    const [first, second] = at(INSTANTS[0]!).organisations;
    expect(first!.months.find(recorded)).toMatchObject({ people_partial: true });
    expect(second!.months.find(recorded)).toMatchObject({ people_partial: false });
    expect(second!.months.at(-1)!.figures!.departments).toMatchObject({ shown: [], other: null, other_withheld: true });
  });

  it("answers the two routes, with the spend of the demo's ledger", async () => {
    const mine = await mockApi<UsageReport>("/orgs/acme/usage?months=12");
    const all = await mockApi<PlatformUsage>("/platform/usage?months=12");
    expect(all.organisations.map((line) => line.org)).toContain(mine.org);
    const current = mine.months.at(-1)!;
    const days = new Date(mine.read_at).getUTCDate();
    const ledger = mockLedger.filter((line) => line.kind === "model" && line.daysAgo < days).reduce((sum, line) => sum + line.usd, 0);
    expect(current.figures!.spend_usd).toBeCloseTo(ledger, 2);
    expect(mockModelSpend(new Date(`${current.start}T00:00:00Z`), new Date())).toBeCloseTo(ledger, 2);
    await expect(mockApi("/orgs/nowhere/usage?months=12")).rejects.toMatchObject({ status: 404 });
  });
});
