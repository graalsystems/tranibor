import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { configurationGaps } from "@/components/connectors/configuration-needed";
import { ApiError, api } from "@/lib/api";
import type { OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/**
 * S100-21 (#3977): a plugin's server that does not answer says the step left to do (what to give, that it is
 * starting) instead of the HTTP client's words, which stay for a real failure, after what gave no answer.
 */
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed/network",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(),
      discoverConnectorOperations: vi.fn(),
      askConnectors: vi.fn().mockResolvedValue({ items: [] }),
      orgGroups: vi.fn().mockResolvedValue({ items: [] }),
      projects: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectorTypes: vi.fn().mockResolvedValue([]),
      listProcedures: vi.fn().mockResolvedValue([]),
    },
  };
});

const RAW = "All connection attempts failed";
const SCHEMA = {
  type: "object",
  required: ["identity_modes", "user_consent"],
  properties: {
    identity_modes: { type: "array", default: ["user_consent"] },
    user_consent: {
      type: "object",
      required: ["token_endpoint", "client_id", "client_secret_ref"],
      properties: {
        token_endpoint: { type: "string", const: "https://network.example/t" },
        client_id: { type: "string" },
        client_secret_ref: { type: "string", default: "store:x" },
      },
    },
  },
};
const COMPLETE = {
  identity_modes: ["user_consent"],
  user_consent: {
    token_endpoint: "https://network.example/t",
    client_id: "app-1",
    client_secret_ref: "store:x",
  },
};
const SEALED = [{ field: "oauth_client_secret", source: "store", version: 1 }];

const network = (over: Record<string, unknown>) =>
  ({
    name: "network",
    kind: "mcp",
    type: "mcp",
    status: "deployed",
    last_error: null,
    url: "http://network.plugins.svc:8080/mcp",
    config: COMPLETE,
    secrets: SEALED,
    operations: [],
    availability: "all_projects",
    enabled_projects: [],
    server: {
      plugin: "network",
      version: "0.2.0",
      server: "network",
      config_schema: SCHEMA,
      secret_fields: [],
    },
    ...over,
  }) as unknown as OrgConnector;

const fields = (over: Record<string, unknown>) =>
  configurationGaps(network(over)).map((gap) => [gap.label, gap.secret]);

beforeEach(() => vi.mocked(api.orgConnector).mockReset());
afterEach(() => vi.mocked(api.discoverConnectorOperations).mockReset());

describe("what a plugin's server lacks", () => {
  it("is named by the field to give, not by the object that holds it", () => {
    expect(fields({ config: {}, secrets: [] })).toEqual([["client id", false]]);
  });

  it("counts the secret a setting refers to until it is typed", () => {
    const unset = [{ ...SEALED[0], version: null }];
    expect(fields({ secrets: unset })).toEqual([["oauth client secret", true]]);
    expect(fields({})).toEqual([]);
  });

  it("does not ask for the platform's own token", () => {
    const own = { field: "_server_token", source: "store", version: null };
    expect(fields({ secrets: [...SEALED, own] })).toEqual([]);
  });

  it("names what the form fills in when only saving is left", () => {
    expect(
      fields({ config: { user_consent: COMPLETE.user_consent } }),
    ).toEqual([["identity modes", false]]);
  });
});

describe("the page of a plugin's connector", () => {
  it("names what to give when the server was asked too early", async () => {
    vi.mocked(api.orgConnector).mockResolvedValue(
      network({ config: {}, secrets: [], status: "error", last_error: RAW }),
    );
    showConnector("network");
    const needed = await screen.findByTestId("configuration-needed-network");
    expect(within(needed).getByText("client id")).toBeInTheDocument();
    expect(screen.queryByText(RAW)).toBeNull();
  });

  it("says that the server is starting", async () => {
    vi.mocked(api.orgConnector).mockResolvedValue(
      network({ last_error: "the server is starting: not ready" }),
    );
    showConnector("network");
    expect(await screen.findByTestId("starting-network")).toHaveTextContent(
      "The server is starting.",
    );
    expect(screen.getByText("Starting")).toBeInTheDocument();
    expect(screen.queryByText("deployed")).toBeNull();
  });

  it("keeps the words of a failure, after what gave no answer", async () => {
    vi.mocked(api.orgConnector).mockResolvedValue(
      network({ status: "error", last_error: RAW }),
    );
    showConnector("network");
    expect(
      await screen.findByText(
        `The platform got no usable answer from the server at http://network.plugins.svc:8080/mcp. Details: ${RAW}`,
      ),
    ).toBeInTheDocument();
  });

  it("answers Discover with the step left to do, read again from the connector", async () => {
    vi.mocked(api.orgConnector)
      .mockResolvedValueOnce(network({}))
      .mockResolvedValue(network({ last_error: "the server is starting" }));
    vi.mocked(api.discoverConnectorOperations).mockRejectedValue(
      new ApiError(409, { title: "State conflict", detail: "raw words" }),
    );
    showConnector("network");
    fireEvent.click(await screen.findByRole("button", { name: "Discover" }));
    await waitFor(() =>
      expect(screen.getAllByText(/^The server is starting\./)).toHaveLength(2),
    );
    expect(screen.queryByText(/raw words/)).toBeNull();
  });

  it("answers Discover with the API's words for a failure", async () => {
    vi.mocked(api.orgConnector).mockResolvedValue(
      network({ status: "error", last_error: RAW }),
    );
    vi.mocked(api.discoverConnectorOperations).mockRejectedValue(
      new ApiError(502, { title: "Error", detail: "HTTP 401" }),
    );
    showConnector("network");
    fireEvent.click(await screen.findByRole("button", { name: "Discover" }));
    expect(await screen.findByText(/HTTP 401/)).toBeInTheDocument();
  });
});
