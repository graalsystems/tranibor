import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CapacityCard, isStale, runStorageClasses, waitedSeconds } from "@/components/admin/capacity-card";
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
      quotas: [
        {
          name: "tenant-quota",
          hard: { "requests.cpu": "32", "requests.memory": "40Gi", "count/services.loadbalancers": "0" },
          used: { "requests.cpu": "4700m", "count/services.loadbalancers": "0" },
        },
        {
          name: "storage-class-quota",
          hard: {
            "csi-rbd-sc.storageclass.storage.k8s.io/requests.storage": "300Gi",
            "csi-rbd-sc.storageclass.storage.k8s.io/persistentvolumeclaims": "57",
            "local-path.storageclass.storage.k8s.io/persistentvolumeclaims": "3",
          },
          used: {
            "csi-rbd-sc.storageclass.storage.k8s.io/requests.storage": "10Gi",
            "csi-rbd-sc.storageclass.storage.k8s.io/persistentvolumeclaims": "57",
            "local-path.storageclass.storage.k8s.io/persistentvolumeclaims": "3",
          },
        },
      ],
      usage: { pods: 4, cpu: "2514m", memory: "2600652Ki" },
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
    // The executor and its figures as a person reads them: no raw quantity, no namespace in the text.
    expect(within(settings).getByRole("heading", { name: /Agent sandboxes/ })).toBeInTheDocument();
    expect(within(settings).queryByText("tranibor")).toBeNull();
    expect(within(settings).getByText("container, gvisor")).toBeInTheDocument();
    expect(within(settings).getByText("2 ready of 2")).toBeInTheDocument();
    expect(within(settings).queryByText("stale")).toBeNull();
    expect(within(settings).queryByText(/2514m|2600652Ki|1150m/)).toBeNull();
    const containers = within(settings).getByTestId("capacity-containers");
    const cells = [...within(containers).getByText("egress-gate").closest("tr")!.cells].map((cell) => cell.textContent);
    expect(cells).toEqual(["egress-gate (sidecar)", "0.05 core", "0.5 core", "64 Mi", "256 Mi"]);
    expect(screen.getByRole("link", { name: "Capacity dashboard" })).toHaveAttribute(
      "href",
      "https://grafana.example/d/tranibor-capacity",
    );
  });

  it("groups the figures by resource: the namespace's quota, one run, all the runs", async () => {
    vi.mocked(api.platformCapacity).mockResolvedValue(platform);
    show();
    const cpu = within(await screen.findByTestId("capacity-resource-cpu"));
    expect(cpu.getByRole("meter", { name: "CPU reserved" })).toHaveAttribute("aria-valuenow", "15");
    expect(cpu.getByText("4.7 of 32 cores")).toBeInTheDocument();
    expect(cpu.getByText("1.2 cores")).toBeInTheDocument();
    expect(cpu.getByText("3.5 cores")).toBeInTheDocument();
    expect(cpu.getByText("2.5 cores")).toBeInTheDocument();
    expect(cpu.queryByText(/Gi/)).toBeNull();
    const memory = within(screen.getByTestId("capacity-resource-memory"));
    expect(memory.getByRole("meter", { name: "Memory reserved" })).toHaveAttribute("aria-valuenow", "0");
    expect(memory.getByText("0 B of 40 Gi")).toBeInTheDocument();
    expect(memory.getByText("1.3 Gi")).toBeInTheDocument();
    expect(memory.getByText("2.5 Gi")).toBeInTheDocument();
    expect(memory.queryByText(/core/)).toBeNull();
    const storage = within(screen.getByTestId("capacity-resource-storage"));
    expect(storage.getByText("5 Gi on csi-rbd-sc")).toBeInTheDocument();
    expect(storage.getByText("10 Gi of 300 Gi")).toBeInTheDocument();
    // A quota that forbids load balancers and holds none says nothing worth watching.
    expect(screen.queryByTestId("capacity-resource-other")).toBeNull();
  });

  it("raises a full quota only where the runs claim their volumes", async () => {
    vi.mocked(api.platformCapacity).mockResolvedValue(platform);
    show();
    const storage = within(await screen.findByTestId("capacity-resource-storage"));
    const runs = storage.getByRole("meter", { name: "Volumes on csi-rbd-sc" });
    expect(runs).toHaveAttribute("aria-valuenow", "100");
    expect(runs.firstElementChild).toHaveClass("bg-failed");
    const others = storage.getByRole("meter", { name: "Volumes on local-path" });
    expect(others).toHaveAttribute("aria-valuenow", "100");
    expect(others.firstElementChild).not.toHaveClass("bg-failed");
    expect(storage.getAllByText(/No run writes here/)).toHaveLength(1);
  });

  it("does not guess which class the runs write to", async () => {
    const report = platform.executors![0]!;
    const byDefault = { ...report, shape: { ...report.shape!, volumes: [{ name: "workspace", kind: "workspace" as const, size: "5Gi" }] } };
    vi.mocked(api.platformCapacity).mockResolvedValue({ ...platform, executors: [byDefault] });
    show();
    const storage = within(await screen.findByTestId("capacity-resource-storage"));
    expect(storage.queryByText(/No run writes here/)).toBeNull();
    expect(storage.getByRole("meter", { name: "Volumes on local-path" }).firstElementChild).toHaveClass("bg-failed");
    expect(runStorageClasses([{ ...report, shape: null }], report.namespace)).toBeNull();
    // Another executor of the same namespace claims none: the first one's class stays the runs'.
    const jobs = { ...report, executor: "k8s_job", shape: { ...report.shape!, volumes: [] } };
    expect(runStorageClasses([jobs, report], report.namespace)).toEqual(new Set(["csi-rbd-sc"]));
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
    expect(screen.queryByRole("link", { name: "Capacity dashboard" })).toBeNull();
    expect(within(screen.getByTestId("capacity-acme-orion")).getByText("1")).toBeInTheDocument();
  });

  it("says how many of a project's waiting runs its organisation's limit holds back", async () => {
    const [atlas, orion] = platform.projects!;
    vi.mocked(api.platformCapacity).mockResolvedValue({
      ...platform,
      projects: [{ ...atlas!, queued: 3, queued_by_organisation_limit: 2 }, orion!],
    });
    show();
    const line = await screen.findByTestId("capacity-acme-atlas");
    expect(within(line).getByText("2 at the organisation's limit")).toBeInTheDocument();
    expect(within(screen.getByTestId("capacity-acme-orion")).queryByText(/organisation's limit/)).toBeNull();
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
