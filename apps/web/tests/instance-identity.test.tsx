import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { InstanceIdentityCard } from "@/components/admin/instance-identity";
import { ApiError, api } from "@/lib/api";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import type { PlatformIdentityRow } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, platformIdentity: vi.fn() } };
});

function wrap(node: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>);
}

describe("how people sign in to this instance (S42-03)", () => {
  it("renders the rows and the read-only note", async () => {
    vi.mocked(api.platformIdentity).mockResolvedValue({
      items: [
        { key: "oidc.issuer", label: "OIDC issuer", value: "https://sso.example.test/realms/x", source: "settings" },
        { key: "oidc.client_secret", label: "OIDC client secret", value: "set", source: "settings" },
      ],
    });
    wrap(<InstanceIdentityCard />);
    expect(await screen.findByText("https://sso.example.test/realms/x")).toBeInTheDocument();
    expect(screen.getByText("OIDC issuer")).toBeInTheDocument();
    expect(screen.getByText("set")).toBeInTheDocument();
    expect(screen.queryByText("missing")).toBeNull();
    expect(screen.getByText(/read-only here/)).toBeInTheDocument();
  });

  it("flags a missing secret with a badge", async () => {
    vi.mocked(api.platformIdentity).mockResolvedValue({
      items: [{ key: "oidc.client_secret", label: "OIDC client secret", value: "missing", source: "default" }],
    });
    wrap(<InstanceIdentityCard />);
    expect(await screen.findByText("missing")).toBeInTheDocument();
  });

  it("is hidden for a reader who is not a platform administrator (403)", async () => {
    vi.mocked(api.platformIdentity).mockRejectedValue(new ApiError(403, { title: "Forbidden" }));
    const { container } = wrap(<InstanceIdentityCard />);
    await waitFor(() => expect(api.platformIdentity).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByTestId("instance-identity")).toBeNull());
    expect(container.querySelector("dl")).toBeNull();
    expect(screen.queryByText("How people sign in to this instance")).toBeNull();
  });

  const rows: PlatformIdentityRow[] = [
    { key: "oidc.issuer", label: "OIDC issuer", value: "https://sso.example.test/realms/x", source: "settings" },
    { key: "oidc.client_secret", label: "OIDC client secret", value: "set", source: "settings" },
    { key: "oidc.default_org", label: "Organisation for unprefixed groups", value: "none", source: "default" },
    { key: "oidc.scopes", label: "OIDC scopes", value: "openid email profile", source: "default" },
    {
      key: "oidc.redirect_uri",
      label: "Redirect URI to register at the identity provider",
      value: "https://api.example.test/api/v1/auth/callback",
      source: "derived",
    },
    { key: "mcp.oauth.enabled", label: "MCP door accepts OAuth tokens", value: "disabled", source: "settings" },
    { key: "session.max_age", label: "Session lifetime", value: "8 h", source: "settings" },
    { key: "dev_login.enabled", label: "Development sign-in", value: "enabled", source: "settings" },
    { key: "oidc.discovery", label: "Discovery document", value: "not configured", source: "derived" },
    { key: "weird.thing", label: "Something new", value: "x", source: "settings" },
  ];

  it("groups the rows under headings, an unknown key under Other", async () => {
    vi.mocked(api.platformIdentity).mockResolvedValue({ items: rows });
    wrap(<InstanceIdentityCard />);
    await screen.findByText("OIDC issuer");
    const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual(["OpenID Connect", "MCP OAuth", "Sessions and bootstrap", "Other"]);
    const other = screen.getByRole("region", { name: "Other" });
    expect(within(other).getByText("Something new")).toBeInTheDocument();
    // The grouped lists replace the table.
    expect(screen.getByTestId("instance-identity").querySelector("table")).toBeNull();
  });

  it("draws a state as a badge, an absence muted, and a source marker only when it is not settings", async () => {
    vi.mocked(api.platformIdentity).mockResolvedValue({ items: rows });
    wrap(<InstanceIdentityCard />);
    await screen.findByText("OIDC issuer");
    const secret = screen.getByText("OIDC client secret").closest("div") as HTMLElement;
    expect(within(secret).getByText("set").className).toContain("rounded-pill");
    expect(within(secret).queryByText("default")).toBeNull();
    const dev = screen.getByText("Development sign-in").closest("div") as HTMLElement;
    expect(within(dev).getByText("enabled").className).toContain("rounded-pill");
    const mcp = screen.getByText("MCP door accepts OAuth tokens").closest("div") as HTMLElement;
    expect(within(mcp).getByText("disabled").className).toContain("rounded-pill");
    const discovery = screen.getByText("Discovery document").closest("div") as HTMLElement;
    const unset = within(discovery).getByText("not configured");
    expect(unset.className).toContain("text-ink-muted");
    expect(unset.className).not.toContain("rounded-pill");
    expect(within(discovery).getByText("derived")).toBeInTheDocument();
    const scopes = screen.getByText("OIDC scopes").closest("div") as HTMLElement;
    expect(within(scopes).getByText("default")).toBeInTheDocument();
  });

  it("makes the redirect URI copyable and keeps its whole value in the tooltip", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    vi.mocked(api.platformIdentity).mockResolvedValue({ items: rows });
    wrap(<InstanceIdentityCard />);
    const uri = await screen.findByText("https://api.example.test/api/v1/auth/callback");
    expect(uri).toHaveAttribute("title", "https://api.example.test/api/v1/auth/callback");
    fireEvent.click(
      screen.getByRole("button", { name: "Copy Redirect URI to register at the identity provider" }),
    );
    expect(writeText).toHaveBeenCalledWith("https://api.example.test/api/v1/auth/callback");
  });

  describe("the rows in the console's language (#2957)", () => {
    afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

    it("labels a row from the catalogue, the API's label standing in for a key it does not know", async () => {
      window.localStorage.setItem(LOCALE_KEY, "fr");
      vi.mocked(api.platformIdentity).mockResolvedValue({
        items: [
          { key: "oidc.issuer", label: "OIDC issuer", value: "https://sso.example.test/realms/x", source: "settings" },
          { key: "mcp.oauth.client.cli", label: "MCP OAuth client cli", value: "abc", source: "settings" },
          { key: "x.new", label: "Something new", value: "x", source: "settings" },
        ],
      });
      wrap(<InstanceIdentityCard />);
      const issuer = translate("fr", "admin.instanceIdentity.row.oidc.issuer");
      expect(issuer).not.toBe("OIDC issuer");
      expect(await screen.findByText(issuer)).toBeInTheDocument();
      expect(screen.queryByText("OIDC issuer")).toBeNull();
      const client = translate("fr", "admin.instanceIdentity.row.mcp.oauth.client", { name: "cli" });
      expect(client).toContain("cli");
      expect(screen.getByText(client)).toBeInTheDocument();
      expect(screen.getByText("Something new")).toBeInTheDocument();
    });
  });
});
