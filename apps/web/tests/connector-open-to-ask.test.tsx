import { screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "@/lib/api";
import type { AskConnectorList, OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/** A connector's page says when Ask does not follow its policies (OR-1215-01, ADR 0282). */
const ADA = {
  name: "ada",
  kind: "mcp",
  type: "mcp",
  status: "ok",
  config: {},
  secrets: [],
  operations: [{ name: "list_streams", access: "read", policy: "forbidden", groups: [] }],
  availability: "selected_projects",
  enabled_projects: [],
  manager_groups: [],
  user_groups: [],
  server: null,
} as unknown as OrgConnector;

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(),
      askConnectors: vi.fn(),
      orgGroups: vi.fn().mockResolvedValue({ items: [] }),
      allProjects: vi.fn().mockResolvedValue([]),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectorTypes: vi.fn().mockResolvedValue([]),
      listProcedures: vi.fn().mockResolvedValue([]),
    },
  };
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/connectors/installed/ada",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/session", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/session")>()),
  useSession: () => ({ org: "acme", projects: [], me: undefined, memberships: [] }),
}));

const opened = (offered: boolean) =>
  ({ items: [{ name: "ada", offered }, { name: "other", offered: true }] }) as unknown as AskConnectorList;

describe("a connector open to Ask", () => {
  beforeEach(() => {
    vi.mocked(api.askConnectors).mockReset();
    vi.mocked(api.orgConnector).mockResolvedValue(ADA);
  });

  it("says that its policies do not apply to Ask, and where Ask's servers are chosen", async () => {
    vi.mocked(api.askConnectors).mockResolvedValue(opened(true));
    showConnector("ada");
    const note = await screen.findByTestId("open-to-ask-ada");
    expect(note).toHaveTextContent("these policies do not apply");
    expect(screen.getByRole("link", { name: "What Ask can use" })).toHaveAttribute("href", "/admin/ask");
    expect(screen.getByTestId("summary-ada")).toHaveTextContent("all closed to agents");
  });

  it.each([
    ["closed to Ask", () => Promise.resolve(opened(false))],
    ["a reader who may not know", () => Promise.reject(new ApiError(403, { title: "Forbidden" }))],
  ])("says nothing: %s", async (_why, answer) => {
    vi.mocked(api.askConnectors).mockImplementation(answer);
    showConnector("ada");
    await screen.findByTestId("summary-ada");
    await waitFor(() => expect(api.askConnectors).toHaveBeenCalled());
    await vi.mocked(api.askConnectors).mock.results[0]!.value.catch(() => undefined);
    expect(screen.queryByTestId("open-to-ask-ada")).toBeNull();
  });
});
