import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import IdentityPage from "@/app/admin/identity/page";
import { ApiError, api } from "@/lib/api";
import { withoutCoreRows } from "@/lib/identity";
import type { AdminSection } from "@/lib/types";

/**
 * S44-04: one Identity page. The instance's sign-in was a card on the Platform page and, again, a
 * plugin section reading the same route; a plugin's own identity section was a third entry.
 */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/admin/identity",
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));

const instanceRows: AdminSection = {
  id: "acme-instance-sign-in",
  title: "Instance sign-in",
  icon: "log-in",
  scope: "platform",
  permission: "platform:admin",
  blocks: [
    { kind: "table", title: "Sign-in", list: "/platform/identity", columns: [{ key: "label", label: "Setting" }] },
  ],
};
const sso: AdminSection = {
  id: "acme-sso",
  title: "Single sign-on",
  icon: "fingerprint",
  scope: "organisation",
  permission: "member:manage",
  description: "Your identity provider signs your people in.",
  blocks: [{ kind: "action", label: "Rotate the SCIM token", path: "/orgs/{org}/scim/rotate" }],
};
const limits: AdminSection = {
  id: "acme-limits",
  title: "Limits",
  icon: "gauge",
  scope: "platform",
  permission: "platform:admin",
  blocks: [{ kind: "action", label: "Reset", path: "/limits/reset" }],
};

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      platformIdentity: vi.fn().mockResolvedValue({
        items: [{ key: "oidc.issuer", label: "OIDC issuer", value: "https://sso.example.test", source: "settings" }],
      }),
      adminSections: vi.fn(),
      sectionCall: vi.fn(),
    },
  };
});

describe("the Identity page (S44-04)", () => {
  it("shows the instance's sign-in once, and the plugin's identity sections, not the others", async () => {
    vi.mocked(api.adminSections).mockResolvedValue([instanceRows, sso, limits]);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <IdentityPage />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("https://sso.example.test")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Single sign-on" })).toBeInTheDocument();
    expect(screen.getByText("Your identity provider signs your people in.")).toBeInTheDocument();
    // The plugin's instance section only repeated the card: it is not drawn a second time.
    expect(screen.queryByRole("heading", { name: "Instance sign-in" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Limits" })).toBeNull();
  });

  it("drops only the blocks that read the core's sign-in route", () => {
    const mixed: AdminSection = {
      ...instanceRows,
      blocks: [
        ...instanceRows.blocks,
        { kind: "form", title: "Edit", schema: {}, read: "/ee/identity?x=1", write: "/ee/identity" },
        { kind: "form", title: "Same", schema: {}, read: "/platform/identity?fresh=1", write: "/ee/x" },
      ],
    };
    expect(withoutCoreRows(mixed).blocks.map((b) => ("title" in b ? b.title : ""))).toEqual(["Edit"]);
  });
});

const PEM = "-----BEGIN CERTIFICATE-----\nMIIBsecretbody\n-----END CERTIFICATE-----";
const ee = {
  id: "ee-identity",
  title: "Identity (EE)",
  icon: "fingerprint",
  scope: "organisation",
  permission: "member:manage",
  description: "Metadata at /api/v1/saml/<slug>/metadata.",
  blocks: [
    { kind: "table", title: "Instance rows", list: "/platform/identity", columns: [{ key: "label", label: "Setting" }] },
    {
      kind: "form",
      title: "SAML",
      read: "/orgs/{org}/saml",
      write: "/orgs/{org}/saml",
      schema: {
        type: "object",
        required: ["idp_entity_id"],
        properties: {
          idp_entity_id: { type: "string", title: "IdP entity id" },
          certificate: { type: "string", format: "multiline", title: "Certificate" },
          group_map: { type: "object", additionalProperties: { type: "string" }, title: "Group map" },
        },
      },
    },
    {
      kind: "form",
      title: "OIDC",
      read: "/orgs/{org}/oidc",
      write: "/orgs/{org}/oidc",
      schema: {
        type: "object",
        required: ["issuer"],
        properties: {
          issuer: { type: "string", title: "Issuer" },
          client_secret: { type: "string", format: "password", title: "Client secret" },
        },
      },
    },
    {
      kind: "table",
      title: "SCIM tokens",
      list: "/orgs/{org}/scim/tokens",
      row_key: "id",
      columns: [{ key: "id", label: "Id" }],
    },
    {
      kind: "secret_once",
      label: "create a SCIM token",
      path: "/orgs/{org}/scim/tokens",
      secret_field: "token",
    },
  ],
} as AdminSection;

function mount() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <IdentityPage />
    </QueryClientProvider>,
  );
}

function serve(over: Record<string, unknown> = {}) {
  vi.mocked(api.sectionCall).mockImplementation(async (method: string, path: string) => {
    if (method !== "GET") return path.endsWith("/tokens") ? { token: "scim_abc123" } : {};
    if (path in over) return over[path];
    if (path === "/orgs/acme/saml")
      return { idp_entity_id: "https://idp.example.test/saml", certificate: PEM, group_map: { "eng-admins": "org-admins" }, extra: 1 };
    if (path === "/orgs/acme/oidc") return { issuer: "", client_secret: "hunter2" };
    if (path === "/orgs/acme/scim/tokens") return { items: [{ id: "tok-1" }, { id: "tok-2" }] };
    return {};
  });
}

describe("the Identity page's form blocks are summaries (OR-1209-identity)", () => {
  it("shows a configured form as a summary with a badge, and no textbox before Edit", async () => {
    serve();
    vi.mocked(api.adminSections).mockResolvedValue([ee]);
    mount();
    const card = (await screen.findByRole("heading", { name: "SAML", level: 2 })).closest("section") as HTMLElement;
    expect(await within(card).findByText("Configured")).toBeInTheDocument();
    expect(within(card).getByText("https://idp.example.test/saml")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
    // The core's rows are not drawn a second time as a block.
    expect(screen.queryByText("Instance rows")).toBeNull();
  });

  it("edits in a drawer: Save sends the schema's fields only, closes it and says Saved", async () => {
    serve();
    vi.mocked(api.adminSections).mockResolvedValue([ee]);
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit SAML" });
    fireEvent.change(within(dialog).getByLabelText(/^IdP entity id/), { target: { value: "https://idp2.example.test" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.sectionCall).toHaveBeenCalledWith("PUT", "/orgs/acme/saml", {
        idp_entity_id: "https://idp2.example.test",
        certificate: PEM,
        group_map: { "eng-admins": "org-admins" },
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit SAML" })).toBeNull());
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });

  it("says Not set up, with a Set up button, when a required field is empty", async () => {
    serve();
    vi.mocked(api.adminSections).mockResolvedValue([ee]);
    mount();
    const card = (await screen.findByRole("heading", { name: "OIDC", level: 2 })).closest("section") as HTMLElement;
    expect(await within(card).findByText("Not set up")).toBeInTheDocument();
    expect(within(card).getByText("Not set up yet.")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Set up" })).toBeInTheDocument();
  });

  it("never shows a password's value, nor a whole certificate, and draws a mapping", async () => {
    serve({ "/orgs/acme/oidc": { issuer: "https://sso.example.test", client_secret: "hunter2" } });
    vi.mocked(api.adminSections).mockResolvedValue([ee]);
    mount();
    expect(await screen.findByText("write-only")).toBeInTheDocument();
    expect(screen.queryByText("hunter2")).toBeNull();
    expect(await screen.findByText("-----BEGIN CERTIFICATE-----")).toBeInTheDocument();
    expect(screen.getByText("3 lines")).toBeInTheDocument();
    expect(screen.queryByText(/MIIBsecretbody/)).toBeNull();
    expect(screen.getByText("eng-admins")).toBeInTheDocument();
    expect(screen.getByText("org-admins")).toBeInTheDocument();
  });

  it("keeps the token creation inside its table, and no card of its own", async () => {
    serve();
    vi.mocked(api.adminSections).mockResolvedValue([ee]);
    mount();
    expect(await screen.findByText("tok-1")).toBeInTheDocument();
    const create = screen.getByRole("button", { name: "create a SCIM token" });
    expect(screen.getAllByRole("button", { name: "create a SCIM token" })).toHaveLength(1);
    expect(screen.queryByTestId("secret-once")).toBeNull();
    fireEvent.click(create);
    expect(screen.getAllByRole("button", { name: "create a SCIM token" })).toHaveLength(2);
    fireEvent.click(within(screen.getByTestId("secret-panel")).getByRole("button", { name: "create a SCIM token" }));
    const secret = await screen.findByTestId("secret-once");
    expect(screen.getByTestId("secret-panel")).toContainElement(secret);
    expect(within(secret).getByDisplayValue("scim_abc123")).toBeInTheDocument();
    // One card for the table and its secret: no heading of its own for the secret.
    expect(screen.queryByRole("heading", { name: "create a SCIM token" })).toBeNull();
  });

  it("keeps a row's link on its original block index after a core block in front was dropped", async () => {
    serve();
    vi.mocked(api.adminSections).mockResolvedValue([ee]);
    mount();
    const link = await screen.findByRole("link", { name: "tok-1" });
    expect(link).toHaveAttribute("href", "/admin/x/ee-identity/3/rows/tok-1");
  });

  it("draws the section's description with its paths as code", async () => {
    serve();
    vi.mocked(api.adminSections).mockResolvedValue([ee]);
    mount();
    const path = await screen.findByText("/api/v1/saml/<slug>/metadata");
    expect(path.tagName).toBe("CODE");
  });

  it("shows an empty state when nothing is shown to this reader (403 and no identity section)", async () => {
    vi.mocked(api.platformIdentity).mockRejectedValueOnce(new ApiError(403, { title: "Forbidden" }));
    vi.mocked(api.adminSections).mockResolvedValue([limits]);
    mount();
    expect(await screen.findByText("No identity settings to show")).toBeInTheDocument();
  });

  it("does not show the empty state when the instance's sign-in is readable", async () => {
    vi.mocked(api.adminSections).mockResolvedValue([limits]);
    mount();
    expect(await screen.findByText("https://sso.example.test")).toBeInTheDocument();
    expect(screen.queryByText("No identity settings to show")).toBeNull();
  });

  it("summarises the instance and each block at a glance", async () => {
    serve();
    vi.mocked(api.platformIdentity).mockResolvedValue({
      items: [
        { key: "oidc.issuer", label: "OIDC issuer", value: "https://sso.example.test/realms/x", source: "settings" },
        { key: "oidc.client_secret", label: "OIDC client secret", value: "missing", source: "settings" },
        { key: "dev_login.enabled", label: "Development sign-in", value: "disabled", source: "settings" },
        { key: "mcp.oauth.enabled", label: "MCP door", value: "enabled", source: "settings" },
      ],
    });
    vi.mocked(api.adminSections).mockResolvedValue([ee]);
    mount();
    const glance = (await screen.findByText("At a glance")).closest("section") as HTMLElement;
    expect(await within(glance).findByText("sso.example.test")).toBeInTheDocument();
    expect(within(glance).getByText("missing")).toBeInTheDocument();
    expect(within(glance).getByText("Configured")).toBeInTheDocument();
    expect(within(glance).getByText("Not set up")).toBeInTheDocument();
    expect(await within(glance).findByText("2")).toBeInTheDocument();
  });
});
