import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CapacityCard, isStale, waitedSeconds } from "@/components/admin/capacity-card";
import { api } from "@/lib/api";
import type { PlatformCapacity } from "@/lib/types";

/** The capacity card of the Platform page (ADR 0340): the occupation for every administrator, the settings for the platform's. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, platformCapacity: vi.fn() } };
});

const READ_AT = "2026-12-20T12:00:00Z";

const platform: PlatformCapacity = {
  scope: "platform",
  read_at: READ_AT,
  report_every_s: 300,
  agents_running: 9,
  jobs_running: 1,
  queued: 3,
  oldest_queued_at: "2026-12-20T11:48:00Z",
  projects: [
    { org: "acme", project: "atlas", agents_running: 8, jobs_running: 1, queued: 3, oldest_queued_at: "2026-12-20T11:48:00Z" },
    { org: "acme", project: "orion", agents_running: 1 },
  ],
  executors: [
    {
      executor: "agent_sandbox",
      namespace: "tranibor",
      max_active: 20,
      max_active_jobs: 4,
      max_active_per_project: 8,
      agent_isolation: "container",
      reported_at: "2026-12-20T11:58:00Z",
      warm_pool: { name: "tranibor-runner", desired: 2, ready: 2 },
      shape: {
        runtime_class: "gvisor",
        requests: { cpu: "1150m", memory: "1344Mi" },
        limits: { cpu: "3500m", memory: "3840Mi" },
        containers: [
          { name: "egress-gate", role: "sidecar", requests: { cpu: "50m", memory: "64Mi" }, limits: { cpu: "500m", memory: "256Mi" } },
          { name: "agent", requests: { cpu: "1", memory: "1Gi" }, limits: { cpu: "2", memory: "3Gi" } },
        ],
        volumes: [
          { name: "workspace", kind: "workspace", size: "5Gi", storage_class: "csi-rbd-sc" },
          { name: "exchange", kind: "scratch", size: "4Gi" },
        ],
      },
      quotas: [{ name: "tenant-quota", hard: { "requests.cpu": "32", "requests.memory": "40Gi" }, used: { "requests.cpu": "4700m" } }],
      usage: { pods: 7, cpu: "3250m", memory: "6Gi" },
      gaps: [],
    },
  ],
  dashboard_url: "https://grafana.example/d/tranibor-capacity",
};

function show() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <CapacityCard />
    </QueryClientProvider>,
  );
}

describe("the capacity card", () => {
  beforeEach(() => vi.mocked(api.platformCapacity).mockReset());

  it("shows the platform's administrator the slots against their caps, the wait and the executor's settings", async () => {
    vi.mocked(api.platformCapacity).mockResolvedValue(platform);
    show();
    const totals = await screen.findByTestId("capacity-totals");
    expect(within(totals).getByText("9 / 20")).toBeInTheDocument();
    expect(within(totals).getByText("1 / 4")).toBeInTheDocument();
    expect(within(totals).getByText("3")).toBeInTheDocument();
    expect(within(totals).getByText("12 min")).toBeInTheDocument();
    const atlas = screen.getByTestId("capacity-acme-atlas");
    expect(within(atlas).getByText("8 / 8")).toBeInTheDocument();
    expect(within(atlas).getByText("at its share")).toBeInTheDocument();
    expect(within(screen.getByTestId("capacity-acme-orion")).queryByText("at its share")).toBeNull();
    const settings = screen.getByTestId("capacity-executor-agent_sandbox");
    expect(within(settings).getByText("gvisor")).toBeInTheDocument();
    expect(within(settings).getByText("2 ready of 2")).toBeInTheDocument();
    expect(within(settings).getByText("1150m cpu, 1344Mi memory")).toBeInTheDocument();
    expect(within(settings).getByText(/Workspace workspace: 5Gi on csi-rbd-sc/)).toBeInTheDocument();
    expect(within(settings).getByText(/Scratch space exchange: 4Gi/)).toBeInTheDocument();
    expect(within(settings).queryByText("stale")).toBeNull();
    expect(within(settings).getByText("3250m CPU, 6Gi over 7 pods")).toBeInTheDocument();
    const quotas = within(settings).getByTestId("capacity-quotas");
    expect(within(quotas).getByText("requests.cpu 4700m / 32, requests.memory 0 / 40Gi")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the capacity dashboard" })).toHaveAttribute(
      "href",
      "https://grafana.example/d/tranibor-capacity",
    );
  });

  it("shows an organisation's administrator their projects' occupation and nothing of the settings", async () => {
    vi.mocked(api.platformCapacity).mockResolvedValue({
      ...platform,
      scope: "organisations",
      executors: [],
      dashboard_url: null,
      projects: [platform.projects![1]!],
    });
    show();
    const totals = await screen.findByTestId("capacity-totals");
    expect(within(totals).getByText("9")).toBeInTheDocument();
    expect(screen.getByText(/The instance's settings are for the platform administrator/)).toBeInTheDocument();
    expect(screen.queryByTestId("capacity-executor-agent_sandbox")).toBeNull();
    expect(screen.queryByText(/No executor has reported/)).toBeNull();
    expect(screen.queryByRole("link", { name: "Open the capacity dashboard" })).toBeNull();
    expect(within(screen.getByTestId("capacity-acme-orion")).getByText("1")).toBeInTheDocument();
  });

  it("says when no executor has reported, and when a report is stale", async () => {
    vi.mocked(api.platformCapacity).mockResolvedValue({ ...platform, executors: [] });
    show();
    expect(await screen.findByText(/No executor has reported its settings yet/)).toBeInTheDocument();
    const report = platform.executors![0]!;
    expect(isStale(report, platform)).toBe(false);
    expect(isStale({ ...report, reported_at: "2026-12-20T11:40:00Z" }, platform)).toBe(true);
    expect(isStale({ ...report, reported_at: null }, platform)).toBe(true);
    expect(waitedSeconds(null, READ_AT)).toBeNull();
  });

  it("says that nothing runs and nothing waits", async () => {
    vi.mocked(api.platformCapacity).mockResolvedValue({ ...platform, projects: [], agents_running: 0, jobs_running: 0, queued: 0, oldest_queued_at: null });
    show();
    expect(await screen.findByText("No run holds a slot or waits for one.")).toBeInTheDocument();
  });

  it("names the executor's gaps", async () => {
    vi.mocked(api.platformCapacity).mockResolvedValue({
      ...platform,
      executors: [{ ...platform.executors![0]!, shape: null, warm_pool: null, gaps: ["warm pool tranibor-runner: 403"] }],
    });
    show();
    expect(await screen.findByText("warm pool tranibor-runner: 403")).toBeInTheDocument();
  });
});
