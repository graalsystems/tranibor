import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { missingFields, startingValues, type JsonSchema } from "@/components/schema-form";
import type { OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/**
 * S100-18: a plugin's server that each person signs in to declares `user_consent`, an object with its own fields.
 * The administrator sets it up here, without a line of JSON: the fields one by one, what the schema fixes already
 * filled in, and the OAuth client secret typed once.
 */
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));

const SECRET = "store:connector/network/oauth_client_secret";
const { schema } = vi.hoisted(() => ({
  schema: {
    type: "object",
    additionalProperties: false,
    required: ["identity_modes", "user_consent"],
    properties: {
      identity_modes: { type: "array", items: { enum: ["user_consent"] }, default: ["user_consent"] },
      user_consent: {
        type: "object",
        required: ["token_endpoint", "client_id", "client_secret_ref", "scopes", "pkce"],
        properties: {
          token_endpoint: { type: "string", const: "https://network.example/token" },
          client_id: { type: "string" },
          client_secret_ref: { type: "string", default: "store:connector/network/oauth_client_secret" },
          scopes: { type: "array", items: { enum: ["openid", "write", "pages"] }, default: ["openid", "write"] },
          pkce: { const: false },
        },
      },
      daily_limit: { type: "integer", default: 10 },
    },
  },
}));
const { state } = vi.hoisted(() => ({ state: { connector: {} as Record<string, unknown> } }));

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(async () => state.connector),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectorTypes: vi.fn().mockResolvedValue([]),
      listProcedures: vi.fn().mockResolvedValue([]),
      updateOrgConnector: vi.fn(async (_org: string, _name: string, body: { config: Record<string, unknown> }) => {
        state.connector = {
          ...state.connector,
          config: body.config,
          secrets: [{ field: "oauth_client_secret", source: "store", version: null }],
        };
        return state.connector as unknown as OrgConnector;
      }),
      setOrgConnectorSecret: vi.fn(async () => state.connector as unknown as OrgConnector),
    },
  };
});

beforeEach(() => {
  state.connector = {
    name: "network",
    kind: "mcp",
    type: "mcp",
    status: "unconfigured",
    config: {},
    secrets: [],
    operations: [],
    availability: "all_projects",
    enabled_projects: [],
    server: { plugin: "network", version: "0.2.0", server: "network", config_schema: schema, secret_fields: [] },
  };
});

describe("a plugin's server that each person signs in to", () => {
  it("is set up with the client id alone, then its secret is typed once", async () => {
    const { api } = await import("@/lib/api");
    showConnector("network", { openSettings: true });
    const card = await screen.findByTestId("connector-network");
    const endpoint = await within(card).findByLabelText(/token endpoint/);
    expect(endpoint).toHaveValue("https://network.example/token");
    expect(endpoint).toHaveAttribute("readonly");
    expect(within(card).getByLabelText(/pkce/)).toHaveValue("false");
    const save = within(card).getByRole("button", { name: "Save settings" });
    expect(save).toBeDisabled();

    fireEvent.change(within(card).getByLabelText(/client id/), { target: { value: "app-1" } });
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() => expect(api.updateOrgConnector).toHaveBeenCalled());
    expect(vi.mocked(api.updateOrgConnector).mock.calls[0]?.[2]).toEqual({
      config: {
        identity_modes: ["user_consent"],
        user_consent: {
          token_endpoint: "https://network.example/token",
          client_id: "app-1",
          client_secret_ref: SECRET,
          scopes: ["openid", "write"],
          pkce: false,
        },
      },
    });
    expect(await within(card).findByTestId("secret-oauth_client_secret")).toBeInTheDocument();
  });

  it("keeps what was saved, but for a value the schema no longer leaves to choose", () => {
    const saved = { identity_modes: ["user_consent"], user_consent: { client_id: "a", scopes: ["pages"], pkce: true } };
    const start = startingValues(schema as JsonSchema, saved);
    expect(start.user_consent).toMatchObject({ client_id: "a", scopes: ["pages"], pkce: false });
    expect(start).not.toHaveProperty("daily_limit");
    expect(missingFields(schema as JsonSchema, {}, true)).toContain("user_consent.client_id");
  });
});
