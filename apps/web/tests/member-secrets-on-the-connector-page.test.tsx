import { screen, within } from "@testing-library/react";
import { cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ConnectorType, OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/**
 * ADR 0278: a connector whose plugin server asks each member for a secret shows its administrator who has set
 * one; no one else sees the card, and a server that asks none shows none.
 */
const person = vi.hoisted(() => ({ role: "org_admin" as string | null }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed/boond",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "acme",
    me: { memberships: person.role ? [{ org: "acme", role: person.role, project_slug: null }] : [] },
  }),
}));

const { boond, plain } = vi.hoisted(() => {
  const base = {
    kind: "mcp",
    type: "mcp",
    status: "deployed",
    config: {},
    secrets: [],
    operations: [],
    availability: "all_projects",
    enabled_projects: [],
  };
  const server = {
    plugin: "boond",
    version: "0.1.0",
    server: "boond",
    config_schema: { type: "object", properties: {} },
    secret_fields: ["client_key"],
  };
  return {
    boond: {
      ...base,
      name: "boond",
      server: { ...server, member_secret_fields: [{ name: "user_token", title: "Your BoondManager user token" }] },
    } as unknown as OrgConnector,
    plain: { ...base, name: "plain", server: { ...server, member_secret_fields: [] } } as unknown as OrgConnector,
  };
});

const connectorMemberSecrets = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(async (_org: string, name: string) => (name === "boond" ? boond : plain)),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectorTypes: vi.fn().mockResolvedValue([
        { kind: "mcp", type: "mcp", display: "MCP server", config_schema: { type: "object" }, secret_fields: [] } as unknown as ConnectorType,
      ]),
      listProcedures: vi.fn().mockResolvedValue([]),
      connectorMemberSecrets,
    },
  };
});

afterEach(() => {
  cleanup();
  connectorMemberSecrets.mockReset();
  person.role = "org_admin";
});

describe("the members' secrets on a connector's page", () => {
  it("shows the administrator who has set one", async () => {
    connectorMemberSecrets.mockResolvedValue({
      connector: "boond",
      fields: [{ name: "user_token", title: "Your BoondManager user token" }],
      members: [{ user_id: "u2", email: "claire@acme.dev", display_name: null, fields: [{ name: "user_token", updated_at: "2026-12-08T09:00:00Z" }] }],
    });
    showConnector("boond");
    const card = await screen.findByTestId("connector-boond");
    const held = await within(card).findByTestId("member-secrets-claire@acme.dev");
    expect(within(held).getByText("Your BoondManager user token")).toBeTruthy();
    expect(connectorMemberSecrets).toHaveBeenCalledWith("acme", "boond");
  });

  it("shows nothing to someone who is not the organisation's administrator", async () => {
    person.role = "contributor";
    showConnector("boond");
    await screen.findByTestId("connector-boond");
    expect(screen.queryByText("Members' own secrets")).toBeNull();
    expect(connectorMemberSecrets).not.toHaveBeenCalled();
  });

  it("shows nothing for a server that asks no member for a secret", async () => {
    showConnector("plain");
    await screen.findByTestId("connector-plain");
    expect(screen.queryByText("Members' own secrets")).toBeNull();
    expect(connectorMemberSecrets).not.toHaveBeenCalled();
  });
});
