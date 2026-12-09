// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectRunsPage from "@/app/p/[slug]/runs/page";
import { api } from "@/lib/api";

/** A project's runs as the console's table (rule A, ADR 0265, OR-1204A-project-runs). */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/p/acme-app/runs",
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, projectRuns: vi.fn(), cancelRun: vi.fn() } };
});

const run = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  status: "succeeded",
  stage_role: "implement",
  attempt: 1,
  model: "acme/model-large",
  cost_usd: 0.75,
  started_at: "2026-12-01T10:00:00Z",
  ended_at: "2026-12-01T10:05:00Z",
  work_item_id: `item-${id}`,
  work_item_key: `APP-${id}`,
  work_item_title: `Title of ${id}`,
  project_slug: "acme-app",
  agent_slug: "developer",
  agent_version: 3,
  ...over,
});

async function page() {
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback={null}>
          <ProjectRunsPage params={Promise.resolve({ slug: "acme-app" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
}
const rowOf = (key: string) => screen.getByText(key).closest("tr")!;

beforeEach(() => {
  vi.mocked(api.projectRuns).mockReset();
  vi.mocked(api.cancelRun).mockReset();
});

describe("a project's runs", () => {
  it("shows each run's work item, step, agent, status, duration, cost and model, and opens it", async () => {
    vi.mocked(api.projectRuns).mockResolvedValue({
      items: [run("r1"), run("r2", { status: "failed", attempt: 2, stage_role: "review" })],
      meta: { has_more: false },
    } as never);
    await page();
    await screen.findByText("APP-r1");
    expect(api.projectRuns).toHaveBeenCalledWith("acme-app", expect.objectContaining({ limit: 200 }));
    expect(rowOf("APP-r1")).toHaveTextContent("Title of r1");
    expect(rowOf("APP-r1")).toHaveTextContent("developer v3");
    expect(rowOf("APP-r1")).toHaveTextContent("5 min");
    expect(rowOf("APP-r1")).toHaveTextContent("$0.75");
    expect(rowOf("APP-r1")).toHaveTextContent("acme/model-large");
    expect(rowOf("APP-r2")).toHaveTextContent("reviewattempt 2");
    expect(screen.getByRole("link", { name: "r1" })).toHaveAttribute("href", "/p/acme-app/runs/r1");
    expect(screen.getByRole("link", { name: "APP-r1" })).toHaveAttribute("href", "/p/acme-app/items/item-r1");
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "review" } });
    expect(screen.queryByText("APP-r1")).toBeNull();
  });

  it("asks the API for one status, and follows its cursor on Next", async () => {
    const first = Array.from({ length: 200 }, (_, i) => run(`a${String(i).padStart(3, "0")}`));
    vi.mocked(api.projectRuns).mockImplementation(async (_slug, query) =>
      query?.cursor === "c1"
        ? ({ items: [run("last")], meta: { has_more: false } } as never)
        : ({ items: first, meta: { has_more: true, next_cursor: "c1" } } as never),
    );
    await page();
    await screen.findByText("1–25 of 200+");
    for (let p = 1; p < 8; p += 1) fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(api.projectRuns).toHaveBeenLastCalledWith("acme-app", expect.objectContaining({ cursor: "c1" })),
    );
    expect(await screen.findByText("APP-last")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "failed" } });
    await waitFor(() =>
      expect(api.projectRuns).toHaveBeenLastCalledWith("acme-app", expect.objectContaining({ status: "failed" })),
    );
  });

  it("stops the ticked runs in flight with a reason once confirmed, and refuses a finished one", async () => {
    vi.mocked(api.projectRuns).mockResolvedValue({
      items: [run("r1", { status: "running", ended_at: null }), run("r2", { status: "queued" }), run("r3")],
      meta: { has_more: false },
    } as never);
    vi.mocked(api.cancelRun).mockResolvedValueOnce({} as never).mockRejectedValueOnce(new Error("already ended"));
    await page();
    await screen.findByText("APP-r1");
    const tick = (key: string) => fireEvent.click(within(rowOf(key)).getByRole("checkbox"));
    tick("APP-r3");
    expect(screen.getByRole("button", { name: "Stop" })).toBeDisabled();
    tick("APP-r3");
    tick("APP-r1");
    tick("APP-r2");
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    const confirmation = screen.getByTestId("confirmation");
    expect(confirmation).toHaveTextContent("Stop these 2 run(s) now: APP-r1 · implement, APP-r2 · implement?");
    fireEvent.change(within(confirmation).getByLabelText(/Why/), { target: { value: "wrong branch" } });
    fireEvent.click(within(confirmation).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(api.cancelRun).toHaveBeenCalledTimes(2));
    expect(api.cancelRun).toHaveBeenCalledWith("r1", "wrong branch");
    const outcome = await screen.findByTestId("project-runs-outcome");
    expect(outcome).toHaveTextContent("Done for 1.");
    expect(outcome).toHaveTextContent("APP-r2 · implement: already ended");
  });
});
