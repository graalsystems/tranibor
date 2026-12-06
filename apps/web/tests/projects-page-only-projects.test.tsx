import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ProjectsPage from "@/app/projects/page";

/**
 * `/projects` is the projects list and nothing else (OR-1205-02). Before S63-104 the list shared `/` with the Ask
 * box (greeting, composer, "Needs your OK", suggestions); the box now lives on the home, never here, even for a
 * signed-in person.
 */
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/projects" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: { id: "u1", display_name: "Vincent Devillers", email: "v@acme.dev", memberships: [] } }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projects: vi.fn().mockResolvedValue({
        items: [{ id: "1", slug: "billing-api", name: "Billing API", status: "active", stats: {} }],
        meta: { has_more: false },
      }),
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
    expect(await screen.findByRole("heading", { name: "Billing API" })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 }).map((h) => h.textContent)).toEqual(["Projects"]);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByText(/Hello|Needs your OK/)).toBeNull();
  });
});
