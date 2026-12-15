import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import TrainsPage from "@/app/p/[slug]/trains/page";
import { api } from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const reel = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...reel,
    api: {
      ...reel.api,
      policy: vi.fn(),
      train: vi.fn((_slug: string, env: string) =>
        Promise.resolve({ env, status: "collecting", batch_size: 0, pending_items: [], frozen: false, window_open: true }),
      ),
      releases: vi.fn(() => Promise.resolve({ items: [], meta: { has_more: false } })),
      approveRelease: vi.fn(),
    },
  };
});

function policyWith(releaseTrain: Record<string, object> | undefined) {
  return { name: "p", version: 1, yaml: "", is_active: true, json: releaseTrain ? { delivery: { release_train: releaseTrain } } : {} };
}

async function renderPage() {
  document.body.innerHTML = "";
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    render(
      <QueryClientProvider client={client}>
        <Suspense fallback="…">
          <TrainsPage params={Promise.resolve({ slug: "billing-api" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
}

describe("the trains page lists the environments of the policy (S26-05)", () => {
  beforeEach(() => vi.mocked(api.train).mockClear());

  it("a policy with prod only shows one train", async () => {
    vi.mocked(api.policy).mockResolvedValue(policyWith({ prod: { mode: "train" } }) as never);
    await renderPage();
    expect(await screen.findByText("Environment prod")).toBeInTheDocument();
    expect(screen.queryByText("Environment staging")).toBeNull();
    expect(vi.mocked(api.train).mock.calls.map((call) => call[1])).toEqual(["prod"]);
  });

  it("follows the policy's environments and order, dev included", async () => {
    vi.mocked(api.policy).mockResolvedValue(
      policyWith({ dev: { mode: "auto_sync" }, qa: { mode: "train" }, prod: { mode: "train" } }) as never,
    );
    await renderPage();
    await screen.findByText("Environment prod");
    const titles = screen.getAllByText(/^Environment /).map((node) => node.textContent);
    expect(titles).toEqual(["Environment dev", "Environment qa", "Environment prod"]);
  });

  it("says that trains are deprecated, and what replaces them (ADR 0302)", async () => {
    vi.mocked(api.policy).mockResolvedValue(policyWith({ prod: { mode: "train" } }) as never);
    await renderPage();
    expect(await screen.findByText(/Release trains are deprecated/)).toBeInTheDocument();
    expect(screen.getByTestId("trains-deprecated")).toHaveAttribute("href", expect.stringContaining("use/workflows"));
  });

  it("a policy without release_train says so, and asks for no train", async () => {
    vi.mocked(api.policy).mockResolvedValue(policyWith(undefined) as never);
    await renderPage();
    expect(await screen.findByText("No release train")).toBeInTheDocument();
    expect(api.train).not.toHaveBeenCalled();
  });
});

/** The batch history is the console's table (rule A, ADR 0265, OR-1204A-project-trains). */
describe("the batch history", () => {
  const release = (id: string, batch: number, status: string, keys: string[]) => ({
    id,
    project_slug: "billing-api",
    env: "prod",
    batch_no: batch,
    status,
    items: keys.map((key) => ({ work_item_key: key, sha: "abc", title: `Title of ${key}` })),
    started_at: "2026-12-01T10:00:00Z",
    ended_at: status === "done" ? "2026-12-01T10:30:00Z" : null,
    verdict: {},
  });

  beforeEach(() => {
    vi.mocked(api.policy).mockResolvedValue(policyWith(undefined) as never);
    vi.mocked(api.releases).mockReset();
    vi.mocked(api.releases)
      .mockResolvedValueOnce({
        items: [release("r1", 1, "done", ["BIL-1"]), release("r2", 2, "awaiting_approval", ["BIL-2", "BIL-3"])],
        meta: { has_more: true, next_cursor: "c1" },
      } as never)
      .mockResolvedValueOnce({
        items: [release("r3", 3, "awaiting_approval", ["BIL-4"])],
        meta: { has_more: false },
      } as never);
  });

  it("reads every page, newest batch first, its duration, and finds a batch by a ticket", async () => {
    await renderPage();
    await screen.findByText("R-3");
    expect(vi.mocked(api.releases).mock.calls[1]?.[2]).toMatchObject({ cursor: "c1" });
    const rows = within(screen.getAllByRole("rowgroup")[1]!).getAllByRole("row");
    expect(rows.map((r) => within(r).getByText(/^R-\d$/).textContent)).toEqual(["R-3", "R-2", "R-1"]);
    expect(screen.getByText("30 min")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "BIL-3" } });
    expect(screen.queryByText("R-1")).toBeNull();
    expect(screen.getByText("R-2")).toBeInTheDocument();
  });

  it("approves the ticked waiting batches once confirmed, and refuses a finished one", async () => {
    vi.mocked(api.approveRelease).mockResolvedValue({} as never);
    await renderPage();
    await screen.findByText("R-3");
    const tick = (batch: string) =>
      fireEvent.click(within(screen.getByText(batch).closest("tr")!).getByRole("checkbox"));
    tick("R-1");
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    tick("R-1");
    tick("R-2");
    tick("R-3");
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(api.approveRelease).not.toHaveBeenCalled();
    expect(screen.getByText(/Approve these 2 batch\(es\)\?/)).toBeInTheDocument();
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(api.approveRelease).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.approveRelease).mock.calls.map((c) => c[0]).sort()).toEqual(["r2", "r3"]);
    expect(await screen.findByTestId("releases-outcome")).toHaveTextContent("Done for 2.");
  });
});
