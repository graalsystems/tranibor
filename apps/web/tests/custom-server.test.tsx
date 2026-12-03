import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { consentConfig, CustomServerForm } from "@/components/catalogue/custom-server";
import { api } from "@/lib/api";
import type { McpServerProbe } from "@/lib/types";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      probeMcpServer: vi.fn(),
      registerMcpOAuthClient: vi.fn(),
      createOrgConnector: vi.fn().mockResolvedValue({ name: "acme-docs" }),
      discoverConnectorOperations: vi.fn().mockResolvedValue({ added: [], changed: [], removed: [] }),
    },
  };
});

const probe = (over: Partial<McpServerProbe>): McpServerProbe =>
  ({
    url: "https://mcp.acme.example/mcp",
    host: "mcp.acme.example",
    suggested_name: "acme-docs",
    auth: "none",
    server: { name: "acme-docs", title: "Acme Docs", icons: [] },
    tools: [{ name: "search", description: "", read_only: true }],
    tool_count: 1,
    egress: "open",
    per_person_sign_in: true,
    ...over,
  }) as McpServerProbe;

function show() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <CustomServerForm org="acme" onDone={() => {}} />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByRole("textbox", { name: "The server's address" }), {
    target: { value: "https://mcp.acme.example/mcp" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Check" }));
}

beforeEach(() => {
  vi.mocked(api.createOrgConnector).mockClear();
  push.mockClear();
});

describe("a custom MCP server (2026-12-02)", () => {
  it("is probed first, then declared as an ordinary mcp connector, and lands on Installed", async () => {
    vi.mocked(api.probeMcpServer).mockResolvedValue(probe({}));
    show();
    const preview = await screen.findByTestId("custom-server-preview");
    expect(preview).toHaveTextContent("Acme Docs");
    expect(preview).toHaveTextContent("No credential");
    expect(preview).toHaveTextContent("Tools: 1 (search)");
    fireEvent.click(screen.getByRole("button", { name: "Install" }));
    await waitFor(() =>
      expect(api.createOrgConnector).toHaveBeenCalledWith("acme", {
        name: "acme-docs",
        type: "mcp",
        kind: "mcp",
        config: { url: "https://mcp.acme.example/mcp" },
        secret_refs: {},
        availability: "selected_projects",
      }),
    );
    await waitFor(() => expect(push.mock.calls[0]![0]).toMatch(/^\/connectors\/installed\?name=acme-docs&discovery=/));
  });

  it("asks for a key when the server wants one, and declares nothing without it", async () => {
    vi.mocked(api.probeMcpServer).mockResolvedValue(probe({ auth: "bearer", tools: null }));
    show();
    expect(await screen.findByTestId("custom-server-preview")).toHaveTextContent("A key");
    expect(screen.getByRole("button", { name: "Install" })).toBeDisabled();
  });

  it("registers the platform for each person's sign-in, and refuses a server it cannot carry", async () => {
    vi.mocked(api.probeMcpServer).mockResolvedValue(probe({ auth: "oauth", tools: null }));
    vi.mocked(api.registerMcpOAuthClient).mockResolvedValue({
      authorization_endpoint: "https://auth.acme.example/authorize",
      token_endpoint: "https://auth.acme.example/token",
      client_id: "c1",
      scopes: ["read"],
      resource: "https://mcp.acme.example/mcp",
    });
    show();
    await screen.findByTestId("custom-server-preview");
    fireEvent.click(screen.getByRole("button", { name: "Install" }));
    await waitFor(() => expect(api.createOrgConnector).toHaveBeenCalled());
    expect(vi.mocked(api.createOrgConnector).mock.calls[0]![1].config).toEqual(
      consentConfig("https://mcp.acme.example/mcp", {
        authorization_endpoint: "https://auth.acme.example/authorize",
        token_endpoint: "https://auth.acme.example/token",
        client_id: "c1",
        scopes: ["read"],
        resource: "https://mcp.acme.example/mcp",
      }),
    );
  });

  it("does not install a server whose sign-in the deployment cannot carry", async () => {
    vi.mocked(api.probeMcpServer).mockResolvedValue(
      probe({ auth: "oauth", per_person_sign_in: false, per_person_sign_in_reason: "the API is not on https" }),
    );
    show();
    expect(await screen.findByTestId("custom-server-preview")).toHaveTextContent("the API is not on https");
    expect(screen.queryByRole("button", { name: "Install" })).toBeNull();
  });

  it("refuses a client the server registered with a secret, which only the library's install seals", async () => {
    vi.mocked(api.probeMcpServer).mockResolvedValue(probe({ auth: "oauth" }));
    vi.mocked(api.registerMcpOAuthClient).mockResolvedValue({
      authorization_endpoint: "a",
      token_endpoint: "b",
      client_id: "c",
      client_secret: "s",
      scopes: [],
    });
    show();
    await screen.findByTestId("custom-server-preview");
    fireEvent.click(screen.getByRole("button", { name: "Install" }));
    expect(await screen.findByText(/issued a client secret/)).toBeInTheDocument();
    expect(api.createOrgConnector).not.toHaveBeenCalled();
  });
});
