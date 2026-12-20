import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AskReachPage from "@/app/admin/ask/page";
import AdminAutomationsPage from "@/app/admin/automations/page";
import { api } from "@/lib/api";

vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "northwind",
    orgs: [{ slug: "northwind", name: "Northwind", automations: "on" }],
    me: { memberships: [{ org: "northwind", project_slug: null, role: "org_admin" }] },
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/admin" }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      askKnowledge: vi.fn(),
      askConnectors: vi.fn(),
      automationGrants: vi.fn(),
    },
  };
});

function show(page: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
}

/** The organisation's automations have their own page of the administration, apart from what Ask can read. */
describe("the Automations page of the administration", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(api.askKnowledge).mockResolvedValue({ max_bases_per_search: 8, bases: [] } as never);
    vi.mocked(api.automationGrants).mockResolvedValue({ items: [], connectors: [] } as never);
    vi.mocked(api.askConnectors).mockResolvedValue({ items: [] } as never);
  });

  it("holds the automations setting and the reads granted to automations", async () => {
    show(<AdminAutomationsPage />);
    expect(screen.getByTestId("org-automations")).toBeTruthy();
    expect(await screen.findByTestId("automation-grants")).toBeTruthy();
  });

  it("is no longer part of the Ask page", async () => {
    show(<AskReachPage />);
    await screen.findByTestId("ask-reach");
    expect(screen.queryByTestId("org-automations")).toBeNull();
    expect(screen.queryByTestId("automation-grants")).toBeNull();
  });
});
