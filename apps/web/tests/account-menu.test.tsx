import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TopNav } from "@/app/top-nav";
import { personName } from "@/components/account/account-menu";
import { api, ApiError } from "@/lib/api";
import { ThemeProvider } from "@/lib/theme";

/** Who is signed in is a menu under their name: account, tokens, theme, sign out. */
const session = vi.hoisted(() => ({
  me: null as null | Record<string, unknown>,
  deconnecter: vi.fn(),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ me: session.me, orgs: [], org: "acme", selectOrg: vi.fn(), deconnecter: session.deconnecter }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      edition: vi.fn().mockResolvedValue({ edition: "community", features: [] }),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      workItems: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      orgActions: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      myRunners: vi.fn(),
    },
  };
});

/** What `GET /me/runners` answers where personal runners are off (`require_served`). */
const notServed = () =>
  new ApiError(404, { title: "Not Found", detail: "personal runners are not served on this deployment (`TRANIBOR_PERSONAL_RUNNERS`)" });

/** A retry, where the console makes one, comes at once: a test that counts the requests does not wait a second for it. */
function wrap(): QueryClient {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <ThemeProvider>
        <TopNav />
      </ThemeProvider>
    </QueryClientProvider>,
  );
  return client;
}

const accountButton = () => screen.getByRole("button", { name: "Account of Ada Lovelace" });
const panel = () => document.getElementById(accountButton().getAttribute("aria-controls")!)!;
/** The read of `/me/runners` has ended, retries included. */
const settled = (client: QueryClient, status: "success" | "error") =>
  waitFor(() => {
    const state = client.getQueryState(["my-runners"]);
    expect(state?.status).toBe(status);
    expect(state?.fetchStatus).toBe("idle");
  });

describe("the account menu", () => {
  beforeEach(() => {
    session.me = { id: "u1", display_name: "Ada Lovelace", email: "ada@globex.test", memberships: [] };
    session.deconnecter.mockClear();
    vi.mocked(api.myRunners).mockReset().mockRejectedValue(notServed());
  });

  it("shows the person's name, not a menu's worth of controls, in the header", () => {
    wrap();
    expect(accountButton()).toHaveAttribute("aria-expanded", "false");
    expect(accountButton()).toHaveTextContent("Ada Lovelace");
    // The theme and the sign-out wait in the menu: the header no longer carries them loose.
    expect(screen.queryByRole("radio", { name: "Light" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });

  it("opens on the account, the tokens, the theme and signing out", () => {
    wrap();
    fireEvent.click(accountButton());
    expect(accountButton()).toHaveAttribute("aria-expanded", "true");
    const panel = document.getElementById(accountButton().getAttribute("aria-controls")!)!;
    expect(within(panel).getByText("ada@globex.test")).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: "My account" })).toHaveAttribute("href", "/account");
    expect(within(panel).getByRole("link", { name: "My sessions" })).toHaveAttribute("href", "/account#sessions");
    expect(within(panel).getByRole("link", { name: "My access tokens" })).toHaveAttribute("href", "/account#tokens");
    expect(within(panel).getByRole("link", { name: "Connect my assistant" })).toHaveAttribute("href", "/integrations");
    expect(within(panel).getByRole("radio", { name: "Light" })).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: "Sign out" }));
    expect(session.deconnecter).toHaveBeenCalledOnce();
  });

  it("a member who administers nothing connects their assistant from it, narrow screens included (S91-39)", () => {
    session.me = {
      id: "u2",
      display_name: "Ada Lovelace",
      email: "ada@globex.test",
      memberships: [{ org: "acme", project: null, role: "viewer" }],
    };
    wrap();
    fireEvent.click(accountButton());
    expect(within(panel()).getByRole("link", { name: "Connect my assistant" })).toHaveAttribute("href", "/integrations");
    fireEvent.keyDown(window, { key: "Escape" });
    // Below 1280 px, the "menu" panel lists the account's entries itself.
    fireEvent.click(screen.getByRole("button", { name: /^Menu/ }));
    const narrow = document.getElementById("menu-principal")!;
    expect(within(narrow).getByRole("link", { name: "Connect my assistant" })).toHaveAttribute("href", "/integrations");
  });

  it("closes on Escape, giving the focus back, and on a click outside", () => {
    wrap();
    fireEvent.click(accountButton());
    fireEvent.keyDown(window, { key: "Escape" });
    expect(accountButton()).toHaveAttribute("aria-expanded", "false");
    expect(accountButton()).toHaveFocus();
    fireEvent.click(accountButton());
    fireEvent.pointerDown(document.body);
    expect(accountButton()).toHaveAttribute("aria-expanded", "false");
  });

  it("signed out: a sign-in link and the theme, no menu", () => {
    session.me = null;
    wrap();
    expect(screen.queryByRole("button", { name: /^Account of/ })).toBeNull();
    expect(screen.getAllByRole("link", { name: "Sign in" }).length).toBeGreaterThan(0);
    expect(screen.getByRole("radio", { name: "Light" })).toBeInTheDocument();
  });

  it("names a person by their name, else by their address", () => {
    expect(personName({ display_name: "Ada Lovelace", email: "v@x.test" })).toBe("Ada Lovelace");
    expect(personName({ display_name: "  ", email: "v@x.test" })).toBe("v@x.test");
  });
});

/**
 * My runner in the account menu (S89-90): linked only where the deployment serves personal runners, which
 * `GET /me/runners` alone says. Asked when the panel opens, never while it is closed.
 */
describe("the account menu's link to My runner", () => {
  beforeEach(() => {
    session.me = { id: "u1", display_name: "Ada Lovelace", email: "ada@globex.test", memberships: [] };
    vi.mocked(api.myRunners).mockReset();
  });

  it("links to My runner once /me/runners answered a list, and asks nothing while the menu is closed", async () => {
    vi.mocked(api.myRunners).mockResolvedValue({ items: [] });
    wrap();
    expect(api.myRunners).not.toHaveBeenCalled();
    fireEvent.click(accountButton());
    const link = await within(panel()).findByRole("link", { name: "My runner" });
    expect(link).toHaveAttribute("href", "/me/runners");
    // After the tokens, with the person's other things.
    const names = within(panel()).getAllByRole("link").map((item) => item.textContent);
    expect(names).toEqual(["My account", "My sessions", "My access tokens", "Connect my assistant", "My apps", "My runner"]);
    // The list is kept: closing and opening again does not ask a second time.
    fireEvent.click(accountButton());
    fireEvent.click(accountButton());
    expect(within(panel()).getByRole("link", { name: "My runner" })).toBeInTheDocument();
    expect(api.myRunners).toHaveBeenCalledTimes(1);
  });

  it("shows no link and no error where /me/runners answers 404, and does not retry", async () => {
    vi.mocked(api.myRunners).mockRejectedValue(notServed());
    const client = wrap();
    fireEvent.click(accountButton());
    await settled(client, "error");
    expect(api.myRunners).toHaveBeenCalledTimes(1);
    expect(within(panel()).queryByRole("link", { name: "My runner" })).toBeNull();
    expect(within(panel()).getAllByRole("link")).toHaveLength(5);
    expect(panel()).not.toHaveTextContent(/not served|not turned on|could not/i);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows no link and no error when /me/runners fails otherwise, after the one retry of any read", async () => {
    vi.mocked(api.myRunners).mockRejectedValue(new ApiError(500, { title: "Internal Server Error" }));
    const client = wrap();
    fireEvent.click(accountButton());
    await settled(client, "error");
    expect(api.myRunners).toHaveBeenCalledTimes(2);
    expect(within(panel()).queryByRole("link", { name: "My runner" })).toBeNull();
    expect(panel()).not.toHaveTextContent(/internal server error|could not/i);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
