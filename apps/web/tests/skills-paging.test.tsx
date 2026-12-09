import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SkillsPage from "@/app/skills/page";
import { api } from "@/lib/api";

/** The installed skills are the table of the console (ADR 0265): every page read, searched, imported elsewhere. */
vi.mock("next/navigation", () => ({
  usePathname: () => "/skills",
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { email: "ada@acme.dev" } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, skillsPage: vi.fn() } };
});

const skill = (slug: string) => ({ slug, description: `About ${slug}`, latest_version: 1, used_by: [], risk: "low", review_status: "approved" });

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.skillsPage).mockImplementation(async (_org, params) =>
    params?.cursor === "alpha"
      ? ({ items: [skill("beta")], meta: { has_more: false, next_cursor: null } } as never)
      : ({ items: [skill("alpha")], meta: { has_more: true, next_cursor: "alpha" } } as never),
  );
});

function page() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SkillsPage />
    </QueryClientProvider>,
  );
}

describe("the installed skills (ADR 0265)", () => {
  it("reads every page before the table, which links each skill and the import page", async () => {
    await act(async () => void page());
    const table = await screen.findByTestId("installed-skills");
    await waitFor(() => expect(within(table).getByRole("link", { name: /beta/ })).toBeInTheDocument());
    expect(within(table).getByRole("link", { name: /alpha/ })).toHaveAttribute("href", "/skills/alpha");
    expect(api.skillsPage).toHaveBeenCalledWith("acme", { cursor: undefined, limit: 100 });
    expect(api.skillsPage).toHaveBeenCalledWith("acme", { cursor: "alpha", limit: 100 });
    expect(screen.queryByRole("button", { name: "More" })).toBeNull();
    expect(screen.getByRole("link", { name: "Import a skill" })).toHaveAttribute("href", "/skills/new");
    // The import forms left the list for their own page.
    expect(screen.queryByText("Import from a repository")).toBeNull();
  });

  it("searches the skills it holds", async () => {
    await act(async () => void page());
    await screen.findByTestId("skill-beta");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "about alpha" } });
    await waitFor(() => expect(screen.queryByTestId("skill-beta")).toBeNull());
    expect(screen.getByTestId("skill-alpha")).toBeInTheDocument();
  });
});
