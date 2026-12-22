import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import McpCataloguePage from "@/app/connectors/mcp-servers/page";
import { api } from "@/lib/api";
import { GATEWAY_HREF, readOrigin } from "@/lib/egress";

/** The organisation's MCP gateway is a view of the MCP servers page, for its administrators. */
const who = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("next/navigation", () => ({ usePathname: () => "/connectors/mcp-servers", useSearchParams: () => new URLSearchParams(window.location.search), useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: { memberships: [{ org: "acme", role: who.role, project_slug: null }] } }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const none = { items: [], meta: { has_more: false, next_cursor: null } };
  return {
    ...real,
    api: {
      ...real.api,
      mcpCatalogue: vi.fn(async () => ({ entries: [], meta: { origin: "embedded", catalogue_version: "1", generated_at: "2026-12-01" } })),
      mcpRequests: vi.fn(async () => ({ ...none, can_decide: true })),
      orgConnectors: vi.fn(async () => none),
      mcpGateway: vi.fn(async () => ({
        gateway: null,
        updated_by: null,
        updated_at: null,
        assertion: { issuer: "https://t.example.com/orgs/acme", jwks_url: "https://t.example.com/jwks.json", keys: [] },
      })),
    },
  };
});

function page(address = "/connectors/mcp-servers") {
  window.history.replaceState(null, "", address);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <McpCataloguePage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  who.role = "org_admin";
  vi.mocked(api.mcpGateway).mockClear();
});
afterEach(cleanup);

describe("the gateway on the MCP servers page", () => {
  it("opens on the library, and reads the gateway only when its tab is chosen", async () => {
    page();
    const tab = await screen.findByRole("tab", { name: "MCP gateway" });
    expect(tab).toHaveAttribute("aria-selected", "false");
    expect(api.mcpGateway).not.toHaveBeenCalled();
    fireEvent.click(tab);
    expect(await screen.findByLabelText("Endpoint")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "All servers" })).toBeNull();
  });

  it("opens on the gateway from the address the network settings and a rule's origin link to", async () => {
    expect(readOrigin("mcp-gateway:acme").href).toBe(GATEWAY_HREF);
    page(GATEWAY_HREF);
    expect(await screen.findByLabelText("Endpoint")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "MCP gateway" })).toHaveAttribute("aria-selected", "true");
  });

  it("is neither listed nor opened for a member", async () => {
    who.role = "contributor";
    page(GATEWAY_HREF);
    await screen.findByRole("tab", { name: "Library" });
    await waitFor(() => expect(api.mcpRequests).toHaveBeenCalled());
    expect(screen.queryByRole("tab", { name: "MCP gateway" })).toBeNull();
    expect(api.mcpGateway).not.toHaveBeenCalled();
  });
});

describe("readOrigin", () => {
  it("says who asked for a host, and shows an unknown origin as written", () => {
    expect(readOrigin("org-connector:a/b")).toEqual({ label: "Connector a/b", href: "/connectors/installed/a%2Fb" });
    expect(readOrigin("knowledge-source:Docs: the site").label).toBe("Knowledge source Docs: the site");
    expect(readOrigin("manual").label).toBe("Added by hand");
    expect(readOrigin(undefined).label).toBe("Added by hand");
    expect(readOrigin("toString:x")).toEqual({ label: "toString:x" });
    expect(readOrigin("org-connector:")).toEqual({ label: "org-connector:" });
  });
});
