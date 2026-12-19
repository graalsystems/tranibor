// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectRunsPage from "@/app/p/[slug]/runs/page";
import { ActivityView } from "@/components/activity/activity-view";
import { QueuedReason } from "@/components/queued-reason";
import { api, ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";

/**
 * A queued run says why it waits (finding #3299): six runs stayed "Queued" for hours and nothing in the
 * console said that the namespace's slots were taken.
 */
const WHY =
  "waiting for a slot (3 of 3 runner slots taken in the namespace; 2 queued before it)";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/p/acme-app/runs",
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return {
    ...real,
    assistantsApi: { ...real.assistantsApi, installations: vi.fn() },
  };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projectRuns: vi.fn(),
      cancelRun: vi.fn(),
      activity: vi.fn(),
      agents: vi.fn(),
      runEvents: vi.fn(),
    },
  };
});

async function show(node: ReactNode) {
  document.body.innerHTML = "";
  await act(async () => {
    render(
      <QueryClientProvider
        client={
          new QueryClient({ defaultOptions: { queries: { retry: false } } })
        }
      >
        <Suspense fallback="…">{node}</Suspense>
      </QueryClientProvider>,
    );
  });
}

const run = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  status: "running",
  stage_role: "implement",
  attempt: 1,
  cost_usd: 0,
  started_at: "2026-12-01T10:00:00Z",
  work_item_id: `item-${id}`,
  work_item_key: `APP-${id}`,
  work_item_title: `Title of ${id}`,
  project_slug: "acme-app",
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.agents).mockResolvedValue([] as never);
  vi.mocked(api.runEvents).mockResolvedValue([]);
  vi.mocked(assistantsApi.installations).mockRejectedValue(
    new ApiError(403, { title: "Forbidden" }),
  );
});

describe("why a queued run waits", () => {
  it("shows the reason next to a queued run and nothing for any other status", () => {
    render(
      <>
        <QueuedReason status="queued" reason={WHY} />
        <QueuedReason status="running" reason="a stale message" />
        <QueuedReason status="queued" reason={null} />
      </>,
    );
    expect(screen.getAllByTestId("queued-reason")).toHaveLength(1);
    expect(screen.getByTestId("queued-reason")).toHaveTextContent(WHY);
  });

  it("is shown on the runs page beside Queued", async () => {
    vi.mocked(api.projectRuns).mockResolvedValue({
      items: [run("r1", { status: "queued", queued_reason: WHY }), run("r2")],
      meta: { has_more: false },
    } as never);
    await show(
      <ProjectRunsPage params={Promise.resolve({ slug: "acme-app" })} />,
    );
    const waiting = (await screen.findByText("APP-r1")).closest("tr")!;
    expect(waiting).toHaveTextContent("Queued");
    expect(waiting).toHaveTextContent(WHY);
    expect(screen.getByText("APP-r2").closest("tr")).not.toHaveTextContent(
      "waiting for a slot",
    );
  });

  it("is shown in the activity list beside a queued run", async () => {
    vi.mocked(api.activity).mockResolvedValue({
      in_flight: [
        {
          kind: "run",
          id: "r-wait",
          status: "queued",
          started_at: "2026-12-01T10:00:00Z",
          can_stop: true,
          queued_reason: WHY,
        },
      ],
      finished: [],
    } as never);
    await show(<ActivityView org="acme" project="acme-app" />);
    expect(await screen.findByTestId("queued-reason")).toHaveTextContent(WHY);
  });
});
