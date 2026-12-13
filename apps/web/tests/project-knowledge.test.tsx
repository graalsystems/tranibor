import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, act } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectKnowledgePage from "@/app/p/[slug]/knowledge/page";
import NewProjectKnowledgePage from "@/app/p/[slug]/knowledge/new/page";
import { api } from "@/lib/api";
import { alsoServedToProject, ownedByProject, servedToProject, usedByLabel } from "@/lib/knowledge";
import type { KnowledgeBase } from "@/lib/types";

const push = vi.fn();
const session = vi.hoisted(() => ({
  me: { memberships: [{ org: "acme", role: "org_admin" }] } as { memberships: Array<Record<string, unknown>> },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/p/billing-api/knowledge" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: session.me }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, orgConnectors: vi.fn(), knowledgeBases: vi.fn(), createProjectKnowledgeBase: vi.fn(), project: vi.fn(), updateKnowledgeBase: vi.fn() } };
});

const make = (slug: string, scope: KnowledgeBase["scope"], projects: string[] = [], owner?: string): KnowledgeBase => ({
  owner_project: owner ?? null,
  slug,
  name: `Base ${slug}`,
  scope,
  projects,
  groups: scope === "groups" ? ["auditors"] : [],
  serving_mode: "files",
  status: "active",
  document_count: 0,
  documents_by_status: {},
});
const orgBase = make("policy", "org");
const mine = make("runbooks", "projects", ["billing-api"], "billing-api");
const joint = make("shared-ops", "projects", ["billing-api", "checkout-web"]);
const theirs = make("checkout-docs", "projects", ["checkout-web"]);
const people = make("audit", "groups");

async function page() {
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback="…">
          <ProjectKnowledgePage params={Promise.resolve({ slug: "billing-api" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
}

describe("what a project's runs are served", () => {
  it("an organisation-wide base, or one that names the project; never a group's, never another project's", () => {
    expect(servedToProject(orgBase, "billing-api")).toBe(true);
    expect(servedToProject(mine, "billing-api")).toBe(true);
    expect(servedToProject(theirs, "billing-api")).toBe(false);
    expect(servedToProject(people, "billing-api")).toBe(false);
    expect(ownedByProject(mine, "billing-api")).toBe(true);
    expect(ownedByProject(orgBase, "billing-api")).toBe(false);
    // Owned means created from the project: narrowing an organisation base to one project does not make it theirs.
    expect(ownedByProject(joint, "billing-api")).toBe(false);
    expect(alsoServedToProject(joint, "billing-api")).toBe(true);
    expect(alsoServedToProject(mine, "billing-api")).toBe(false);
  });

  it("says who uses a base, with the projects' names", () => {
    expect(usedByLabel(orgBase)).toBe("Every project");
    expect(usedByLabel(mine, { "billing-api": "Billing API" })).toBe("Billing API");
    expect(usedByLabel(people)).toBe("People in groups auditors (never agents)");
  });
});

async function newPage() {
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Suspense fallback="…">
          <NewProjectKnowledgePage params={Promise.resolve({ slug: "billing-api" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
}

const rowOf = (name: string) => screen.getByText(name).closest("tr")!;

/** The project's knowledge is the console's table (rule A, ADR 0265, OR-1204A-project-knowledge). */
describe("the project's Knowledge page (S39-14)", () => {
  beforeEach(() => {
    push.mockReset();
    session.me = { memberships: [{ org: "acme", role: "org_admin" }] };
    vi.mocked(api.project).mockResolvedValue({ slug: "billing-api", name: "Billing API" } as never);
    vi.mocked(api.knowledgeBases).mockResolvedValue([orgBase, mine, joint, theirs, people]);
    vi.mocked(api.createProjectKnowledgeBase).mockResolvedValue(make("handbook", "projects", ["billing-api"], "billing-api"));
    vi.mocked(api.updateKnowledgeBase).mockReset();
    vi.mocked(api.updateKnowledgeBase).mockResolvedValue({} as never);
  });

  it("lists what the project's runs are served, each with its source, and nothing else", async () => {
    await page();
    const table = await screen.findByTestId("project-knowledge");
    expect(within(table).getByRole("link", { name: /Base runbooks/ })).toHaveAttribute("href", "/p/billing-api/knowledge/runbooks");
    expect(rowOf("Base runbooks")).toHaveTextContent("This project");
    expect(rowOf("Base shared-ops")).toHaveTextContent("Shared with some projects");
    expect(rowOf("Base policy")).toHaveTextContent("Every project");
    expect(screen.queryByText("Base checkout-docs")).toBeNull();
    expect(screen.queryByText("Base audit")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "This project" }));
    expect(screen.queryByText("Base policy")).toBeNull();
    expect(screen.getByText("Base runbooks")).toBeInTheDocument();
  });

  it("archives the project's own bases once confirmed, and refuses an organisation's", async () => {
    await page();
    await screen.findByTestId("project-knowledge");
    const tick = (name: string) => fireEvent.click(within(rowOf(name)).getByRole("checkbox"));
    tick("Base policy");
    expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
    tick("Base policy");
    tick("Base runbooks");
    fireEvent.click(screen.getByRole("button", { name: "Archive" }));
    expect(api.updateKnowledgeBase).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Archive" }));
    await waitFor(() =>
      expect(api.updateKnowledgeBase).toHaveBeenCalledWith("acme", "runbooks", { status: "archived" }),
    );
    expect(await screen.findByTestId("project-knowledge-outcome")).toHaveTextContent("Done for 1.");
  });

  it("links Create to its own page, which creates a base owned by the project and opens it", async () => {
    await page();
    expect(await screen.findByRole("link", { name: "New knowledge base" })).toHaveAttribute(
      "href",
      "/p/billing-api/knowledge/new",
    );
    cleanup();
    await newPage();
    const form = await screen.findByRole("form", { name: "New knowledge base" });
    expect(within(form).queryByText("Scope")).toBeNull();
    expect(form).toHaveTextContent("Served to the runs of Billing API only");
    fireEvent.change(within(form).getByPlaceholderText("runbooks"), { target: { value: "new" } });
    expect(within(form).getByRole("button", { name: "Create" })).toBeDisabled();
    fireEvent.change(within(form).getByPlaceholderText("runbooks"), { target: { value: "handbook" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createProjectKnowledgeBase).toHaveBeenCalled());
    const [project, body] = vi.mocked(api.createProjectKnowledgeBase).mock.calls[0]!;
    expect(project).toBe("billing-api");
    expect(body).toMatchObject({ slug: "handbook" });
    expect(body).not.toHaveProperty("scope");
    await waitFor(() => expect(push).toHaveBeenCalledWith("/p/billing-api/knowledge/handbook"));
  });

  it("offers an organisation administrator where the index is, and sends a built-in base's search language", async () => {
    vi.mocked(api.orgConnectors).mockResolvedValue({ items: [] } as never);
    await newPage();
    const form = await screen.findByRole("form", { name: "New knowledge base" });
    expect(within(form).getByTestId("knowledge-where")).toBeInTheDocument();
    expect(within(form).queryByTestId("knowledge-external-admin-only")).toBeNull();
    expect(within(form).getByRole("radio", { name: /Built in/ })).toBeChecked();
    fireEvent.change(within(form).getByPlaceholderText("runbooks"), { target: { value: "handbook" } });
    fireEvent.change(within(form).getByLabelText(/Search language/), { target: { value: "french" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createProjectKnowledgeBase).toHaveBeenCalled());
    expect(vi.mocked(api.createProjectKnowledgeBase).mock.calls[0]![1]).toEqual({
      slug: "handbook",
      name: "handbook",
      description: undefined,
      serving_mode: "files",
      language: "french",
    });
  });

  it("offers the owner of the project the built-in choices only, and says who may create an external base", async () => {
    session.me = { memberships: [{ org: "acme", role: "project_owner", project_slug: "billing-api" }] };
    await newPage();
    const form = await screen.findByRole("form", { name: "New knowledge base" });
    expect(within(form).queryByTestId("knowledge-where")).toBeNull();
    expect(within(form).queryByRole("radio")).toBeNull();
    expect(within(form).getByTestId("knowledge-external-admin-only")).toHaveTextContent(
      "needs an organisation administrator",
    );
    expect(within(form).getByLabelText(/Search language/)).toBeInTheDocument();
    expect(screen.queryByTestId("knowledge-external-elsewhere")).toBeNull();
    fireEvent.change(within(form).getByPlaceholderText("runbooks"), { target: { value: "handbook" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createProjectKnowledgeBase).toHaveBeenCalled());
    expect(vi.mocked(api.createProjectKnowledgeBase).mock.calls[0]![1]).not.toHaveProperty("index_backend");
  });

  it("offers the creation to an owner of this project, not to a developer or to another project's owner", async () => {
    session.me = { memberships: [{ org: "acme", role: "project_owner", project_slug: "billing-api" }] };
    await page();
    await screen.findByTestId("project-knowledge");
    expect(screen.getByRole("link", { name: "New knowledge base" })).toBeInTheDocument();
  });

  it.each([
    ["a developer of the project", { org: "acme", role: "contributor", project_slug: "billing-api" }],
    ["the owner of another project", { org: "acme", role: "project_owner", project_slug: "checkout-web" }],
  ])("offers no creation and no gesture to %s", async (_who, membership) => {
    session.me = { memberships: [membership] };
    await page();
    await screen.findByTestId("project-knowledge");
    expect(screen.queryByRole("link", { name: "New knowledge base" })).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    cleanup();
    await newPage();
    expect(screen.queryByRole("form", { name: "New knowledge base" })).toBeNull();
  });
});
