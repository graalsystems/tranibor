import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/** A saved connector shows the health its check gave it, including the two it cannot test (#626). */
const connector = (status: string, last_error: string) =>
  ({
    name: "ada",
    kind: "mcp",
    type: "mcp",
    status,
    last_error,
    config: {},
    secrets: [],
    operations: [],
    availability: "selected_projects",
    enabled_projects: [],
    manager_groups: [],
    user_groups: [],
    server: null,
  }) as unknown as OrgConnector;

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(),
      askConnectors: vi.fn().mockResolvedValue({ items: [] }),
      orgGroups: vi.fn().mockResolvedValue({ items: [] }),
      allProjects: vi.fn().mockResolvedValue([]),
      projects: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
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
  useSession: () => ({
    org: "acme",
    projects: [],
    me: undefined,
    memberships: [],
  }),
}));

describe("the health a saved connector got", () => {
  beforeEach(() => vi.mocked(api.orgConnector).mockReset());

  it.each([
    [
      "needs_person",
      "answers a person only: tested at a person's sign-in",
      "Needs a person's sign-in",
    ],
    [
      "via_outpost",
      "reached through an outpost: not tested from here",
      "Not tested from here: reached through an outpost",
    ],
  ])(
    "%s is named, not shown raw, and its reason is kept",
    async (status, reason, label) => {
      vi.mocked(api.orgConnector).mockResolvedValue(connector(status, reason));
      showConnector("ada");
      expect(await screen.findByText(label)).toBeInTheDocument();
      expect(screen.queryByText(status)).toBeNull();
      expect(await screen.findByText(reason)).toBeInTheDocument();
    },
  );
});
