import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrgConnectorsPage from "@/app/connectors/installed/page";
import { ProjectOperations } from "@/components/project-operations";
import { api } from "@/lib/api";
import type { OrgConnector, ProjectOperation } from "@/lib/types";
import { pageOf } from "./page";

const { params } = vi.hoisted(() => ({ params: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed",
  useSearchParams: () => params,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnectors: vi.fn(),
      projectOperations: vi.fn(),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      connectors: vi.fn().mockResolvedValue([]),
      connectorTypes: vi.fn().mockResolvedValue([]),
    },
  };
});

const connector = (name: string) => ({ name, kind: "mcp", type: "mcp", operations: [] }) as unknown as OrgConnector;
const operation = (name: string) =>
  ({
    connector: "supplier",
    operation: name,
    access: "read",
    org_policy: "allowed",
    project_policy: null,
    effective_policy: "allowed",
  }) as unknown as ProjectOperation;

function show(ui: React.ReactElement) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>,
  );
}

describe("the project's operations are read one page at a time (ADR 0206)", () => {
  beforeEach(() => vi.mocked(api.projectOperations).mockReset());

  it("asks for the next page with the cursor the server gave, and appends it", async () => {
    vi.mocked(api.projectOperations)
      .mockResolvedValueOnce(pageOf([operation("read_a")], "c1"))
      .mockResolvedValueOnce(pageOf([operation("read_b")]));
    show(<ProjectOperations slug="billing-api" />);
    expect(await screen.findByText("read_a")).toBeInTheDocument();
    expect(screen.queryByText("read_b")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(await screen.findByText("read_b")).toBeInTheDocument();
    expect(screen.getByText("read_a")).toBeInTheDocument();
    expect(vi.mocked(api.projectOperations).mock.calls[1]![1]).toMatchObject({ cursor: "c1" });
    expect(screen.queryByRole("button", { name: "More" })).toBeNull();
  });
});

describe("the organisation's connectors are read page after page, without their tools (OR-1204-22)", () => {
  beforeEach(() => vi.mocked(api.orgConnectors).mockReset());

  it("reads every page with `summary`, then the table searches what it read", async () => {
    vi.mocked(api.orgConnectors).mockImplementation(async (_org, query) =>
      query?.cursor ? pageOf([connector("beta-server")]) : pageOf([connector("alpha-server")], "next"),
    );
    show(<OrgConnectorsPage />);
    expect(await screen.findByText("alpha-server")).toBeInTheDocument();
    expect(screen.getByText("beta-server")).toBeInTheDocument();
    const calls = vi.mocked(api.orgConnectors).mock.calls.map(([, query]) => query);
    expect(calls).toEqual([
      { summary: true, cursor: undefined, limit: 200 },
      { summary: true, cursor: "next", limit: 200 },
    ]);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "beta" } });
    await waitFor(() => expect(screen.queryByText("alpha-server")).toBeNull());
    expect(screen.getByText("beta-server")).toBeInTheDocument();
  });
});
