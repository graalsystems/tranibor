import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import McpCataloguePage from "@/app/connectors/mcp-servers/page";
import type { McpCatalogue, McpCatalogueEntry } from "@/lib/types";
import file from "../src/mocks/mcp-catalogue.json";

const { push, install, discover } = vi.hoisted(() => ({
  push: vi.fn(),
  install: vi.fn(),
  discover: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/mcp-servers", useSearchParams: () => new URLSearchParams(window.location.search),
  useRouter: () => ({ push }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      mcpCatalogue: vi.fn(async () => withSelfHosted()),
      installMcpCatalogueEntry: install,
      discoverConnectorOperations: discover,
    },
  };
});

/** A server each organisation runs itself (finding #953): its address is what the install asks. */
const SELF_HOSTED: McpCatalogueEntry = {
  id: "our-crawler",
  title: "Our crawler",
  description: "A self-hosted crawler's MCP server.",
  publisher: "us",
  official: false,
  reference: false,
  origin: "site",
  transport: "remote",
  remote: null,
  remote_template: {
    url: "{base_url}/t/{tenant}/mcp",
    protocol: "streamable-http",
    refused_domains: ["crawler-cloud.example"],
  },
  required_settings: [
    { name: "base_url", title: "Your instance", description: null, kind: "url" },
    {
      name: "tenant",
      title: "Tenant",
      description: "Your tenant at the instance.",
      kind: "string",
    },
  ],
  auth: "none",
  egress_hosts: [],
  categories: ["search"],
  install: "installable",
  install_routes: ["direct"],
  state: "available",
  installed_as: [],
  egress: "unknown",
  can: { install: true, configure_projects: [], enable_projects: [] },
  cannot_reason: null,
  enablement: [],
};

function withSelfHosted(): McpCatalogue {
  const entries = (file.entries as unknown as McpCatalogueEntry[]).map(
    (entry) => ({
      ...structuredClone(entry),
      can: {
        install: entry.install === "installable",
        configure_projects: [],
        enable_projects: [],
      },
      cannot_reason: null,
      enablement: [],
    }),
  );
  return {
    ...structuredClone(file),
    entries: [...entries, structuredClone(SELF_HOSTED)],
  } as unknown as McpCatalogue;
}

function page() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <McpCataloguePage />
    </QueryClientProvider>,
  );
}

describe("an entry whose address the organisation gives (finding #953)", () => {
  it("asks each setting, shows the address they form and sends them with the install", async () => {
    push.mockReset();
    install.mockReset();
    install.mockResolvedValue({
      name: "our-crawler",
      kind: "mcp",
      type: "mcp",
      operations: [],
    });
    discover.mockResolvedValue({
      added: [],
      changed: [],
      removed: [],
      unchanged: 0,
    });
    page();
    const card = await screen.findByTestId("entry-our-crawler");
    fireEvent.click(within(card).getByTestId("open-our-crawler"));
    expect(
      within(screen.getByRole("dialog")).getByTestId("mcp-detail-settings"),
    ).toHaveTextContent("Your instance, Tenant");
    fireEvent.keyDown(document, { key: "Escape" });

    fireEvent.click(within(card).getByRole("button", { name: "Install" }));
    const drawer = screen.getByRole("dialog");
    const submit = within(drawer).getByRole("button", { name: "Install" });
    const instance = within(drawer).getByLabelText(/Your instance/);
    const tenant = within(drawer).getByLabelText(/Tenant/);
    expect(instance).toHaveAttribute("type", "url");
    expect(instance).toBeRequired();
    expect(submit).toBeDisabled();

    fireEvent.change(instance, {
      target: { value: "https://crawl.acme.example/" },
    });
    expect(submit).toBeDisabled();
    fireEvent.change(tenant, { target: { value: "  " } });
    expect(submit).toBeDisabled();
    fireEvent.change(tenant, { target: { value: "acme" } });
    expect(submit).toBeEnabled();
    expect(within(drawer).getByTestId("install-server-url")).toHaveTextContent(
      "https://crawl.acme.example/t/acme/mcp",
    );

    fireEvent.click(submit);
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(install).toHaveBeenCalledWith("acme", "our-crawler", {
      name: "our-crawler",
      secret_refs: {},
      settings: { base_url: "https://crawl.acme.example/", tenant: "acme" },
      availability: "selected_projects",
    });
  });

  it("asks nothing of an entry with its own address", async () => {
    install.mockReset();
    page();
    const card = await screen.findByTestId("entry-github");
    fireEvent.click(within(card).getByRole("button", { name: "Install" }));
    const drawer = screen.getByRole("dialog");
    expect(within(drawer).queryByTestId("install-settings")).toBeNull();
  });
});
