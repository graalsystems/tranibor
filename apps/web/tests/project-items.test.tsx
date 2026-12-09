// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectItemsPage from "@/app/p/[slug]/items/page";
import NewWorkItemPage from "@/app/p/[slug]/items/new/page";
import { api } from "@/lib/api";

/** A project's work items as the console's table (rule A, ADR 0265, OR-1204A-project-items). */
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => "/p/acme-app/items",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: [{ slug: "acme", currency: "EUR" }], me: null }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      workItems: vi.fn(),
      action: vi.fn(),
      stopWorkItem: vi.fn(),
      workflows: vi.fn().mockResolvedValue([
        { name: "hotfix", version: 1, is_default: false },
        { name: "delivery", version: 3, is_default: true },
      ]),
      connectors: vi.fn().mockResolvedValue([]),
      createWorkItem: vi.fn(),
    },
  };
});

const item = (key: string, over: Record<string, unknown> = {}) => ({
  id: `id-${key}`,
  project_slug: "acme-app",
  tracker_key: key,
  title: `Title of ${key}`,
  state: "ready",
  state_display: "Ready",
  workflow_name: "delivery",
  workflow_version: 3,
  totals: { runs: 2, duration_s: 600, cost_usd: 1.5 },
  created_at: "2026-12-01T10:00:00Z",
  ...over,
});

function wrap(children: React.ReactNode) {
  return (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>{children}</Suspense>
    </QueryClientProvider>
  );
}
const params = Promise.resolve({ slug: "acme-app" });
const rowOf = (key: string) => screen.getByText(key).closest("tr")!;

beforeEach(() => {
  push.mockReset();
  vi.mocked(api.workItems).mockReset();
  vi.mocked(api.action).mockReset();
  vi.mocked(api.stopWorkItem).mockReset();
});

describe("the work items list", () => {
  it("shows each work item's key, title, workflow, state, runs, duration and cost, and opens it", async () => {
    vi.mocked(api.workItems).mockResolvedValue({
      items: [item("APP-1"), item("APP-2", { paused: true, state_display: "In review" })],
      meta: { has_more: false },
    } as never);
    await act(async () => {
      render(wrap(<ProjectItemsPage params={params} />));
    });
    await screen.findByText("APP-1");
    expect(rowOf("APP-1")).toHaveTextContent("Title of APP-1");
    expect(rowOf("APP-1")).toHaveTextContent("delivery");
    expect(rowOf("APP-1")).toHaveTextContent("10 min");
    expect(rowOf("APP-1")).toHaveTextContent("$1.50");
    expect(rowOf("APP-2")).toHaveTextContent("In reviewPaused");
    expect(screen.getByRole("link", { name: "APP-1" })).toHaveAttribute("href", "/p/acme-app/items/id-APP-1");
    expect(screen.getByRole("link", { name: "New work item" })).toHaveAttribute("href", "/p/acme-app/items/new");
    expect(screen.getByRole("link", { name: "Board" })).toHaveAttribute("href", "/p/acme-app/board");
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "review" } });
    expect(screen.queryByText("APP-1")).toBeNull();
  });

  it("asks the API for the caller's own work items", async () => {
    vi.mocked(api.workItems).mockResolvedValue({ items: [item("APP-1")], meta: { has_more: false } } as never);
    await act(async () => {
      render(wrap(<ProjectItemsPage params={params} />));
    });
    await screen.findByText("APP-1");
    fireEvent.change(screen.getByLabelText("Whose work items"), { target: { value: "mine" } });
    await waitFor(() =>
      expect(api.workItems).toHaveBeenLastCalledWith("acme-app", expect.objectContaining({ responsible: "me" })),
    );
  });

  it("keeps the API's paging: Next on the last page reads the next thousand from the cursor", async () => {
    const first = Array.from({ length: 1000 }, (_, i) => item(`APP-${String(i).padStart(4, "0")}`));
    vi.mocked(api.workItems).mockImplementation(async (_slug, query) => {
      if (query?.cursor === "c1000") return { items: [item("APP-LAST")], meta: { has_more: false } } as never;
      const start = query?.cursor ? Number(query.cursor.slice(1)) : 0;
      const page = first.slice(start, start + 200);
      const end = start + 200;
      return { items: page, meta: { has_more: true, next_cursor: `c${end}` } } as never;
    });
    await act(async () => {
      render(wrap(<ProjectItemsPage params={params} />));
    });
    await screen.findByText("1–25 of 1000+");
    expect(vi.mocked(api.workItems).mock.calls).toHaveLength(5);
    for (let page = 1; page < 40; page += 1) fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(api.workItems).toHaveBeenLastCalledWith("acme-app", expect.objectContaining({ cursor: "c1000" })),
    );
    expect(await screen.findByText("APP-LAST")).toBeInTheDocument();
  });

  it("stops the ticked work items with a reason once confirmed, and refuses an ended one", async () => {
    vi.mocked(api.workItems).mockResolvedValue({
      items: [item("APP-1"), item("APP-2"), item("APP-3", { state_outcome: "success", closed_at: "2026-12-02T10:00:00Z" })],
      meta: { has_more: false },
    } as never);
    vi.mocked(api.stopWorkItem).mockResolvedValueOnce({}).mockRejectedValueOnce(new Error("needs the developer role"));
    await act(async () => {
      render(wrap(<ProjectItemsPage params={params} />));
    });
    await screen.findByText("APP-1");
    const tick = (key: string) => fireEvent.click(within(rowOf(key)).getByRole("checkbox"));
    tick("APP-3");
    expect(screen.getByRole("button", { name: "Stop" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Pause" })).toBeDisabled();
    tick("APP-3");
    tick("APP-1");
    tick("APP-2");
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    const confirmation = screen.getByTestId("confirmation");
    expect(confirmation).toHaveTextContent("Stop these 2 work item(s): APP-1, APP-2?");
    const stop = within(confirmation).getByRole("button", { name: "Stop" });
    expect(stop).toBeDisabled();
    fireEvent.change(within(confirmation).getByLabelText(/Why/), { target: { value: "filed twice" } });
    fireEvent.click(stop);
    await waitFor(() => expect(api.stopWorkItem).toHaveBeenCalledTimes(2));
    expect(api.stopWorkItem).toHaveBeenCalledWith("id-APP-1", "filed twice");
    const outcome = await screen.findByTestId("work-items-outcome");
    expect(outcome).toHaveTextContent("Done for 1.");
    expect(outcome).toHaveTextContent("APP-2: needs the developer role");
  });

  it("pauses and resumes the ticked ones, each where it applies", async () => {
    vi.mocked(api.workItems).mockResolvedValue({
      items: [item("APP-1"), item("APP-2", { paused: true })],
      meta: { has_more: false },
    } as never);
    vi.mocked(api.action).mockResolvedValue({});
    await act(async () => {
      render(wrap(<ProjectItemsPage params={params} />));
    });
    await screen.findByText("APP-1");
    fireEvent.click(within(rowOf("APP-2")).getByRole("checkbox"));
    expect(screen.getByRole("button", { name: "Pause" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(api.action).toHaveBeenCalledWith("id-APP-2", "resume"));
  });
});

describe("the page that files a work item", () => {
  it("offers the default workflow first, files the work item, then opens it", async () => {
    vi.mocked(api.createWorkItem).mockResolvedValue(item("APP-9") as never);
    await act(async () => {
      render(wrap(<NewWorkItemPage params={params} />));
    });
    const workflow = await screen.findByLabelText("Workflow");
    expect((workflow as HTMLSelectElement).value).toBe("delivery");
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Fix the login" } });
    fireEvent.click(screen.getByRole("button", { name: /Create/ }));
    await waitFor(() => expect(api.createWorkItem).toHaveBeenCalled());
    expect(vi.mocked(api.createWorkItem).mock.calls[0]?.[0]).toBe("acme-app");
    await waitFor(() => expect(push).toHaveBeenCalledWith("/p/acme-app/items/id-APP-9"));
  });
});
