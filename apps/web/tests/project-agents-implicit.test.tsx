import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectAgentsPage from "@/app/p/[slug]/agents/page";
import { api } from "@/lib/api";
import { builtinAgentDemo } from "@/mocks/data";

/**
 * A project whose workflows name no registry agent read "Project agents: none yet" at the top, and
 * its built-in agents were a name and a role at the bottom of the page: nothing said they run, nor
 * what. The empty sentence now points to them, and each says its prompt, model and tools.
 */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/p/foundation/agents",
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { email: "lea@acme.dev", memberships: [] } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projectAgents: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      agents: vi.fn().mockResolvedValue([]),
      implicitAgents: vi.fn(),
      projectAgentChannel: vi.fn().mockResolvedValue({ channel: "stable" }),
      describeBuiltinAgent: vi.fn(),
      workflowAgents: vi.fn(),
      resolveProjectAgents: vi.fn(),
      createAgent: vi.fn().mockResolvedValue({}),
      unpinProjectAgent: vi.fn(),
    },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.implicitAgents).mockResolvedValue([
    { workflow: "default-simple", actor: "dev", role: "implement", model: "profile:by_size" },
    { workflow: "default-simple", actor: "checker", role: "verify", model: "profile:standard" },
  ]);
  vi.mocked(api.workflowAgents).mockResolvedValue([
    { workflow: "default-simple", actor: "dev", role: "implement", model: "profile:by_size", agent: null, registered: false },
    { workflow: "default-simple", actor: "reviewer", role: "review", agent: "reviewer", registered: true },
    { workflow: "default-simple", actor: "ghost", role: "review", agent: "ghost", registered: false },
  ]);
  vi.mocked(api.resolveProjectAgents).mockResolvedValue([
    { ref: "ghost", slug: "ghost", status: "not_installed", pinned: false, in_catalogue: false },
    { ref: "reviewer", slug: "reviewer", status: "resolved", version: 3, pinned: true, display_name: "Reviewer", in_catalogue: true },
  ]);
  vi.mocked(api.describeBuiltinAgent).mockImplementation(async (_slug, actor) =>
    builtinAgentDemo(`/x?role=${actor.role}&model=${actor.model}`),
  );
});

describe("the project's built-in agents", () => {
  it("are announced where the project's agents are said to be none, and each says what it runs", async () => {
    await act(async () => {
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <Suspense fallback="…">
            <ProjectAgentsPage params={Promise.resolve({ slug: "foundation" })} />
          </Suspense>
        </QueryClientProvider>,
      );
    });
    await waitFor(() =>
      expect(screen.getByTestId("project-owned-none")).toHaveTextContent("Its workflows still run 2 built-in agents"),
    );
    const list = await screen.findByTestId("implicit");
    await waitFor(() => expect(within(list).getAllByTestId("builtin-agent")).toHaveLength(2));
    expect(api.describeBuiltinAgent).toHaveBeenCalledWith("foundation", expect.objectContaining({ role: "implement" }));
    expect(within(list).getAllByTestId("builtin-agent-prompt")[0]).toHaveTextContent("You carry the implement role");
  });

  it("lists every agent the workflows run in one table: registry version, built-in, or a name the registry lacks", async () => {
    await act(async () => {
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <Suspense fallback="…">
            <ProjectAgentsPage params={Promise.resolve({ slug: "foundation" })} />
          </Suspense>
        </QueryClientProvider>,
      );
    });
    const table = await screen.findByTestId("project-agents");
    await waitFor(() => expect(within(table).getByText(/v3 · pinned/)).toBeInTheDocument());
    const rows = within(table).getAllByRole("row").slice(1).map((r) => r.textContent);
    expect(rows[0]).toContain("built-in agent · implement playbook");
    expect(rows[1]).toContain("Reviewer");
    expect(rows[2]).toContain("names ghost, which is not in the registry");
  });

  it("registers a built-in agent with its playbook as instructions, so there is something to edit", async () => {
    await act(async () => {
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <Suspense fallback="…">
            <ProjectAgentsPage params={Promise.resolve({ slug: "foundation" })} />
          </Suspense>
        </QueryClientProvider>,
      );
    });
    const list = await screen.findByTestId("implicit");
    fireEvent.click(within(list).getAllByRole("button", { name: "Register" })[0]!);
    await waitFor(() => expect(api.createAgent).toHaveBeenCalled());
    const [, body] = vi.mocked(api.createAgent).mock.calls[0]!;
    expect(body.spec?.instructions).toContain("You carry the implement role");
    expect(body.spec?.model).toBe("profile:by_size");
    expect(await within(list).findByRole("status")).toHaveTextContent("with the implement playbook as its instructions");
  });

  it("reads every page of the pins before the table (ADR 0206, ADR 0265 §6)", async () => {
    const pin = (agent: string) => ({ agent, channel: "stable", version: 1, overrides: {} }) as never;
    vi.mocked(api.projectAgents)
      .mockResolvedValueOnce({ items: [pin("alpha")], meta: { has_more: true, next_cursor: "after-alpha" } })
      .mockResolvedValueOnce({ items: [pin("beta")], meta: { has_more: false, next_cursor: null } });
    await act(async () => {
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <Suspense fallback="…">
            <ProjectAgentsPage params={Promise.resolve({ slug: "foundation" })} />
          </Suspense>
        </QueryClientProvider>,
      );
    });
    const table = await screen.findByTestId("pins");
    expect(within(table).getByText("alpha")).toBeInTheDocument();
    expect(within(table).getByText("beta")).toBeInTheDocument();
    expect(api.projectAgents).toHaveBeenLastCalledWith("foundation", { cursor: "after-alpha", limit: 200 });
  });

  it("unpins the ticked agents once confirmed, saying what is lost, and links Pin an agent to its page", async () => {
    const pin = (agent: string, overrides = {}) => ({ agent, channel: "stable", version: 2, overrides }) as never;
    vi.mocked(api.projectAgents).mockResolvedValue({
      items: [pin("alpha", { limits: { max_turns: 5 } }), pin("beta")],
      meta: { has_more: false, next_cursor: null },
    });
    vi.mocked(api.unpinProjectAgent).mockResolvedValue(undefined as never);
    await act(async () => {
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <Suspense fallback="…">
            <ProjectAgentsPage params={Promise.resolve({ slug: "foundation" })} />
          </Suspense>
        </QueryClientProvider>,
      );
    });
    const table = await screen.findByTestId("pins");
    expect(screen.getByRole("link", { name: "Pin an agent" })).toHaveAttribute("href", "/p/foundation/agents/pin");
    expect(within(table).getByRole("link", { name: "alpha" })).toHaveAttribute("href", "/agents/alpha");
    fireEvent.click(within(within(table).getByText("alpha").closest("tr")!).getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Unpin" }));
    expect(api.unpinProjectAgent).not.toHaveBeenCalled();
    const confirmation = screen.getByTestId("confirmation");
    expect(confirmation).toHaveTextContent("the limits tightened here are lost");
    fireEvent.click(within(confirmation).getByRole("button", { name: "Unpin" }));
    await waitFor(() => expect(api.unpinProjectAgent).toHaveBeenCalledWith("foundation", "alpha"));
    expect(await screen.findByTestId("pins-outcome")).toHaveTextContent("Done for 1.");
  });
});
