// SPDX-License-Identifier: Apache-2.0
/**
 * The demo's usage (ADR 0383), over the months before today. The organisation's activity is recorded since the
 * middle of a month: that one is partial and the ones before it have no figure. A second organisation was created
 * four months ago; it is too small for a department to be named.
 *
 * Every figure of a month comes from its people, so that they agree: no door has more people than were active, the
 * departments add up to them under the API's own rule of five, and the spend is the demo ledger's.
 */
import { ApiError } from "@/lib/api";
import type { PlatformUsage, UsageFigures, UsageMonth, UsageReport } from "@/lib/types";

const MINIMUM = 5;
const HOUR = 3_600_000;

/** What models cost between two instants, in USD, as the demo's spend page counts it. */
export type SpendBetween = (start: Date, end: Date) => number;

interface Demo {
  org: string;
  name: string;
  /** The people active in each month, the current one first; the last one is the month the recording began in. */
  people: number[];
  /** The organisation was created in its first month: nothing of it is missing. */
  born: boolean;
  peak: number;
  spend: SpendBetween;
}

const monthsBack = (now: Date, back: number) => new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - back, 1));

function departmentsOf(people: number): UsageFigures["departments"] {
  const engineering = Math.round(people * 0.5);
  const support = Math.round(people * 0.25);
  const groups = [
    { department: "Engineering", people: engineering },
    { department: "Customer support", people: support },
    { department: "Legal", people: Math.min(2, people - engineering - support) },
    { department: null, people: Math.max(0, people - engineering - support - 2) },
  ];
  const other = groups.filter((group) => group.people < MINIMUM).reduce((sum, group) => sum + group.people, 0);
  const withheld = other > 0 && other < MINIMUM;
  return {
    minimum: MINIMUM,
    shown: groups.filter((group) => group.people >= MINIMUM).sort((a, b) => b.people - a.people),
    other: withheld ? null : other,
    other_withheld: withheld,
  };
}

function figuresOf(demo: Demo, back: number, start: Date, end: Date): UsageFigures {
  const people = demo.people[back]!;
  const share = (part: number) => Math.round(people * part);
  const span = end.getTime() - start.getTime();
  const peak = Math.max(1, demo.peak - Math.floor(back / 2));
  const work = (part: number) => Math.round((people * part * span) / (30 * 24 * HOUR));
  return {
    active_people: people,
    active_by_door: {
      console: share(0.8),
      embed: 0,
      cli: share(0.2),
      editor: share(0.1),
      code_session: share(0.15),
      api: share(0.05),
      mcp: share(0.35),
    },
    departments: departmentsOf(people),
    peak_agents: peak,
    peak_agents_at: new Date(start.getTime() + Math.floor(span * 0.45)).toISOString(),
    // Fewer than `peak` agents all the time: about a tenth of the hours they could have worked.
    agent_hours: Math.round((peak * span) / HOUR) / 10,
    resumed_runs: back === 0 ? 3 : 0,
    work: {
      delivered: { finding: work(0.6), digest: work(0.1), person: work(1.1), automation: work(0.3), derived: work(0.2), other: 0 },
      declined: { finding: work(0.2), digest: 0, person: work(0.1), automation: 0, derived: 0, other: 0 },
      cancelled: { finding: work(0.15), digest: 0, person: work(0.1), automation: work(0.05), derived: 0, other: 0 },
    },
    spend_usd: demo.spend(start, end),
  };
}

function reportOf(demo: Demo, months: number, now: Date): UsageReport {
  const lines: UsageMonth[] = [];
  for (let back = months - 1; back >= 0; back -= 1) {
    const start = monthsBack(now, back);
    const next = monthsBack(now, back - 1);
    const base = { month: start.toISOString().slice(0, 7), start: start.toISOString().slice(0, 10), end: next.toISOString().slice(0, 10) };
    if (back >= demo.people.length) {
      lines.push({ ...base, state: "unknown", recorded_from: null, people_partial: false, closed_at: null, figures: null });
      continue;
    }
    const first = back === demo.people.length - 1;
    const closes = new Date(next.getTime() + 48 * HOUR);
    const closed = back > 0 && closes <= now;
    lines.push({
      ...base,
      state: back === 0 ? "open" : closed ? "closed" : "closing",
      recorded_from: new Date(start.getTime() + (first ? (13 * 24 + 9) * HOUR : 0)).toISOString(),
      people_partial: first && !demo.born,
      closed_at: closed ? closes.toISOString() : null,
      figures: figuresOf(demo, back, start, back === 0 ? now : next),
    });
  }
  return { org: demo.org, name: demo.name, read_at: now.toISOString(), months: lines };
}

/** The demo's answer to the two usage routes; `undefined` for any other. */
export function usageApi(
  path: string,
  organisation: { slug: string; name: string },
  spend: SpendBetween,
  now = new Date(),
): UsageReport | PlatformUsage | undefined {
  const [bare, search] = path.split("?");
  const route = /^\/(?:orgs\/([^/]+)|platform)\/usage$/.exec(bare ?? "");
  if (!route) return undefined;
  const months = Number(new URLSearchParams(search).get("months") ?? 12);
  const demos: Demo[] = [
    { org: organisation.slug, name: organisation.name, people: [38, 41, 37, 33, 34, 28, 26, 22, 11], born: false, peak: 9, spend },
    { org: "harbour-labs", name: "Harbour Labs", people: [4, 4, 3, 2], born: true, peak: 2, spend: (start, end) => Math.round(spend(start, end) * 10) / 100 },
  ];
  if (!route[1]) return { read_at: now.toISOString(), organisations: demos.map((demo) => reportOf(demo, months, now)) };
  const demo = demos.find((one) => one.org === decodeURIComponent(route[1]!));
  if (!demo) throw new ApiError(404, { title: "Not Found", detail: `Organisation ${route[1]} not found` });
  return reportOf(demo, months, now);
}
