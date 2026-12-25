import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectsPage from "@/app/projects/page";
import { api } from "@/lib/api";
import type { ProjectDto } from "@/lib/types";

/**
 * `/projects` is the console's table (rule A, ADR 0265): search, sort, a row opening the project, New
 * project on its own page, and Suspend and Archive on the ticked projects, each confirmed first.
 */
vi.mock("next/navigation", () => ({ usePathname: () => "/projects", useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
const session = vi.hoisted(() => ({ org: {} as Record<string, unknown> }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", orgs: [session.org], me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, allProjects: vi.fn(), suspendProject: vi.fn(), deleteProject: vi.fn(), eraseProject: vi.fn() } };
});

const project = (slug: string, over: Partial<ProjectDto> = {}): ProjectDto =>
  ({ id: slug, slug, org: "acme", name: slug.toUpperCase(), status: "active", config: {}, stats: {}, ...over }) as ProjectDto;

function page() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ProjectsPage />
    </QueryClientProvider>,
  );
}
const tick = (slug: string) => fireEvent.click(within(screen.getByTestId(`project-${slug}`)).getByRole("checkbox"));

beforeEach(() => {
  session.org = { slug: "acme", role: "org_admin", project_creation: "admins" };
  vi.mocked(api.allProjects).mockReset().mockResolvedValue([
    project("billing", { workflow_name: "software", stats: { active_work_items: 3, cost_month_eur: 12 } }),
    project("people", { workflow_name: "joiners-leavers", stats: { active_work_items: 9 } }),
    project("old", { status: "suspended" }),
  ]);
  vi.mocked(api.suspendProject).mockReset();
  vi.mocked(api.deleteProject).mockReset();
  vi.mocked(api.eraseProject).mockReset();
});

describe("the projects list (ADR 0265)", () => {
  it("is a table that searches, sorts, links each project and creates on its own page", async () => {
    page();
    await screen.findByTestId("project-billing");
    expect(screen.getByRole("link", { name: "New project" })).toHaveAttribute("href", "/projects/new");
    expect(within(screen.getByTestId("project-people")).getByRole("link")).toHaveAttribute("href", "/p/people");
    // The release train was removed (ADR 0302): no column counts one.
    expect(screen.getAllByRole("columnheader").map((c) => c.textContent).join(" ")).not.toMatch(/train/i);
    fireEvent.click(screen.getByRole("button", { name: "Active tickets" }));
    fireEvent.click(screen.getByRole("button", { name: "Active tickets" }));
    const rows = within(screen.getByTestId("projects")).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveAttribute("data-testid", "project-people");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "software" } });
    await waitFor(() => expect(screen.queryByTestId("project-people")).toBeNull());
    expect(screen.getByTestId("project-billing")).toBeInTheDocument();
  });

  it("offers New project to a member only when the organisation lets its members create (ADR 0382)", async () => {
    session.org = { slug: "acme", role: "viewer", project_creation: "admins" };
    vi.mocked(api.allProjects).mockResolvedValue([]);
    const { unmount } = page();
    expect(await screen.findByText(/An administrator of the organisation creates projects/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "New project" })).toBeNull();
    unmount();
    session.org = { slug: "acme", role: "viewer", project_creation: "members" };
    page();
    expect(await screen.findByRole("link", { name: "New project" })).toHaveAttribute("href", "/projects/new");
  });

  it("suspends the ticked active projects once confirmed, and only those", async () => {
    vi.mocked(api.suspendProject).mockResolvedValue(project("billing", { status: "suspended" }));
    page();
    await screen.findByTestId("project-billing");
    tick("old");
    expect(screen.getByRole("button", { name: "Suspend" })).toBeDisabled();
    tick("old");
    tick("billing");
    tick("people");
    fireEvent.click(screen.getByRole("button", { name: "Suspend" }));
    expect(api.suspendProject).not.toHaveBeenCalled();
    expect(await screen.findByText(/Suspend 2 project\(s\): billing, people\?/)).toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: "Suspend" });
    fireEvent.click(buttons[buttons.length - 1]!);
    await waitFor(() => expect(api.suspendProject).toHaveBeenCalledTimes(2));
    expect(api.suspendProject).toHaveBeenCalledWith("billing");
    expect(api.suspendProject).toHaveBeenCalledWith("people");
    expect(await screen.findByTestId("projects-bulk-outcome")).toHaveTextContent("Done for 2.");
  });

  it("archives once confirmed, and says which project the server refused", async () => {
    vi.mocked(api.deleteProject).mockImplementation(async (slug) => {
      if (slug === "old") throw new Error("not a project admin");
    });
    page();
    await screen.findByTestId("project-billing");
    tick("billing");
    tick("old");
    fireEvent.click(screen.getByRole("button", { name: "Archive" }));
    expect(api.deleteProject).not.toHaveBeenCalled();
    const buttons = await screen.findAllByRole("button", { name: "Archive" });
    fireEvent.click(buttons[buttons.length - 1]!);
    const outcome = await screen.findByTestId("projects-bulk-outcome");
    expect(outcome).toHaveTextContent("Done for 1.");
    expect(outcome).toHaveTextContent("old: not a project admin");
  });
});

describe("deleting for good (ADR 0313)", () => {
  it("is offered for archived projects only, and waits for the word typed out", async () => {
    vi.mocked(api.allProjects).mockResolvedValue([project("billing"), project("probe", { status: "archived" })]);
    vi.mocked(api.eraseProject).mockResolvedValue({ slug: "probe" } as never);
    page();
    await screen.findByTestId("project-billing");
    fireEvent.click(screen.getByRole("checkbox", { name: "Show archived (1)" }));
    tick("billing");
    tick("probe");
    expect(screen.getByRole("button", { name: "Delete for good" })).toBeDisabled();
    tick("billing");
    fireEvent.click(screen.getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByText(/Delete 1 archived project\(s\) for good: probe\?/)).toBeInTheDocument();
    const field = screen.getByLabelText(/^Type delete to confirm/);
    const confirm = () => screen.getAllByRole("button", { name: "Delete for good" }).at(-1)!;
    fireEvent.change(field, { target: { value: "probe" } });
    expect(confirm()).toBeDisabled();
    fireEvent.change(field, { target: { value: "delete" } });
    fireEvent.click(confirm());
    await waitFor(() => expect(api.eraseProject).toHaveBeenCalledWith("probe", "probe"));
    expect(api.eraseProject).toHaveBeenCalledTimes(1);
  });
});

describe("the projects the API pages", () => {
  it("are all read, page after page, before the table", async () => {
    const { api: real } = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = new URL(String(input), "http://localhost");
      const second = url.searchParams.get("cursor") === "c1";
      const body = second
        ? { items: [project("zeta")], meta: { has_more: false, next_cursor: null } }
        : { items: [project("alpha")], meta: { has_more: true, next_cursor: "c1" } };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    const rows = await real.allProjects("acme");
    expect(rows.map((p) => p.slug)).toEqual(["alpha", "zeta"]);
    expect(String(fetch.mock.calls[0]?.[0])).toContain("/orgs/acme/projects?limit=200");
    fetch.mockRestore();
  });
});
