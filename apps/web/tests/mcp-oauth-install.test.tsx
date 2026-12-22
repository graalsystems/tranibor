import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import McpCataloguePage from "@/app/connectors/mcp-servers/page";
import {
  consentOfDraft,
  EMPTY_CONSENT,
  prefilled,
  problemOfConsent,
  readProbe,
} from "@/components/catalogue/oauth-consent-fields";
import type { McpCatalogue, McpCatalogueEntry, McpServerProbe } from "@/lib/types";
import file from "../src/mocks/mcp-catalogue.json";

const { push, install, discover, probe, register, installed } = vi.hoisted(() => ({
  push: vi.fn(),
  install: vi.fn(),
  discover: vi.fn(),
  probe: vi.fn(),
  register: vi.fn(),
  installed: new Map<string, string[]>(),
}));

vi.mock("next/navigation", () => ({ usePathname: () => "/connectors/mcp-servers", useSearchParams: () => new URLSearchParams(window.location.search), useRouter: () => ({ push }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      mcpCatalogue: vi.fn(async () => catalogue()),
      installMcpCatalogueEntry: install,
      discoverConnectorOperations: discover,
      probeMcpServer: probe,
      registerMcpOAuthClient: register,
    },
  };
});

const NOTION = "https://mcp.notion.com/mcp";

/** The shipped file as the API answers an administrator of a deployment that carries a person's sign-in. */
function catalogue(): McpCatalogue {
  const entries = (file.entries as unknown as McpCatalogueEntry[]).map((entry) => ({
    ...structuredClone(entry),
    install_routes: entry.install === "needs_hosting" ? [] : (["direct"] as Array<"direct">),
    can: { install: entry.install !== "needs_hosting", configure_projects: [], enable_projects: [] },
    cannot_reason: null,
    enablement: [],
    installed_as: installed.get(entry.id) ?? [],
    state: installed.has(entry.id) ? ("installed" as const) : ("available" as const),
  }));
  return { ...structuredClone(file), entries } as unknown as McpCatalogue;
}

function discovered(overrides: Partial<NonNullable<McpServerProbe["oauth"]>> = {}): McpServerProbe {
  return {
    url: NOTION,
    host: "mcp.notion.com",
    suggested_name: "notion",
    auth: "oauth",
    egress: "unknown",
    per_person_sign_in: true,
    oauth: {
      resource: NOTION,
      authorization_server: "https://auth.notion.test",
      authorization_endpoint: "https://auth.notion.test/authorize",
      token_endpoint: "https://auth.notion.test/token",
      registration_endpoint: "https://auth.notion.test/register",
      revocation_endpoint: null,
      resource_metadata_url: "https://mcp.notion.com/.well-known/oauth-protected-resource/mcp",
      scopes: ["read", "offline_access"],
      pkce: true,
      dynamic_registration: true,
      redirect_uri: "https://tranibor.test/api/v1/me/connected-accounts/callback",
      problem: null,
      ...overrides,
    },
  };
}

function page() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <McpCataloguePage />
    </QueryClientProvider>,
  );
}

async function openNotion() {
  page();
  fireEvent.click(within(await screen.findByTestId("entry-notion")).getByRole("button", { name: "Install" }));
  return screen.getByRole("dialog");
}

beforeEach(() => {
  for (const mock of [push, install, discover, probe, register]) mock.mockReset();
  installed.clear();
  install.mockResolvedValue({ name: "notion", kind: "mcp", type: "mcp", operations: [] });
  discover.mockResolvedValue({ added: [], changed: [], removed: [], unchanged: 0 });
});

describe("an OAuth server installs for each person's own sign-in (ADR 0261)", () => {
  it("the platform registers itself at the discovered authorization server, then installs with that consent", async () => {
    probe.mockResolvedValue(discovered());
    const consent = {
      authorization_endpoint: "https://auth.notion.test/authorize",
      token_endpoint: "https://auth.notion.test/token",
      client_id: "registered-client",
      client_secret: null,
      scopes: ["read", "offline_access"],
      revocation_endpoint: null,
      resource: NOTION,
    };
    register.mockResolvedValue(consent);
    const drawer = await openNotion();
    expect(drawer).toHaveTextContent("Each person signs in with their own account");
    expect(within(drawer).queryByLabelText("token value")).toBeNull();
    expect(await within(drawer).findByText(/Tranibor registers itself there when you install/)).toBeInTheDocument();
    expect(probe).toHaveBeenCalledWith("acme", { url: NOTION });

    fireEvent.click(within(drawer).getByRole("button", { name: "Install" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(register).toHaveBeenCalledWith("acme", { url: NOTION });
    expect(install).toHaveBeenCalledWith("acme", "notion", {
      name: "notion",
      route: "direct",
      user_consent: consent,
      availability: "selected_projects",
    });
  });

  it("without dynamic registration the administrator types a client, prefilled with the discovered endpoints", async () => {
    probe.mockResolvedValue(discovered({ registration_endpoint: null, dynamic_registration: false }));
    const drawer = await openNotion();
    expect(await within(drawer).findByText(/register a client there by hand/)).toBeInTheDocument();
    expect(drawer).toHaveTextContent("https://tranibor.test/api/v1/me/connected-accounts/callback");
    const submit = within(drawer).getByRole("button", { name: "Install" });
    expect(submit).toBeDisabled();

    fireEvent.change(within(drawer).getByLabelText("Client id"), { target: { value: "typed-client" } });
    expect(within(drawer).getByLabelText("Authorization endpoint")).toHaveValue("https://auth.notion.test/authorize");
    expect(submit).toBeEnabled();
    fireEvent.click(submit);
    await waitFor(() => expect(install).toHaveBeenCalled());
    expect(register).not.toHaveBeenCalled();
    expect(install.mock.calls[0]![2].user_consent).toEqual({
      authorization_endpoint: "https://auth.notion.test/authorize",
      token_endpoint: "https://auth.notion.test/token",
      client_id: "typed-client",
      scopes: ["read", "offline_access"],
      resource: NOTION,
    });
  });

  it("an authorization server that refuses PKCE is said, and nothing is registered", async () => {
    probe.mockResolvedValue(discovered({ pkce: false, problem: "the authorization server does not advertise PKCE `S256`" }));
    const drawer = await openNotion();
    expect(await within(drawer).findByText(/does not advertise PKCE/)).toBeInTheDocument();
    expect(register).not.toHaveBeenCalled();
  });

  it("an installed server offers each member to connect their own account", async () => {
    installed.set("notion", ["notion"]);
    probe.mockResolvedValue(discovered());
    page();
    const link = await within(await screen.findByTestId("entry-notion")).findByTestId("connect-notion");
    expect(link).toHaveAttribute("href", "/me/connected-accounts/notion/connect?org=acme");
    expect(within(screen.getByTestId("entry-github")).queryByText("Connect your account")).toBeNull();
  });
});

describe("the consent draft", () => {
  it("is complete in discover mode, and needs the endpoints and a client id by hand", () => {
    expect(problemOfConsent(EMPTY_CONSENT)).toBeNull();
    const manual = prefilled(EMPTY_CONSENT, discovered());
    expect(manual.mode).toBe("manual");
    expect(manual.scopes).toBe("read offline_access");
    expect(problemOfConsent(manual)).toMatch(/client id/);
    expect(problemOfConsent({ ...manual, client_id: "c" })).toBeNull();
  });

  it("sends a secret and a revocation endpoint only when typed", () => {
    const draft = { ...prefilled(EMPTY_CONSENT, discovered()), client_id: " c ", client_secret: "s" };
    expect(consentOfDraft(draft, NOTION)).toEqual({
      authorization_endpoint: "https://auth.notion.test/authorize",
      token_endpoint: "https://auth.notion.test/token",
      client_id: "c",
      client_secret: "s",
      scopes: ["read", "offline_access"],
      resource: NOTION,
    });
  });

  it("reads a probe: a deployment that cannot carry a sign-in blocks, a server without metadata goes by hand", () => {
    expect(readProbe(undefined).line).toEqual({ key: "assistants.mcp.oauth.looking" });
    expect(readProbe({ ...discovered(), per_person_sign_in: false }).blocked).toEqual({
      key: "assistants.mcp.oauth.noDeployment",
    });
    expect(readProbe({ ...discovered(), per_person_sign_in: false, per_person_sign_in_reason: "not https" }).blocked).toBe(
      "not https",
    );
    expect(readProbe({ ...discovered(), oauth: null, auth: "bearer" }).manual).toBe(true);
    expect(readProbe(discovered()).manual).toBe(false);
  });
});
