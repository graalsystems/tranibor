import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DataRetentionPage from "@/app/admin/data-retention/page";
import { api } from "@/lib/api";
import { actionLabel, targetHref } from "@/lib/audit";
import { tl } from "@/lib/i18n";

/** The data retention page (ADR 0358): what grows, its rule and its last pass; and how a run's audit entry reads. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, dataRetention: vi.fn() } };
});

describe("the data retention page", () => {
  beforeEach(() => {
    vi.mocked(api.dataRetention).mockResolvedValue({
      items: [
        { kind: "run_detail", days: 90, min_days: 30, size_bytes: 2 * 1024 * 1024, rows: 1234, oldest: "2026-09-01T08:00:00Z", last_pass_at: "2026-12-20T03:00:00Z", last_deleted: 7, last_failed: false },
        { kind: "events", days: 0, min_days: 30, size_bytes: null, rows: null, oldest: null, last_pass_at: null, last_deleted: null, last_failed: false },
      ],
      compaction: { enabled: false, after_hours: 24, last_pass_at: null, last_deleted: null, last_failed: false },
    });
  });

  it("says what is kept for how long, and what the last pass removed", async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DataRetentionPage />
      </QueryClientProvider>,
    );
    const detail = await screen.findByTestId("retention-run_detail");
    expect(detail).toHaveTextContent("Run detail");
    expect(detail).toHaveTextContent("2 Mi");
    expect(detail).toHaveTextContent("90 days");
    expect(detail).toHaveTextContent("7 rows removed");
    const events = screen.getByTestId("retention-events");
    expect(events).toHaveTextContent("For ever");
    expect(events).toHaveTextContent("No pass yet");
    expect(screen.getByText("Compaction of ended runs' detail is off.")).toBeInTheDocument();
  });

  it("scrolls its table from the keyboard when the screen is narrower than it", async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DataRetentionPage />
      </QueryClientProvider>,
    );
    const table = await screen.findByRole("table", { name: "Data retention" });
    expect(table.parentElement).toHaveAttribute("tabindex", "0");
  });

  it("names a run's audit entry and links to the run", () => {
    expect(actionLabel(tl, "run.finish")).toBe("Work and runs · Finish");
    const entry = { org: "acme", target_type: "run", target_id: "run-1", payload: { project: "billing" } };
    expect(targetHref(entry, "acme")).toBe("/p/billing/runs/run-1");
    expect(targetHref({ ...entry, payload: {} }, "acme")).toBeNull();
  });
});
