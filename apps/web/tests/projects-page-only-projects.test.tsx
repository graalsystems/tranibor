import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ProjectsPage from "@/app/projects/page";

/**
 * `/projects` is the projects list and nothing else (OR-1205-02). Before S63-104 the list shared `/` with the Ask
 * box (greeting, composer, "Needs your OK", suggestions); the box now lives on the home, never here, even for a
 * signed-in person.
 */
vi.mock("next/navigation", () => ({ usePathname: () => "/projects", useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: [{ slug: "acme", role: "org_admin" }], me: { id: "u1", display_name: "Vincent Devillers", email: "v@acme.dev", memberships: [] } }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      allProjects: vi.fn().mockResolvedValue([
        { id: "1", slug: "billing-api", name: "Billing API", status: "active", stats: { active_work_items: 2 } },
        { id: "2", slug: "old-probe", name: "Old probe", status: "archived", stats: { active_work_items: 7 } },
      ]),
    },
  };
});

describe("the projects page", () => {
  it("shows the projects only: no greeting, no Ask box, no Needs-your-OK strip", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectsPage />
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("link", { name: /Billing API/ })).toHaveAttribute("href", "/p/billing-api");
    expect(screen.getAllByRole("heading", { level: 1 }).map((h) => h.textContent)).toEqual(["Projects"]);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByText(/Hello|Needs your OK/)).toBeNull();
  });

  it("leaves archived projects out until Show archived is ticked, and counts what it shows", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectsPage />
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("link", { name: /Billing API/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Old probe/ })).toBeNull();
    expect(screen.getByText("Tickets in flight").previousSibling).toHaveTextContent("2");
    fireEvent.click(screen.getByRole("checkbox", { name: "Show archived (1)" }));
    expect(await screen.findByRole("link", { name: /Old probe/ })).toHaveAttribute("href", "/p/old-probe");
  });
});
