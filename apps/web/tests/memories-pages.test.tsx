import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, act } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import MemoriesPage from "@/app/memories/page";
import MemoryPage from "@/app/memories/[slug]/page";
import NewMemoryPage from "@/app/memories/new/page";
import ProjectMemoryPage from "@/app/p/[slug]/memory/page";
import { api } from "@/lib/api";
import { reachLabel } from "@/lib/memories";
import type { Memory, MemoryStore, ProjectMemorySummary } from "@/lib/types";
import { pick } from "./pick";

/** The memories pages (S40-11, ADR 0075): the organisation's registry and page, and the project's selector. */
const push = vi.hoisted(() => vi.fn());
const session = vi.hoisted(() => ({
  me: { memberships: [{ org: "acme", role: "org_admin" }] } as { memberships: Array<Record<string, unknown>> },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/memories" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: session.me }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      memories: vi.fn(),
      memoriesPage: vi.fn(),
      memory: vi.fn(),
      createGlobalMemory: vi.fn(),
      updateMemory: vi.fn(),
      searchGlobalMemory: vi.fn(),
      globalMemoryPending: vi.fn(),
      decideGlobalMemory: vi.fn(),
      projects: vi.fn(),
      allProjects: vi.fn(),
      projectMemories: vi.fn(),
      createProjectMemory: vi.fn(),
      memorySearch: vi.fn(),
      memoryPending: vi.fn(),
      memoryDecide: vi.fn(),
      agents: vi.fn(),
      exportMemory: vi.fn(),
      exportGlobalMemory: vi.fn(),
      projectMemoryOverview: vi.fn(),
      projectMemoryHealth: vi.fn(),
    },
  };
});

const store = (extra: Partial<MemoryStore>): MemoryStore => ({
  slug: "security-lessons",
  display_name: "Security lessons",
  scope: "global",
  reach: "org",
  projects: [],
  status: "active",
  implicit: false,
  used_by: [],
  ...extra,
});
const SECURITY = store({ used_by: [{ agent: "architect", version: 3 }] });
const ARCH = store({ slug: "architecture-decisions", display_name: "Architecture decisions", reach: "projects", projects: ["billing-api"] });
const DECISIONS = store({ slug: "decisions", display_name: "Decisions", scope: "project", project: "billing-api", reach: null, projects: ["billing-api"] });
const proposal: Memory = { id: "g1", kind: "run_lesson", subject: "tls", content: "Pin TLS 1.2.", status: "pending", proposed_by: "r7" };

function wrap(node: React.ReactNode) {
  return (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback="…">{node}</Suspense>
    </QueryClientProvider>
  );
}
async function show(node: React.ReactNode) {
  await act(async () => {
    render(wrap(node));
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  session.me = { memberships: [{ org: "acme", role: "org_admin" }] };
  vi.mocked(api.memories).mockResolvedValue([SECURITY, ARCH]);
  vi.mocked(api.memoriesPage).mockResolvedValue({ items: [SECURITY, ARCH], meta: { has_more: false, next_cursor: null } });
  vi.mocked(api.projects).mockResolvedValue({ items: [{ slug: "billing-api", name: "Billing API" }, { slug: "checkout-web", name: "Checkout Web" }], meta: { has_more: false } } as never);
  vi.mocked(api.allProjects).mockResolvedValue([{ slug: "billing-api", name: "Billing API" }, { slug: "checkout-web", name: "Checkout Web" }] as never);
  vi.mocked(api.agents).mockResolvedValue([{ slug: "architect", display_name: "Architect" }] as never);
  vi.mocked(api.projectMemoryOverview).mockResolvedValue({ org: "acme", weeks: 4, projects: [] });
  vi.mocked(api.projectMemoryHealth).mockResolvedValue(summary({}));
});

const summary = (extra: Partial<ProjectMemorySummary>): ProjectMemorySummary => ({
  project: "billing-api",
  name: "Billing API",
  enabled: true,
  health: "ok",
  health_detail: "",
  pending: 0,
  pending_more: false,
  runs: 5,
  runs_fed: 2,
  last_fed_at: "2026-12-01T10:00:00Z",
  ...extra,
});
const PAYROLL = summary({ project: "payroll", name: undefined, enabled: false, health: "off", pending: undefined, runs: 0, runs_fed: 0, last_fed_at: undefined });

describe("the project memories on the registry (#2776)", () => {
  it("lists each project with its queue and its runs given a memory, linked to its memory page", async () => {
    vi.mocked(api.projectMemoryOverview).mockResolvedValue({
      org: "acme",
      weeks: 4,
      projects: [summary({ pending: 100, pending_more: true }), PAYROLL],
    });
    await show(<MemoriesPage />);
    const table = await screen.findByTestId("project-memories");
    expect(within(table).getByRole("link", { name: "Billing API" })).toHaveAttribute("href", "/p/billing-api/memory");
    expect(within(table).getByText("100+")).toBeInTheDocument();
    expect(within(table).getByText("2 / 5")).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: "payroll" })).toHaveAttribute("href", "/p/payroll/memory");
    expect(screen.queryByText(/does not answer/)).not.toBeInTheDocument();
  });

  it("says which projects' memory does not answer", async () => {
    vi.mocked(api.projectMemoryOverview).mockResolvedValue({
      org: "acme",
      weeks: 4,
      projects: [summary({ health: "failing", health_detail: "RuntimeError: 504", runs_fed: 0 })],
    });
    await show(<MemoriesPage />);
    const table = await screen.findByTestId("project-memories");
    expect(within(table).getByTitle("RuntimeError: 504")).toBeInTheDocument();
    expect(screen.getByText(/The memory of billing-api does not answer/)).toBeInTheDocument();
  });
});

describe("the organisation's registry (ADR 0265)", () => {
  it("lists the global memories with their reach, status and the agents that use them", async () => {
    await show(<MemoriesPage />);
    const table = await screen.findByTestId("memories");
    expect(within(table).getByRole("link", { name: /^Security lessons/ })).toHaveAttribute("href", "/memories/security-lessons");
    expect(within(table).getByText("every project")).toBeInTheDocument();
    expect(within(table).getByText("projects billing-api")).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: "architect v3" })).toHaveAttribute("href", "/agents/architect");
    expect(api.memoriesPage).toHaveBeenCalledWith("acme", { scope: "global", cursor: undefined, limit: 100 });
  });

  it("reads every page before the table, which searches what it holds", async () => {
    vi.mocked(api.memoriesPage).mockImplementation(async (_org, params) =>
      params?.cursor === "security-lessons"
        ? { items: [ARCH], meta: { has_more: false, next_cursor: null } }
        : { items: [SECURITY], meta: { has_more: true, next_cursor: "security-lessons" } },
    );
    await show(<MemoriesPage />);
    const table = await screen.findByTestId("memories");
    await waitFor(() => expect(within(table).getByRole("link", { name: /^Architecture decisions/ })).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "More" })).toBeNull();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "billing-api" } });
    await waitFor(() => expect(screen.queryByTestId("memory-security-lessons")).toBeNull());
    expect(screen.getByTestId("memory-architecture-decisions")).toBeInTheDocument();
  });

  it("archives the ticked memories once confirmed, and restores an archived one", async () => {
    vi.mocked(api.memoriesPage).mockResolvedValue({
      items: [SECURITY, { ...ARCH, status: "archived" }],
      meta: { has_more: false, next_cursor: null },
    });
    vi.mocked(api.updateMemory).mockResolvedValue(SECURITY);
    await show(<MemoriesPage />);
    const tick = (slug: string) => fireEvent.click(within(screen.getByTestId(`memory-${slug}`)).getByRole("checkbox"));
    await screen.findByTestId("memory-security-lessons");
    tick("security-lessons");
    expect(screen.getByRole("button", { name: "Restore" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Archive" }));
    expect(api.updateMemory).not.toHaveBeenCalled();
    expect(await screen.findByText(/Archive 1 memory\(ies\): security-lessons\?/)).toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: "Archive" });
    fireEvent.click(buttons[buttons.length - 1]!);
    await waitFor(() => expect(api.updateMemory).toHaveBeenCalledWith("acme", "security-lessons", { status: "archived" }));
    expect(await screen.findByTestId("memories-bulk-outcome")).toHaveTextContent("Done for 1.");
    tick("architecture-decisions");
    fireEvent.click(screen.getByRole("button", { name: "Restore" }));
    await waitFor(() => expect(api.updateMemory).toHaveBeenCalledWith("acme", "architecture-decisions", { status: "active" }));
  });

  it("sends an administrator to the creation page", async () => {
    await show(<MemoriesPage />);
    expect(await screen.findByRole("link", { name: "New memory" })).toHaveAttribute("href", "/memories/new");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("an administrator creates one, with a reach, on its own page, then opens it", async () => {
    vi.mocked(api.allProjects).mockResolvedValue([
      { slug: "billing-api", name: "Billing API" },
      { slug: "checkout-web", name: "Checkout Web" },
    ] as never);
    vi.mocked(api.createGlobalMemory).mockResolvedValue({ ...SECURITY, slug: "lessons-two" });
    await show(<NewMemoryPage />);
    fireEvent.change(screen.getByLabelText("Slug"), { target: { value: "lessons-two" } });
    fireEvent.change(screen.getByLabelText("Reach"), { target: { value: "projects" } });
    await pick(screen.getByLabelText("Projects that read it"), "checkout-web");
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(api.createGlobalMemory).toHaveBeenCalledWith("acme", {
        slug: "lessons-two",
        display_name: "lessons-two",
        description: undefined,
        reach: "projects",
        projects: ["checkout-web"],
      }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/memories/lessons-two"));
  });

  it("offers nobody but an administrator the creation or the bulk gestures", async () => {
    session.me = { memberships: [{ org: "acme", role: "contributor" }] };
    await show(<MemoriesPage />);
    await screen.findByTestId("memories");
    expect(screen.queryByRole("link", { name: "New memory" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Archive" })).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("tells anyone else on the creation page who creates one", async () => {
    session.me = { memberships: [{ org: "acme", role: "contributor" }] };
    await show(<NewMemoryPage />);
    expect(screen.getByText("Only an organisation administrator creates an organisation memory.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Slug")).toBeNull();
  });
});

describe("one global memory", () => {
  beforeEach(() => {
    vi.mocked(api.memory).mockResolvedValue(SECURITY);
    vi.mocked(api.globalMemoryPending).mockResolvedValue({ items: [proposal], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.searchGlobalMemory).mockResolvedValue([{ id: "m1", kind: "decision", subject: "tls-min", content: "TLS 1.3 minimum.", status: "active" }]);
    vi.mocked(api.decideGlobalMemory).mockResolvedValue({});
    vi.mocked(api.updateMemory).mockResolvedValue(SECURITY);
  });
  const open = () => show(<MemoryPage params={Promise.resolve({ slug: "security-lessons" })} />);

  it("searches it, and decides what agents proposed", async () => {
    await open();
    fireEvent.change(await screen.findByLabelText("Search this memory"), { target: { value: "tls" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("TLS 1.3 minimum.")).toBeInTheDocument();
    expect(api.searchGlobalMemory).toHaveBeenCalledWith("acme", "security-lessons", "tls");
    const proposals = await screen.findByTestId("memory-proposals");
    fireEvent.click(within(proposals).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(api.decideGlobalMemory).toHaveBeenCalledWith("acme", "security-lessons", "g1", "accept"));
  });

  it("reads the review queue a page at a time: More asks the server for the next one (ADR 0206)", async () => {
    const later = { ...proposal, id: "g2", subject: "hsts", content: "HSTS everywhere." };
    vi.mocked(api.globalMemoryPending)
      .mockResolvedValueOnce({ items: [proposal], meta: { has_more: true, next_cursor: "c1" } })
      .mockResolvedValueOnce({ items: [later], meta: { has_more: false, next_cursor: null } });
    await open();
    const proposals = await screen.findByTestId("memory-proposals");
    expect(await within(proposals).findAllByRole("listitem")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(await screen.findByText("HSTS everywhere.")).toBeInTheDocument();
    expect(api.globalMemoryPending).toHaveBeenLastCalledWith("acme", "security-lessons", { cursor: "c1" });
    expect(within(proposals).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "More" })).toBeNull();
  });

  it("edits its reach with a project picker, and archives it", async () => {
    await open();
    fireEvent.change(await screen.findByLabelText("Reach"), { target: { value: "projects" } });
    await pick(screen.getByLabelText("Projects that read it"), "billing-api");
    fireEvent.click(screen.getByRole("button", { name: "Save the reach" }));
    await waitFor(() => expect(api.updateMemory).toHaveBeenCalledWith("acme", "security-lessons", { reach: "projects", projects: ["billing-api"] }));
    fireEvent.click(screen.getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(api.updateMemory).toHaveBeenCalledWith("acme", "security-lessons", { status: "archived" }));
    expect(screen.getByRole("link", { name: "architect v3" })).toBeInTheDocument();
  });

  it("downloads it as an OKF bundle, and shows a refusal as it is said", async () => {
    vi.mocked(api.exportGlobalMemory).mockResolvedValueOnce(new Blob(["zip"], { type: "application/zip" }));
    URL.createObjectURL = vi.fn(() => "blob:bundle");
    URL.revokeObjectURL = vi.fn();
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Download (OKF)" }));
    await waitFor(() => expect(api.exportGlobalMemory).toHaveBeenCalledWith("acme", "security-lessons"));
    vi.mocked(api.exportGlobalMemory).mockRejectedValueOnce(new Error("the `EcphoriaMemory` memory backend cannot list one memory's facts"));
    fireEvent.click(screen.getByRole("button", { name: "Download (OKF)" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot list one memory's facts");
  });

  it("shows a member neither the proposals nor the controls", async () => {
    session.me = { memberships: [{ org: "acme", role: "contributor" }] };
    await open();
    await screen.findByText(/An organisation administrator decides what agents propose/);
    expect(api.globalMemoryPending).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Save the reach" })).toBeNull();
  });
});

describe("a project's memories", () => {
  const IMPLICIT = [
    store({ slug: "shared", display_name: "Shared memory", scope: "project", implicit: true, reach: null }),
    store({ slug: "own", display_name: "Own memory", scope: "project", implicit: true, reach: null }),
  ];
  beforeEach(() => {
    vi.mocked(api.projectMemories).mockResolvedValue([...IMPLICIT, DECISIONS, SECURITY]);
    vi.mocked(api.memorySearch).mockResolvedValue([]);
    vi.mocked(api.memoryPending).mockResolvedValue({ items: [proposal], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.memoryDecide).mockResolvedValue({});
    vi.mocked(api.searchGlobalMemory).mockResolvedValue([]);
    vi.mocked(api.createProjectMemory).mockResolvedValue(DECISIONS);
  });
  const open = () => show(<ProjectMemoryPage params={Promise.resolve({ slug: "billing-api" })} />);

  it("says so when its memory does not answer (#2776)", async () => {
    vi.mocked(api.projectMemoryHealth).mockResolvedValue(summary({ health: "failing", health_detail: "no credits" }));
    await open();
    expect(await screen.findByText(/no credits/)).toBeInTheDocument();
    expect(api.projectMemoryHealth).toHaveBeenCalledWith("billing-api");
  });

  it("shows a reader a generic message, never the provider's error (#2776)", async () => {
    vi.mocked(api.projectMemoryHealth).mockResolvedValue(summary({ health: "failing", health_detail: "", can_manage: false }));
    await open();
    expect(await screen.findByText(/memory is failing/)).toBeInTheDocument();
    expect(screen.queryByText(/\(\)/)).not.toBeInTheDocument();
  });

  it("says when no recent run received a memory (#2776)", async () => {
    vi.mocked(api.projectMemoryHealth).mockResolvedValue(summary({ runs: 3, runs_fed: 0, last_fed_at: undefined }));
    await open();
    expect(await screen.findByTestId("memory-unfed")).toHaveTextContent("3");
  });

  it("says nothing when its memory answers and feeds its runs", async () => {
    await open();
    await screen.findByLabelText("Memory");
    expect(screen.queryByTestId("memory-unfed")).not.toBeInTheDocument();
    expect(screen.queryByText(/does not answer/)).not.toBeInTheDocument();
  });

  it("reads the shared memory by default, an agent's own one, a named one", async () => {
    await open();
    const picker = await screen.findByLabelText("Memory");
    await screen.findByRole("option", { name: "Decisions" });
    await waitFor(() => expect(api.memoryPending).toHaveBeenCalledWith("billing-api", {}, { cursor: undefined }));
    fireEvent.change(picker, { target: { value: "memory:decisions" } });
    await waitFor(() => expect(api.memoryPending).toHaveBeenLastCalledWith("billing-api", { memory: "decisions" }, { cursor: undefined }));
    fireEvent.change(picker, { target: { value: "own" } });
    expect(screen.getByText("Choose an agent to read its own memory.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Agent"), { target: { value: "architect" } });
    await waitFor(() => expect(api.memoryPending).toHaveBeenLastCalledWith("billing-api", { memory: "own", agent: "architect" }, { cursor: undefined }));
    // A decision is made in the memory being read.
    fireEvent.click(await screen.findByRole("button", { name: "Accept" }));
    await waitFor(() => expect(api.memoryDecide).toHaveBeenCalledWith("billing-api", "g1", "accept", { memory: "own", agent: "architect" }));
  });

  it("downloads the memory being read", async () => {
    vi.mocked(api.exportMemory).mockResolvedValue(new Blob(["zip"], { type: "application/zip" }));
    URL.createObjectURL = vi.fn(() => "blob:bundle");
    URL.revokeObjectURL = vi.fn();
    await open();
    fireEvent.change(await screen.findByLabelText("Memory"), { target: { value: "memory:decisions" } });
    fireEvent.click(screen.getByRole("button", { name: "Download (OKF)" }));
    await waitFor(() => expect(api.exportMemory).toHaveBeenCalledWith("billing-api", { memory: "decisions" }));
  });

  it("shows the organisation's memories that reach it, read-only", async () => {
    await open();
    fireEvent.change(await screen.findByLabelText("Memory"), { target: { value: "global:security-lessons" } });
    expect(await screen.findByRole("link", { name: "the organisation's registry" })).toHaveAttribute("href", "/memories/security-lessons");
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Search the memory"), { target: { value: "tls" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() => expect(api.searchGlobalMemory).toHaveBeenCalledWith("acme", "security-lessons", "tls"));
  });

  it("an owner creates a project memory; a developer cannot", async () => {
    session.me = { memberships: [{ org: "acme", role: "project_owner", project_slug: "billing-api" }] };
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "New project memory" }));
    const drawer = await screen.findByRole("dialog");
    fireEvent.change(within(drawer).getByLabelText("Slug"), { target: { value: "runbooks" } });
    fireEvent.click(within(drawer).getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(api.createProjectMemory).toHaveBeenCalledWith("billing-api", { slug: "runbooks", display_name: "runbooks", description: undefined }),
    );
  });

  it("offers a developer no creation", async () => {
    session.me = { memberships: [{ org: "acme", role: "contributor", project_slug: "billing-api" }] };
    await open();
    await screen.findByLabelText("Memory");
    expect(screen.queryByRole("button", { name: "New project memory" })).toBeNull();
  });
});

describe("a memory's reach in words", () => {
  it("names every project on the memory's page, three at most in a list or a menu", () => {
    const wide = { reach: "projects" as const, projects: ["alpha", "bravo", "charlie", "delta"] };
    expect(reachLabel(wide)).toBe("projects alpha, bravo, charlie, delta");
    expect(reachLabel(wide, { short: true })).toBe("projects alpha, bravo and 2 more");
    expect(reachLabel({ reach: "projects", projects: [] }, { short: true })).toBe("projects none yet");
    expect(reachLabel({ reach: "org", projects: [] })).toBe("every project");
  });
});
