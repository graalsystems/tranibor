// SPDX-License-Identifier: Apache-2.0
/** What a customer uses and costs (S112-47): the list's mark and column, the customer's card, the CSV of a month. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AppInstallation, AppUsage } from "@tranibor/contracts/api";
import { Quiet, ThisMonth, UsageCard, UsageDownload } from "@/components/admin/apps/usage";
import { orgAppApi } from "@/lib/apps/api";

vi.mock("@/lib/apps/api", () => ({ orgAppApi: { usage: vi.fn() } }));

const usage = (month: string, cost: string, changes: Partial<AppUsage> = {}): AppUsage => ({
  month,
  people: 3,
  decisions: 7,
  work_items: 9,
  work_items_by: { person: 3, phone: 6, mail: 0, schedule: 0, other: 0 },
  cost,
  currency: "EUR",
  run_minutes: 34,
  phone_messages: 5,
  as_of: "2026-12-28T09:00:00Z",
  ...changes,
});

const ago = (days: number) => new Date(Date.now() - days * 24 * 3600 * 1000).toISOString();

const customer = (changes: Partial<AppInstallation> = {}) =>
  ({ slug: "north", status: "ready", created_at: ago(60), ...changes }) as AppInstallation;

beforeEach(() => vi.mocked(orgAppApi.usage).mockReset());

describe("the list of customers", () => {
  it.each([
    ["opened 15 days ago", customer({ last_seen_at: ago(15) }), true],
    ["never opened, made long ago", customer(), true],
    ["opened yesterday", customer({ last_seen_at: ago(1) }), false],
    ["made last week, never opened", customer({ created_at: ago(7) }), false],
    ["suspended", customer({ status: "suspended" }), false],
  ])("marks a customer %s: %o", (_, installation, marked) => {
    render(<Quiet installation={installation} />);
    expect(screen.queryByText("Not opened for 14 days") !== null).toBe(marked);
  });

  it("says who came and what it cost this month, and nothing when the month is not given", () => {
    const { rerender } = render(<ThisMonth usage={usage("2026-12", "4.2000")} />);
    expect(screen.getByText("3 came")).toBeTruthy();
    expect(screen.getByText("€4.20")).toBeTruthy();
    rerender(<ThisMonth usage={undefined} />);
    expect(screen.queryByText(/came/)).toBeNull();
    expect(screen.queryByText("€0.00")).toBeNull();
  });
});

describe("the customer's page", () => {
  it("shows the month's figures, as of when, and each month before it", () => {
    render(
      <UsageCard
        installation={customer({ usage: usage("2026-12", "4.2000"), usage_history: [usage("2026-11", "8.4000")] })}
      />,
    );
    expect(screen.getByText(/December 2026, so far/)).toBeTruthy();
    expect(screen.getByText("Agent run minutes").nextSibling?.textContent).toBe("34");
    expect(screen.getByText(/a person 3, a phone 6/)).toBeTruthy();
    const november = screen.getByRole("row", { name: /November 2026/ });
    expect(november.textContent).toContain("€8.40");
    // The dearest month fills the bar, the other is in proportion.
    const bars = [...document.querySelectorAll<HTMLElement>("tbody td[aria-hidden] div")].map((b) => b.style.width);
    expect(bars).toEqual(["100%", "50%"]);
  });

  it("is absent when the server gives no figures", () => {
    render(<UsageCard installation={customer()} />);
    expect(screen.queryByTestId("apps-usage")).toBeNull();
  });
});

describe("the CSV of a month", () => {
  it("asks for the last finished month unless another is chosen", async () => {
    vi.mocked(orgAppApi.usage).mockResolvedValue(new Blob(["x"]));
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<UsageDownload org="acme" />);
    const now = new Date();
    const last = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1)).toISOString().slice(0, 7);
    fireEvent.click(screen.getByRole("button", { name: "Download the month (CSV)" }));
    await waitFor(() => expect(orgAppApi.usage).toHaveBeenCalledWith("acme", last));
    fireEvent.change(screen.getByLabelText("Month of the CSV"), { target: { value: "2026-01" } });
    fireEvent.click(screen.getByRole("button", { name: "Download the month (CSV)" }));
    await waitFor(() => expect(orgAppApi.usage).toHaveBeenLastCalledWith("acme", "2026-01"));
  });
});
