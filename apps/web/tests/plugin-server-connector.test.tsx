import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import OrgConnectorsPage from "@/app/connectors/installed/page";
import type { ConnectorType, OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/**
 * S43-08: a plugin's server is configured in its connector with the SERVER's schema and secret fields
 * (ADR 0096), not the `mcp` type's `url`; the platform's `_server_token` is not offered; Catalogue →
 * Plugins links to the connector's own page with its settings open (`?settings=open`, OR-1204-22); a former
 * link to the list (`?connector=<server>`) is sent there.
 */
const { replace } = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));

const { servicenow } = vi.hoisted(() => ({
  servicenow: {
    name: "servicenow",
    kind: "mcp",
    type: "mcp",
    status: "unconfigured",
    config: {},
    secrets: [{ field: "_server_token", source: "store", version: 1 }],
    operations: [],
    availability: "all_projects",
    enabled_projects: [],
    server: {
      plugin: "servicenow",
      version: "0.1.0",
      server: "servicenow",
      config_schema: { type: "object", required: ["instance_url"], properties: { instance_url: { type: "string" } } },
      secret_fields: ["client_secret"],
    },
  } as unknown as OrgConnector,
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnectors: vi.fn().mockResolvedValue({ items: [servicenow], meta: { has_more: false, next_cursor: null } }),
      orgConnector: vi.fn(async () => servicenow),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectorTypes: vi.fn().mockResolvedValue([
        {
          kind: "mcp",
          type: "mcp",
          display: "MCP server",
          config_schema: { type: "object", required: ["url"], properties: { url: { type: "string" } } },
          secret_fields: ["token"],
        } as unknown as ConnectorType,
      ]),
      listProcedures: vi.fn().mockResolvedValue([]),
    },
  };
});

afterEach(() => window.history.replaceState(null, "", "/"));

describe("a plugin server's connector", () => {
  it("a former link to the list (?connector=) is sent to the connector's page, its settings open", async () => {
    window.history.replaceState(null, "", "/connectors/installed?connector=servicenow");
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <OrgConnectorsPage />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/connectors/installed/servicenow?settings=open"));
  });

  it("opens with the server's own schema and secrets, never the platform's token", async () => {
    showConnector("servicenow", { openSettings: true });
    const card = await screen.findByTestId("connector-servicenow");
    expect(within(card).getByTestId("plugin-server-servicenow")).toHaveTextContent("The server of the plugin servicenow 0.1.0");
    // Its settings are open, drawn from the server's schema: `instance_url`, not the mcp type's `url`.
    expect(await within(card).findByLabelText(/instance url/)).toBeInTheDocument();
    expect(within(card).queryByLabelText(/^url/)).toBeNull();
    expect(within(card).getByTestId("secret-client_secret")).toBeInTheDocument();
    expect(within(card).queryByTestId("secret-token")).toBeNull();
    expect(within(card).queryByTestId("secret-_server_token")).toBeNull();
    // A plugin's server is uninstalled with its plugin, not from here.
    expect(screen.queryByRole("button", { name: "Uninstall" })).toBeNull();
    expect(screen.getByRole("link", { name: "Uninstalled with its plugin" })).toHaveAttribute("href", "/library/plugins/servicenow");
  });
});
