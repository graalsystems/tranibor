import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { fireEvent } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AccountPage from "@/app/account/page";
import AdminPage from "@/app/admin/page";
import { api } from "@/lib/api";
import { ThemeProvider } from "@/lib/theme";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/account" }));

/** The Roles card, on My account, lists roles by scope, not by repeating the organisation (S40-07). */
const memberships = vi.hoisted(() => ({ list: [] as unknown[] }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "northwind",
    me: {
      display_name: "Vincent Devillers",
      email: "v@example.test",
      last_login_at: "2026-11-08T08:00:00Z",
      memberships: memberships.list,
    },
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      edition: vi.fn(),
      myTokens: vi.fn().mockResolvedValue({
        items: [
          { id: "t1", name: "laptop-cli", scopes: ["*"], expires_at: null, last_used_at: null },
          { id: "t2", name: "old-ci", scopes: ["*"], expires_at: "2026-01-01T00:00:00Z", last_used_at: null },
        ],
        meta: { has_more: false, next_cursor: null },
      }),
      mySessions: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      myLinkedAccounts: vi.fn().mockResolvedValue({ items: [], instances: [] }),
      myConnectorSecrets: vi.fn().mockResolvedValue({ items: [] }),
      // Off unless the operator turned it on (ADR 0297): the route is a 404, and the page shows nothing of it.
      myLentSubscriptions: vi.fn().mockRejectedValue(new real.ApiError(404, { title: "Not Found" })),
      myPushSubscriptions: vi.fn().mockResolvedValue({ items: [] }),
      endSession: vi.fn().mockResolvedValue(undefined),
      endOtherSessions: vi.fn().mockResolvedValue({ ended: 1 }),
      policyCeiling: vi.fn().mockResolvedValue({}),
      authMethods: vi.fn().mockResolvedValue({ posture: "organisation", door: null, methods: ["identity_provider"] }),
    },
  };
});

const row = (org: string, role: string, project_slug?: string) => ({ org, role, project_slug: project_slug ?? null });

/** The Roles card; the Organisation card (S40-24), in the administration, names the slug on its own. */
const rolesCard = () => screen.getByRole("heading", { name: "Roles" }).closest("section")!;

function wrap(Page: () => React.ReactNode = AccountPage) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ThemeProvider>
        <Page />
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

describe("my account, your roles", () => {
  beforeEach(() => {
    memberships.list = [
      row("northwind", "org_admin"),
      row("northwind", "project_owner", "essai-it4it"),
      row("northwind", "project_owner", "billing"),
    ];
  });

  it("community: platform : org_admin, project/<slug> : role, no organisation slug", async () => {
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
    wrap();
    const list = await screen.findByRole("list", { name: "Your roles" });
    await waitFor(() =>
      expect(within(list).getAllByTestId("membership").map((li) => li.textContent)).toEqual([
        "platform : org_admin",
        "project/billing : project_owner",
        "project/essai-it4it : project_owner",
      ]),
    );
    expect(within(list).queryByText(/northwind/)).toBeNull();
    expect(within(rolesCard()).queryByText("northwind")).toBeNull();
  });

  it("enterprise: the organisation named once, 'organisation : org_admin', a group per organisation", async () => {
    memberships.list = [...memberships.list, row("acme", "contributor")];
    vi.mocked(api.edition).mockResolvedValue({ edition: "enterprise", features: ["multi_org"] } as never);
    wrap();
    const list = await screen.findByRole("list", { name: "Your roles in northwind" });
    expect(within(list).getAllByTestId("membership")[0]!.textContent).toBe("organisation : org_admin");
    expect(within(rolesCard()).getAllByText("northwind")).toHaveLength(1);
    expect(screen.getByRole("list", { name: "Your roles in acme" })).toBeTruthy();
  });

  it("holds what is the person's: profile, sessions, access tokens, linked accounts, connector secrets, roles and preferences", async () => {
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
    listSessions([]);
    wrap();
    expect(screen.getByRole("heading", { level: 1, name: "My account" })).toBeTruthy();
    const titles = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(titles).toEqual(["Profile", "Sessions", "Notifications", "Where I am told", "Access tokens", "Linked accounts", "Your secrets for connectors", "Roles", "Preferences"]);
    // The side index leads to each of them.
    const index = screen.getByRole("navigation", { name: "Account sections" });
    expect(within(index).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
      "#profile",
      "#sessions",
      "#notifications",
      "#notice-channels",
      "#tokens",
      "#linked-accounts",
      "#connector-secrets",
      "#roles",
      "#preferences",
    ]);
    const profile = screen.getByRole("heading", { name: "Profile" }).closest("section")!;
    expect(within(profile).getByText("Vincent Devillers")).toBeTruthy();
    expect(within(profile).getByText("v@example.test")).toBeTruthy();
    // The photo is uploaded here (ADR 0162): initials until there is one.
    expect(within(profile).getByTestId("avatar-initials").textContent).toBe("VD");
    expect(within(profile).getByRole("button", { name: "Upload a photo" })).toBeTruthy();
    const preferences = screen.getByRole("heading", { name: "Preferences" }).closest("section")!;
    expect(within(preferences).getByRole("radio", { name: "Light" })).toBeTruthy();
    const tokens = screen.getByRole("heading", { name: "Access tokens" }).closest("section")!;
    expect(tokens.id).toBe("tokens");
    expect(await within(tokens).findByText("laptop-cli")).toBeTruthy();
    // Creating a token opens its own page (ADR 0265 §4).
    expect(within(tokens).getByRole("link", { name: "New access token" })).toHaveAttribute("href", "/account/tokens/new");
    // An expired token says so.
    const old = within(tokens).getByText("old-ci").closest("tr")!;
    expect(within(old).getByText("Expired")).toBeTruthy();
    // My AI accounts is not served here (the route answered 404): no card, no index entry, no error.
    await waitFor(() => expect(api.myLentSubscriptions).toHaveBeenCalledWith("northwind"));
    expect(screen.queryByRole("heading", { name: "My AI accounts" })).toBeNull();
    expect(document.getElementById("lent-subscription")).toBeNull();
  });

  it("adds My AI accounts, after the connector secrets, where the deployment lets a person lend one (ADR 0297)", async () => {
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
    listSessions([]);
    const notServed = vi.mocked(api.myLentSubscriptions).getMockImplementation();
    vi.mocked(api.myLentSubscriptions).mockResolvedValue({ open: true, items: [{ provider: "anthropic", lent: false, updated_at: null }] });
    try {
      wrap();
      const card = (await screen.findByRole("heading", { level: 2, name: "My AI accounts" })).closest("section")!;
      expect(card.id).toBe("lent-subscription");
      const titles = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
      expect(titles.slice(titles.indexOf("Your secrets for connectors"))).toEqual(["Your secrets for connectors", "My AI accounts", "Roles", "Preferences"]);
      const index = screen.getByRole("navigation", { name: "Account sections" });
      const links = within(index).getAllByRole("link").map((a) => a.getAttribute("href"));
      expect(links.slice(links.indexOf("#connector-secrets"))).toEqual(["#connector-secrets", "#lent-subscription", "#roles", "#preferences"]);
      expect(within(index).getByRole("link", { name: "My AI accounts" })).toBeTruthy();
    } finally {
      vi.mocked(api.myLentSubscriptions).mockImplementation(notServed!);
    }
  });
});

const SESSIONS = [
  {
    id: "s-here",
    channel: "oidc",
    kind: "browser" as const,
    created_at: "2026-11-09T08:00:00Z",
    expires_at: "2099-11-09T16:00:00Z",
    last_seen_at: "2026-11-09T09:00:00Z",
    user_agent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36",
    ip: "203.0.113.24",
    current: true,
  },
  {
    id: "s-phone",
    channel: "oidc",
    kind: "browser" as const,
    created_at: "2026-11-09T07:00:00Z",
    expires_at: "2099-11-09T15:00:00Z",
    last_seen_at: "2026-11-09T07:30:00Z",
    user_agent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Version/18.1 Mobile/15E148 Safari/604.1",
    ip: "198.51.100.7",
    current: false,
  },
];

/** The server's answer: `current` filters in SQL, so the mock filters the same way (ADR 0206). */
function listSessions(all: typeof SESSIONS) {
  vi.mocked(api.mySessions).mockImplementation(async (params = {}) => ({
    items: all.filter((s) => params.current === undefined || s.current === params.current),
    meta: { has_more: false, next_cursor: null },
  }));
}

describe("my account, your sessions (ADR 0130)", () => {
  beforeEach(() => {
    memberships.list = [row("northwind", "org_admin")];
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
  });

  const sessionsCard = () => screen.getByRole("heading", { name: "Sessions" }).closest("section")!;

  it("lists each browser, this one marked, with its address", async () => {
    listSessions(SESSIONS);
    wrap();
    const list = await screen.findByRole("table", { name: "Your sessions" });
    const rows = (await within(list).findAllByTestId("session")).map((cell) => cell.closest("tr")!);
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("Chrome on Windows")).toBeTruthy();
    expect(within(rows[0]!).getByText("This session")).toBeTruthy();
    expect(within(rows[1]!).getByText("Safari on iOS")).toBeTruthy();
    expect(rows[1]!.textContent).toContain("198.51.100.7");
  });

  it("ends another session after a confirmation", async () => {
    listSessions(SESSIONS);
    wrap();
    const rows = (await within(await screen.findByRole("table", { name: "Your sessions" })).findAllByTestId("session")).map(
      (cell) => cell.closest("tr")!,
    );
    fireEvent.click(within(rows[1]!).getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(within(sessionsCard()).getByRole("button", { name: "End" }));
    expect(api.endSession).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "End the session" }));
    await waitFor(() => expect(api.endSession).toHaveBeenCalledWith("s-phone"));
  });

  it("signs out of every other session, and offers it only when there is one", async () => {
    listSessions(SESSIONS);
    wrap();
    fireEvent.click(await within(sessionsCard()).findByRole("button", { name: "Sign out of all other sessions" }));
    fireEvent.click(await screen.findByRole("button", { name: "Sign out of the other sessions" }));
    await waitFor(() => expect(api.endOtherSessions).toHaveBeenCalledOnce());
  });

  it("alone, offers nothing to end", async () => {
    listSessions([SESSIONS[0]!]);
    wrap();
    await within(sessionsCard()).findByText("This session");
    expect(within(sessionsCard()).queryByRole("button", { name: "Sign out of all other sessions" })).toBeNull();
  });

  it("says why this browser is not listed when it signed in before sessions were recorded", async () => {
    listSessions([SESSIONS[1]!]);
    wrap();
    expect(await within(sessionsCard()).findByText(/signed in before sessions were listed/)).toBeTruthy();
  });
});

describe("my account, on a personal installation (ADR 0242 §4)", () => {
  it("leads to pairing a phone on the computer, and nowhere else", async () => {
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
    vi.mocked(api.authMethods).mockResolvedValue({ posture: "personal", door: "loopback", methods: ["owner"] });
    wrap();
    const link = await screen.findByRole("link", { name: "Pair a phone" });
    expect(link.getAttribute("href")).toBe("/account/devices");
  });

  it.each([
    { posture: "personal", door: "relay", methods: ["device_pairing"] },
    { posture: "organisation", door: null, methods: ["identity_provider"] },
  ] as const)("offers no pairing through the relay or to an organisation: %o", async (methods) => {
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
    vi.mocked(api.authMethods).mockResolvedValue({ ...methods, methods: [...methods.methods] });
    wrap();
    await waitFor(() => expect(api.authMethods).toHaveBeenCalled());
    await screen.findByRole("heading", { name: "Roles" });
    expect(screen.queryByRole("link", { name: "Pair a phone" })).toBeNull();
  });
});

describe("administration overview", () => {
  it("opens with the Organisation card, and holds nothing of the signed-in person (S40-24)", async () => {
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
    vi.mocked(api.myTokens).mockClear();
    wrap(AdminPage);
    const titles = (await screen.findAllByRole("heading")).map((h) => h.textContent);
    expect(titles[0]).toBe("Organisation");
    expect(await screen.findByLabelText("Display name")).toBeTruthy();
    for (const title of ["Session", "Roles", "Profile", "Preferences", "Access tokens", "My access tokens"])
      expect(screen.queryByRole("heading", { name: title })).toBeNull();
    expect(screen.queryByRole("button", { name: /Create an API token/ })).toBeNull();
    expect(api.myTokens).not.toHaveBeenCalled();
  });

  it("keeps the network on its own page: no network card on the overview (S44-04)", async () => {
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
    wrap(AdminPage);
    await screen.findByRole("heading", { name: "Organisation" });
    for (const title of ["What agents may reach", "Network access", "Outbound proxy", "Network activity"])
      expect(screen.queryByRole("heading", { name: title })).toBeNull();
  });
});

describe("my account reads at a glance (S91-34)", () => {
  beforeEach(() => {
    memberships.list = [row("northwind", "org_admin")];
  });

  /** Each card's explanation, by its title: behind the (i) next to the title, no longer a paragraph of the body. */
  const EXPLAINED: [string, RegExp][] = [
    ["Profile", /^Your name, address, job title and department come from your identity provider/],
    ["Sessions", /^The browsers where you are signed in\./],
    ["Notifications", /^Tell this device when something waits for your decision\./],
    ["Where I am told", /^When something waits for you, the platform tries these channels in this order/],
    ["Access tokens", /^Every token you hold: for the API and the CLI/],
    ["Linked accounts", /^Your accounts on code forges and chat tools\./],
    ["Your secrets for connectors", /^Some connectors ask each member for a secret of their own/],
    ["Preferences", /^Kept in this browser: another browser keeps its own\./],
  ];

  it("keeps each card's explanation in a tooltip next to its title, folded until hover, focus or a click", async () => {
    vi.mocked(api.edition).mockResolvedValue({ edition: "community", features: [] } as never);
    listSessions([]);
    wrap();
    for (const [title, explanation] of EXPLAINED) {
      const card = screen.getByRole("heading", { level: 2, name: title }).closest("section")!;
      const about = within(card).getByRole("button", { name: `About ${title}` });
      // A screen reader reads it on focus; the eye sees it on hover, on focus or once clicked.
      expect(about).toHaveAccessibleDescription(explanation);
      const bubble = within(card).getByText(explanation).closest("[data-testid='info-tip-bubble']");
      expect(bubble, title).not.toBeNull();
      expect(bubble!.className).toMatch(/(^| )hidden( |$)/);
      expect(bubble!.className).toContain("group-focus-within/tip:block");
    }
    // The links of the tokens' explanation stay links, reachable with Tab from the (i).
    const tokens = screen.getByRole("heading", { level: 2, name: "Access tokens" }).closest("section")!;
    const bubble = within(tokens).getByRole("button", { name: "About Access tokens" }).nextElementSibling!;
    expect(within(bubble as HTMLElement).getByRole("link", { name: "Integrations" })).toHaveAttribute("href", "/integrations");
  });
});
