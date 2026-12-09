import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { configurationGaps } from "@/components/connectors/configuration-needed";
import { withoutFields } from "@/components/schema-form";
import type { ConnectorType, OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/**
 * OR-1209-02: a plugin server whose descriptor lists its secret fields among the schema's properties and
 * its required fields (dns-ovh, and every published server with a secret) is configured from its page:
 * the secrets are sealed rows (never plain inputs), "save" waits only for the settings, the PATCH carries no
 * secret, and what is missing is named field by field instead of the API's raw error.
 */
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed/dns-ovh",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));

const { dnsOvh, update } = vi.hoisted(() => ({
  update: vi.fn().mockResolvedValue({}),
  dnsOvh: {
    name: "dns-ovh",
    kind: "mcp",
    type: "mcp",
    status: "unconfigured",
    last_error:
      "configuration incomplete: missing endpoint, application_key, zones",
    config: {},
    secrets: [{ field: "_server_token", source: "store", version: 1 }],
    operations: [],
    availability: "all_projects",
    enabled_projects: [],
    server: {
      plugin: "dns-ovh",
      version: "0.1.2",
      server: "dns-ovh",
      config_schema: {
        type: "object",
        required: [
          "endpoint",
          "application_key",
          "application_secret",
          "consumer_key",
          "zones",
        ],
        properties: {
          endpoint: {
            type: "string",
            enum: ["ovh-eu", "ovh-ca"],
            "x-help": "The OVH region.",
          },
          application_key: {
            type: "string",
            "x-help": "From the OVH token page.",
            "x-link": "https://eu.api.ovh.com/createToken/",
          },
          application_secret: {
            type: "string",
            "x-help": "The application secret.",
          },
          consumer_key: { type: "string", "x-help": "The consumer key." },
          zones: { type: "array", items: { type: "string" } },
        },
      },
      secret_fields: ["application_secret", "consumer_key"],
    },
  } as unknown as OrgConnector,
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(async () => dnsOvh),
      updateOrgConnector: update,
      projects: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectorTypes: vi.fn().mockResolvedValue([] as ConnectorType[]),
      listProcedures: vi.fn().mockResolvedValue([]),
    },
  };
});

describe("configurationGaps", () => {
  const base = dnsOvh;
  it("lists the empty settings and the unset secrets", () => {
    expect(configurationGaps(base).map((g) => [g.field, g.secret])).toEqual([
      ["endpoint", false],
      ["application_key", false],
      ["application_secret", true],
      ["consumer_key", true],
      ["zones", false],
    ]);
  });

  it("counts a reference or a sealed value as set, and a lost one (version null) as missing", () => {
    const next = {
      ...base,
      config: { endpoint: "ovh-eu", application_key: "k", zones: ["a.com"] },
      secrets: [
        {
          field: "application_secret",
          source: "reference",
          reference: "env:X",
        },
        { field: "consumer_key", source: "store", version: null },
      ],
    } as unknown as OrgConnector;
    expect(configurationGaps(next).map((g) => g.field)).toEqual([
      "consumer_key",
    ]);
  });

  it("is empty for a connector that is no plugin's server", () => {
    expect(
      configurationGaps({ ...base, server: null } as unknown as OrgConnector),
    ).toEqual([]);
  });

  it("withoutFields drops the properties and required entries", () => {
    const schema = withoutFields(base.server!.config_schema, ["consumer_key"]);
    expect(Object.keys(schema.properties ?? {})).not.toContain("consumer_key");
    expect(schema.required).not.toContain("consumer_key");
  });
});

describe("a plugin server that lists its secrets in its schema", () => {
  it("names what is missing, with its help and link, and never the raw error", async () => {
    showConnector("dns-ovh");
    const panel = await screen.findByTestId("configuration-needed-dns-ovh");
    expect(within(panel).getByText("Configuration needed")).toBeInTheDocument();
    expect(
      within(panel).getByTestId("gap-application_secret"),
    ).toHaveTextContent("secret, sealed");
    expect(within(panel).getByTestId("gap-application_key")).toHaveTextContent(
      "From the OVH token page.",
    );
    expect(
      within(panel).getByRole("link", { name: "Documentation" }),
    ).toHaveAttribute("href", "https://eu.api.ovh.com/createToken/");
    expect(screen.queryByText(/configuration incomplete/)).toBeNull();
  });

  it("opens the settings, with no plain input for a secret and a save that waits only for the settings", async () => {
    showConnector("dns-ovh");
    const card = await screen.findByTestId("connector-dns-ovh");
    expect(await within(card).findByLabelText(/endpoint/)).toBeInTheDocument();
    expect(within(card).queryByLabelText(/application secret \*/)).toBeNull();
    expect(within(card).queryByLabelText(/consumer key \*/)).toBeNull();
    const rows = within(card).getByTestId("secret-application_secret");
    expect(
      within(rows).getByText("The application secret."),
    ).toBeInTheDocument();
    const save = within(card).getByRole("button", { name: "Save settings" });
    expect(save).toBeDisabled();
    fireEvent.change(within(card).getByLabelText(/endpoint/), {
      target: { value: "ovh-eu" },
    });
    fireEvent.change(within(card).getByLabelText(/application key/), {
      target: { value: "ak" },
    });
    fireEvent.change(within(card).getByLabelText(/zones/), {
      target: { value: "example.com" },
    });
    await waitFor(() => expect(save).toBeEnabled());
    fireEvent.click(save);
    await waitFor(() => expect(update).toHaveBeenCalled());
    const body = update.mock.calls[0]![2] as {
      config: Record<string, unknown>;
    };
    expect(Object.keys(body.config)).not.toContain("application_secret");
    expect(Object.keys(body.config)).not.toContain("consumer_key");
    expect(body.config.endpoint).toBe("ovh-eu");
  });

  it("Configure brings the settings back after they were closed", async () => {
    showConnector("dns-ovh");
    const card = await screen.findByTestId("connector-dns-ovh");
    await within(card).findByLabelText(/endpoint/);
    fireEvent.click(
      within(card).getByRole("button", { name: "Close settings" }),
    );
    expect(within(card).queryByLabelText(/endpoint/)).toBeNull();
    fireEvent.click(within(card).getByRole("button", { name: "Configure" }));
    expect(await within(card).findByLabelText(/endpoint/)).toBeInTheDocument();
  });
});
